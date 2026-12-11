"""Configuration: defaults < config file < environment < command-line flags."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


def _xdg(var: str, fallback: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / fallback)


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / "voicetty"
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "voicetty"
MODELS_DIR = DATA_DIR / "models"
CONFIG_FILE = CONFIG_DIR / "config.toml"
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state") / "voicetty"
LOG_FILE = STATE_DIR / "voicetty.log"
# One control socket per running session; the menu bar app talks to these.
SESSIONS_DIR = STATE_DIR / "sessions"


def default_input_device() -> str:
    if sys.platform == "darwin":
        return ":default"  # avfoundation: the macOS system input device
    return "default"  # pulse / alsa


# Biases whisper toward terminal vocabulary ("git status", not "good status").
DEFAULT_PROMPT = "git, npm, pip, ssh, sudo, cd, ls, grep, Python, Docker, Claude Code, README"


@dataclass
class Config:
    # Key that starts/stops recording. Control keys only, e.g. "ctrl-]", "ctrl-space", "ctrl-g".
    hotkey: str = "ctrl-]"
    # Type the words into the terminal while you speak (corrected as you go).
    live: bool = True
    # Seconds between live updates.
    live_interval: float = 0.5
    # Press Enter automatically after inserting the text.
    auto_enter: bool = False
    # "whisper-cpp" (local, default), "faster-whisper" (local, Python), "openai" (any
    # OpenAI-compatible /audio/transcriptions endpoint), or "fake" (testing).
    backend: str = "whisper-cpp"
    # Model: for whisper-cpp a path or a short name like "base.en"; for faster-whisper a
    # size like "base.en"; for openai a model id like "whisper-1".
    model: str = "base.en"
    # Spoken language ("en", "fa", "de", ...) or "auto".
    language: str = "auto"
    # Recorder: "ffmpeg", "sox", or "fake" (testing).
    recorder: str = "ffmpeg"
    # Input device for the recorder. macOS: ":default" (system input) or ":0", ":1", ... (see `voicetty devices`).
    input_device: str = field(default_factory=default_input_device)
    # Show a status bar on the bottom row (recording timer, mic level, errors).
    status_bar: bool = True
    # Also show state in the terminal window title.
    title_status: bool = True
    # Play short sounds when recording starts/stops (macOS only).
    sounds: bool = True
    # Words/names to help recognition (whisper prompt). Add your own project names and tools.
    prompt: str = DEFAULT_PROMPT
    # OpenAI-compatible backend settings.
    api_base: str = "https://api.openai.com/v1"
    api_key_env: str = "OPENAI_API_KEY"
    # Text returned by the "fake" backend.
    fake_text: str = "hello from voicetty"
    # Path to whisper-cli binary (whisper.cpp); found on PATH if empty.
    whisper_cli: str = ""

    def api_key(self) -> str:
        return os.environ.get("VOICETTY_API_KEY") or os.environ.get(self.api_key_env, "")


def _coerce(value: str, current):
    if isinstance(current, bool):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return value


def load(path: Path | None = None) -> Config:
    cfg = Config()
    path = Path(os.environ.get("VOICETTY_CONFIG", "")) if os.environ.get("VOICETTY_CONFIG") else (path or CONFIG_FILE)
    if path.is_file() and tomllib is not None:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        for f in fields(cfg):
            if f.name in data:
                setattr(cfg, f.name, data[f.name])
    for f in fields(cfg):
        env = os.environ.get("VOICETTY_" + f.name.upper())
        if env is not None:
            setattr(cfg, f.name, _coerce(env, getattr(cfg, f.name)))
    return cfg


SAMPLE_CONFIG = """\
# voicetty configuration. Every key is optional.

hotkey = "ctrl-]"        # ctrl-<letter>, ctrl-space, ctrl-], ctrl-\\\\, ctrl-^, ctrl-_
live = true              # type words while you speak; false = insert once at the end
auto_enter = false       # press Enter after inserting the text
backend = "whisper-cpp"  # whisper-cpp | faster-whisper | openai
model = "base.en"        # tiny, base, small, medium, large-v3-turbo (+ ".en" variants) or a path
language = "auto"        # "en", "fa", "de", ... or "auto"
recorder = "ffmpeg"      # ffmpeg | sox
input_device = "{device}"
status_bar = true       # bottom-row status bar with recording timer and mic level
title_status = true
sounds = true
prompt = "{prompt}, kubectl, pytest"   # vocabulary hint: add your tools and project names

# For backend = "openai" (OpenAI, Groq, a local server, ...):
# api_base = "https://api.openai.com/v1"
# api_key_env = "OPENAI_API_KEY"
"""
