import Foundation

/// App 退出时的 bridge 清场协调器：
/// 发 shutdown → 等 result/退出最多 `timeouts.shutdown` → 超时 SIGTERM →
/// 等最多 `timeouts.sigtermGrace` → 仍存活则 SIGKILL。
/// 保证 App 退出后不留下 bridge 进程。
final class TerminationCoordinator {

    struct Timeouts: Equatable {
        /// 等待 shutdown 完成（result/进程退出）的上限。
        var shutdown: TimeInterval = 10.0
        /// SIGTERM 后等待退出的宽限期。
        var sigtermGrace: TimeInterval = 2.0

        static let `default` = Timeouts()
    }

    enum Step: Equatable {
        case shutdownSent
        case processExited
        case shutdownTimedOut
        case sigtermSent
        case sigkillSent
    }

    private let client: BridgeClient
    private let timeouts: Timeouts

    private let lock = NSLock()
    private var recorded: [Step] = []

    init(client: BridgeClient, timeouts: Timeouts = .default) {
        self.client = client
        self.timeouts = timeouts
    }

    /// 已执行的步骤（供 UI/测试观察升级链路）。
    var steps: [Step] {
        lock.lock()
        defer { lock.unlock() }
        return recorded
    }

    /// 执行清场，返回时进程保证已退出（或已尽力 SIGKILL）。
    func terminate() async {
        record(.shutdownSent)
        let shutdownTask = Task { [client] in
            await client.sendShutdownRequest()
        }
        defer { shutdownTask.cancel() }

        // 阶段 1：等 result/退出，最多 timeouts.shutdown。
        // 完成判据是“进程退出”（result 仅记录不终结等待）：
        // 只有进程真正退出才算 bridge 清理完毕，避免留下孙进程。
        let exited = await waitUntilExit(timeout: timeouts.shutdown)
        if exited || !client.isRunning {
            record(.processExited)
            return
        }

        // 阶段 2：SIGTERM。
        record(.shutdownTimedOut)
        client.sendSignal(SIGTERM)
        record(.sigtermSent)
        let diedAfterTerm = await waitUntilExit(timeout: timeouts.sigtermGrace)
        if diedAfterTerm || !client.isRunning {
            record(.processExited)
            return
        }

        // 阶段 3：SIGKILL（不可阻塞）。
        client.sendSignal(SIGKILL)
        record(.sigkillSent)
        _ = await waitUntilExit(timeout: max(timeouts.sigtermGrace, 2.0))
        record(.processExited)
    }

    // MARK: - 私有

    private func record(_ step: Step) {
        lock.lock()
        recorded.append(step)
        lock.unlock()
    }

    /// 等进程退出；超时返回 false（等待任务被取消）。
    private func waitUntilExit(timeout: TimeInterval) async -> Bool {
        await withTaskGroup(of: Bool.self) { group in
            group.addTask { [client] in
                await client.waitForExit()
                return true
            }
            group.addTask {
                let nanoseconds = UInt64(max(timeout, 0) * 1_000_000_000)
                try? await Task.sleep(nanoseconds: nanoseconds)
                return false
            }
            let first = await group.next()
            group.cancelAll()
            return first ?? true
        }
    }
}
