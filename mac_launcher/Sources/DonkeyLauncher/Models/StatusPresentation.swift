import Foundation

// MARK: - stage 事件 → 中文展示

/// `domain=drive` 的 status 事件 stage。
enum DriveStage: Equatable {
    case sweeped
    case reusedInstance
    case startingWeb
    case webReady
    case startingCar
    case launched
    case unknown(String)

    init(raw: String) {
        switch raw {
        case "sweeped": self = .sweeped
        case "reused_instance": self = .reusedInstance
        case "starting_web": self = .startingWeb
        case "web_ready": self = .webReady
        case "starting_car": self = .startingCar
        case "launched": self = .launched
        default: self = .unknown(raw)
        }
    }

    var label: String {
        switch self {
        case .sweeped: return "已清扫残留进程"
        case .reusedInstance: return "复用运行中的 Web UI"
        case .startingWeb: return "正在启动 Web UI…"
        case .webReady: return "Web UI 就绪"
        case .startingCar: return "正在启动车端…"
        case .launched: return "已启动"
        case .unknown(let raw): return raw
        }
    }
}

/// `domain=web` 的 status 事件 stage。
enum WebStage: Equatable {
    case starting
    case ready
    case unknown(String)

    init(raw: String) {
        switch raw {
        case "starting": self = .starting
        case "ready": self = .ready
        default: self = .unknown(raw)
        }
    }

    var label: String {
        switch self {
        case .starting: return "正在启动…"
        case .ready: return "已就绪"
        case .unknown(let raw): return raw
        }
    }
}

// MARK: - 错误文案

/// bridge 错误 → 用户可见文案（所有视图共享）。
enum BridgeErrorText {
    static func describe(_ error: Error) -> String {
        if let requestError = error as? BridgeRequestError {
            if requestError.code == "not_found" {
                // bridge 对 not_found 自带友好 message，直接透传。
                return requestError.message
            }
            return "[\(requestError.code)] \(requestError.message)"
        }
        if let clientError = error as? BridgeClientError {
            switch clientError {
            case .notRunning: return "bridge 未运行"
            case .spawnFailed(let reason): return "bridge 启动失败：\(reason)"
            case .brokenPipe: return "与 bridge 的连接已断开"
            case .processExited: return "bridge 进程已退出"
            }
        }
        return "操作失败：\(String(describing: error))"
    }
}

// MARK: - 展示格式化

enum ByteFormat {
    /// 1024 进制：`512 B` / `1.0 KB` / `120.6 KB` / `1.0 MB`。
    static func string(_ bytes: Int) -> String {
        let value = Double(max(bytes, 0))
        if value < 1024 {
            return "\(Int(value)) B"
        }
        let units = ["KB", "MB", "GB", "TB"]
        var scaled = value / 1024
        var index = 0
        while scaled >= 1024 && index < units.count - 1 {
            scaled /= 1024
            index += 1
        }
        return String(format: "%.1f %@", scaled, units[index])
    }
}

enum EpochFormat {
    /// epoch 秒 → `yyyy-MM-dd HH:mm`。
    static func string(_ epoch: Double, timeZone: TimeZone = .current) -> String {
        guard epoch > 0 else { return "—" }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        formatter.timeZone = timeZone
        return formatter.string(from: Date(timeIntervalSince1970: epoch))
    }
}
