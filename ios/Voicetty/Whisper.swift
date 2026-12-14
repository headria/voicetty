import CryptoKit
import Foundation
import VoicettyCore
import whisper

/// whisper.cpp running on the phone. A context isn't thread-safe, so every call goes
/// through one serial queue.
final class WhisperEngine: @unchecked Sendable {
    private let ctx: OpaquePointer
    let queue = DispatchQueue(label: "voicetty.whisper", qos: .userInitiated)

    init(modelPath: String) throws {
        var params = whisper_context_default_params()
        #if targetEnvironment(simulator)
        params.use_gpu = false   // the simulator has no usable Metal device for ggml
        #endif
        guard let ctx = whisper_init_from_file_with_params(modelPath, params) else {
            throw ModelError.loadFailed
        }
        self.ctx = ctx
    }

    deinit { whisper_free(ctx) }

    /// Transcribe 16 kHz mono samples. Call on `queue`.
    func transcribe(_ samples: [Float], prompt: String = Transcript.defaultPrompt) -> String {
        var audio = samples
        let minimum = 16_000 + 1_600   // whisper refuses clips under one second
        if audio.count < minimum {
            audio += [Float](repeating: 0, count: minimum - audio.count)
        }
        var p = whisper_full_default_params(WHISPER_SAMPLING_GREEDY)
        p.print_realtime = false
        p.print_progress = false
        p.print_timestamps = false
        p.print_special = false
        p.translate = false
        p.no_context = true
        p.suppress_blank = true
        p.n_threads = Int32(max(1, min(4, ProcessInfo.processInfo.activeProcessorCount - 2)))
        let status: Int32 = "en".withCString { lang in
            prompt.withCString { cPrompt in
                p.language = lang
                p.initial_prompt = cPrompt
                return audio.withUnsafeBufferPointer { buf in
                    whisper_full(ctx, p, buf.baseAddress, Int32(buf.count))
                }
            }
        }
        guard status == 0 else { return "" }
        var text = ""
        for i in 0..<whisper_full_n_segments(ctx) {
            if let seg = whisper_full_get_segment_text(ctx, i) {
                text += String(cString: seg)
            }
        }
        return Transcript.finalize(text, prompt: prompt)
    }
}

enum ModelError: LocalizedError {
    case badChecksum, loadFailed, httpStatus(Int)

    var errorDescription: String? {
        switch self {
        case .badChecksum: return "The downloaded speech model failed its checksum and was deleted."
        case .loadFailed: return "Couldn't load the speech model."
        case .httpStatus(let code): return "Model download failed (HTTP \(code))."
        }
    }
}

/// Downloads the whisper model once, from the same pinned commit and with the same SHA-256
/// check as the desktop voicetty.
enum ModelStore {
    static let name = "base.en"
    static let sha256 = "a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002"
    static let url = URL(string:
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.en.bin")!

    static var fileURL: URL {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("models", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("ggml-\(name).bin")
    }

    static var isDownloaded: Bool { FileManager.default.fileExists(atPath: fileURL.path) }

    static func download(progress: @escaping @Sendable (Double) -> Void) async throws -> URL {
        if isDownloaded { return fileURL }
        let delegate = ProgressDelegate(progress: progress)
        let (tmp, response) = try await URLSession.shared.download(from: url, delegate: delegate)
        if let http = response as? HTTPURLResponse, http.statusCode != 200 {
            throw ModelError.httpStatus(http.statusCode)
        }
        guard try sha256Hex(of: tmp) == sha256 else {
            try? FileManager.default.removeItem(at: tmp)
            throw ModelError.badChecksum
        }
        var dest = fileURL
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: tmp, to: dest)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true   // re-downloadable, keep it out of iCloud backups
        try? dest.setResourceValues(values)
        return dest
    }

    private static func sha256Hex(of url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        while let chunk = try handle.read(upToCount: 1 << 20), !chunk.isEmpty {
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private final class ProgressDelegate: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
        let progress: @Sendable (Double) -> Void
        init(progress: @escaping @Sendable (Double) -> Void) { self.progress = progress }

        func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData _: Int64,
                        totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
            if totalBytesExpectedToWrite > 0 {
                progress(Double(totalBytesWritten) / Double(totalBytesExpectedToWrite))
            }
        }

        func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {}
    }
}
