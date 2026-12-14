import Foundation

/// Transcript handling, ported from the desktop voicetty (transcribe.py and wrapper.py)
/// so both behave the same way.
public enum Transcript {
    /// Words whisper tends to get wrong in a terminal; passed as its initial prompt.
    public static let defaultPrompt =
        "git, npm, pip, ssh, sudo, cd, ls, grep, Python, Docker, Claude Code, README"

    private static let noise = try! NSRegularExpression(
        pattern: #"\[(?:BLANK_AUDIO|MUSIC|NOISE|SILENCE|INAUDIBLE)[^\]]*\]|\((?:silence|music|noise|inaudible)[^)]*\)"#,
        options: [.caseInsensitive])

    /// Drop whisper's markers for silence and noise and collapse whitespace.
    public static func clean(_ text: String) -> String {
        let range = NSRange(text.startIndex..., in: text)
        let stripped = noise.stringByReplacingMatches(in: text, range: range, withTemplate: " ")
        return stripped.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    private static func words(_ text: String) -> String {
        text.lowercased()
            .components(separatedBy: CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "_")).inverted)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }

    /// Clean a raw transcript. On silence whisper sometimes repeats the prompt back:
    /// that counts as nothing heard.
    public static func finalize(_ raw: String, prompt: String = defaultPrompt) -> String {
        let text = clean(raw)
        let heard = words(text)
        if !prompt.isEmpty, heard.split(separator: " ").count >= 2, words(prompt).contains(heard) {
            return ""
        }
        return text
    }

    /// Drop control characters so a transcript can never inject keys or escape sequences.
    public static func sanitize(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        for s in text.unicodeScalars {
            if s == "\r" || s == "\n" || s == "\t" {
                out.append(" ")
            } else if s.value >= 0x20 && s.value != 0x7F && !(0x80..<0xA0).contains(s.value) {
                out.append(s)
            }
        }
        return String(out)
    }

    /// The keystrokes that turn `old` (already typed at the prompt) into `new`:
    /// backspace over what changed, then type the rest.
    public static func edit(from old: String, to new: String) -> [UInt8] {
        let o = Array(old.unicodeScalars), n = Array(new.unicodeScalars)
        var keep = 0
        while keep < min(o.count, n.count) && o[keep] == n[keep] { keep += 1 }
        var bytes = [UInt8](repeating: 0x7F, count: o.count - keep)
        var rest = String.UnicodeScalarView()
        rest.append(contentsOf: n[keep...])
        bytes += Array(String(rest).utf8)
        return bytes
    }
}
