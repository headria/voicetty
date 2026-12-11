"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import termios
import tty
from pathlib import Path

from . import __version__, config
from .keys import parse_hotkey
from .recorder import Recorder, RecorderError, list_devices
from .transcribe import (KNOWN_MODELS, TranscribeError, download_model, find_whisper_cli, transcribe,
                         whisper_cpp_model_path)

SUBCOMMANDS = ("setup", "doctor", "devices", "dictate", "config", "ctl")

USAGE = """\
voicetty [options] [--] [command ...]   run a command (default: your $SHELL) with voice dictation
voicetty setup [--model NAME]           download a whisper.cpp model
voicetty doctor                         check that everything is installed
voicetty devices                        list microphones
voicetty dictate [--copy]               record once, print the text (for scripts and keybindings)
voicetty config                         write a sample config file
voicetty ctl toggle|start|stop|send|cancel|status
                                       control the most recently used voicetty session
"""


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("-k", "--hotkey", help="push-to-talk key (default ctrl-])")
    p.add_argument("-e", "--enter", action="store_true", default=None, help="press Enter after inserting text")
    p.add_argument("--no-live", dest="live", action="store_false", default=None,
                   help="insert the text once at the end instead of typing it while you speak")
    p.add_argument("-b", "--backend", choices=["whisper-cpp", "faster-whisper", "openai", "fake"])
    p.add_argument("-m", "--model", help="model name or path (default base.en)")
    p.add_argument("-l", "--language", help='spoken language, e.g. "en", "fa", or "auto"')
    p.add_argument("-d", "--device", dest="input_device", help="microphone (see: voicetty devices)")


def _apply(cfg: config.Config, ns: argparse.Namespace) -> config.Config:
    for name in ("hotkey", "backend", "model", "language", "input_device"):
        val = getattr(ns, name, None)
        if val:
            setattr(cfg, name, val)
    if getattr(ns, "enter", None):
        cfg.auto_enter = True
    if getattr(ns, "live", None) is False:
        cfg.live = False
    return cfg


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in SUBCOMMANDS:
        return globals()["cmd_" + argv[0]](argv[1:])

    p = argparse.ArgumentParser(prog="voicetty", usage=USAGE,
                                description="Push-to-talk voice dictation for any terminal.")
    _common(p)
    p.add_argument("--version", action="version", version=f"voicetty {__version__}")
    p.add_argument("command", nargs=argparse.REMAINDER, help="command to run (default: $SHELL)")
    ns = p.parse_args(argv)
    cfg = _apply(config.load(), ns)

    cmd = [c for c in ns.command if c != "--"] if ns.command[:1] == ["--"] else ns.command
    if not cmd:
        cmd = [os.environ.get("SHELL") or "/bin/sh"]
    try:
        parse_hotkey(cfg.hotkey)
    except ValueError as e:
        p.error(str(e))
    if not sys.stdin.isatty():
        p.error("stdin is not a terminal")

    from .wrapper import run
    key = cfg.hotkey
    sys.stderr.write(f"voicetty: press {key} to talk, {key} again to insert text, Esc to cancel.\n")
    return run(cmd, cfg)


# -- subcommands ------------------------------------------------------------------

def cmd_setup(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="voicetty setup", description="Download a whisper.cpp model.")
    p.add_argument("--model", default=None, choices=KNOWN_MODELS,
                   help="tiny/base/small are fast; large-v3-turbo is most accurate (default: config model)")
    ns = p.parse_args(argv)
    cfg = config.load()
    name = ns.model or cfg.model
    try:
        download_model(name)
    except TranscribeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not find_whisper_cli(cfg):
        print("\nNext: install whisper.cpp ->  brew install whisper-cpp   (Linux: build from github.com/ggml-org/whisper.cpp)")
    if name != cfg.model:
        print(f'\nTo use it, set  model = "{name}"  in {config.CONFIG_FILE}  (or pass --model {name})')
    return 0


