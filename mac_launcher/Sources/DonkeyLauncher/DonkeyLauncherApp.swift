import SwiftUI

@main
struct DonkeyLauncherApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @ObservedObject private var appState = AppState.shared

    var body: some Scene {
        WindowGroup("DonkeyDrift 启动器") {
            MainSplitView(appState: appState)
                .frame(minWidth: 980, minHeight: 640)
        }
        .windowResizability(.contentMinSize)
    }
}
