import Citadel
import Foundation
import NIOCore
import NIOSSH
import VoicettyCore

enum SSHError: LocalizedError {
    case hostKeyChanged(expected: String, got: String)
    case noPassword

    var errorDescription: String? {
        switch self {
        case let .hostKeyChanged(expected, got):
            return """
            The server's host key changed. This can mean someone is intercepting the connection.
            Expected \(HostKey.fingerprint(expected) ?? expected)
            Got \(HostKey.fingerprint(got) ?? got)
            If you changed the server on purpose, edit the host and tap "Forget host key".
            """
        case .noPassword:
            return "No password saved for this host."
        }
    }
}

/// Trust-on-first-use host key check (like OpenSSH's known_hosts).
private final class HostKeyCheck: NIOSSHClientServerAuthenticationDelegate, @unchecked Sendable {
    let known: String?
    let onTrust: @Sendable (String) -> Void

    init(known: String?, onTrust: @escaping @Sendable (String) -> Void) {
        self.known = known
        self.onTrust = onTrust
    }

    func validateHostKey(hostKey: NIOSSHPublicKey, validationCompletePromise: EventLoopPromise<Void>) {
        let presented = String(openSSHPublicKey: hostKey)
        switch HostKey.decide(known: known, presented: presented) {
        case .trustNew:
            onTrust(presented)
            validationCompletePromise.succeed(())
        case .match:
            validationCompletePromise.succeed(())
        case .mismatch:
            validationCompletePromise.fail(SSHError.hostKeyChanged(expected: known ?? "", got: presented))
        }
    }
}

/// One interactive shell over SSH. Input is queued and written in order by a single task.
final class SSHConnection: @unchecked Sendable {
    private var client: SSHClient?
    private var input: AsyncStream<[UInt8]>.Continuation?
    private var resizes: AsyncStream<(Int, Int)>.Continuation?
    private var task: Task<Void, Never>?

    /// Connects and runs the shell until it exits. `onOutput` and `onClose` are called on the main actor.
    func start(host: Host, password: String?, cols: Int, rows: Int,
               onTrust: @escaping @Sendable (String) -> Void,
               onOutput: @escaping @MainActor ([UInt8]) -> Void,
               onClose: @escaping @MainActor (Error?) -> Void) {
        let (inStream, inCont) = AsyncStream<[UInt8]>.makeStream()
        let (sizeStream, sizeCont) = AsyncStream<(Int, Int)>.makeStream()
        input = inCont
        resizes = sizeCont
        task = Task {
            do {
                let auth: SSHAuthenticationMethod
                switch host.auth {
                case .password:
                    guard let password else { throw SSHError.noPassword }
                    auth = .passwordBased(username: host.username, password: password)
                case .deviceKey:
                    auth = .ed25519(username: host.username, privateKey: DeviceKey.privateKey)
                }
                let client = try await SSHClient.connect(
                    host: host.hostname, port: host.port, authenticationMethod: auth,
                    hostKeyValidator: .custom(HostKeyCheck(known: host.knownHostKey, onTrust: onTrust)),
                    reconnect: .never, connectTimeout: .seconds(15))
                self.client = client
                let request = SSHChannelRequestEvent.PseudoTerminalRequest(
                    wantReply: true, term: "xterm-256color",
                    terminalCharacterWidth: cols, terminalRowHeight: rows,
                    terminalPixelWidth: 0, terminalPixelHeight: 0,
                    terminalModes: SSHTerminalModes([:]))
                try await client.withPTY(request) { inbound, outbound in
                    let writer = Task {
                        await withTaskGroup(of: Void.self) { group in
                            group.addTask {
                                for await bytes in inStream {
                                    try? await outbound.write(ByteBuffer(bytes: bytes))
                                }
                            }
                            group.addTask {
                                for await (c, r) in sizeStream {
                                    try? await outbound.changeSize(cols: c, rows: r, pixelWidth: 0, pixelHeight: 0)
                                }
                            }
                        }
                    }
                    defer { writer.cancel() }
                    for try await event in inbound {
                        switch event {
                        case .stdout(let buf), .stderr(let buf):
                            let bytes = Array(buf.readableBytesView)
                            await onOutput(bytes)
                        }
                    }
                }
                try? await client.close()
                await onClose(nil)
            } catch {
                await onClose(error)
            }
            inCont.finish()
            sizeCont.finish()
        }
    }

    func send(_ bytes: [UInt8]) {
        guard !bytes.isEmpty else { return }
        input?.yield(bytes)
    }

    func resize(cols: Int, rows: Int) {
        resizes?.yield((cols, rows))
    }

    func stop() {
        input?.finish()
        resizes?.finish()
        task?.cancel()
        let client = self.client
        Task { try? await client?.close() }
    }
}
