"""The PTY wrapper: runs a command (your shell, ssh, claude, ...) and adds push-to-talk.

Everything you type is passed through unchanged, except the hotkey. Press it once to
start recording, press it again to stop; the transcript is then sent to the program
as if you had typed (or pasted) it. Press Esc while recording to cancel.

The bottom row of the terminal is reserved for a status bar (like tmux): the program
is told the screen is one row shorter, and a scroll region keeps its output above it.
"""

from __future__ import annotations

import enum
import errno
import fcntl
import os
import pty
import queue
import re
import select
import socket
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tty

from .config import LOG_FILE, SESSIONS_DIR, Config
from .keys import parse_hotkey
from .recorder import Recorder, RecorderError
from .transcribe import TranscribeError, transcribe

BRACKETED_ON = b"\x1b[?2004h"
BRACKETED_OFF = b"\x1b[?2004l"
PASTE_START, PASTE_END = b"\x1b[200~", b"\x1b[201~"
ESC = b"\x1b"
DECSTBM = re.compile(rb"\x1b\[(\d*)(?:;(\d*))?r")
RIS = b"\x1bc"

METER = " ▁▂▃▄▅▆▇█"
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
QUIET_DB = -55.0      # below this the mic is effectively hearing nothing
NO_SOUND_AFTER = 2.5  # seconds of silence before suggesting a mic/permission problem


class State(enum.Enum):
    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"


def sanitize(text: str) -> bytes:
    """Drop control characters so a transcript can never inject keys or escape sequences."""
    text = "".join(" " if ch in "\r\n\t" else ch for ch in text)
    text = "".join(ch for ch in text if ch >= " " and ch != "\x7f" and not 0x80 <= ord(ch) < 0xA0)
    return text.encode("utf-8")


def _write_all(fd: int, data: bytes) -> None:
    while data:
        try:
            n = os.write(fd, data)
        except InterruptedError:
            continue
        except BlockingIOError:
            select.select([], [fd], [])
            continue
        data = data[n:]


def _get_winsize(fd: int) -> tuple[int, int]:
    try:
        rows, cols, _, _ = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        return rows, cols
    except OSError:
        return 0, 0


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        pass


class Log:
    """Tiny append-only debug log (never contains transcripts or keystrokes)."""

    def __init__(self) -> None:
        self.fh = None
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            self.fh = LOG_FILE.open("a", buffering=1)
        except OSError:
            pass

    def __call__(self, msg: str) -> None:
        if self.fh:
            self.fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


