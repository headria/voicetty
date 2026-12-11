# Security

## Reporting a vulnerability

Please report security problems privately through
[GitHub's private vulnerability reporting](https://github.com/headria/voicetty/security/advisories/new),
not in a public issue. You'll get a reply within a few days.

## Security model

voicetty is a pseudo-terminal wrapper (like `tmux` or `script`) that adds dictation.

- **No network listeners.** The only listener is a Unix socket per session in
  `~/.local/state/voicetty/sessions/` (directory `0700`, socket `0600`), so only your own user can
  reach it. Its `send` command presses Enter only for text voicetty is currently dictating.
- **Never runs anything on its own.** Transcripts are typed into the program, with control characters
  stripped so speech can't inject keystrokes or escape sequences. Nothing runs until you press Enter,
  unless you opt in with `-e` / `auto_enter`.
- **Local by default.** Audio is recorded and transcribed on your machine and kept in temporary files
  readable only by you, deleted after each transcription. Only the optional `openai` backend sends
  audio over the network.
- **Verified models.** `voicetty setup` downloads models from a pinned commit and checks a pinned
  SHA-256 hash before using them.
- **No secrets in logs.** `~/.local/state/voicetty/voicetty.log` records events (started, stopped,
  word counts), never transcripts or typed characters, even with `VOICETTY_DEBUG=1`.
- **Supply chain.** No runtime dependencies. PyPI releases are built and uploaded by GitHub Actions
  with PyPI Trusted Publishing, so no upload token exists.

Because dictation can be misheard, read commands before pressing Enter, especially in a root shell.
