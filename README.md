# voxterm

**Push-to-talk voice dictation for any terminal.** Talk to your shell, your SSH sessions and AI coding
CLIs (Claude Code, Codex, Gemini CLI, aider, ...) without opening their desktop apps.

```
$ voxterm claude
voxterm: press ctrl-] to talk, ctrl-] again to insert text, Esc to cancel.
> █
   [ctrl-]]  "refactor the config loader and add tests for it"  [ctrl-]]
> refactor the config loader and add tests for it█
```

- **Works in every terminal app**: Terminal.app, iTerm2, Ghostty, WezTerm, Kitty, Alacritty, VS Code, ...
  voxterm wraps your shell (like `tmux` does), so it doesn't depend on the terminal emulator.
- **Works over SSH**: audio is recorded and transcribed on *your* machine; only text is sent. Run
  `voxterm` locally, then `ssh` as usual: the server needs nothing installed.
- **Local and private by default**: speech-to-text runs offline with
  [whisper.cpp](https://github.com/ggml-org/whisper.cpp). A cloud API is optional.
- **Safe input**: transcripts are inserted as a *paste* (bracketed paste), never auto-run unless you
  ask for it, and control characters are stripped so speech can never inject keystrokes.
- **Tiny**: pure Python standard library, no dependencies for the core.

## Install

macOS (Linux works too, see below):

```bash
brew install ffmpeg whisper-cpp
uv tool install git+https://github.com/OWNER/voxterm     # or: pipx install git+https://github.com/OWNER/voxterm
voxterm setup              # downloads the default model (base.en, ~150 MB)
voxterm doctor             # checks everything
```

The first time you record, macOS asks to give your **terminal app** microphone access.

## Use

```bash
voxterm                    # your $SHELL with dictation; everything inside it gets voice input
voxterm claude             # just one program
voxterm ssh me@server      # a remote session (transcription still happens locally)
voxterm -e claude          # press Enter automatically after the text is inserted
```

| Key | Action |
| --- | --- |
| `ctrl-]` | start recording: words are typed on the prompt **while you speak** |
| `ctrl-]` again | stop; a final, more accurate pass fixes any words that changed |
| `Enter` (while recording) | stop, let the final pass finish, then send the command |
| `Esc` (while recording) | cancel and erase the live text |

Live typing re-transcribes what you've said every half second and corrects earlier words with
backspaces as whisper hears more context. Use `--no-live` (or `live = false`) to insert the text once
at the end instead, as a single paste. Don't type on the keyboard while live dictation is running.

A status bar on the bottom row shows what's happening:

```
 voxterm · ctrl-] to talk                                   idle
 ● LIVE 0:03 ▁▃▆█▅▂  ctrl-] = insert · Esc = cancel         recording, with a live mic level meter
 ⠹ transcribing…                                            converting speech to text
 ✓ inserted 7 words · press Enter to send                   done
```

If the meter stays flat while you talk, it says so: usually microphone permission for your terminal
app (System Settings → Privacy & Security → Microphone). The bar reserves the bottom row the way tmux
does, so your program's output never overlaps it. Turn it off with `status_bar = false`. Problems are
logged (without your words) to `~/.local/state/voxterm/voxterm.log`.

### Menu bar app and global shortcuts (macOS)

A microphone in the menu bar shows whether you're recording (red, with a timer) or transcribing, and
global shortcuts work from any app:

| Shortcut | Action |
| --- | --- |
| `⌃⌥Space` | start / stop dictation |
| `⌃⌥↩` | stop and send |
| `⌃⌥Esc` | cancel |

They control the voxterm session you typed in most recently; the text still goes into that terminal.
Build and start it with:

```bash
macos/build.sh --install      # needs Xcode command line tools; installs to ~/Applications
```

No Accessibility permission is needed. Scripts (or tools like Raycast, skhd, Hammerspoon) can do the
same with `voxterm ctl toggle|start|stop|send|cancel|status`.

### One-shot dictation

```bash
voxterm dictate            # record until Enter, print the text
voxterm dictate --copy     # ...and copy it to the clipboard
git commit -m "$(voxterm dictate)"
```

## Configuration

`voxterm config` writes `~/.config/voxterm/config.toml`:

```toml
hotkey = "ctrl-]"        # ctrl-<letter>, ctrl-space, ctrl-], ctrl-\, ctrl-^, ctrl-_
auto_enter = false
backend = "whisper-cpp"  # whisper-cpp | faster-whisper | openai
model = "base.en"        # tiny, base, small, medium, large-v3-turbo (+ ".en") or a path to a .bin
language = "auto"        # "en", "fa", "de", ... or "auto"
input_device = ":default"
prompt = "git, npm, ssh, ..., kubectl, MyProject"   # vocabulary hint for names and jargon
```

Every key can also be set with an environment variable (`VOXTERM_HOTKEY=ctrl-g`) or a flag
(`voxterm --hotkey ctrl-g --model small`).

**Vocabulary hint.** `prompt` tells whisper which words to expect. The default lists common terminal
words (without it, "git status" is often heard as "good status"). Add your own tools and project names.

**Choosing a model.** `*.en` models are English-only and more accurate for English. For other languages
(Persian, German, Spanish, ...) use a multilingual model and set `language`:

```bash
voxterm setup --model small
voxterm --model small --language fa
```

`large-v3-turbo` gives the best accuracy if your machine is fast enough (Apple Silicon is).

**Backends.**

| backend | runs | needs |
| --- | --- | --- |
| `whisper-cpp` (default) | locally | `whisper-cli` + a model from `voxterm setup` |
| `faster-whisper` | locally | `pip install 'voxterm[faster-whisper]'` |
| `openai` | cloud | `OPENAI_API_KEY`; any OpenAI-compatible endpoint via `api_base` (Groq, a local server, ...) |

**Microphone.** `voxterm devices` lists inputs. On macOS the default follows the system input
setting.

## Terminal keybindings (optional)

If you'd rather not wrap your shell, bind `voxterm dictate` to a key in your terminal. See
[`integrations/`](integrations/) for WezTerm, Kitty and tmux examples.

## Linux

```bash
sudo apt install ffmpeg          # or sox
# build whisper.cpp: https://github.com/ggml-org/whisper.cpp#quick-start  (puts whisper-cli in build/bin)
```

PulseAudio/PipeWire is used when `pactl` exists, otherwise ALSA. Window-title status works; sounds are
macOS-only for now.

## How it works

voxterm starts your command in a pseudo-terminal and copies bytes both ways. It watches your keystrokes
for the hotkey (both the classic control byte and the kitty `CSI u` encoding, so it works inside TUIs
that enable the kitty keyboard protocol). On the hotkey it records with `ffmpeg`, transcribes with
whisper, and writes the text into the pseudo-terminal, wrapped in bracketed-paste markers when the
program has enabled them. To the program it looks exactly like you pasted the text.

## Development

```bash
uv run --with pytest --no-project python -m pytest -q
```

Tests use a fake recorder and backend (`VOXTERM_RECORDER=fake VOXTERM_BACKEND=fake`), including an
end-to-end run of the wrapper inside a real pseudo-terminal.

Contributions welcome: Windows support (ConPTY), a VAD auto-stop mode, a hold-to-talk mode for
terminals that report key releases, and streaming transcription are good next steps.

## License

MIT
