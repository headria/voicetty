import SwiftUI

/// The strip above the keyboard: a big Talk button when idle; while recording, a live
/// status (time, level meter) with cancel, stop and send.
struct DictationBar: View {
    @ObservedObject var dictation: Dictation

    var body: some View {
        VStack(spacing: 0) {
            if let error = dictation.error {
                Text(error)
                    .font(.footnote)
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Color.orange.opacity(0.85))
                    .onTapGesture { dictation.error = nil }
            }
            content
                .frame(height: 52)
                .padding(.horizontal, 10)
                .background(background)
        }
    }

    private var background: Color {
        switch dictation.state {
        case .recording: return Color(red: 0.70, green: 0.11, blue: 0.11)
        case .transcribing: return Color(red: 0.45, green: 0.30, blue: 0.05)
        default: return Color(white: 0.12)
        }
    }

    @ViewBuilder private var content: some View {
        switch dictation.state {
        case .idle:
            HStack {
                Button { dictation.toggle() } label: {
                    Label("Talk", systemImage: "mic.fill")
                        .font(.headline)
                        .padding(.horizontal, 18)
                        .padding(.vertical, 8)
                        .background(Capsule().fill(LinearGradient(
                            colors: [Color(red: 1, green: 0.42, blue: 0.42), Color(red: 0.75, green: 0.52, blue: 0.99)],
                            startPoint: .leading, endPoint: .trailing)))
                        .foregroundStyle(.white)
                }
                .accessibilityIdentifier("talk")
                Text("Speak; it types as you talk. Enter sends.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                Spacer(minLength: 0)
            }
        case .preparing(let message):
            HStack(spacing: 10) {
                ProgressView().tint(.white)
                Text(message).font(.subheadline).foregroundStyle(.white)
                Spacer()
            }
        case .recording:
            HStack(spacing: 12) {
                Circle().fill(.white).frame(width: 9, height: 9)
                Text("LIVE \(timeString)")
                    .font(.system(.subheadline, design: .monospaced).bold())
                    .foregroundStyle(.white)
                LevelMeter(level: dictation.level)
                Spacer()
                barButton("xmark", label: "Cancel", id: "cancel") { dictation.cancel() }
                barButton("stop.fill", label: "Stop", id: "stop") { dictation.stop(submit: false) }
                barButton("arrow.up", label: "Send", id: "send", filled: true) { dictation.stop(submit: true) }
            }
        case .transcribing:
            HStack(spacing: 10) {
                ProgressView().tint(.white)
                Text("Finishing transcript…").font(.subheadline).foregroundStyle(.white)
                Spacer()
            }
        }
    }

    private var timeString: String {
        let s = Int(dictation.elapsed)
        return String(format: "%d:%02d", s / 60, s % 60)
    }

    private func barButton(_ icon: String, label: String, id: String, filled: Bool = false,
                           action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: 16, weight: .bold))
                .frame(width: 38, height: 38)
                .background(Circle().fill(filled ? Color.white : Color.white.opacity(0.18)))
                .foregroundStyle(filled ? Color(red: 0.70, green: 0.11, blue: 0.11) : .white)
        }
        .accessibilityLabel(label)
        .accessibilityIdentifier(id)
    }
}

private struct LevelMeter: View {
    let level: Float
    private let weights: [Float] = [0.5, 0.8, 1.0, 0.7, 0.9]

    var body: some View {
        HStack(alignment: .bottom, spacing: 3) {
            ForEach(weights.indices, id: \.self) { i in
                RoundedRectangle(cornerRadius: 1)
                    .fill(.white)
                    .frame(width: 4, height: CGFloat(4 + 16 * min(1, level * weights[i])))
            }
        }
        .frame(height: 20, alignment: .bottom)
        .animation(.easeOut(duration: 0.1), value: level)
    }
}
