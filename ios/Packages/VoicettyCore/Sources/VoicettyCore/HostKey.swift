import CryptoKit
import Foundation

/// Trust-on-first-use host key checking, like OpenSSH's known_hosts.
public enum HostKeyDecision: Equatable {
    case trustNew          // first connection: remember this key
    case match             // same key as last time
    case mismatch          // key changed: refuse to connect
}

public enum HostKey {
    public static func decide(known: String?, presented: String) -> HostKeyDecision {
        guard let known, !known.isEmpty else { return .trustNew }
        return normalize(known) == normalize(presented) ? .match : .mismatch
    }

    /// Key type and base64 blob only; the trailing comment does not matter.
    static func normalize(_ key: String) -> String {
        key.split(separator: " ").prefix(2).joined(separator: " ")
    }

    /// The fingerprint OpenSSH prints, e.g. "SHA256:uNiVztksCsDhcc0u9e8BujQXVUpKZIDTMczCvj3tD2s".
    public static func fingerprint(_ openSSHKey: String) -> String? {
        let parts = openSSHKey.split(separator: " ")
        guard parts.count >= 2, let blob = Data(base64Encoded: String(parts[1])) else { return nil }
        let digest = Data(SHA256.hash(data: blob)).base64EncodedString()
        return "SHA256:" + digest.replacingOccurrences(of: "=", with: "")
    }
}
