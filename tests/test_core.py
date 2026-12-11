import os

import pytest

from voicetty.config import Config
from voicetty.keys import parse_hotkey
from voicetty.transcribe import clean
from voicetty.wrapper import PASTE_END, PASTE_START, Session, State, sanitize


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


def _session(live=False):
    cfg = Config(backend="fake", recorder="fake", sounds=False, title_status=False, live=live)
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
    s.results.put(("ok", "git status", s.gen))
    s._deliver()
    assert os.read(r, 100) == PASTE_START + b"git status" + PASTE_END


def test_prompt_echo_is_treated_as_silence():
    from voicetty.transcribe import transcribe
    cfg = Config(backend="fake", prompt="git, npm, Claude Code")
    cfg.fake_text = "Git, npm."
    assert transcribe("unused.wav", cfg) == ""
    cfg.fake_text = "git"  # a single real word is kept
    assert transcribe("unused.wav", cfg) == "git"
    cfg.fake_text = "git status please"
    assert transcribe("unused.wav", cfg) == "git status please"


def test_child_cannot_take_over_status_row():
    s = _session()
    s.bar, s.rows, s.cols = True, 24, 80
    assert s.filter_output(b"a\x1b[rb") == b"a\x1b[1;23rb"
    assert s.filter_output(b"\x1b[5;30r") == b"\x1b[5;23r"
    assert s.filter_output(b"\x1b[2;10r") == b"\x1b[2;10r"
    assert s.filter_output(b"\x1bc").endswith(b"\x1b[1;23r\x1b8")


def test_status_bar_text():
    from voicetty.wrapper import State
    s = _session()
    s.cols = 80
    assert "ctrl-] to talk" in s._bar_text(0)[1]
    s.state, s.rec_started, s.last_loud, s.levels = State.RECORDING, 0.0, 0.0, [-20.0, -60.0]
    style, text = s._bar_text(65.0)
    assert style == "rec" and "REC 1:05" in text and "no sound" in text


def test_live_typing_corrects_with_backspaces():
    s = _session(live=True)
    r, w = os.pipe()
    s.master_fd = w
    s.state = State.RECORDING
    s.results.put(("partial", "show me the good", s.gen))
    s._deliver()
    assert os.read(r, 100) == b"show me the good"
    s.results.put(("partial", "show me the git status", s.gen))
    s._deliver()
    assert os.read(r, 100) == b"\x7f" * 3 + b"it status"   # only "ood" is retyped
    s.results.put(("partial", "stale", s.gen - 1))            # results from an old recording are ignored
    s.state = State.TRANSCRIBING
    s.results.put(("ok", "Show me the git status.", s.gen))
    s._deliver()
    assert os.read(r, 100) == b"\x7f" * 22 + b"Show me the git status."
    assert s.state is State.IDLE and s.typed == ""


def test_cancel_erases_live_text():
    s = _session(live=True)
    r, w = os.pipe()
    s.master_fd = w
    s.toggle()
    s.typed = "hello"
    s.cancel()
    assert os.read(r, 100) == b"\x7f" * 5


def test_enter_while_recording_stops_and_sends():
    import time
    s = _session(live=False)
    s.cfg.fake_text = "git status"
    r, w = os.pipe()
    s.master_fd = w
    s.start()
    assert s.filter_input(b"\r") == b""          # Enter is held back...
    assert s.state is State.TRANSCRIBING and s.submit_after
    end = time.time() + 5
    while s.results.empty() and time.time() < end:  # the final pass runs in a background thread
        time.sleep(0.01)
    s._deliver()
    assert os.read(r, 100) == b"git status"
    assert [b for _, b in s.pending] == [b"\r"]  # ...and sent after the final text


def test_enter_when_idle_passes_through():
    s = _session()
    assert s.filter_input(b"ls\r") == b"ls\r"


def test_control_commands():
    s = _session()
    assert s.handle_command("status").startswith("state=idle")
    s.handle_command("start")
    assert s.state is State.RECORDING
    assert "state=recording" in s.handle_command("status")
    s.handle_command("send")
    assert s.state is State.TRANSCRIBING and s.submit_after
    assert s.handle_command("bogus").startswith("error")


def test_debug_log_never_contains_typed_characters(monkeypatch):
    monkeypatch.setenv("VOICETTY_DEBUG", "1")
    s = _session()
    lines = []
    s.log = lines.append
    s.filter_input(b"hunter2\r")
    assert lines and all("hunter2" not in line for line in lines)
    assert "control bytes: 0d" in lines[0]


def test_socket_send_never_presses_enter_on_its_own():
    s = _session()
    assert s.handle_command("send") == "error not dictating"
    assert s.pending == []


def _fake_download(monkeypatch, payload):
    import io
    from voicetty import transcribe as t

    class Resp(io.BytesIO):
        headers = {"Content-Length": str(len(payload))}

    monkeypatch.setattr(t.urllib.request, "urlopen", lambda url, timeout=0: Resp(payload))
    return t


def test_model_download_rejects_bad_checksum(monkeypatch, tmp_path):
    t = _fake_download(monkeypatch, b"not the real model")
    with pytest.raises(t.TranscribeError, match="checksum mismatch"):
        t.download_model("tiny.en", tmp_path, progress=lambda *_: None)
    assert list(tmp_path.iterdir()) == []  # nothing left behind


def test_model_download_accepts_good_checksum(monkeypatch, tmp_path):
    import hashlib
    payload = b"pretend model bytes"
    t = _fake_download(monkeypatch, payload)
    monkeypatch.setitem(t.MODEL_SHA256, "tiny.en", hashlib.sha256(payload).hexdigest())
    path = t.download_model("tiny.en", tmp_path, progress=lambda *_: None)
    assert path.read_bytes() == payload
    assert "/resolve/" + t.MODEL_REPO_COMMIT + "/" in t.MODEL_URL.format(commit=t.MODEL_REPO_COMMIT, name="x")
