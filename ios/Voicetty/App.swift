import SwiftUI
import VoicettyCore

@main
struct VoicettyApp: App {
    @StateObject private var store = HostStore()

    init() {
        #if DEBUG
        // For automated testing: write this device's public key where a test can pick it up.
        if ProcessInfo.processInfo.environment["VOICETTY_EXPORT_KEY"] != nil {
            let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            try? DeviceKey.authorizedKeysLine.write(to: docs.appendingPathComponent("device_key.pub"),
                                                     atomically: true, encoding: .utf8)
        }
        #endif
    }

    var body: some Scene {
        WindowGroup {
            HostListView()
                .environmentObject(store)
                .preferredColorScheme(.dark)
        }
    }
}

struct HostListView: View {
    @EnvironmentObject var store: HostStore
    @State private var editing: Host?
    @State private var showKey = false

    var body: some View {
        NavigationStack {
            List {
                if store.hosts.isEmpty {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Talk to your servers").font(.headline)
                            Text("Add a server, connect, and tap Talk. Speech is turned into text on this iPhone; only text goes over SSH.")
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }
                Section {
                    ForEach(store.hosts) { host in
                        NavigationLink(value: host) {
                            VStack(alignment: .leading) {
                                Text(host.title).font(.body.weight(.medium))
                                Text(verbatim: "\(host.username)@\(host.hostname):\(host.port)")
                                    .font(.caption.monospaced()).foregroundStyle(.secondary)
                            }
                        }
                        .swipeActions {
                            Button(role: .destructive) { store.delete(host) } label: { Label("Delete", systemImage: "trash") }
                            Button { editing = host } label: { Label("Edit", systemImage: "pencil") }
                        }
                    }
                }
                Section {
                    Button { showKey = true } label: { Label("This iPhone's SSH key", systemImage: "key") }
                }
            }
            .navigationTitle("voicetty")
            .navigationDestination(for: Host.self) { host in
                TerminalScreen(host: host)
                    .ignoresSafeArea(.keyboard)
                    .navigationTitle(host.title)
                    .navigationBarTitleDisplayMode(.inline)
            }
            .toolbar {
                Button { editing = Host() } label: { Image(systemName: "plus") }
                    .accessibilityIdentifier("addHost")
            }
            .sheet(item: $editing) { host in
                HostEditView(host: host, isNew: !store.hosts.contains { $0.id == host.id })
            }
            .sheet(isPresented: $showKey) { DeviceKeyView() }
        }
    }
}

struct HostEditView: View {
    @EnvironmentObject var store: HostStore
    @Environment(\.dismiss) private var dismiss
    @State var host: Host
    let isNew: Bool
    @State private var password = ""
    @State private var portText = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Server") {
                    TextField("Name (optional)", text: $host.name)
                    TextField("Host name or IP", text: $host.hostname)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                        .accessibilityIdentifier("hostname")
                    TextField("Port", text: $portText).keyboardType(.numberPad)
                    TextField("User name", text: $host.username)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .accessibilityIdentifier("username")
                }
                Section {
                    Picker("Sign in with", selection: $host.auth) {
                        ForEach(Host.Auth.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                    if host.auth == .password {
                        SecureField(isNew ? "Password" : "Password (leave empty to keep)", text: $password)
                    }
                } footer: {
                    if host.auth == .deviceKey {
                        Text("Add this iPhone's key to ~/.ssh/authorized_keys on the server. Find it under \"This iPhone's SSH key\".")
                    }
                }
                if let key = host.knownHostKey {
                    Section {
                        Text(HostKeyLabel.fingerprint(key)).font(.caption.monospaced())
                        Button("Forget host key", role: .destructive) { host.knownHostKey = nil }
                    } header: { Text("Trusted host key") }
                }
            }
            .navigationTitle(isNew ? "New server" : "Edit server")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear { portText = String(host.port) }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        host.port = Int(portText) ?? 22
                        store.save(host, password: host.auth == .password && !password.isEmpty ? password : nil)
                        dismiss()
                    }
                    .disabled(host.hostname.isEmpty || host.username.isEmpty)
                    .accessibilityIdentifier("save")
                }
            }
        }
    }
}

struct DeviceKeyView: View {
    @Environment(\.dismiss) private var dismiss
    private let line = DeviceKey.authorizedKeysLine

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text(line).font(.caption.monospaced()).textSelection(.enabled)
                    Button { UIPasteboard.general.string = line } label: { Label("Copy", systemImage: "doc.on.doc") }
                    ShareLink(item: line) { Label("Share", systemImage: "square.and.arrow.up") }
                } footer: {
                    Text("Append this line to ~/.ssh/authorized_keys on each server. The private key never leaves this iPhone's Keychain.")
                }
            }
            .navigationTitle("This iPhone's SSH key")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
        }
    }
}

enum HostKeyLabel {
    static func fingerprint(_ key: String) -> String {
        let type = key.split(separator: " ").first.map(String.init) ?? ""
        return "\(type) \(HostKey.fingerprint(key) ?? "")"
    }
}
