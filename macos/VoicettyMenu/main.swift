// voicetty menu bar app: a microphone in the menu bar plus global shortcuts that control the
// most recently used voicetty session (through its control socket). The session does the
// recording, live typing and transcription; this app is only a remote control and indicator.
//
//   ⌃⌥Space   start / stop dictation
//   ⌃⌥Return  stop and send (press Enter once the final text is in)
//   ⌃⌥Escape  cancel

import Carbon
import Cocoa

// MARK: - Talking to voicetty sessions

struct Session {
    let pid: Int
    let path: String
    let state: String      // idle | recording | transcribing
    let secs: Int
    let name: String
}

enum Sessions {
    static var dir: URL {
        let env = ProcessInfo.processInfo.environment["XDG_STATE_HOME"]
        let base = env.map { URL(fileURLWithPath: $0) }
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".local/state")
        return base.appendingPathComponent("voicetty/sessions")
    }

    /// Running sessions, most recently used first. Stale sockets are removed.
    static func list() -> [Session] {
        let fm = FileManager.default
        guard let names = try? fm.contentsOfDirectory(atPath: dir.path) else { return [] }
        var found: [(Date, Session)] = []
        for name in names where name.hasSuffix(".sock") {
            let path = dir.appendingPathComponent(name).path
            guard let pid = Int(name.dropLast(5)) else { continue }
            if kill(pid_t(pid), 0) != 0 && errno == ESRCH {
                try? fm.removeItem(atPath: path)
                continue
            }
            guard let reply = send(path, "status") else { continue }
            let f = parse(reply)
            let mtime = (try? fm.attributesOfItem(atPath: path)[.modificationDate] as? Date) ?? .distantPast
            found.append((mtime, Session(pid: pid, path: path, state: f["state"] ?? "idle",
                                         secs: Int(f["secs"] ?? "0") ?? 0, name: f["name"] ?? "?")))
        }
        return found.sorted { $0.0 > $1.0 }.map { $0.1 }
    }

    static func parse(_ reply: String) -> [String: String] {
        var out: [String: String] = [:]
        for part in reply.split(separator: " ") {
            let kv = part.split(separator: "=", maxSplits: 1)
            if kv.count == 2 { out[String(kv[0])] = String(kv[1]) }
        }
        return out
    }

    /// Send one command over the session's unix socket and return its one-line reply.
    @discardableResult
    static func send(_ path: String, _ cmd: String) -> String? {
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return nil }
        defer { close(fd) }
        var tv = timeval(tv_sec: 0, tv_usec: 500_000)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8)
        guard bytes.count < MemoryLayout.size(ofValue: addr.sun_path) else { return nil }
        withUnsafeMutableBytes(of: &addr.sun_path) { buf in
            for (i, b) in bytes.enumerated() { buf[i] = b }
            buf[bytes.count] = 0
        }
        let ok = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        if ok != 0 {
            if errno == ECONNREFUSED { try? FileManager.default.removeItem(atPath: path) }
            return nil
        }
        let msg = Array((cmd + "\n").utf8)
        guard write(fd, msg, msg.count) == msg.count else { return nil }
        var buf = [UInt8](repeating: 0, count: 1024)
        let n = read(fd, &buf, buf.count)
        guard n > 0 else { return nil }
        return String(decoding: buf[0..<n], as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

// MARK: - Global hotkeys (Carbon: works without Accessibility permission)

enum HotKey: UInt32 {
    case toggle = 1, send = 2, cancel = 3

    var combo: (key: Int, mods: Int, label: String) {
        switch self {
        case .toggle: return (kVK_Space, controlKey | optionKey, "⌃⌥Space")
        case .send: return (kVK_Return, controlKey | optionKey, "⌃⌥↩")
        case .cancel: return (kVK_Escape, controlKey | optionKey, "⌃⌥Esc")
        }
    }
}

final class HotKeys {
    private var refs: [EventHotKeyRef?] = []
    var onPress: ((HotKey) -> Void)?

    func register() -> [HotKey] {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, ctx in
            var id = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                              nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
            if let ctx, let key = HotKey(rawValue: id.id) {
                let me = Unmanaged<HotKeys>.fromOpaque(ctx).takeUnretainedValue()
                DispatchQueue.main.async { me.onPress?(key) }
            }
            return noErr
        }, 1, &spec, me, nil)

        var failed: [HotKey] = []
        for key in [HotKey.toggle, .send, .cancel] {
            var ref: EventHotKeyRef?
            let id = EventHotKeyID(signature: OSType(0x564F_4943) /* 'VOIC' */, id: key.rawValue)
            let status = RegisterEventHotKey(UInt32(key.combo.key), UInt32(key.combo.mods), id,
                                             GetApplicationEventTarget(), 0, &ref)
            if status == noErr { refs.append(ref) } else { failed.append(key) }
        }
        return failed
    }
}

