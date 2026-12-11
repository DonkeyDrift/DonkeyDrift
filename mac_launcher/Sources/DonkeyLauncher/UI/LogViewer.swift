import SwiftUI

/// 一行运行日志。
struct LogLine: Identifiable, Equatable {
    let id: Int
    let date: Date
    let source: String
    let stream: String
    let text: String
}

/// 实时日志查看器：自动滚动、source/流别前缀、运行中状态、退出码展示。
struct LogViewer: View {
    let lines: [LogLine]
    let isRunning: Bool
    let exitCode: Int?

    @State private var autoScroll = true

    private static let timeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm:ss"
        return formatter
    }()

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Text("运行日志")
                    .font(.headline)
                if isRunning {
                    ProgressView()
                        .controlSize(.small)
                    Text("运行中…")
                        .foregroundColor(.secondary)
                }
                if let code = exitCode {
                    Text("退出码: \(code)")
                        .foregroundColor(code == 0 ? .green : .red)
                        .monospacedDigit()
                }
                Spacer()
                Toggle("自动滚动", isOn: $autoScroll)
                    .toggleStyle(.checkbox)
            }

            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        ForEach(lines) { line in
                            lineView(line)
                                .id(line.id)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
                }
                .background(Color(nsColor: .textBackgroundColor))
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(Color.secondary.opacity(0.25))
                )
                .onChange(of: lines.count) { _ in
                    guard autoScroll, let last = lines.last else { return }
                    proxy.scrollTo(last.id, anchor: .bottom)
                }
            }
        }
    }

    private func lineView(_ line: LogLine) -> some View {
        let time = Self.timeFormatter.string(from: line.date)
        let prefix = "\(time) [\(line.source)/\(line.stream)]"
        return Text("\(prefix) \(line.text)")
            .font(.system(.caption, design: .monospaced))
            .foregroundColor(line.stream == "stderr" ? .red : .primary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
    }
}
