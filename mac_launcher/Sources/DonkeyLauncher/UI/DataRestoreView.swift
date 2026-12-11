import SwiftUI

/// No.5 Restore Data：data.list_backups 列表选择 → 确认 → data.restore {archive}。
struct DataRestoreView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var archives: [BackupInfo] = []
    @State private var selectedID: String? = nil
    @State private var confirmPresented = false
    @State private var busy = false
    @State private var loaded = false
    @State private var resultText: String? = nil
    @State private var errorText: String? = nil

    private var selected: BackupInfo? {
        archives.first { $0.id == selectedID }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ItemHeader(item: item)

            HStack(spacing: 12) {
                Text("备份列表")
                    .font(.headline)
                Button("刷新") {
                    Task { await load() }
                }
                .disabled(busy)
                if busy && !loaded {
                    ProgressView().controlSize(.small)
                }
                Spacer()
            }

            if archives.isEmpty {
                Text(loaded ? "没有可用的备份归档。" : "正在加载备份列表…")
                    .font(.caption)
                    .foregroundColor(.secondary)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 4) {
                        ForEach(archives) { archive in
                            archiveRow(archive)
                        }
                    }
                }
                .frame(maxHeight: 240)
            }

            HStack(spacing: 12) {
                Button(role: .destructive) {
                    confirmPresented = true
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("恢复中…")
                        }
                    } else {
                        Text("恢复所选备份…")
                    }
                }
                .disabled(busy || selected == nil)

                if let selected {
                    Text("将恢复到：\(selected.name)")
                        .font(.caption)
                        .foregroundColor(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Spacer()
            }

            if let resultText {
                ResultBanner(text: resultText, isError: false)
            }
            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }
        }
        .padding(16)
        .task {
            await load()
        }
        .confirmationDialog(
            "确认用所选备份恢复 data 目录？当前 data 内容将被替换",
            isPresented: $confirmPresented,
            titleVisibility: .visible
        ) {
            Button("确认恢复", role: .destructive) {
                Task { await restore() }
            }
            Button("取消", role: .cancel) {}
        } message: {
            if let selected {
                Text(selected.path)
            }
        }
    }

    private func archiveRow(_ archive: BackupInfo) -> some View {
        let isSelected = archive.id == selectedID
        return Button {
            selectedID = archive.id
        } label: {
            HStack {
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .foregroundColor(isSelected ? .accentColor : .secondary)
                Text(archive.path)
                    .font(.system(.caption, design: .monospaced))
                    .lineLimit(1)
                    .truncationMode(.middle)
                Spacer()
                Text(ByteFormat.string(archive.bytes))
                    .font(.caption)
                    .foregroundColor(.secondary)
                Text(EpochFormat.string(archive.mtime))
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
            .contentShape(Rectangle())
            .padding(.vertical, 6)
            .padding(.horizontal, 8)
            .background(
                isSelected ? Color.accentColor.opacity(0.12) : Color.secondary.opacity(0.07),
                in: RoundedRectangle(cornerRadius: 6)
            )
        }
        .buttonStyle(.plain)
        .disabled(busy)
    }

    // MARK: - 逻辑

    private func load() async {
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            let data = try await appState.request("data.list_backups")
            archives = try data.decoded(BackupsInfo.self).archives
            if let selectedID, !archives.contains(where: { $0.id == selectedID }) {
                self.selectedID = nil
            }
            loaded = true
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }

    private func restore() async {
        guard let archive = selected else { return }
        busy = true
        errorText = nil
        resultText = nil
        defer { busy = false }
        do {
            let data = try await appState.request(
                "data.restore",
                params: .object(["archive": .string(archive.path)])
            )
            let info = try data.decoded(DataRestoreInfo.self)
            if info.restored {
                resultText = "已从备份恢复：\(archive.path)"
            }
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}

private extension BackupInfo {
    /// 路径末段作为短名（path 的 basename）。
    var name: String {
        (path as NSString).lastPathComponent
    }
}
