import SwiftUI

/// No.11 Train Online：说明文案 + 确认 → train_online.run {confirm:true} + 日志 + 结果。
struct TrainOnlineView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var confirmPresented = false
    @State private var busy = false
    @State private var exitCode: Int? = nil
    @State private var errorText: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ItemHeader(item: item)

            VStack(alignment: .leading, spacing: 6) {
                Label("云端训练流程", systemImage: "icloud.and.arrow.up")
                    .font(.headline)
                Text("打包 → 上传 → 训练 → 下载。配置文件 train_online.conf（首次运行自动生成）。")
                    .foregroundColor(.secondary)
                Text("此操作会联网并上传数据，训练期间请保持网络畅通。")
                    .font(.caption)
                    .foregroundColor(.orange)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.orange.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))

            HStack(spacing: 12) {
                Button {
                    confirmPresented = true
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("训练中…")
                        }
                    } else {
                        Text("确认开始")
                    }
                }
                .disabled(busy)

                if let exitCode {
                    Text("退出码: \(exitCode)")
                        .font(.caption.monospacedDigit())
                        .foregroundColor(exitCode == 0 ? .green : .red)
                }
                Spacer()
            }

            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("训练日志")
                    .font(.headline)
                LogViewer(
                    lines: taskLines,
                    isRunning: busy,
                    exitCode: busy ? nil : exitCode
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .padding(16)
        .confirmationDialog(
            "确认开始云端训练？将打包并上传当前项目数据",
            isPresented: $confirmPresented,
            titleVisibility: .visible
        ) {
            Button("确认开始") {
                Task { await runTrainOnline() }
            }
            Button("取消", role: .cancel) {}
        } message: {
            Text("此操作会联网上传数据，训练日志将实时显示在下方。")
        }
    }

    private var taskLines: [LogLine] {
        appState.logLines.filter { $0.source == "task" || $0.source == "bridge" }
    }

    private func runTrainOnline() async {
        busy = true
        errorText = nil
        exitCode = nil
        defer { busy = false }
        do {
            let data = try await appState.request(
                "train_online.run",
                params: .object(["confirm": .bool(true)])
            )
            let info = try data.decoded(TrainOnlineInfo.self)
            exitCode = info.exitCode
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}
