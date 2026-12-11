import os

import pytest

from voxterm.config import Config
from voxterm.keys import parse_hotkey
from voxterm.transcribe import clean
from voxterm.wrapper import PASTE_END, PASTE_START, Session, State, sanitize


def test_parse_hotkey():
    assert parse_hotkey("ctrl-]") == [b"\x1d", b"\x1b[93;5u"]
    assert parse_hotkey("ctrl-space")[0] == b"\x00"
    assert parse_hotkey("Ctrl+G") == [b"\x07", b"\x1b[103;5u"]
    for bad in ("ctrl-c", "ctrl-[", "f12", "alt-x"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_clean_drops_whisper_noise():
    assert clean(" [BLANK_AUDIO] ") == ""
    assert clean("  list the files\n (silence) in src ") == "list the files in src"


def test_sanitize_strips_control_chars():
    assert sanitize("rm -rf\x1b[A\nnow\x07") == b"rm -rf[A now"
    assert sanitize("سلام") == "سلام".encode()


def _session():
    cfg = Config(backend="fake", recorder="fake", sounds=False, title_status=False)
    s = Session(cfg, out_fd=os.open(os.devnull, os.O_WRONLY))
    return s


def test_filter_input_passes_through_and_toggles():
    s = _session()
    assert s.filter_input(b"abc") == b"abc"
    assert s.filter_input(b"ab\x1dcd") == b"abcd"
    assert s.state is State.RECORDING
    assert s.filter_input(b"\x1b") == b""  # Esc cancels while recording
    assert s.state is State.IDLE


def test_bracketed_paste_tracking():
    s = _session()
    s.track_output(b"prompt\x1b[?2004h$ ")
    assert s.bracketed
    s.track_output(b"\x1b[?2004l")
    assert not s.bracketed


def test_deliver_wraps_in_bracketed_paste():
    s = _session()
    r, w = os.pipe()
    s.master_fd = w
    s.bracketed = True
    s.results.put(("ok", "git status"))
    s._deliver()
    assert os.read(r, 100) == PASTE_START + b"git status" + PASTE_END


def test_prompt_echo_is_treated_as_silence():
    from voxterm.transcribe import transcribe
    cfg = Config(backend="fake", prompt="git, npm, Claude Code")
    cfg.fake_text = "Git, npm."
    assert transcribe("unused.wav", cfg) == ""
    cfg.fake_text = "git"  # a single real word is kept
    assert transcribe("unused.wav", cfg) == "git"
    cfg.fake_text = "git status please"
    assert transcribe("unused.wav", cfg) == "git status please"
