import Foundation

/// bridge 子进程的启动配置。
struct BridgeConfiguration: Equatable {
    /// 可执行文件 + 参数（argv）。
    var command: [String]
    /// bridge 的工作目录。
    var currentDirectory: URL
    /// 附加环境变量（叠加在当前进程环境之上；仅测试用）。
    var environment: [String: String]?

    /// 协议默认 bridge 命令。
    static let defaultCommand: [String] = [
        "/Users/hwp/Dev/DKC/DonkeyDrift/.venv/bin/python",
        "-m",
        "donkeycar.management.launcher_bridge",
    ]

    /// 协议固定工作目录。
    static let defaultWorkingDirectory = URL(fileURLWithPath: "/Users/hwp/Dev/DKC/mycar")

    /// 环境变量 `DONKEY_BRIDGE_COMMAND` 覆盖整条命令（按空格拆分）。
    static let commandOverrideEnvironmentKey = "DONKEY_BRIDGE_COMMAND"

    static func resolve(environment: [String: String] = ProcessInfo.processInfo.environment) -> BridgeConfiguration {
        var command = defaultCommand
        if let override = environment[commandOverrideEnvironmentKey] {
            let parts = override
                .split(separator: " ", omittingEmptySubsequences: true)
                .map(String.init)
            if !parts.isEmpty {
                command = parts
            }
        }
        return BridgeConfiguration(
            command: command,
            currentDirectory: defaultWorkingDirectory,
            environment: nil
        )
    }
}
