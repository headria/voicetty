import SwiftTerm
import SwiftUI
import UIKit

/// The terminal for one host, with the dictation bar pinned above the keyboard.
struct TerminalScreen: UIViewControllerRepresentable {
    let host: Host
    @EnvironmentObject var store: HostStore

    func makeUIViewController(context: Context) -> TerminalViewController {
        TerminalViewController(host: host, store: store)
    }

    func updateUIViewController(_ vc: TerminalViewController, context: Context) {}
}

final class TerminalViewController: UIViewController, TerminalViewDelegate {
    private let host: Host
    private let store: HostStore
    private let terminal = TerminalView(frame: .zero)
    private let connection = SSHConnection()
    private let dictation = Dictation()
    private var started = false

    init(host: Host, store: HostStore) {
        self.host = host
        self.store = store
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        terminal.terminalDelegate = self
        terminal.font = UIFont.monospacedSystemFont(ofSize: 13, weight: .regular)
        terminal.nativeBackgroundColor = .black
        terminal.nativeForegroundColor = UIColor(white: 0.9, alpha: 1)
        terminal.translatesAutoresizingMaskIntoConstraints = false
        terminal.accessibilityIdentifier = "terminal"

        dictation.send = { [weak self] bytes in self?.connection.send(bytes) }
        let bar = UIHostingController(rootView: DictationBar(dictation: dictation))
        bar.view.backgroundColor = .clear
        bar.view.translatesAutoresizingMaskIntoConstraints = false
        addChild(bar)
        view.addSubview(terminal)
        view.addSubview(bar.view)
        bar.didMove(toParent: self)

        NSLayoutConstraint.activate([
            terminal.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            terminal.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            terminal.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
            terminal.bottomAnchor.constraint(equalTo: bar.view.topAnchor),
            bar.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            bar.view.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            bar.view.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
        ])
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        _ = terminal.becomeFirstResponder()
        // The swipe-back gesture claims touches near the left edge, which swallowed taps on Esc,
        // and an accidental swipe would drop the SSH session. The back button still works.
        setSwipeBack(enabled: false)
        guard !started else { return }
        started = true
        connect()
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        setSwipeBack(enabled: true)
    }

    private func setSwipeBack(enabled: Bool) {
        navigationController?.interactivePopGestureRecognizer?.isEnabled = enabled
        if #available(iOS 26.0, *) {
            navigationController?.interactiveContentPopGestureRecognizer?.isEnabled = enabled
        }
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        if isMovingFromParent || navigationController == nil {
            dictation.cancel()
            connection.stop()
        }
    }

    private func connect() {
        let t = terminal.getTerminal()
        terminal.feed(text: "Connecting to \(host.username)@\(host.hostname):\(host.port)…\r\n")
        let id = host.id
        let store = self.store
        connection.start(
            host: host, password: store.password(for: host), cols: t.cols, rows: t.rows,
            onTrust: { key in Task { @MainActor in store.trust(hostKey: key, for: id) } },
            onOutput: { [weak self] bytes in self?.terminal.feed(byteArray: bytes[...]) },
            onClose: { [weak self] error in
                guard let self else { return }
                self.dictation.cancel()
                if let error {
                    self.terminal.feed(text: "\r\n\u{1B}[31m\(error.localizedDescription.replacingOccurrences(of: "\n", with: "\r\n"))\u{1B}[0m\r\n")
                } else {
                    self.terminal.feed(text: "\r\n[connection closed]\r\n")
                }
            })
    }

    // MARK: TerminalViewDelegate

    func send(source: TerminalView, data: ArraySlice<UInt8>) {
        let bytes = dictation.filter(Array(data))
        connection.send(bytes)
    }

    func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {
        connection.resize(cols: newCols, rows: newRows)
    }

    func setTerminalTitle(source: TerminalView, title: String) {}
    func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
    func scrolled(source: TerminalView, position: Double) {}
    func requestOpenLink(source: TerminalView, link: String, params: [String: String]) {
        if let url = URL(string: link), url.scheme == "https" || url.scheme == "http" {
            UIApplication.shared.open(url)
        }
    }
    func bell(source: TerminalView) {}
    func clipboardCopy(source: TerminalView, content: Data) {
        if let s = String(data: content, encoding: .utf8) { UIPasteboard.general.string = s }
    }
    func iTermContent(source: TerminalView, content: ArraySlice<UInt8>) {}
    func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}
}
