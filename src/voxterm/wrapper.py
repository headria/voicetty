"""The PTY wrapper: runs a command (your shell, ssh, claude, ...) and adds push-to-talk.

Everything you type is passed through unchanged, except the hotkey. Press it once to
start recording, press it again to stop; the transcript is then sent to the program
as if you had typed (or pasted) it. Press Esc while recording to cancel.
"""

from __future__ import annotations

import enum
import errno
import fcntl
import os
import pty
import queue
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tty

from .config import Config
from .keys import parse_hotkey
from .recorder import Recorder, RecorderError
from .transcribe import TranscribeError, transcribe

BRACKETED_ON = b"\x1b[?2004h"
BRACKETED_OFF = b"\x1b[?2004l"
PASTE_START, PASTE_END = b"\x1b[200~", b"\x1b[201~"
ESC = b"\x1b"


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


def _copy_winsize(src: int, dst: int) -> None:
    try:
        size = fcntl.ioctl(src, termios.TIOCGWINSZ, b"\0" * 8)
        fcntl.ioctl(dst, termios.TIOCSWINSZ, size)
    except OSError:
        pass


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
        self.title_restore_at: float | None = None
        self.pending: list[tuple[float, bytes]] = []  # (when, bytes for the child)
        self.child_pid = 0
        self.child_status: int | None = None

    # -- status feedback --------------------------------------------------------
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

    def _error(self, msg: str) -> None:
        _write_all(self.out_fd, b"\x07")
        self._title(f"voxterm: {msg}")
        self.title_restore_at = time.monotonic() + 4

    # -- state machine ------------------------------------------------------------
    def toggle(self) -> None:
        if self.state is State.IDLE:
            try:
                self.recorder.start()
            except RecorderError as e:
                self._error(str(e))
                return
            self.state = State.RECORDING
            self.title_restore_at = None
            self._title("● voxterm: listening… (hotkey = done, Esc = cancel)")
            self._sound("Tink")
        elif self.state is State.RECORDING:
            self.state = State.TRANSCRIBING
            self._title("… voxterm: transcribing")
            self._sound("Pop")
            threading.Thread(target=self._finish, daemon=True).start()
        else:
            _write_all(self.out_fd, b"\x07")  # busy

    def cancel(self) -> None:
        self.recorder.cancel()
        self.state = State.IDLE
        self._title(None)
        self._sound("Funk")

    def _finish(self) -> None:
        try:
            wav = self.recorder.stop()
            try:
                self.results.put(("ok", transcribe(wav, self.cfg)))
            finally:
                self.recorder.cleanup()
        except (RecorderError, TranscribeError) as e:
            self.results.put(("error", str(e)))
        except Exception as e:  # never kill the terminal over a dictation failure
            self.results.put(("error", f"{type(e).__name__}: {e}"))
        os.write(self.wake_w, b"!")

    def _deliver(self) -> None:
        while not self.results.empty():
            kind, text = self.results.get()
            self.state = State.IDLE
            if kind == "error":
                self._error(text)
                continue
            self._title(None)
            payload = sanitize(text)
            if not payload:
                self._error("heard nothing")
                continue
            if self.bracketed:
                payload = PASTE_START + payload + PASTE_END
            _write_all(self.master_fd, payload)
            if self.cfg.auto_enter:
                # A short gap so TUIs finish handling the paste before Enter arrives.
                self.pending.append((time.monotonic() + 0.08, b"\r"))

    # -- byte streams -------------------------------------------------------------
    def filter_input(self, data: bytes) -> bytes:
        """Remove hotkey presses from user input (acting on them); return what to forward."""
        if self.state is State.RECORDING and data == ESC:
            self.cancel()
            return b""
        out = bytearray()
        while data:
            hits = [(data.find(s), s) for s in self.hotkeys]
            hits = [(i, s) for i, s in hits if i >= 0]
            if not hits:
                out += data
                break
            i, seq = min(hits)
            out += data[:i]
            data = data[i + len(seq):]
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
        pid, self.master_fd = pty.fork()
        if pid == 0:  # child
            os.environ["VOXTERM"] = "1"
            try:
                os.execvp(argv[0], argv)
            except OSError as e:
                os.write(2, f"voxterm: cannot run {argv[0]}: {e.strerror}\r\n".encode())
            os._exit(127)

        self.child_pid = pid
        # macOS select() does not always report the pty closing, so also watch SIGCHLD.
        old_chld = signal.signal(signal.SIGCHLD, lambda *_: os.write(self.wake_w, b"c"))
        is_tty = os.isatty(self.in_fd)
        saved = termios.tcgetattr(self.in_fd) if is_tty else None
        old_winch = None
        if is_tty:
            _copy_winsize(self.in_fd, self.master_fd)
            old_winch = signal.signal(signal.SIGWINCH, lambda *_: _copy_winsize(self.in_fd, self.master_fd))
            tty.setraw(self.in_fd)
        try:
            self._loop()
        finally:
            if self.state is State.RECORDING:
                self.recorder.cancel()
            self._title(None)
            if saved is not None:
                termios.tcsetattr(self.in_fd, termios.TCSAFLUSH, saved)
            if old_winch is not None:
                signal.signal(signal.SIGWINCH, old_winch)
            signal.signal(signal.SIGCHLD, old_chld)
            os.close(self.master_fd)
        if self.child_status is None:
            _, self.child_status = os.waitpid(pid, 0)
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
            _write_all(self.out_fd, data)

    def _loop(self) -> None:
        fds = [self.in_fd, self.master_fd, self.wake_r]
        while True:
            now = time.monotonic()
            deadlines = [t for t, _ in self.pending]
            if self.title_restore_at:
                deadlines.append(self.title_restore_at)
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
                _write_all(self.out_fd, data)

            if self.in_fd in ready:
                data = os.read(self.in_fd, 4096)
                if not data:
                    fds.remove(self.in_fd)
                else:
                    data = self.filter_input(data)
                    if data:
                        _write_all(self.master_fd, data)

            if self.wake_r in ready:
                os.read(self.wake_r, 64)
                self._deliver()
                if self._child_exited():
                    self._drain_child()
                    return

            now = time.monotonic()
            due = [b for t, b in self.pending if t <= now]
            self.pending = [(t, b) for t, b in self.pending if t > now]
            for b in due:
                _write_all(self.master_fd, b)
            if self.title_restore_at and now >= self.title_restore_at:
                self.title_restore_at = None
                self._title(None)


def run(argv: list[str], cfg: Config) -> int:
    if os.environ.get("VOXTERM") == "1":
        sys.stderr.write("voxterm: already running inside voxterm; starting the command directly\n")
        os.execvp(argv[0], argv)
    return Session(cfg).run(argv)
