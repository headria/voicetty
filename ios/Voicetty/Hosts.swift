import CryptoKit
import Foundation
import NIOSSH
import Security

/// A saved server. Secrets (passwords) live in the Keychain, never in UserDefaults.
struct Host: Codable, Identifiable, Hashable {
    enum Auth: String, Codable, CaseIterable {
        case password
        case deviceKey   // the ed25519 key this app generates and keeps in the Keychain

        var label: String { self == .password ? "Password" : "This iPhone's key" }
    }

    var id = UUID()
    var name = ""
    var hostname = ""
    var port = 22
    var username = ""
    var auth: Auth = .deviceKey
    var knownHostKey: String?   // trusted on first connect, checked on every later one

    var title: String { name.isEmpty ? "\(username)@\(hostname)" : name }
}

@MainActor
final class HostStore: ObservableObject {
    @Published private(set) var hosts: [Host] = []
    private let defaultsKey = "voicetty.hosts"

    init() {
        if let data = UserDefaults.standard.data(forKey: defaultsKey),
           let saved = try? JSONDecoder().decode([Host].self, from: data) {
            hosts = saved
        }
    }

    func save(_ host: Host, password: String?) {
        if let i = hosts.firstIndex(where: { $0.id == host.id }) {
            hosts[i] = host
        } else {
            hosts.append(host)
        }
        if let password {
            Keychain.set(password, account: "password.\(host.id)")
        }
        persist()
    }

    func delete(_ host: Host) {
        hosts.removeAll { $0.id == host.id }
        Keychain.delete(account: "password.\(host.id)")
        persist()
    }

    func password(for host: Host) -> String? {
        Keychain.get(account: "password.\(host.id)")
    }

    func trust(hostKey: String, for id: UUID) {
        guard let i = hosts.firstIndex(where: { $0.id == id }) else { return }
        hosts[i].knownHostKey = hostKey
        persist()
    }

    private func persist() {
        if let data = try? JSONEncoder().encode(hosts) {
            UserDefaults.standard.set(data, forKey: defaultsKey)
        }
    }
}

/// The app's own SSH key: generated on first use and kept in the Keychain on this device
/// only, so there is never a private key to paste or copy around.
enum DeviceKey {
    private static let account = "device-key.ed25519"

    static var privateKey: Curve25519.Signing.PrivateKey {
        if let b64 = Keychain.get(account: account), let raw = Data(base64Encoded: b64),
           let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: raw) {
            return key
        }
        let key = Curve25519.Signing.PrivateKey()
        Keychain.set(key.rawRepresentation.base64EncodedString(), account: account)
        return key
    }

    /// One line for the server's ~/.ssh/authorized_keys.
    static var authorizedKeysLine: String {
        let pub = NIOSSHPrivateKey(ed25519Key: privateKey).publicKey
        return String(openSSHPublicKey: pub) + " voicetty-iphone"
    }
}

enum Keychain {
    private static let service = "io.github.headria.voicetty"

    private static func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    static func set(_ value: String, account: String) {
        delete(account: account)
        var q = query(account)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }

    static func get(account: String) -> String? {
        var q = query(account)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else {
            return nil
        }
        return String(data: data, encoding: .utf8)
    }

    static func delete(account: String) {
        SecItemDelete(query(account) as CFDictionary)
    }
}
