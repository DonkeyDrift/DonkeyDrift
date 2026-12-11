import SwiftUI

/// 主窗口：左侧分类菜单（对应 TUI 菜单表格），右侧详情。
struct MainSplitView: View {
    @ObservedObject var appState: AppState
    @State private var selection: String? = nil

    /// 按 bridge 返回顺序分组（管理/数据/驾驶/筛选/训练…）。
    private var categories: [(name: String, items: [MenuItem])] {
        var order: [String] = []
        var groups: [String: [MenuItem]] = [:]
        for item in appState.menuItems {
            if groups[item.category] == nil {
                order.append(item.category)
            }
            groups[item.category, default: []].append(item)
        }
        return order.map { ($0, groups[$0] ?? []) }
    }

    private var selectedItem: MenuItem? {
        appState.menuItems.first { $0.id == selection }
    }

    var body: some View {
        VStack(spacing: 0) {
            if let banner = appState.bridgeBanner {
                BannerView(message: banner) {
                    appState.restartBridge()
                }
            }

            NavigationSplitView {
                sidebar
            } detail: {
                detail
            }

            Divider()
            statusBar
        }
    }

    // MARK: - 侧栏

    private var sidebar: some View {
        List(selection: $selection) {
            ForEach(categories, id: \.name) { category in
                Section(category.name) {
                    ForEach(category.items) { item in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("No. \(item.no)  \(item.name)")
                                .font(.system(.body, design: .monospaced))
                            Text(item.description)
                                .font(.caption)
                                .foregroundColor(.secondary)
                                .lineLimit(2)
                        }
                        .padding(.vertical, 2)
                        .tag(item.id)
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min: 280, ideal: 280, max: 280)
    }

    // MARK: - 详情

    @ViewBuilder
    private var detail: some View {
        if appState.menuItems.isEmpty {
            VStack(spacing: 12) {
                if appState.connectionStatus == .connecting || appState.connectionStatus == .reconnecting {
                    ProgressView()
                    Text("正在连接 bridge…")
                        .foregroundColor(.secondary)
                } else {
                    Text("bridge 未连接，菜单不可用。")
                        .foregroundColor(.secondary)
                    Button("重启 bridge") {
                        appState.restartBridge()
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if let item = selectedItem {
            switch item.kind {
            case .generic:
                GenericCommandView(appState: appState, item: item)
            case .custom:
                customDetail(for: item)
            }
        } else {
            VStack(spacing: 8) {
                Text("DonkeyDrift 启动器")
                    .font(.title2.bold())
                Text("请在左侧选择功能")
                    .foregroundColor(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    // MARK: - custom 项分发（Wave 2 全量实现）

    @ViewBuilder
    private func customDetail(for item: MenuItem) -> some View {
        switch item.id {
        case "drive":
            DriveView(appState: appState, item: item)
        case "web":
            WebView(appState: appState, item: item)
        case "open":
            OpenProjectView(appState: appState, item: item)
        case "clear_data":
            DataClearView(appState: appState, item: item)
        case "backup_data":
            DataBackupView(appState: appState, item: item)
        case "restore_data":
            DataRestoreView(appState: appState, item: item)
        case "drifter_console":
            DrifterView(appState: appState, item: item)
        case "train_online":
            TrainOnlineView(appState: appState, item: item)
        default:
            // 未知 custom id 的兜底（当前 8 项已全覆盖）。
            CustomItemPlaceholderView(item: item)
        }
    }

    // MARK: - 状态栏

    private var statusBar: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(statusColor)
                .frame(width: 8, height: 8)
            Text("bridge：\(appState.connectionStatus.label)")
            Spacer()
            Text("菜单 \(appState.menuItems.count) 项")
                .foregroundColor(.secondary)
        }
        .font(.caption)
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private var statusColor: Color {
        switch appState.connectionStatus {
        case .connected:
            return .green
        case .connecting, .reconnecting:
            return .orange
        case .disconnected:
            return .red
        }
    }
}

/// bridge 崩溃横幅 + 「重启 bridge」按钮。
struct BannerView: View {
    let message: String
    let onRestart: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundColor(.orange)
            Text(message)
                .lineLimit(2)
            Spacer()
            Button("重启 bridge", action: onRestart)
        }
        .font(.callout)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color.orange.opacity(0.15))
    }
}
