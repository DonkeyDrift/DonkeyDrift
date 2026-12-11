import XCTest
@testable import DonkeyLauncher

/// AppState ↔ bridge 菜单加载回归锚点。
///
/// 2026-12-11 实测教训：AppState 未做 @MainActor 隔离时，fetchMenu 等
/// async 方法在协作线程池回写 @Published，与主线程事件回调的 Combine
/// publisher 锁互锁，主线程死锁、menu 请求永远发不出（「正在连接
/// bridge…」假死）。本测试端到端验证菜单能真正加载。
@MainActor
final class AppStateMenuTests: XCTestCase {

    func testFetchMenuLoadsElevenItemsFromBridge() async throws {
        setenv("DONKEY_BRIDGE_COMMAND",
               "\(TestSupport.python3Path) \(TestSupport.fakeBridgePath)", 1)
        defer { unsetenv("DONKEY_BRIDGE_COMMAND") }

        let state = AppState()  // 非 singleton，避免污染共享状态
        state.startBridge()
        addTeardownBlock { [weak state] in
            Task { await state?.performAppTermination() }
        }

        // 菜单到齐即通过；死锁回归时这里会超时失败。
        //（waitUntil 的闭包非隔离，读 @MainActor 状态不合法，故内联轮询。）
        var loaded = false
        for _ in 0..<80 {
            if !state.menuItems.isEmpty {
                loaded = true
                break
            }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        XCTAssertTrue(loaded, "menu 未加载（主线程 @Published 死锁回归？）")
        XCTAssertEqual(state.menuItems.count, 11)
        XCTAssertEqual(state.menuItems.first?.id, "create_car")
        XCTAssertEqual(state.menuItems.last?.id, "train_online")
        XCTAssertEqual(state.connectionStatus, .connected)
    }
}