def cmd_doctor(argv: list[str]) -> int:
    cfg = config.load()
    ok = True

    def check(cond: bool, good: str, bad: str) -> None:
        nonlocal ok
        print(("  ✓ " + good) if cond else ("  ✗ " + bad))
        ok = ok and cond

    print(f"voicetty {__version__}  (config: {config.CONFIG_FILE}{'' if config.CONFIG_FILE.exists() else ', not created'})")
    print(f"  hotkey={cfg.hotkey} backend={cfg.backend} model={cfg.model} language={cfg.language} "
          f"recorder={cfg.recorder} device={cfg.input_device}")
    try:
        parse_hotkey(cfg.hotkey)
        check(True, f"hotkey {cfg.hotkey} is valid", "")
    except ValueError as e:
        check(False, "", str(e))
    if cfg.recorder == "ffmpeg":
        check(bool(shutil.which("ffmpeg")), "ffmpeg found", "ffmpeg missing: brew install ffmpeg")
    elif cfg.recorder == "sox":
        check(bool(shutil.which("rec") or shutil.which("sox")), "sox found", "sox missing: brew install sox")
    if cfg.backend == "whisper-cpp":
        exe = find_whisper_cli(cfg)
        check(bool(exe), f"whisper-cli found: {exe}", "whisper-cli missing: brew install whisper-cpp")
        m = whisper_cpp_model_path(cfg.model)
        check(m.is_file(), f"model found: {m}", f"model missing: voicetty setup --model {cfg.model}")
    elif cfg.backend == "faster-whisper":
        try:
            import faster_whisper  # noqa: F401
            check(True, "faster-whisper installed", "")
        except ImportError:
            check(False, "", "faster-whisper missing: pip install faster-whisper")
    elif cfg.backend == "openai":
        check(bool(cfg.api_key()), f"API key found (${cfg.api_key_env})", f"set ${cfg.api_key_env}")
    if sys.platform == "darwin":
        print("  i the first recording asks for microphone access for your terminal app "
              "(System Settings → Privacy & Security → Microphone)")
    print("\nall good, run: voicetty" if ok else "\nfix the ✗ items above")
    return 0 if ok else 1


def cmd_devices(argv: list[str]) -> int:
    print("Microphones (put one in your config file):")
    print(list_devices())
    return 0


def cmd_dictate(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="voicetty dictate",
                                description="Record until Enter (or --seconds), then print the transcript.")
    _common(p)
    p.add_argument("-s", "--seconds", type=float, help="record a fixed number of seconds")
    p.add_argument("-c", "--copy", action="store_true", help="also copy the text to the clipboard")
    ns = p.parse_args(argv)
    cfg = _apply(config.load(), ns)
    rec = Recorder(cfg)
    try:
        rec.start()
        if ns.seconds:
            import time
            print(f"● recording {ns.seconds:g}s…", file=sys.stderr)
            time.sleep(ns.seconds)
        else:
            print("● recording, press Enter to stop (Ctrl-C to cancel)…", file=sys.stderr)
            _wait_for_enter()
        wav = rec.stop()
        print("… transcribing", file=sys.stderr)
        text = transcribe(wav, cfg)
    except KeyboardInterrupt:
        rec.cancel()
        print("cancelled", file=sys.stderr)
        return 130
    except (RecorderError, TranscribeError) as e:
        rec.cancel()
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        rec.cleanup()
    if not text:
        print("heard nothing (check the mic with: voicetty devices)", file=sys.stderr)
        return 1
    print(text)
    if ns.copy:
        _copy(text)
    return 0


def _wait_for_enter() -> None:
    tty_in = sys.stdin if sys.stdin.isatty() else open("/dev/tty")
    fd = tty_in.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while os.read(fd, 1) not in (b"\n", b"\r", b"\x04", b""):
            pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def _copy(text: str) -> None:
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-b", "-i"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, input=text.encode(), check=False)
            return
    print("no clipboard tool found", file=sys.stderr)


def cmd_config(argv: list[str]) -> int:
    path = config.CONFIG_FILE
    if path.exists() and "--force" not in argv:
        print(f"{path} already exists (use --force to overwrite)")
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.SAMPLE_CONFIG.format(device=config.default_input_device(), prompt=config.DEFAULT_PROMPT))
    print(f"wrote {path}")
    return 0


def sessions() -> list[str]:
    """Control sockets of running sessions, most recently used first (stale ones removed)."""
    import socket
    found = []
    if config.SESSIONS_DIR.is_dir():
        for p in config.SESSIONS_DIR.glob("*.sock"):
            try:
                pid = int(p.stem)
                os.kill(pid, 0)
            except (ValueError, ProcessLookupError):
                p.unlink(missing_ok=True)
                continue
            except PermissionError:
                pass
            found.append((p.stat().st_mtime, str(p)))
    return [path for _, path in sorted(found, reverse=True)]


def send_command(path: str, cmd: str) -> str:
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        s.connect(path)
        s.sendall(cmd.encode() + b"\n")
        return s.recv(1024).decode().strip()


def cmd_ctl(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="voicetty ctl", description="Control a running voicetty session.")
    p.add_argument("command", choices=["toggle", "start", "stop", "send", "cancel", "status", "list"])
    ns = p.parse_args(argv)
    socks = sessions()
    if not socks:
        print("no voicetty session is running", file=sys.stderr)
        return 1
    if ns.command == "list":
        for path in socks:
            try:
                print(Path(path).stem, send_command(path, "status"))
            except OSError as e:
                print(Path(path).stem, f"unreachable: {e}")
        return 0
    try:
        print(send_command(socks[0], ns.command))
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0
