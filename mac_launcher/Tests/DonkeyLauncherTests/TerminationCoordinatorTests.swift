import XCTest
@testable import DonkeyLauncher

/// TerminationCoordinator 超时升级链路：
/// shutdown → (超时) SIGTERM → (超时) SIGKILL。
/// 测试把超时调短加速；只杀自己 spawn 的进程。
final class TerminationCoordinatorTests: XCTestCase {
    private var spawned: [BridgeClient] = []

    override func tearDown() {
        for client in spawned where client.isRunning {
            client.sendSignal(SIGKILL)
        }
        spawned = []
        super.tearDown()
    }

    private func spawn(_ command: [String]) throws -> BridgeClient {
        let client = try TestSupport.makeClient(command: command)
        spawned.append(client)
        return client
    }

    /// 快路径：fake_bridge 正常响应 shutdown 并退出，无升级。
    func testGracefulShutdownFastPath() async throws {
        let client = try spawn([TestSupport.python3Path, TestSupport.fakeBridgePath])
        let coordinator = TerminationCoordinator(
            client: client,
            timeouts: .init(shutdown: 5, sigtermGrace: 1)
        )
        await coordinator.terminate()

        XCTAssertEqual(coordinator.steps, [.shutdownSent, .processExited])
        XCTAssertFalse(client.isRunning)
    }

    /// 不响应 shutdown 的进程（/bin/sleep 60）：
    /// shutdown 超时 → SIGTERM → 退出。
    func testTimeoutEscalationToSigterm() async throws {
        let client = try spawn(["/bin/sleep", "60"])
        let coordinator = TerminationCoordinator(
            client: client,
            timeouts: .init(shutdown: 0.5, sigtermGrace: 1.5)
        )
        await coordinator.terminate()

        XCTAssertEqual(
            coordinator.steps,
            [.shutdownSent, .shutdownTimedOut, .sigtermSent, .processExited]
        )
        XCTAssertFalse(client.isRunning, "SIGTERM 后进程应已退出")
    }

    /// 连 SIGTERM 都忽略的进程：升级到 SIGKILL。
    /// `trap '' TERM` 的 SIG_IGN 会跨 exec 继承，sleep 直接忽略 TERM。
    func testSigkillEscalationWhenSigtermIgnored() async throws {
        let client = try spawn(["/bin/sh", "-c", "trap '' TERM; exec sleep 60"])
        let coordinator = TerminationCoordinator(
            client: client,
            timeouts: .init(shutdown: 0.5, sigtermGrace: 0.5)
        )
        await coordinator.terminate()

        XCTAssertEqual(
            coordinator.steps,
            [.shutdownSent, .shutdownTimedOut, .sigtermSent, .sigkillSent, .processExited]
        )
        XCTAssertFalse(client.isRunning, "SIGKILL 后进程必须退出")
    }
}
