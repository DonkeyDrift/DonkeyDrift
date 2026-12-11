import SwiftUI

/// No.8 Web：web.start/stop/status + URL 卡 + 日志。
/// 浏览器由本地 NSWorkspace 打开（open_browser 固定 false）。
struct WebView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var status: WebStatusInfo? = nil
    @State private var stage: WebStage? = nil
    @State private var startInfo: WebStartInfo? = nil
    @State private var busy = false
    @State private var resultText: String? = nil
    @State private var errorText: String? = nil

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
        .onChange(of: appState.webStatusTick) { tick in
            guard let tick else { return }
            applyStatusEvent(tick.data)
        }
    }

    // MARK: - 操作

    private var controls: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                Button {
                    Task { await startWeb() }
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("处理中…")
                        }
                    } else {
                        Text("启动 Web UI")
                    }
                }
                .disabled(busy)

                Button("停止") {
                    Task { await stopWeb() }
                }
                .disabled(busy)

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
                if let running = status?.running ?? startInfo.map({ _ in true }) {
                    StatusBadge(running: running)
                }
                if let ownedHint {
                    Label(ownedHint, systemImage: "exclamationmark.circle")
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
                if let pid = currentPID {
                    Text("pid \(pid)")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.secondary)
                }
                if let port = status?.backendPort ?? startInfo?.backendPort {
                    Text("backend :\(port)")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.secondary)
                }
            }

            if let url = currentURL {
                UrlCard(url: url)
            } else {
                Text("未获取到 Web UI URL")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
        }
        .padding(12)
        .background(Color.secondary.opacity(0.07), in: RoundedRectangle(cornerRadius: 8))
    }

    // MARK: - 日志

    private var logSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("运行日志")
                .font(.headline)
            LogViewer(lines: filteredLines, isRunning: false, exitCode: nil)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    // MARK: - 数据

    private var currentURL: String? {
        startInfo?.url ?? status?.url
    }

    private var currentPID: Int? {
        status?.pid ?? startInfo?.pid
    }

    /// 复用的外部实例提示（owned=false 时明示）。
    private var ownedHint: String? {
        guard let status, status.running, !status.owned else { return nil }
        return "复用运行中的 Web UI（非本链路管理）"
    }

    private var filteredLines: [LogLine] {
        appState.logLines.filter { $0.source == "web" || $0.source == "bridge" || $0.source == "task" }
    }

    // MARK: - 逻辑

    private func pollLoop() async {
        while !Task.isCancelled {
            await poll()
            try? await Task.sleep(nanoseconds: 2_000_000_000)
        }
    }

    private func poll() async {
        guard appState.connectionStatus == .connected else { return }
        do {
            let data = try await appState.request("web.status")
            status = try data.decoded(WebStatusInfo.self)
        } catch {
            // 轮询失败静默。
        }
    }

    private func applyStatusEvent(_ data: JSONValue) {
        guard let raw = data["stage"]?.stringValue else { return }
        stage = WebStage(raw: raw)
        if let url = data["url"]?.stringValue, let pid = data["pid"]?.intValue {
            startInfo = WebStartInfo(
                url: url,
                pid: pid,
                backendPort: data["backend_port"]?.intValue ?? startInfo?.backendPort
            )
        }
        if WebStage(raw: raw) == .ready {
            Task { await poll() }
        }
    }

    private func startWeb() async {
        busy = true
        errorText = nil
        resultText = nil
        stage = .starting
        defer { busy = false }
        do {
            // open_browser 固定 false：浏览器由 UI 侧 NSWorkspace 打开。
            let data = try await appState.request(
                "web.start",
                params: .object(["open_browser": .bool(false)])
            )
            let info = try data.decoded(WebStartInfo.self)
            startInfo = info
            stage = .ready
            resultText = "Web UI 已就绪：\(info.url)"
            await poll()
        } catch {
            errorText = BridgeErrorText.describe(error)
            stage = nil
        }
    }

    private func stopWeb() async {
        busy = true
        errorText = nil
        resultText = nil
        defer { busy = false }
        do {
            let data = try await appState.request("web.stop")
            let info = try data.decoded(StopInfo.self)
            resultText = info.stopped.isEmpty
                ? "没有需要停止的进程（外部实例不受影响）"
                : "已停止：\(info.stopped.joined(separator: "、"))"
            startInfo = nil
            stage = nil
            await poll()
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}
