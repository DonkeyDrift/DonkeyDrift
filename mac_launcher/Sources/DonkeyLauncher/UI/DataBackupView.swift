import SwiftUI

/// No.4 Backup Data：可选 dest → data.backup → 显示 archive 路径 + bytes。
struct DataBackupView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var dest: String = ""
    @State private var busy = false
    @State private var backupInfo: DataBackupInfo? = nil
    @State private var errorText: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ItemHeader(item: item)

            VStack(alignment: .leading, spacing: 6) {
                Text("备份位置（可选）")
                    .font(.headline)
                HStack(spacing: 8) {
                    TextField("留空使用默认备份目录", text: $dest)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(.caption, design: .monospaced))
                        .disabled(busy)
                    Button {
                        Task { await backup() }
                    } label: {
                        if busy {
                            HStack(spacing: 6) {
                                ProgressView().controlSize(.small)
                                Text("备份中…")
                            }
                        } else {
                            Text("开始备份")
                        }
                    }
                    .disabled(busy)
                }
                Text("将当前项目 data 目录打包为 tar 归档。")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }

            if let backupInfo {
                VStack(alignment: .leading, spacing: 6) {
                    Text("备份完成")
                        .font(.headline)
                        .foregroundColor(.green)
                    labeledRow(label: "归档", value: backupInfo.archive)
                    labeledRow(label: "大小", value: ByteFormat.string(backupInfo.bytes))
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.green.opacity(0.07), in: RoundedRectangle(cornerRadius: 8))
            }

            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }
        }
        .padding(16)
    }

    private func labeledRow(label: String, value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(label)
                .font(.caption.bold())
                .frame(width: 36, alignment: .leading)
            Text(value)
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func backup() async {
        busy = true
        errorText = nil
        backupInfo = nil
        defer { busy = false }
        do {
            var params: [String: JSONValue] = [:]
            let trimmed = dest.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                params["dest"] = .string(trimmed)
            }
            let data = try await appState.request("data.backup", params: .object(params))
            backupInfo = try data.decoded(DataBackupInfo.self)
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}