class Session:
    def __init__(self, cfg: Config, out_fd: int = 1, in_fd: int = 0):
        self.cfg = cfg
        self.hotkeys = parse_hotkey(cfg.hotkey)
        self.in_fd, self.out_fd = in_fd, out_fd
        self.state = State.IDLE
        self.recorder = Recorder(cfg)
        self.results: queue.Queue[tuple[str, str]] = queue.Queue()
        self.wake_r, self.wake_w = os.pipe()
        self.bracketed = False
        self.master_fd = -1
        self.title_pushed = False
        self.pending: list[tuple[float, bytes]] = []  # (when, bytes for the child)
        self.child_pid = 0
        self.child_status: int | None = None
        self.log = Log()
        # status bar
        self.bar = False
        self.rows = self.cols = 0
        self.bar_dirty = True
        self.last_output = 0.0
        self.last_bar = ""
        self.flash: tuple[str, str, float] | None = None  # (style, text, until)
        self.rec_started = 0.0
        self.levels: list[float] = []
        self.last_loud = 0.0
        self.resized = False
        # live dictation
        self.gen = 0             # bumps on every start/stop/cancel so stale results are dropped
        self.typed = ""          # live text currently on the prompt
        self.submit_after = False  # press Enter after the final text (Enter pressed while dictating)
        self.ipc: socket.socket | None = None
        self.ipc_path = ""
        self.last_touch = 0.0
        self.name = ""
        self.heard_speech = False

    # -- feedback ---------------------------------------------------------------
    def _title(self, text: str | None) -> None:
        if not self.cfg.title_status:
            return
        if text is None:
            if self.title_pushed:
                _write_all(self.out_fd, b"\x1b[23;0t")  # pop saved title
                self.title_pushed = False
            return
        if not self.title_pushed:
            _write_all(self.out_fd, b"\x1b[22;0t")  # push current title
            self.title_pushed = True
        _write_all(self.out_fd, b"\x1b]2;" + sanitize(text) + b"\x07")

    def _sound(self, name: str) -> None:
        if self.cfg.sounds and sys.platform == "darwin":
            path = f"/System/Library/Sounds/{name}.aiff"
            if os.path.exists(path):
                subprocess.Popen(["afplay", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)

    def _flash(self, style: str, text: str, seconds: float = 5.0) -> None:
        self.flash = (style, text, time.monotonic() + seconds)
        self.bar_dirty = True

    def _error(self, msg: str) -> None:
        self.log(f"error: {msg}")
        _write_all(self.out_fd, b"\x07")
        self._title(None)
        self._flash("error", f"✗ {msg}", 8.0)
        if not self.bar:  # no status bar: fall back to the window title
            self._title(f"voicetty: {msg}")

    # -- status bar ---------------------------------------------------------------
    def _bar_setup(self) -> None:
        """Reserve the bottom row: shrink the child's screen and set a scroll region above it."""
        rows, cols = _get_winsize(self.in_fd)
        self.rows, self.cols = rows, cols
        self.bar = self.cfg.status_bar and rows >= 4 and cols >= 20 and os.isatty(self.out_fd)
        if not self.bar:
            if rows and cols:
                _set_winsize(self.master_fd, rows, cols)
            return
        _set_winsize(self.master_fd, rows - 1, cols)
        # If the cursor is on the last row, scroll everything up one line first.
        _write_all(self.out_fd, b"\r\n\x1b[1A" + self._region())
        self.bar_dirty = True

    def _region(self) -> bytes:
        return b"\x1b7\x1b[1;%dr\x1b8" % (self.rows - 1)

    def _bar_teardown(self) -> None:
        if self.bar:
            _write_all(self.out_fd, b"\x1b7\x1b[r\x1b[%d;1H\x1b[0m\x1b[2K\x1b8" % self.rows)
            self.bar = False

    def filter_output(self, data: bytes) -> bytes:
        """Keep the child inside its scroll region (it may try to reset it to the full screen)."""
        if not self.bar:
            return data
        limit = self.rows - 1

        def clamp(m: re.Match) -> bytes:
            top = m.group(1) or b"1"
            bottom = int(m.group(2) or limit)
            return b"\x1b[%s;%dr" % (top, min(bottom, limit))

        data = DECSTBM.sub(clamp, data)
        if RIS in data:
            data += self._region()
        return data

    def _bar_text(self, now: float) -> tuple[str, str]:
        key = self.cfg.hotkey
        if self.state is State.RECORDING:
            secs = int(now - self.rec_started)
            meter = "".join(METER[min(8, max(0, int((db - QUIET_DB) / 5)))] if db is not None else "·"
                            for db in self.levels[-12:]).ljust(12, " ")
            hint = f"{key} = insert · Esc = cancel"
            if now - self.last_loud > NO_SOUND_AFTER and now - self.rec_started > NO_SOUND_AFTER:
                if any(db is not None for db in self.levels):
                    hint = "no sound: check mic & Privacy > Microphone"
            label = "● LIVE" if self.cfg.live else "● REC"
            return "rec", f" {label} {secs // 60}:{secs % 60:02d} {meter} {hint} "
        if self.state is State.TRANSCRIBING:
            spin = SPINNER[int(now * 10) % len(SPINNER)]
            return "busy", f" {spin} transcribing… "
        if self.flash and now < self.flash[2]:
            return self.flash[0], " " + self.flash[1] + " "
        return "idle", f" voicetty · {key} to talk "

    _STYLES = {
        "idle": b"\x1b[0;2m",            # dim
        "rec": b"\x1b[0;1;97;41m",       # bold white on red
        "busy": b"\x1b[0;1;30;43m",      # black on yellow
        "ok": b"\x1b[0;1;30;42m",        # black on green
        "error": b"\x1b[0;1;97;41m",
    }

    def _draw_bar(self, now: float) -> None:
        style, text = self._bar_text(now)
        if len(text) > self.cols - 1:
            text = text[: self.cols - 2] + "…"
        key = style + text
        if key == self.last_bar and not self.bar_dirty:
            return
        self.last_bar, self.bar_dirty = key, False
        _write_all(self.out_fd, b"\x1b7\x1b[%d;1H\x1b[0m\x1b[2K" % self.rows
                   + self._STYLES[style] + text.encode() + b"\x1b[0m\x1b8")

    def _tick_bar(self, now: float) -> None:
        if self.state is State.RECORDING:
            db = self.recorder.level()
            self.levels.append(db)
            del self.levels[:-12]
            if db is not None and db > QUIET_DB:
                self.last_loud = now
            if db is None or db > QUIET_DB:
                self.heard_speech = True
        if self.flash and now >= self.flash[2]:
            self.flash = None
            self.bar_dirty = True
        # Only draw while the program is quiet, so we never land inside its escape sequences.
        if self.bar and now - self.last_output >= 0.03:
            self._draw_bar(now)

    def _on_resize(self) -> None:
        rows, cols = _get_winsize(self.in_fd)
        if not self.bar:
            if rows and cols:
                _set_winsize(self.master_fd, rows, cols)
            return
        self.rows, self.cols = rows, cols
        _set_winsize(self.master_fd, max(1, rows - 1), cols)
        _write_all(self.out_fd, self._region())
        self.bar_dirty = True

    # -- state machine ------------------------------------------------------------
    def toggle(self) -> None:
        self.log(f"toggle (state={self.state.value})")
        if self.state is State.IDLE:
            self.start()
        elif self.state is State.RECORDING:
            self.stop()
        else:
            _write_all(self.out_fd, b"\x07")  # busy
        self.bar_dirty = True

    def start(self) -> None:
        if self.state is not State.IDLE:
            return
        try:
            self.recorder.start()
        except RecorderError as e:
            self._error(str(e))
            return
        self.log(f"recording started (live={self.cfg.live})")
        self.state = State.RECORDING
        self.rec_started = self.last_loud = time.monotonic()
        self.levels = []
        self.heard_speech = False
        self.typed = ""
        self.submit_after = False
        self.flash = None
        self.gen += 1
        if self.cfg.live:
            threading.Thread(target=self._live_loop, args=(self.gen,), daemon=True).start()
        self._title("● voicetty: listening…")
        self._sound("Tink")
        self.bar_dirty = True

    def stop(self, submit: bool = False) -> None:
        """Stop recording and run the final pass; with submit, press Enter once the text is in."""
        if submit:
            self.submit_after = True
        if self.state is not State.RECORDING:
            return
        self.log(f"recording stopped after {time.monotonic() - self.rec_started:.1f}s (submit={submit})")
        self.state = State.TRANSCRIBING
        self.gen += 1  # any live result still in flight is now stale
        self._title("… voicetty: transcribing")
        self._sound("Pop")
        threading.Thread(target=self._finish, args=(self.gen,), daemon=True).start()
        self.bar_dirty = True

    def cancel(self) -> None:
        self.log("recording cancelled")
        self.gen += 1
        self.recorder.cancel()
        self.state = State.IDLE
        self._set_typed("")  # erase the live text
        self._title(None)
        self._sound("Funk")
        self._flash("idle", "cancelled", 2.0)

    def _prewarm(self) -> None:
        """Run whisper once on silence so the first real dictation doesn't pay GPU/model warm-up."""
        if self.cfg.backend != "whisper-cpp":
            return
        import tempfile
        from .recorder import _write_silence
        fd, path = tempfile.mkstemp(prefix="voicetty-warm-", suffix=".wav")
        os.close(fd)
        t0 = time.monotonic()
        try:
            _write_silence(path, 1.0)
            transcribe(path, self.cfg)
            self.log(f"prewarm done in {time.monotonic() - t0:.2f}s")
        except Exception as e:
            self.log(f"prewarm failed: {e}")  # the real attempt will show the error
        finally:
            os.unlink(path)

    def _live_loop(self, gen: int) -> None:
        """While recording, re-transcribe everything heard so far and post it as a partial result."""
        last = 0.0
        while self.gen == gen and self.state is State.RECORDING:
            time.sleep(0.05)
            if time.monotonic() - last < self.cfg.live_interval or not self.heard_speech:
                continue
            last = time.monotonic()
            snap = self.recorder.snapshot()
            if not snap:
                continue
            try:
                text = transcribe(snap, self.cfg)
            except Exception as e:  # the final pass reports real errors
                self.log(f"live update failed: {e}")
                continue
            finally:
                os.unlink(snap)
            if self.gen == gen:
                self.results.put(("partial", text, gen))
                os.write(self.wake_w, b"p")

    def _finish(self, gen: int) -> None:
        t0 = time.monotonic()
        try:
            wav = self.recorder.stop()
            try:
                text = transcribe(wav, self.cfg)
                self.log(f"transcribed {len(text.split())} words in {time.monotonic() - t0:.2f}s")
                self.results.put(("ok", text, gen))
            finally:
                self.recorder.cleanup()
        except (RecorderError, TranscribeError) as e:
            self.results.put(("error", str(e), gen))
        except Exception as e:  # never kill the terminal over a dictation failure
            self.results.put(("error", f"{type(e).__name__}: {e}", gen))
        os.write(self.wake_w, b"!")

    def _set_typed(self, text: str) -> None:
        """Make the live text on the prompt read `text`: backspace over what changed, type the rest."""
        new = sanitize(text).decode("utf-8")
        old = self.typed
        keep = 0
        while keep < min(len(old), len(new)) and old[keep] == new[keep]:
            keep += 1
        data = b"\x7f" * (len(old) - keep) + new[keep:].encode("utf-8")
        if data:
            _write_all(self.master_fd, data)
        self.typed = new

    def _deliver(self) -> None:
        while not self.results.empty():
            kind, text, gen = self.results.get()
            if kind == "partial":
                if gen == self.gen and self.state is State.RECORDING:
                    self._set_typed(text)
                    self.bar_dirty = True
                continue
            if gen != self.gen:
                continue
            self.state = State.IDLE
            self.bar_dirty = True
            if kind == "error":
                self._error(text)
                continue
            self._title(None)
            if self.cfg.live:
                if text:
                    self._set_typed(text)  # final, most accurate pass replaces the live text
                final = self.typed
                self.typed = ""
            else:
                final = sanitize(text).decode("utf-8")
                payload = final.encode("utf-8")
                if payload:
                    _write_all(self.master_fd, PASTE_START + payload + PASTE_END if self.bracketed else payload)
            submit, self.submit_after = self.submit_after or self.cfg.auto_enter, False
            if not final:
                self._error("heard nothing: speak closer, or check `voicetty devices`")
                continue
            words = len(final.split())
            self._flash("ok", f"✓ {'sent' if submit else 'inserted'} {words} word{'s' if words != 1 else ''}"
                        + ("" if submit else " · press Enter to send"), 3.0)
            if submit:
                # A short gap so TUIs finish handling the text before Enter arrives.
                self.pending.append((time.monotonic() + 0.08, b"\r"))

    # -- control socket (used by the menu bar app) --------------------------------
    def _ipc_setup(self) -> None:
        try:
            SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(SESSIONS_DIR, 0o700)
            self.ipc_path = str(SESSIONS_DIR / f"{os.getpid()}.sock")
            if len(self.ipc_path.encode()) > 100:
                raise OSError(f"socket path too long ({self.ipc_path}); set a shorter XDG_STATE_HOME")
            if os.path.exists(self.ipc_path):
                os.unlink(self.ipc_path)
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(self.ipc_path)
            os.chmod(self.ipc_path, 0o600)
            sock.listen(8)
            sock.setblocking(False)
            self.ipc = sock
        except OSError as e:
            self.log(f"control socket unavailable: {e}")
            self.ipc = None

    def _ipc_teardown(self) -> None:
        if self.ipc is not None:
            self.ipc.close()
            self.ipc = None
            try:
                os.unlink(self.ipc_path)
            except OSError:
                pass

    def _touch(self) -> None:
        """Mark this session as the most recently used one (the menu bar app targets it)."""
        now = time.monotonic()
        if self.ipc is not None and now - self.last_touch > 1.0:
            self.last_touch = now
            try:
                os.utime(self.ipc_path)
            except OSError:
                pass

    def _ipc_accept(self) -> None:
        try:
            conn, _ = self.ipc.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(0.5)
            try:
                cmd = conn.recv(256).decode(errors="replace").strip()
            except OSError:
                return
            reply = self.handle_command(cmd)
            try:
                conn.sendall(reply.encode() + b"\n")
            except OSError:
                pass

    def handle_command(self, cmd: str) -> str:
        if cmd in ("toggle", "start", "stop", "send", "cancel"):
            self.log(f"remote command: {cmd}")
            self._touch()
        if cmd == "toggle":
            self.toggle()
        elif cmd == "start":
            self.start()
        elif cmd == "stop":
            self.stop()
        elif cmd == "send":
            # Only ever presses Enter for text voicetty just dictated, never on its own.
            if self.state is State.IDLE:
                return "error not dictating"
            self.stop(submit=True)
        elif cmd == "cancel":
            if self.state is State.RECORDING:
                self.cancel()
        elif cmd != "status":
            return "error unknown command"
        secs = time.monotonic() - self.rec_started if self.state is State.RECORDING else 0.0
        return (f"state={self.state.value} secs={secs:.0f} live={int(self.cfg.live)} "
                f"name={self.name} hotkey={self.cfg.hotkey}")

    # -- byte streams -------------------------------------------------------------
    def filter_input(self, data: bytes) -> bytes:
        """Act on the hotkey, Esc and Enter during dictation; return the bytes to forward."""
        if os.environ.get("VOICETTY_DEBUG"):
            # Only control bytes (hotkeys, Enter, Esc) are logged, never typed characters,
            # so passwords and other secrets can't end up in the log.
            controls = " ".join(f"{b:02x}" for b in data if b < 0x20 or b == 0x7F)
            self.log(f"input {len(data)} bytes; control bytes: {controls or 'none'}")
        if self.state is State.RECORDING and data == ESC:
            self.cancel()
            return b""
        out = bytearray()
        while data:
            keys = list(self.hotkeys)
            if self.state is not State.IDLE:
                keys.append(b"\r")  # Enter: finish dictation, then send
            hits = [(data.find(k), k) for k in keys]
            hits = [(i, k) for i, k in hits if i >= 0]
            if not hits:
                out += data
                break
            i, key = min(hits)
            out += data[:i]
            data = data[i + len(key):]
            if key == b"\r":
                self.log("enter during dictation: stop and send")
                self.stop(submit=True)
            else:
                self.toggle()
        return bytes(out)

    def track_output(self, data: bytes) -> None:
        on, off = data.rfind(BRACKETED_ON), data.rfind(BRACKETED_OFF)
        if on > off:
            self.bracketed = True
        elif off > on:
            self.bracketed = False

    # -- main loop ----------------------------------------------------------------
    def run(self, argv: list[str]) -> int:
        self.log(f"start {argv[0]!r} hotkey={self.cfg.hotkey} backend={self.cfg.backend} "
                 f"model={self.cfg.model} device={self.cfg.input_device}")
        pid, self.master_fd = pty.fork()
        if pid == 0:  # child
            os.environ["VOICETTY"] = "1"
            try:
                os.execvp(argv[0], argv)
            except OSError as e:
                os.write(2, f"voicetty: cannot run {argv[0]}: {e.strerror}\r\n".encode())
            os._exit(127)

        self.child_pid = pid
        self.name = os.path.basename(argv[0])
        self._ipc_setup()
        threading.Thread(target=self._prewarm, daemon=True).start()
        # macOS select() does not always report the pty closing, so also watch SIGCHLD.
        old_chld = signal.signal(signal.SIGCHLD, lambda *_: os.write(self.wake_w, b"c"))
        is_tty = os.isatty(self.in_fd)
        saved = termios.tcgetattr(self.in_fd) if is_tty else None
        old_winch = None
        if is_tty:
            self._bar_setup()

            def on_winch(*_):
                self.resized = True
                os.write(self.wake_w, b"w")

            old_winch = signal.signal(signal.SIGWINCH, on_winch)
            tty.setraw(self.in_fd)
        try:
            self._loop()
        finally:
            if self.state is State.RECORDING:
                self.recorder.cancel()
            self._ipc_teardown()
            self._bar_teardown()
            self._title(None)
            if saved is not None:
                termios.tcsetattr(self.in_fd, termios.TCSAFLUSH, saved)
            if old_winch is not None:
                signal.signal(signal.SIGWINCH, old_winch)
            signal.signal(signal.SIGCHLD, old_chld)
            os.close(self.master_fd)
        if self.child_status is None:
            _, self.child_status = os.waitpid(pid, 0)
        self.log("exit")
        return os.waitstatus_to_exitcode(self.child_status)

    def _child_exited(self) -> bool:
        if self.child_status is None:
            try:
                done, status = os.waitpid(self.child_pid, os.WNOHANG)
            except ChildProcessError:
                return True
            if done:
                self.child_status = status
        return self.child_status is not None

    def _drain_child(self) -> None:
        while True:
            r, _, _ = select.select([self.master_fd], [], [], 0.05)
            if not r:
                return
            try:
                data = os.read(self.master_fd, 65536)
            except OSError:
                return
            if not data:
                return
            _write_all(self.out_fd, self.filter_output(data))

    def _loop(self) -> None:
        fds = [self.in_fd, self.master_fd, self.wake_r]
        if self.ipc is not None:
            fds.append(self.ipc)
        while True:
            now = time.monotonic()
            deadlines = [t for t, _ in self.pending]
            if self.bar and (self.bar_dirty or self.flash or self.state is not State.IDLE):
                deadlines.append(now + 0.1)  # animate / redraw
            elif self.state is State.RECORDING:
                deadlines.append(now + 0.1)
            timeout = max(0.0, min(deadlines) - now) if deadlines else None
            try:
                ready, _, _ = select.select(fds, [], [], timeout)
            except InterruptedError:
                continue

            if self.master_fd in ready:
                try:
                    data = os.read(self.master_fd, 65536)
                except OSError as e:
                    if e.errno in (errno.EIO, errno.EBADF):
                        return
                    raise
                if not data:
                    return
                self.track_output(data)
                _write_all(self.out_fd, self.filter_output(data))
                self.last_output = time.monotonic()
                self.bar_dirty = True  # the program may have cleared the screen

            if self.in_fd in ready:
                data = os.read(self.in_fd, 4096)
                if not data:
                    fds.remove(self.in_fd)
                else:
                    self._touch()
                    data = self.filter_input(data)
                    if data:
                        _write_all(self.master_fd, data)

            if self.ipc is not None and self.ipc in ready:
                self._ipc_accept()

            if self.wake_r in ready:
                os.read(self.wake_r, 64)
                if self.resized:
                    self.resized = False
                    self._on_resize()
                self._deliver()
                if self._child_exited():
                    self._drain_child()
                    return

            now = time.monotonic()
            due = [b for t, b in self.pending if t <= now]
            self.pending = [(t, b) for t, b in self.pending if t > now]
            for b in due:
                _write_all(self.master_fd, b)
            self._tick_bar(now)


def run(argv: list[str], cfg: Config) -> int:
    if os.environ.get("VOICETTY") == "1":
        sys.stderr.write("voicetty: already running inside voicetty; starting the command directly\n")
        os.execvp(argv[0], argv)
    return Session(cfg).run(argv)
