"""Microphone recording via ffmpeg or sox, writing 16 kHz mono WAV (what whisper wants)."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import array
import math
import wave

from .config import Config


class RecorderError(RuntimeError):
    pass


class Recorder:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.path: str | None = None

    # -- command lines ---------------------------------------------------------
    def _command(self, out: str) -> list[str]:
        kind = self.cfg.recorder
        if kind == "ffmpeg":
            exe = shutil.which("ffmpeg")
            if not exe:
                raise RecorderError("ffmpeg not found (macOS: brew install ffmpeg)")
            if sys.platform == "darwin":
                src = ["-f", "avfoundation", "-i", self.cfg.input_device]
            else:
                fmt = "pulse" if shutil.which("pactl") else "alsa"
                src = ["-f", fmt, "-i", self.cfg.input_device]
            return [exe, "-hide_banner", "-loglevel", "error", "-y",
                    *src, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                    # flush every packet so the live level meter can read the growing file
                    "-flush_packets", "1", "-fflags", "+bitexact", out]
        if kind == "sox":
            exe = shutil.which("rec") or shutil.which("sox")
            if not exe:
                raise RecorderError("sox not found (macOS: brew install sox)")
            pre = [exe] if exe.endswith("rec") else [exe, "-d"]
            return [*pre, "-q", "-c", "1", "-r", "16000", "-b", "16", out]
        raise RecorderError(f"unknown recorder {kind!r}")

    # -- lifecycle --------------------------------------------------------------
    def start(self) -> None:
        fd, self.path = tempfile.mkstemp(prefix="voxterm-", suffix=".wav")
        os.close(fd)
        if self.cfg.recorder == "fake":
            return
        self.proc = subprocess.Popen(
            self._command(self.path),
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            start_new_session=True,  # keep our terminal's Ctrl-C away from it
        )
        time.sleep(0.05)
        if self.proc.poll() is not None:
            err = self.proc.stderr.read().decode(errors="replace").strip() if self.proc.stderr else ""
            self.proc = None
            raise RecorderError(f"recorder failed to start: {err or 'unknown error'}")

    def level(self, window: float = 0.12) -> float | None:
        """Loudness of the last `window` seconds in dBFS (about -90 silent .. 0 max), None if unknown."""
        if self.cfg.recorder == "fake" or not self.path:
            return None
        try:
            size = os.path.getsize(self.path)
            n = int(16000 * window) * 2
            if size < 44 + n:
                return None
            with open(self.path, "rb") as fh:
                fh.seek((size - n) & ~1)
                raw = fh.read(n)
        except OSError:
            return None
        samples = array.array("h")
        samples.frombytes(raw[: len(raw) & ~1])
        if sys.byteorder == "big":
            samples.byteswap()
        if not samples:
            return None
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        return 20 * math.log10(max(rms, 1.0) / 32768)

    def stop(self) -> str:
        """Stop recording and return the WAV path."""
        if self.cfg.recorder == "fake":
            _write_silence(self.path)
            return self.path
        proc, self.proc = self.proc, None
        if proc is None:
            raise RecorderError("not recording")
        try:
            if self.cfg.recorder == "ffmpeg" and proc.stdin:
                proc.stdin.write(b"q")  # ffmpeg finishes the file cleanly on 'q'
                proc.stdin.flush()
                proc.stdin.close()
            else:
                proc.send_signal(signal.SIGINT)
            proc.wait(timeout=5)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()
        if not self.path or not os.path.exists(self.path) or os.path.getsize(self.path) <= 44:
            err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
            raise RecorderError(f"no audio captured{': ' + err if err else ''}")
        return self.path

    def cancel(self) -> None:
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()
            self.proc = None
        self.cleanup()

    def cleanup(self) -> None:
        if self.path and os.path.exists(self.path):
            os.unlink(self.path)
        self.path = None


def _write_silence(path: str, seconds: float = 0.5) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))


def list_devices() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        return "ffmpeg not found"
    if sys.platform == "darwin":
        r = subprocess.run([exe, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                           capture_output=True, text=True)
        lines = r.stderr.splitlines()
        out, audio = [], False
        for ln in lines:
            if "audio devices" in ln:
                audio = True
                continue
            if audio and "] [" in ln:
                idx_name = ln.split("] ", 1)[1]
                idx, name = idx_name.split("] ", 1)
                out.append(f'  input_device = ":{idx.strip("[")}"   # {name}')
        return "\n".join(out) or r.stderr
    if shutil.which("pactl"):
        r = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True)
        return r.stdout
    r = subprocess.run(["arecord", "-L"], capture_output=True, text=True)
    return r.stdout or r.stderr
