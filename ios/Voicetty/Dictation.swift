import Foundation
import VoicettyCore

/// Push-to-talk with live typing, the same flow as the desktop voicetty: while you speak the
/// transcript so far is typed at the prompt; stopping runs one final, more accurate pass over
/// the whole recording; Enter stops and sends; Esc (or ✕) cancels and erases the live text.
@MainActor
final class Dictation: ObservableObject {
    enum State: Equatable {
        case idle
        case preparing(String)   // downloading or loading the model
        case recording
        case transcribing
    }

    @Published private(set) var state: State = .idle
    @Published private(set) var level: Float = 0
    @Published private(set) var elapsed: TimeInterval = 0
    @Published var error: String?

    /// Where keystrokes go (the SSH session).
    var send: ([UInt8]) -> Void = { _ in }

    private let audio = AudioCapture()
    private var engine: WhisperEngine?
    private var typed = ""
    private var gen = 0
    private var submitAfter = false
    private var startedAt = Date()
    private var ticker: Timer?
    private var liveBusy = false
    private var lastLive = Date.distantPast
    private let liveInterval: TimeInterval = 0.6

    /// For testing without a microphone or model: words of this text are "heard" one by one.
    private let fakeText = ProcessInfo.processInfo.environment["VOICETTY_FAKE_TEXT"]

    var isRecording: Bool { state == .recording }
    var isBusy: Bool { state != .idle }

    func toggle() {
        switch state {
        case .idle: Task { await start() }
        case .recording: stop(submit: false)
        default: break
        }
    }

    func start() async {
        guard state == .idle else { return }
        error = nil
        if fakeText == nil {
            do {
                try await prepareEngine()
            } catch {
                self.error = error.localizedDescription
                state = .idle
                return
            }
            guard await AudioCapture.requestPermission() else {
                error = "Microphone access is off. Turn it on in Settings › Voicetty."
                state = .idle
                return
            }
            do {
                try audio.start()
            } catch {
                self.error = "Couldn't start the microphone: \(error.localizedDescription)"
                state = .idle
                return
            }
        }
        gen += 1
        typed = ""
        submitAfter = false
        startedAt = Date()
        elapsed = 0
        lastLive = .distantPast
        state = .recording
        let g = gen
        ticker = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick(g) }
        }
    }

    /// Stop recording and type the final transcript; with `submit`, press Enter once it's in.
    func stop(submit: Bool) {
        if submit { submitAfter = true }
        guard state == .recording else { return }
        state = .transcribing
        gen += 1
        let g = gen
        ticker?.invalidate()
        level = 0
        if let fakeText {
            finish(fakeText, gen: g)
            return
        }
        let samples = audio.stop()
        guard let engine else { return }
        engine.queue.async {
            let text = engine.transcribe(samples)
            Task { @MainActor in self.finish(text, gen: g) }
        }
    }

    func cancel() {
        guard state == .recording || state == .transcribing else { return }
        gen += 1
        ticker?.invalidate()
        if fakeText == nil, state == .recording { audio.stop() }
        state = .idle
        level = 0
        submitAfter = false
        setTyped("")
    }

    /// Route a keystroke from the terminal: returns what to forward to the server.
    func filter(_ data: [UInt8]) -> [UInt8] {
        let dictating = state == .recording || state == .transcribing
        switch InputFilter.classify(data, dictating: dictating, recording: isRecording) {
        case .forward(let bytes):
            return bytes
        case .cancel:
            cancel()
            return []
        case .stopAndSend(let prefix):
            send(prefix)
            stop(submit: true)
            return []
        }
    }

    // MARK: - internals

    private func prepareEngine() async throws {
        if engine != nil { return }
        if !ModelStore.isDownloaded {
            state = .preparing("Downloading speech model… 0%")
            _ = try await ModelStore.download { p in
                Task { @MainActor in
                    if case .preparing = self.state {
                        self.state = .preparing("Downloading speech model… \(Int(p * 100))%")
                    }
                }
            }
        }
        state = .preparing("Loading speech model…")
        let path = ModelStore.fileURL.path
        engine = try await Task.detached(priority: .userInitiated) {
            let e = try WhisperEngine(modelPath: path)
            _ = e.queue.sync { e.transcribe([Float](repeating: 0, count: 16_000)) }   // warm up
            return e
        }.value
        state = .idle
    }

    private func tick(_ g: Int) {
        guard g == gen, state == .recording else { return }
        elapsed = Date().timeIntervalSince(startedAt)
        if let fakeText {
            let words = fakeText.split(separator: " ")
            let n = min(words.count, Int(elapsed / 0.5))
            level = n < words.count ? Float.random(in: 0.3...0.9) : 0.05
            setTyped(words.prefix(n).joined(separator: " "))
            return
        }
        level = audio.level
        guard !liveBusy, audio.heardSpeech, Date().timeIntervalSince(lastLive) >= liveInterval,
              let engine else { return }
        lastLive = Date()
        liveBusy = true
        let samples = audio.snapshot()
        engine.queue.async {
            let text = engine.transcribe(samples)
            Task { @MainActor in
                self.liveBusy = false
                if g == self.gen, self.state == .recording {
                    self.setTyped(text)
                }
            }
        }
    }

    private func finish(_ text: String, gen g: Int) {
        guard g == gen else { return }
        state = .idle
        if !text.isEmpty { setTyped(text) }   // the final pass replaces the live text
        typed = ""
        if submitAfter { send([0x0D]) }
        submitAfter = false
    }

    private func setTyped(_ text: String) {
        let new = Transcript.sanitize(text)
        let bytes = Transcript.edit(from: typed, to: new)
        if !bytes.isEmpty { send(bytes) }
        typed = new
    }
}
