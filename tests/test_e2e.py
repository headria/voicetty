"""Drive the real wrapper inside a pseudo-terminal, with fake audio, around `cat`."""

import os
import pty
import select
import sys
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
        env = dict(os.environ, PYTHONPATH=os.path.abspath(SRC), VOXTERM_BACKEND="fake", VOXTERM_RECORDER="fake",
                   VOXTERM_FAKE_TEXT="echo hello world", VOXTERM_SOUNDS="0", VOXTERM_CONFIG="/nonexistent")
        env.pop("VOXTERM", None)
        os.execvpe(sys.executable, [sys.executable, "-m", "voxterm", "cat"], env)
    try:
        _read_until(fd, b"to talk")
        time.sleep(0.3)
        os.write(fd, b"typed\r")
        _read_until(fd, b"typed")
        os.write(fd, b"\x1d")          # start "recording"
        time.sleep(0.2)
        os.write(fd, b"\x1d")          # stop -> fake transcript is inserted
        out = _read_until(fd, b"echo hello world")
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
