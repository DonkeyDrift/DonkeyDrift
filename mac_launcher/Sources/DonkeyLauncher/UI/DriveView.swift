import SwiftUI

/// No.6 Drive：启动/停止 + 状态卡（2s 轮询 + status 事件双保险）+ URL 卡 + 日志。
/// 只展示不控制——不含复位/切模式等车控按钮。
struct DriveView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var status: DriveStatusInfo? = nil
    @State private var stage: DriveStage? = nil
    @State private var startInfo: DriveStartInfo? = nil
    @State private var stopWeb = true
    @State private var busy = false
    @State private var resultText: String? = nil
    @State private var errorText: String? = nil
    @State private var logFilter: DriveLogFilter = .all

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ItemHeader(item: item)
                .padding(.bottom, 12)

            controls
            Divider().padding(.vertical, 10)
            statusCard
            Divider().padding(.vertical, 10)
            logSection
        }
        .padding(16)
        .task(id: appState.connectionStatus) {
            await pollLoop()
        }
        .onChange(of: appState.driveStatusTick) { tick in
            guard let tick else { return }
            let launched = applyStatusEvent(tick.data)
            if launched {
                Task { await poll() }
            }
        }
    }

    // MARK: - 操作

    private var controls: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                Button {
                    Task { await startDrive() }
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("处理中…")
                        }
                    } else {
                        Text("启动 Drive")
                    }
                }
                .disabled(busy)

                Button("停止") {
                    Task { await stopDrive() }
                }
                .disabled(busy)

                Toggle("同时停止 Web UI", isOn: $stopWeb)
                    .toggleStyle(.checkbox)
                    .disabled(busy)
                    .help("仅对本链路启动的 Web UI 生效；复用的外部实例不会被停止")

                Spacer()
            }

            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }
            if let resultText {
                ResultBanner(text: resultText, isError: false)
            }
        }
    }

    // MARK: - 状态卡

    private var statusCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("状态")
                    .font(.headline)
                if let running = status?.running {
                    StatusBadge(running: running)
                }
                if let hint = reusedHint {
                    Label(hint, systemImage: "arrow.triangle.2.circlepath")
                        .font(.caption)
                        .foregroundColor(.orange)
                }
                Spacer()
                if let stage {
                    Text("阶段：\(stage.label)")
                        .font(.caption)
                        .foregroundColor(.secondary)
                }
            }

            HStack(spacing: 24) {
                procRow(label: "Web", proc: webProc)
                procRow(label: "车端", proc: carProc)
                if let port = startInfo?.backendPort {
                    Text("backend :\(port)")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.secondary)
                }
            }

            if let url = currentURL {
                UrlCard(url: url)
            } else {
                Text("未获取到驾驶页 URL")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
        }
        .padding(12)
        .background(Color.secondary.opacity(0.07), in: RoundedRectangle(cornerRadius: 8))
    }

    private func procRow(label: String, proc: ProcStateInfo?) -> some View {
        HStack(spacing: 8) {
            Text(label)
                .font(.caption.bold())
                .frame(width: 32, alignment: .leading)
            if let proc {
                StatusBadge(running: proc.running)
                if let pid = proc.pid {
                    Text("pid \(pid)")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.secondary)
                }
            } else {
                StatusBadge(running: false, stoppedText: "未知")
            }
        }
    }

    // MARK: - 日志

    private var logSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("运行日志")
                    .font(.headline)
                Spacer()
                Picker("来源", selection: $logFilter) {
                    ForEach(DriveLogFilter.allCases) { filter in
                        Text(filter.title).tag(filter)
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 260)
            }
            LogViewer(lines: filteredLines, isRunning: false, exitCode: nil)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    // MARK: - 数据

    private var webProc: ProcStateInfo? {
        if let status { return status.web }
        if let startInfo { return ProcStateInfo(running: true, pid: startInfo.webPid) }
        return nil
    }

    private var carProc: ProcStateInfo? {
        if let status { return status.car }
        if let startInfo { return ProcStateInfo(running: true, pid: startInfo.carPid) }
        return nil
    }

    private var currentURL: String? {
        startInfo?.url ?? status?.url
    }

    private var reusedHint: String? {
        if startInfo?.reused == true { return "复用运行中的 Web UI" }
        if stage == .reusedInstance { return "复用运行中的 Web UI" }
        return nil
    }

    private var filteredLines: [LogLine] {
        guard logFilter != .all else { return appState.logLines }
        return appState.logLines.filter { $0.source == logFilter.source }
    }

    // MARK: - 逻辑

    private func pollLoop() async {
        while !Task.isCancelled {
            await poll()
            try? await Task.sleep(nanoseconds: 2_000_000_000)
        }
    }

    /// drive.status 轮询（2s）。
    private func poll() async {
        guard appState.connectionStatus == .connected else { return }
        do {
            let data = try await appState.request("drive.status")
            status = try data.decoded(DriveStatusInfo.self)
        } catch {
            // 轮询失败静默（连接断开等），由状态栏/横幅提示。
        }
    }

    /// 应用 status 事件；返回 true 表示已到 launched（需要补一次轮询）。
    @discardableResult
    private func applyStatusEvent(_ data: JSONValue) -> Bool {
        guard let raw = data["stage"]?.stringValue else { return false }
        let newStage = DriveStage(raw: raw)
        stage = newStage
        if let url = data["url"]?.stringValue {
            startInfo = DriveStartInfo(
                url: url,
                reused: data["reused"]?.boolValue ?? startInfo?.reused ?? false,
                webPid: data["web_pid"]?.intValue ?? startInfo?.webPid,
                carPid: data["car_pid"]?.intValue ?? startInfo?.carPid,
                backendPort: data["backend_port"]?.intValue ?? startInfo?.backendPort
            )
        }
        return newStage == .launched
    }

    private func startDrive() async {
        busy = true
        errorText = nil
        resultText = nil
        stage = .startingWeb
        defer { busy = false }
        do {
            let data = try await appState.request("drive.start")
            let info = try data.decoded(DriveStartInfo.self)
            startInfo = info
            stage = .launched
            resultText = info.reused
                ? "已连接（复用运行中的 Web UI）：\(info.url)"
                : "Drive 已启动：\(info.url)"
            await poll()
        } catch {
            errorText = BridgeErrorText.describe(error)
            stage = nil
        }
    }

    private func stopDrive() async {
        busy = true
        errorText = nil
        resultText = nil
        defer { busy = false }
        do {
            let data = try await appState.request(
                "drive.stop",
                params: .object(["stop_web": .bool(stopWeb)])
            )
            let info = try data.decoded(StopInfo.self)
            resultText = info.stopped.isEmpty
                ? "没有需要停止的进程（可能已停止）"
                : "已停止：\(info.stopped.joined(separator: "、"))"
            startInfo = nil
            stage = nil
            await poll()
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}

/// 日志来源过滤。
enum DriveLogFilter: String, CaseIterable, Identifiable {
    case all
    case car
    case web
    case bridge

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: return "全部"
        case .car: return "车端"
        case .web: return "Web"
        case .bridge: return "bridge"
        }
    }

    /// all 返回 nil（不过滤）。
    var source: String? {
        self == .all ? nil : rawValue
    }
}
