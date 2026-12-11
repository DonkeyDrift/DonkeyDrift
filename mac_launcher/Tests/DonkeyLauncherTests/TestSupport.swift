import Foundation
@testable import DonkeyLauncher

/// 测试公共工具：fixture 路径、子进程构造、事件收集。
enum TestSupport {
    /// 包根目录（.../mac_launcher）。
    static let packageRoot = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent()   // Tests/DonkeyLauncherTests
        .deletingLastPathComponent()   // Tests
        .deletingLastPathComponent()   // mac_launcher

    static var fakeBridgePath: String {
        packageRoot.appendingPathComponent("Fixtures/fake_bridge.py").path
    }

    static let python3Path = "/usr/bin/python3"

    /// spawn 一个 bridge 子进程（cwd 用临时目录，只杀自己 spawn 的进程）。
    static func makeClient(command: [String]) throws -> BridgeClient {
        let configuration = BridgeConfiguration(
            command: command,
            currentDirectory: URL(fileURLWithPath: NSTemporaryDirectory()),
            environment: nil
        )
        let client = BridgeClient(configuration: configuration)
        try client.start()
        return client
    }

    static func makeFakeBridgeClient() throws -> BridgeClient {
        try makeClient(command: [python3Path, fakeBridgePath])
    }

    /// 轮询等待条件成立；超时返回 false。
    static func waitUntil(
        timeout: TimeInterval = 5,
        _ condition: @escaping () -> Bool
    ) async -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if condition() {
                return true
            }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
        return condition()
    }
}

/// 线程安全的事件收集器（onEvent 回调在读线程上同步调用）。
final class EventCollector {
    private let lock = NSLock()
    private var stored: [BridgeEvent] = []

    func record(_ event: BridgeEvent) {
        lock.lock()
        stored.append(event)
        lock.unlock()
    }

    var events: [BridgeEvent] {
        lock.lock()
        defer { lock.unlock() }
        return stored
    }

    var logs: [LogEvent] {
        events.compactMap {
            if case .log(let log) = $0 { return log }
            return nil
        }
    }

    var procExits: [ProcExitEvent] {
        events.compactMap {
            if case .procExit(let exit) = $0 { return exit }
            return nil
        }
    }
}
