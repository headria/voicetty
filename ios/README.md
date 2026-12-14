# voicetty for iPhone

An SSH terminal for iPhone and iPad with push-to-talk dictation. Speech is turned into
text **on the device** by [whisper.cpp](https://github.com/ggml-org/whisper.cpp); only text
goes over SSH. Same flow as the desktop voicetty:

- **Talk** starts dictation. Words are typed at the prompt as you speak.
- **Enter** (or the ↑ button) stops and sends. **■** stops without sending.
- **Esc** (or ✕) cancels and erases what was typed.
- The usual terminal keys (Esc, Ctrl, Tab, arrows, `~ | / -`) sit above the keyboard.

<p align="center">
  <img src="../docs/ios-dictation.png" alt="Live dictation at an SSH prompt" width="260">
  &nbsp;&nbsp;
  <img src="../docs/ios-servers.png" alt="Saved servers" width="260">
</p>

> Status: early preview. Not on the App Store yet; build it yourself with Xcode.

## Build and run

Requirements: Xcode 16 or newer with the iOS Simulator and the **Metal Toolchain** component
(Xcode › Settings › Components; the terminal view uses Metal shaders), iOS 17+.

```bash
open ios/Voicetty.xcodeproj
```

Pick an iPhone simulator or your own device and press Run. To install on your own iPhone,
choose your Apple ID team under *Signing & Capabilities* (a free Apple ID works, but the
app then expires after 7 days).

On the first **Talk**, the app downloads the `base.en` speech model (~148 MB) from a pinned
commit of the whisper.cpp model repository and checks its SHA-256, the same as the desktop
`voicetty setup`.

## Signing in to your servers

- **This iPhone's key** (recommended): the app generates an ed25519 key and keeps it in the
  iOS Keychain (this device only). Open *This iPhone's SSH key*, copy the line and append it
  to `~/.ssh/authorized_keys` on the server.
- **Password**: stored in the iOS Keychain, never in plain settings.

Host keys are trusted on first connect and checked on every connection after that, like
OpenSSH's `known_hosts`. If a server's key changes, the app refuses to connect and shows
both fingerprints.

## Privacy

- The microphone is used only while dictation is on; audio stays in memory and is never
  saved or uploaded.
- The only network traffic is your SSH connection and the one-time model download.

## Layout

| Path | What |
|---|---|
| `Voicetty/` | The app: SwiftUI host list, SwiftTerm terminal, Citadel SSH, dictation |
| `Packages/VoicettyCore` | Platform-independent logic (transcript cleanup, live-typing diff, host-key checks), tested with `swift test` |
| `Packages/WhisperFramework` | whisper.cpp's official XCFramework, pinned by checksum |

Run the core tests:

```bash
cd ios/Packages/VoicettyCore && swift test
```

## Testing without a microphone

Launch with the environment variable `VOICETTY_FAKE_TEXT="git status"` and dictation
"hears" that text word by word instead of using the microphone and model.
