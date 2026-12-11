import AppKit

/// App 生命周期：
/// - 关窗即退出（applicationShouldTerminateAfterLastWindowClosed）；
/// - 退出走 `.terminateLater`，由 TerminationCoordinator 清场后再放行，
///   保证 App 退出后不留下 bridge 孙进程。
final class AppDelegate: NSObject, NSApplicationDelegate {

    func applicationDidFinishLaunching(_ notification: Notification) {
        // NSApplicationDelegate 为 MainActor 隔离，直接调用即可
        //（AppState 整类 @MainActor，勿再经非隔离闭包中转）。
        AppState.shared.startBridge()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Task { @MainActor in
            await AppState.shared.performAppTermination()
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}
