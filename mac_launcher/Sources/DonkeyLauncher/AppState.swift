import Foundation
import SwiftUI

/// UI 共享状态：bridge 连接、菜单、日志。
/// 整类 @MainActor 隔离：所有 @Published 变更强制在主线程执行。
/// （2026-12-11 实测教训：不加隔离时 fetchMenu 等 async 方法按 Swift
/// 并发语义跑在协作线程池，@Published 回写与主线程事件回调的 Combine
/// publisher 锁互锁，主线程死锁在 ObservableObjectPublisher.send()，
/// menu 请求永远发不出——「正在连接 bridge…」假死。）
@MainActor
final class AppState: ObservableObject {

    static let shared = AppState()

    enum ConnectionStatus: Equatable {
        case connecting
        case connected
        case disconnected
        case reconnecting

        var label: String {
            switch self {
            case .connecting: return "连接中"
            case .connected: return "已连接"
            case .disconnected: return "已断开"
            case .reconnecting: return "重连中"
            }
        }
    }

    /// status 事件心跳（seq 自增，视图 onChange 消费）。
    struct StatusTick: Equatable {
        let seq: Int
        let domain: StatusDomain
        let data: JSONValue
    }

    @Published var menuItems: [MenuItem] = []
    @Published var connectionStatus: ConnectionStatus = .connecting
    /// bridge 崩溃/异常横幅（nil 表示无横幅）。
    @Published var bridgeBanner: String? = nil
    @Published var logLines: [LogLine] = []
    /// domain=drive 的最新 status 事件（轮询之外的第二条状态来源）。
    @Published fileprivate(set) var driveStatusTick: StatusTick? = nil
    /// domain=web 的最新 status 事件。
    @Published fileprivate(set) var webStatusTick: StatusTick? = nil

    private(set) var client: BridgeClient?
    private var logSequence = 0
    private var statusSequence = 0
    private let maxLogLines = 2000

    // MARK: - bridge 生命周期

    /// 启动（或重启）bridge 并拉取菜单。
    func startBridge() {
        if let client, client.isRunning {
            return
        }
        connectionStatus = (client == nil) ? .connecting : .reconnecting
        bridgeBanner = nil

        let client = BridgeClient(configuration: .resolve())
        client.onEvent = { [weak self] event in
            Task { @MainActor [weak self] in
                self?.handle(event)
            }
        }
        client.onExit = { [weak self] status in
            Task { @MainActor [weak self] in
                self?.handleBridgeExit(status: status)
            }
        }

        do {
            try client.start()
        } catch {
            self.client = nil
            connectionStatus = .disconnected
            bridgeBanner = "bridge 启动失败：\(String(describing: error))"
            return
        }

        self.client = client
        Task { @MainActor in
            await self.fetchMenu()
        }
    }

    /// 横幅上的「重启 bridge」。
    func restartBridge() {
        connectionStatus = .reconnecting
        bridgeBanner = nil
        // 旧 bridge 基本已退出（横幅场景）；仍在跑则先按退出链路清场。
        Task { @MainActor in
            if let old = self.client, old.isRunning {
                let coordinator = TerminationCoordinator(client: old)
                await coordinator.terminate()
            }
            self.client = nil
            self.startBridge()
        }
    }

    /// App 退出：走 TerminationCoordinator 清场（10s→SIGTERM→SIGKILL）。
    func performAppTermination() async {
        guard let client, client.isRunning else { return }
        let coordinator = TerminationCoordinator(client: client)
        await coordinator.terminate()
    }

    // MARK: - 菜单与请求

    @discardableResult
    func fetchMenu() async -> Bool {
        guard let client else { return false }
        do {
            let data = try await client.request("menu")
            let menu = try data.decoded(MenuData.self)
            menuItems = menu.items
            connectionStatus = .connected
            bridgeBanner = nil
            return true
        } catch {
            connectionStatus = .disconnected
            bridgeBanner = "无法获取菜单：\(String(describing: error))"
            return false
        }
    }

    /// op=preview。
    func preview(itemId: String, values: [String: String]) async throws -> PreviewData {
        guard let client else { throw BridgeClientError.notRunning }
        let data = try await client.request("preview", params: BridgeOps.itemParams(itemId: itemId, values: values))
        return try data.decoded(PreviewData.self)
    }

    /// op=run。
    func run(itemId: String, values: [String: String]) async throws -> RunData {
        guard let client else { throw BridgeClientError.notRunning }
        let data = try await client.request("run", params: BridgeOps.itemParams(itemId: itemId, values: values))
        return try data.decoded(RunData.self)
    }

    /// 通用 op 请求（Wave 2 各功能视图共用）。
    func request(_ op: String, params: JSONValue = .object([:])) async throws -> JSONValue {
        guard let client else { throw BridgeClientError.notRunning }
        return try await client.request(op, params: params)
    }

    // MARK: - 事件处理（主线程）

    private func handle(_ event: BridgeEvent) {
        switch event {
        case .log(let log):
            appendLog(source: log.source.rawValue, stream: log.stream.rawValue, text: log.text)
        case .status(let status):
            appendLog(source: "bridge", stream: "stdout", text: "[status/\(status.domain.rawValue)] \(jsonText(status.data))")
            statusSequence += 1
            let tick = StatusTick(seq: statusSequence, domain: status.domain, data: status.data)
            switch status.domain {
            case .drive:
                driveStatusTick = tick
            case .web:
                webStatusTick = tick
            case .task:
                break // task 域只进日志
            }
        case .procExit(let exit):
            var text = "[\(exit.source.rawValue)] 进程退出 code=\(exit.code.map(String.init) ?? "nil") signal=\(exit.signal.map(String.init) ?? "nil")"
            if exit.signal != nil {
                text += "（可能残留子进程，请检查 bridge 日志）"
            }
            appendLog(source: exit.source.rawValue, stream: "stdout", text: text)
        }
    }

    private func handleBridgeExit(status: Int32) {
        connectionStatus = .disconnected
        bridgeBanner = "bridge 进程已退出（status=\(status)），功能不可用。"
    }

    private func appendLog(source: String, stream: String, text: String) {
        logSequence += 1
        logLines.append(LogLine(
            id: logSequence,
            date: Date(),
            source: source,
            stream: stream,
            text: text
        ))
        if logLines.count > maxLogLines {
            logLines.removeFirst(logLines.count - maxLogLines)
        }
    }

    private func jsonText(_ value: JSONValue) -> String {
        guard let data = try? JSONEncoder().encode(value) else { return "<\(value)>" }
        return String(decoding: data, as: UTF8.self)
    }
}
