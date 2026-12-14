/// What the terminal should do with keyboard input while dictation may be running.
/// Mirrors the desktop wrapper: Esc cancels a recording, Enter finishes dictation and sends.
public enum InputAction: Equatable {
    case forward([UInt8])
    case cancel
    case stopAndSend(prefix: [UInt8])
}

public enum InputFilter {
    public static func classify(_ data: [UInt8], dictating: Bool, recording: Bool) -> InputAction {
        if recording && data == [0x1B] { return .cancel }
        if dictating, let i = data.firstIndex(of: 0x0D) {
            return .stopAndSend(prefix: Array(data[..<i]))
        }
        return .forward(data)
    }
}
