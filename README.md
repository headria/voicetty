<div align="center">

# 🎙️ voicetty

**Talk to your terminal.** Push-to-talk voice dictation for any terminal, any shell, any SSH session,
and AI coding agents like **Claude Code**, **Codex CLI**, **Gemini CLI** and **aider**.

Local and private by default · Words appear while you speak · No dependencies

[![CI](https://github.com/headria/voicetty/actions/workflows/ci.yml/badge.svg)](https://github.com/headria/voicetty/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/headria/voicetty/blob/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/voicetty)](https://pypi.org/project/voicetty/)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![macOS | Linux](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

<img src="https://cdn.jsdelivr.net/gh/headria/voicetty@main/docs/demo.svg" alt="voicetty typing a spoken request into Claude Code, with a red LIVE status bar and mic level meter" width="760">

</div>

---

AI agents made the terminal conversational. You now *describe* what you want in long paragraphs,
and typing those is the slow part. Speaking is about 3× faster than typing.

But voice input usually means leaving the terminal for a desktop app, or a system dictation tool that
fumbles `git`, `npm` and `kubectl`. **voicetty puts push-to-talk directly into the terminal you
already use:**

```bash
voicetty claude
```

Press <kbd>Ctrl</kbd>+<kbd>]</kbd>, talk, and watch your words appear on the prompt. Press
<kbd>Enter</kbd> to send.

## ✨ Features

- **Live typing.** Words appear while you speak and get corrected as the model hears more context. A
  final, more accurate pass runs when you stop.
- **Works in every terminal app.** Terminal.app, iTerm2, Ghostty, WezTerm, Kitty, Alacritty, the VS Code
  terminal… voicetty wraps your program the way `tmux` does, so it doesn't care which emulator you use.
- **Works over SSH.** Audio is recorded and transcribed on *your* machine; only text crosses the wire.
  Nothing needs to be installed on the server.
- **Private by default.** Speech-to-text runs offline with
  [whisper.cpp](https://github.com/ggml-org/whisper.cpp). About 0.3 s per phrase on Apple Silicon. Cloud
  APIs are optional.
- **Knows terminal words.** A built-in vocabulary hint means "git status" comes out as `git status`, not
  "good status". Add your own project names.
- **Status bar.** A live recording timer, mic level meter and clear error messages on the bottom row,
  without ever drawing over your program.
- **Menu bar app and global shortcuts (macOS).** Start and stop dictation from anywhere with
  <kbd>⌃⌥Space</kbd>.
- **iPhone and iPad app (preview).** An SSH terminal with the same push-to-talk, running whisper.cpp
  on the phone. See [ios/](https://github.com/headria/voicetty/tree/main/ios).
- **Safe input.** Transcripts are inserted, never executed until you press Enter. Control characters
  are stripped, so speech can't inject keystrokes.
- **Tiny.** Pure Python standard library. No dependencies to audit.
- **Any language Whisper speaks.** English, Persian, German, Spanish, Hindi, Chinese and ~95 more.

## 🚀 Quick start

**macOS**

```bash
brew install ffmpeg whisper-cpp
uv tool install voicetty                                    # or: pipx install voicetty
voicetty setup                                              # downloads the speech model (~150 MB, once)
voicetty claude                                             # or just `voicetty` for your whole shell
```

The first time you record, macOS asks you to allow microphone access for your terminal app. Run
`voicetty doctor` any time to check your setup.

**Linux**

```bash
sudo apt install ffmpeg                                     # or your distro's equivalent
# build whisper.cpp (puts whisper-cli in build/bin; add it to PATH):
#   https://github.com/ggml-org/whisper.cpp#quick-start
pipx install voicetty                                       # or: uv tool install voicetty
voicetty setup && voicetty
```

## 🎛️ Usage

```bash
voicetty                    # your $SHELL with voice; everything you start inside it gets voice input
voicetty claude             # just one program: Claude Code, codex, gemini, aider, vim, …
voicetty ssh me@server      # a remote session (transcription still happens locally)
voicetty -e claude          # press Enter automatically when you stop talking
```

| Key | While idle | While recording |
| --- | --- | --- |
| <kbd>Ctrl</kbd>+<kbd>]</kbd> | start recording | stop; text stays on the prompt for you to edit |
| <kbd>Enter</kbd> | (normal Enter) | stop, wait for the final text, **send it** |
| <kbd>Esc</kbd> | (normal Esc) | cancel and erase what was typed |

The status bar at the bottom tells you what's happening:

```
 voicetty · ctrl-] to talk                              ← ready
 ● LIVE 0:03 ▁▃▆█▅▂   ctrl-] = insert · Esc = cancel    ← recording; the meter shows your mic level
 ⠹ transcribing…                                         ← final pass
 ✓ sent 12 words                                         ← done
```

If the meter stays flat while you talk, it tells you to check microphone permission.

> 💡 **Tip:** at a plain shell prompt your words run as a *command*, so "let's" opens a quote and zsh
> shows `quote>` (press Ctrl-C). Dictate prose into an agent like `claude`, and commands into the shell.

### Menu bar app and global shortcuts (macOS)

A microphone in the menu bar shows whether you're recording (red, with a timer) or transcribing.
Shortcuts work from **any** app, even when the terminal isn't focused:

| Shortcut | Action |
| --- | --- |
| <kbd>⌃⌥Space</kbd> | start / stop dictation |
| <kbd>⌃⌥↩</kbd> | stop and send |
| <kbd>⌃⌥Esc</kbd> | cancel |

They control the voicetty session you typed in most recently. Build and install (requires the Xcode
command line tools; no Accessibility permission needed):

```bash
git clone https://github.com/headria/voicetty && voicetty/macos/build.sh --install
```

### iPhone and iPad (preview)

The same push-to-talk, in an SSH terminal on your phone. Speech becomes text **on the device**
(whisper.cpp), and only text goes over SSH. Tap **Talk**, speak, and watch it type; Enter sends.

<p align="center">
  <img src="https://cdn.jsdelivr.net/gh/headria/voicetty@main/docs/ios-dictation.png" alt="voicetty on iPhone: a spoken request being typed live at an SSH prompt, with a red LIVE bar, timer and level meter" width="260">
  &nbsp;&nbsp;
  <img src="https://cdn.jsdelivr.net/gh/headria/voicetty@main/docs/ios-servers.png" alt="voicetty on iPhone: the list of saved SSH servers" width="260">
</p>

It's an early preview, not on the App Store yet. Build it with Xcode: see
[`ios/`](https://github.com/headria/voicetty/tree/main/ios).

### Scripting

```bash
voicetty ctl toggle|start|stop|send|cancel|status   # control the running session (Raycast, skhd, Hammerspoon…)
voicetty dictate                                    # record once, print the text
git commit -m "$(voicetty dictate)"
```

Prefer keybindings in your terminal emulator instead of a wrapper? See
[`integrations/`](https://github.com/headria/voicetty/tree/main/integrations) for WezTerm, Kitty and tmux.

## ⚙️ Configuration

`voicetty config` writes `~/.config/voicetty/config.toml`. Every key is optional:

```toml
hotkey = "ctrl-]"         # ctrl-<letter>, ctrl-space, ctrl-], ctrl-\, ctrl-^, ctrl-_
live = true               # type while you speak; false = insert once at the end
auto_enter = false        # press Enter after the text is inserted
backend = "whisper-cpp"   # whisper-cpp | faster-whisper | openai
model = "base.en"         # tiny, base, small, medium, large-v3-turbo (+ ".en"), or a path to a .bin
language = "auto"         # "en", "fa", "de", "es", … or "auto"
input_device = ":default" # see `voicetty devices`
prompt = "git, npm, ssh, …, kubectl, MyProject"   # vocabulary hint: add your tools and names
```

Every key also works as an environment variable (`VOICETTY_HOTKEY=ctrl-g`) or a flag
(`voicetty --hotkey ctrl-g --model small`).

### Models and languages

| Model | Size | Good for |
| --- | --- | --- |
| `base.en` (default) | 150 MB | fast English |
| `small` / `small.en` | 480 MB | better accuracy, **multilingual** |
| `large-v3-turbo` | 1.6 GB | best accuracy; fast on Apple Silicon |

```bash
voicetty setup --model small
voicetty --model small --language fa      # e.g. Persian
```

`.en` models are English-only. For other languages use a multilingual model.

### Backends

| Backend | Runs | Needs |
| --- | --- | --- |
| `whisper-cpp` (default) | on your machine | `whisper-cli` and a model from `voicetty setup` |
| `faster-whisper` | on your machine | `pip install 'voicetty[faster-whisper]'` |
| `openai` | cloud | `OPENAI_API_KEY`; any OpenAI-compatible endpoint via `api_base` (Groq, a local server, …) |

## 🤔 How does it compare?

| | voicetty | OS dictation | Desktop dictation apps | Agent desktop apps |
| --- | :---: | :---: | :---: | :---: |
| Stays in your terminal | ✅ | ✅ | ✅ | ❌ |
| Works over SSH | ✅ | ✅ | ✅ | ❌ |
| Offline / private | ✅ | depends | some | ❌ |
| Knows developer vocabulary | ✅ | ❌ | some | ✅ |
| Terminal-aware status and Enter-to-send | ✅ | ❌ | ❌ | n/a |
| Open source, scriptable | ✅ | ❌ | some | ❌ |
| Works outside the terminal | ❌ | ✅ | ✅ | n/a |

If you want dictation in *every* app, use a system-wide tool. voicetty is built for the terminal.

## 🔧 How it works

```mermaid
flowchart LR
    K[Your keyboard] --> V
    M[🎙️ Microphone] -->|ffmpeg| V
    V[voicetty<br/>pseudo-terminal] <--> P[Your program<br/>zsh · claude · ssh · vim]
    V -->|audio so far, every 0.5 s| W[whisper.cpp<br/>local]
    W -->|text| V
    T[Menu bar app /<br/>voicetty ctl] -.->|unix socket| V
```

voicetty starts your program in a pseudo-terminal and passes every byte through unchanged, except
the hotkey. While you talk it re-transcribes the audio so far about twice a second. It types the
difference into the program, backspacing over any words the model has revised. When you stop, a
final full pass replaces the live text. The bottom row is reserved for the status bar with a scroll
region (like tmux), so the program's output never overlaps it.

## ❓ FAQ

**Does my voice leave my computer?** Not with the default backend. Recording and transcription run
locally. Only the `openai` backend sends audio, and only if you configure it.

**Does it work with Claude Code / Codex / Gemini CLI / aider / vim?** Yes. Anything that runs in a
terminal: `voicetty <command>`.

**Is it safe on a server?** You usually don't need it there: run `voicetty ssh me@server` on your
laptop, and only text crosses the wire. If you do install it on a server, it opens no network ports,
never runs anything on its own, and its control socket is private to your user. See
[SECURITY.md](https://github.com/headria/voicetty/blob/main/SECURITY.md) for the full security model.

**iPhone?** There's an early iOS app in
[ios/](https://github.com/headria/voicetty/tree/main/ios): an SSH terminal where speech is turned into
text on the phone and only text goes over SSH. It's not on the App Store yet; build it with Xcode.

**Windows?** Not yet (it needs ConPTY support). WSL works like Linux. Contributions welcome!

**The hotkey does nothing.** Your terminal may capture <kbd>Ctrl</kbd>+<kbd>]</kbd>. Try
`voicetty -k ctrl-g`. Check `~/.local/state/voicetty/voicetty.log`, which records events but never
your words.

**It mishears names.** Add them to `prompt` in the config, or use a bigger model.

## 🗺️ Roadmap

- [x] PyPI release
- [ ] Homebrew formula
- [ ] Voice activity detection: auto-stop when you stop talking
- [ ] Hold-to-talk on terminals that report key releases (kitty protocol)
- [ ] Persistent whisper server for even lower latency
- [ ] Windows (ConPTY)
- [ ] iPhone app on TestFlight / App Store
- [ ] Voice commands ("new line", "press enter", "undo that")

## 🤝 Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](https://github.com/headria/voicetty/blob/main/CONTRIBUTING.md). The test suite needs no
microphone:

```bash
uv run --with pytest --no-project python -m pytest -q
```

If voicetty saves you typing, a ⭐ helps other people find it.

## 📄 License

[MIT](https://github.com/headria/voicetty/blob/main/LICENSE)
