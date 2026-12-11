# Contributing to voicetty

Thanks for helping! voicetty is small on purpose: the core is pure Python standard library, so
please keep new runtime dependencies optional (behind an extra, like `faster-whisper`).

## Setup

```bash
git clone https://github.com/headria/voicetty && cd voicetty
uv tool install --editable .        # the `voicetty` command now runs your checkout
uv run --with pytest --no-project python -m pytest -q
```

The tests need no microphone or model: `VOICETTY_RECORDER=fake VOICETTY_BACKEND=fake` swap in a
fake recorder and transcriber, and `tests/test_e2e.py` drives the real wrapper inside a
pseudo-terminal.

To try a change by hand without speaking, use the same fakes:

```bash
VOICETTY_RECORDER=fake VOICETTY_BACKEND=fake VOICETTY_FAKE_TEXT="hello world" voicetty cat
```

## Layout

| Path | What |
| --- | --- |
| `src/voicetty/wrapper.py` | the pseudo-terminal wrapper: hotkey, live typing, status bar, control socket |
| `src/voicetty/recorder.py` | microphone recording (ffmpeg / sox) and the live level meter |
| `src/voicetty/transcribe.py` | speech-to-text backends |
| `src/voicetty/cli.py` | commands: `setup`, `doctor`, `dictate`, `ctl`, … |
| `macos/VoicettyMenu/` | the Swift menu bar app (`macos/build.sh` to build) |

## Pull requests

- Add or update a test for behaviour changes.
- Keep the terminal safe: never write anything to the program that didn't come from the user or a
  sanitized transcript.
- Never log transcripts or keystrokes.

Good first issues are on the roadmap in the README: voice activity detection, voice commands,
a Homebrew formula and Windows support.
