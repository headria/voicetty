import XCTest
@testable import VoicettyCore

final class TranscriptTests: XCTestCase {
    func testCleanDropsNoiseMarkers() {
        XCTAssertEqual(Transcript.clean(" [BLANK_AUDIO]  git   status (silence) "), "git status")
    }

    func testPromptEchoCountsAsNothing() {
        XCTAssertEqual(Transcript.finalize("Python, Docker"), "")
        XCTAssertEqual(Transcript.finalize("git"), "git")  // a single word is a real command
        XCTAssertEqual(Transcript.finalize("restart docker please"), "restart docker please")
    }

    func testSanitizeStripsControlCharacters() {
        XCTAssertEqual(Transcript.sanitize("rm\u{1B}[2J\nls\u{7F}\u{9B}x"), "rm[2J lsx")
    }

    func testEditBackspacesOnlyWhatChanged() {
        XCTAssertEqual(Transcript.edit(from: "", to: "git"), Array("git".utf8))
        XCTAssertEqual(Transcript.edit(from: "good status", to: "git status"),
                       [UInt8](repeating: 0x7F, count: 10) + Array("it status".utf8))
        XCTAssertEqual(Transcript.edit(from: "git stat", to: "git status"), Array("us".utf8))
        XCTAssertEqual(Transcript.edit(from: "abc", to: ""), [0x7F, 0x7F, 0x7F])
    }

    func testEditCountsCharactersNotBytes() {
        XCTAssertEqual(Transcript.edit(from: "café", to: "cafe"), [0x7F] + Array("e".utf8))
    }
}

final class HostKeyTests: XCTestCase {
    let key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"

    func testTrustOnFirstUse() {
        XCTAssertEqual(HostKey.decide(known: nil, presented: key), .trustNew)
        XCTAssertEqual(HostKey.decide(known: key + " me@laptop", presented: key), .match)
        XCTAssertEqual(HostKey.decide(known: key, presented: "ssh-ed25519 AAAAother"), .mismatch)
    }

    func testFingerprintFormat() {
        let fp = HostKey.fingerprint(key)
        XCTAssertNotNil(fp)
        XCTAssertTrue(fp!.hasPrefix("SHA256:"))
        XCTAssertFalse(fp!.contains("="))
    }
}

final class InputFilterTests: XCTestCase {
    func testEscCancelsOnlyWhileRecording() {
        XCTAssertEqual(InputFilter.classify([0x1B], dictating: true, recording: true), .cancel)
        XCTAssertEqual(InputFilter.classify([0x1B], dictating: false, recording: false), .forward([0x1B]))
    }

    func testEnterStopsAndSends() {
        XCTAssertEqual(InputFilter.classify(Array("x\r".utf8), dictating: true, recording: true),
                       .stopAndSend(prefix: Array("x".utf8)))
        XCTAssertEqual(InputFilter.classify([0x0D], dictating: false, recording: false), .forward([0x0D]))
    }
}
