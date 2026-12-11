import SwiftUI

/// No.3 Clear Data：确认对话框 → data.clear {confirm:true} → 显示 removed。
struct DataClearView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var confirmPresented = false
    @State private var busy = false
    @State private var resultText: String? = nil
    @State private var errorText: String? = nil
    @State private var lastRemoved: Int? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ItemHeader(item: item)

            VStack(alignment: .leading, spacing: 6) {
                Label("危险操作", systemImage: "exclamationmark.triangle.fill")
                    .font(.headline)
                    .foregroundColor(.red)
                Text("将清空当前项目的 data 目录（训练数据将被删除）。此操作不可恢复。")
                    .foregroundColor(.secondary)
                Text("当前项目目录由 bridge 决定（启动目录或最近打开的项目）。")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.red.opacity(0.07), in: RoundedRectangle(cornerRadius: 8))

            HStack(spacing: 12) {
                Button(role: .destructive) {
                    confirmPresented = true
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("清空中…")
                        }
                    } else {
                        Text("清空 data 目录…")
                    }
                }
                .disabled(busy)
                Spacer()
            }

            if let lastRemoved {
                ResultBanner(
                    text: "已清空：删除 \(lastRemoved) 个文件",
                    isError: false
                )
            }
            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }
        }
        .padding(16)
        .confirmationDialog(
            "确认清空 data 目录？不可恢复",
            isPresented: $confirmPresented,
            titleVisibility: .visible
        ) {
            Button("确认清空", role: .destructive) {
                Task { await clearData() }
            }
            Button("取消", role: .cancel) {}
        } message: {
            Text("当前项目 data 目录下的所有文件将被删除，无法恢复。")
        }
    }

    private func clearData() async {
        busy = true
        errorText = nil
        resultText = nil
        defer { busy = false }
        do {
            let data = try await appState.request(
                "data.clear",
                params: .object(["confirm": .bool(true)])
            )
            let info = try data.decoded(DataClearInfo.self)
            lastRemoved = info.removed
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}
