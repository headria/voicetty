# Changelog

## Unreleased

- iPhone and iPad app (preview) in `ios/`: an SSH terminal with push-to-talk dictation. whisper.cpp
  runs on the device, live typing, Enter sends, Esc cancels. Sign in with a per-device ed25519 key
  or a Keychain-stored password; host keys are trusted on first use and checked afterwards.

## 0.1.1

Security hardening.

- `VOICETTY_DEBUG=1` no longer logs typed characters; only control bytes (hotkey, Enter, Esc) are
  recorded, so passwords can't end up in the log.
- `voicetty setup` downloads models from a pinned commit and verifies a pinned SHA-256 hash; a
  corrupted or tampered file is rejected and deleted. Existing models are verified too.
- The control socket's `send` command only presses Enter for text being dictated; it no longer sends
  Enter when idle.
- Added SECURITY.md with the security model and how to report vulnerabilities.

## 0.1.0

First release.

- Push-to-talk dictation in any terminal via a pseudo-terminal wrapper (`voicetty <command>`)
- Live typing while you speak, with corrections and a final accurate pass
- Enter while dictating stops, waits for the final text, and sends it
- Bottom status bar with a recording timer, mic level meter and errors
- Local speech-to-text with whisper.cpp; faster-whisper and OpenAI-compatible backends
- Built-in developer vocabulary hint
- `voicetty ctl` control socket and a macOS menu bar app with global shortcuts
- `voicetty setup`, `doctor`, `devices`, `dictate`, `config`