// MARK: - Menu bar UI

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let hotkeys = HotKeys()
    private var timer: Timer?
    private var current: Session?
    private var sessionCount = 0
    private var failedKeys: [HotKey] = []

    func applicationDidFinishLaunching(_ note: Notification) {
        hotkeys.onPress = { [weak self] key in self?.hotKey(key) }
        failedKeys = hotkeys.register()
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in self?.refresh() }
    }

    private func refresh() {
        let all = Sessions.list()
        sessionCount = all.count
        current = all.first
        guard let button = item.button else { return }
        let (symbol, tint, title): (String, NSColor?, String) = {
            guard let s = current else { return ("mic.slash", nil, "") }
            switch s.state {
            case "recording": return ("mic.fill", .systemRed, String(format: " %d:%02d", s.secs / 60, s.secs % 60))
            case "transcribing": return ("waveform", .systemOrange, "")
            default: return ("mic", nil, "")
            }
        }()
        button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "voicetty")
        button.image?.isTemplate = tint == nil
        button.contentTintColor = tint
        button.title = title
        button.imagePosition = .imageLeading
    }

    private func hotKey(_ key: HotKey) {
        refresh()
        guard let s = current else {
            NSSound.beep()
            return
        }
        switch key {
        case .toggle: Sessions.send(s.path, "toggle")
        case .send: Sessions.send(s.path, "send")
        case .cancel: Sessions.send(s.path, "cancel")
        }
        refresh()
    }

    // Rebuild the menu each time it opens, so it always shows the current state.
    func menuNeedsUpdate(_ menu: NSMenu) {
        refresh()
        menu.removeAllItems()
        if let s = current {
            let what: String
            switch s.state {
            case "recording": what = String(format: "● Recording in %@ (%d:%02d)", s.name, s.secs / 60, s.secs % 60)
            case "transcribing": what = "Transcribing in \(s.name)…"
            default: what = "Ready: \(s.name) (pid \(s.pid))"
            }
            menu.addItem(disabled(what))
            menu.addItem(.separator())
            let recording = s.state == "recording"
            menu.addItem(action(recording ? "Stop Dictation" : "Start Dictation", HotKey.toggle.combo.label,
                                #selector(toggleAction)))
            menu.addItem(action("Stop and Send", HotKey.send.combo.label, #selector(sendAction), enabled: recording))
            menu.addItem(action("Cancel", HotKey.cancel.combo.label, #selector(cancelAction), enabled: recording))
            if sessionCount > 1 {
                menu.addItem(disabled("\(sessionCount) sessions: shortcuts go to the last one you typed in"))
            }
        } else {
            menu.addItem(disabled("No voicetty session running"))
            menu.addItem(disabled("Run `voicetty` in a terminal, then use \(HotKey.toggle.combo.label)"))
        }
        if !failedKeys.isEmpty {
            menu.addItem(.separator())
            menu.addItem(disabled("⚠︎ Shortcut taken by another app: " + failedKeys.map { $0.combo.label }.joined(separator: ", ")))
        }
        menu.addItem(.separator())
        menu.addItem(action("Open Log", "", #selector(openLog)))
        menu.addItem(action("Quit voicetty Menu", "", #selector(quit)))
    }

    private func disabled(_ title: String) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        i.isEnabled = false
        return i
    }

    private func action(_ title: String, _ shortcut: String, _ sel: Selector, enabled: Bool = true) -> NSMenuItem {
        let i = NSMenuItem(title: shortcut.isEmpty ? title : "\(title)    \(shortcut)", action: enabled ? sel : nil,
                           keyEquivalent: "")
        i.target = self
        i.isEnabled = enabled
        return i
    }

    @objc private func toggleAction() { hotKey(.toggle) }
    @objc private func sendAction() { hotKey(.send) }
    @objc private func cancelAction() { hotKey(.cancel) }
    @objc private func quit() { NSApp.terminate(nil) }
    @objc private func openLog() {
        let log = Sessions.dir.deletingLastPathComponent().appendingPathComponent("voicetty.log")
        NSWorkspace.shared.open(log)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // menu bar only, no Dock icon
app.run()
