"""Drive the real wrapper inside a pseudo-terminal, with fake audio, around `cat`."""

import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def _read_until(fd, needle, timeout=5.0):
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if needle in buf:
                return buf
    raise AssertionError(f"{needle!r} not seen; got {buf!r}")


def test_dictation_reaches_child():
    pid, fd = pty.fork()
    if pid == 0:
        env = dict(os.environ, PYTHONPATH=os.path.abspath(SRC), VOICETTY_BACKEND="fake", VOICETTY_RECORDER="fake",
                   VOICETTY_FAKE_TEXT="echo hello world", VOICETTY_SOUNDS="0", VOICETTY_CONFIG="/nonexistent")
        env.pop("VOICETTY", None)
        os.execvpe(sys.executable, [sys.executable, "-m", "voicetty", "cat"], env)
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        # The status bar is drawn only once the wrapper is in raw mode and ready for the hotkey.
        startup = _read_until(fd, b"\xc2\xb7 ctrl-] to talk")
        os.write(fd, b"typed\r")
        startup += _read_until(fd, b"typed")
        assert b"\x1b[1;23r" in startup   # bottom row reserved via scroll region
        os.write(fd, b"\x1d")          # start "recording"
        live = _read_until(fd, b"echo hello world")  # typed live, before we stop
        time.sleep(0.2)
        os.write(fd, b"\x1d")          # stop -> fake transcript is inserted
        out = live + _read_until(fd, b"inserted 3 words")
        assert b"LIVE 0:0" in out       # status bar showed the recording state
        assert b"\x1d" not in out      # hotkey never reaches the child
        os.write(fd, b"\r\x04")        # end cat
        # Keep reading while waiting: like a real terminal, so the wrapper can flush on exit.
        end = time.time() + 5
        while time.time() < end:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                break
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    os.read(fd, 4096)
                except OSError:
                    pass
        else:
            raise AssertionError("wrapper did not exit after the child did")
        assert os.waitstatus_to_exitcode(status) == 0
    finally:
        os.close(fd)


def test_ctl_controls_running_session():
    """`voicetty ctl` finds the session through its socket and starts/sends dictation remotely."""
    import pathlib
    import shutil
    import subprocess
    import tempfile
    import threading
    tmp_path = pathlib.Path(tempfile.mkdtemp(dir="/tmp"))  # unix socket paths must stay short
    env = dict(os.environ, PYTHONPATH=os.path.abspath(SRC), VOICETTY_BACKEND="fake", VOICETTY_RECORDER="fake",
               VOICETTY_FAKE_TEXT="echo remote", VOICETTY_SOUNDS="0", VOICETTY_CONFIG="/nonexistent",
               XDG_STATE_HOME=str(tmp_path))
    env.pop("VOICETTY", None)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-m", "voicetty", "cat"], env)

    # Act like a real terminal: keep reading output while ctl talks to the session.
    output = bytearray()
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    return
                if not chunk:
                    return
                output.extend(chunk)

    def wait_for(needle, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            if needle in output:
                return
            time.sleep(0.02)
        raise AssertionError(f"{needle!r} not seen; got {bytes(output)[-300:]!r}")

    def ctl(cmd):
        return subprocess.run([sys.executable, "-m", "voicetty", "ctl", cmd], env=env,
                              capture_output=True, text=True).stdout

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    try:
        wait_for(b"\xc2\xb7 ctrl-] to talk")  # status bar drawn: the session is ready
        end = time.time() + 3
        while time.time() < end and not ctl("status"):  # the socket appears just after the banner
            time.sleep(0.05)
        assert "state=idle" in ctl("status")
        assert "state=recording" in ctl("start")
        wait_for(b"echo remote")       # typed live
        ctl("send")
        wait_for(b"sent 2 words")
        wait_for(b"echo remote\r\n")   # Enter was pressed: cat echoes the line back
        os.write(fd, b"\x04")
        end = time.time() + 5
        while time.time() < end and not os.waitpid(pid, os.WNOHANG)[0]:
            time.sleep(0.05)
        assert not list((tmp_path / "voicetty" / "sessions").glob("*.sock"))  # socket cleaned up
    finally:
        stop.set()
        t.join(1)
        os.close(fd)
        shutil.rmtree(tmp_path, ignore_errors=True)
