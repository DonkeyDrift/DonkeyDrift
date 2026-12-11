import Foundation

// MARK: - drive / web 状态

/// 子进程状态：`{"running": Bool, "pid": Int?}`。
struct ProcStateInfo: Codable, Equatable {
    let running: Bool
    let pid: Int?
}

/// op=drive.status 的 data：
/// `{running, web:{running,pid}, car:{running,pid}, url, instance}`。
struct DriveStatusInfo: Codable, Equatable {
    let running: Bool
    let web: ProcStateInfo
    let car: ProcStateInfo
    let url: String?
    /// 实例登记（pid/frontend_port/backend_port…），UI 不细用，保真透传。
    let instance: JSONValue?
}

/// op=web.status 的 data：
/// `{running, pid, owned, backend_port, url}`。
struct WebStatusInfo: Codable, Equatable {
    let running: Bool
    let pid: Int?
    /// 是否本链路代管（false = 复用的外部实例）。
    let owned: Bool
    let backendPort: Int?
    let url: String?

    private enum CodingKeys: String, CodingKey {
        case running, pid, owned, url
        case backendPort = "backend_port"
    }
}

/// op=drive.start 的 data：
/// `{url, reused, web_pid, car_pid, backend_port}`。
struct DriveStartInfo: Codable, Equatable {
    let url: String
    let reused: Bool
    let webPid: Int?
    let carPid: Int?
    let backendPort: Int?

    private enum CodingKeys: String, CodingKey {
        case url, reused
        case webPid = "web_pid"
        case carPid = "car_pid"
        case backendPort = "backend_port"
    }
}

/// op=web.start 的 data：`{url, pid, backend_port}`。
struct WebStartInfo: Codable, Equatable {
    let url: String
    let pid: Int?
    let backendPort: Int?

    private enum CodingKeys: String, CodingKey {
        case url, pid
        case backendPort = "backend_port"
    }
}

/// drive.stop / web.stop / shutdown 的 data：`{stopped: [..]}`。
struct StopInfo: Codable, Equatable {
    let stopped: [String]
}

// MARK: - 项目

/// `projects.scan` 单项：`{path, name}`。
struct ProjectInfo: Codable, Equatable, Identifiable {
    let path: String
    let name: String

    var id: String { path }
}

struct ProjectsInfo: Codable, Equatable {
    let projects: [ProjectInfo]
}

/// `project.open` 的 data：`{project}`。
struct ProjectOpenInfo: Codable, Equatable {
    let project: String
}

// MARK: - data 清 / 备 / 复

/// `data.clear` 的 data：`{removed}`。
struct DataClearInfo: Codable, Equatable {
    let removed: Int
}

/// `data.backup` 的 data：`{archive, bytes}`。
struct DataBackupInfo: Codable, Equatable {
    let archive: String
    let bytes: Int
}

/// `data.list_backups` 单项：`{path, bytes, mtime}`（mtime = epoch 秒）。
struct BackupInfo: Codable, Equatable, Identifiable {
    let path: String
    let bytes: Int
    let mtime: Double

    var id: String { path }
}

struct BackupsInfo: Codable, Equatable {
    let archives: [BackupInfo]
}

/// `data.restore` 的 data：`{restored: true}`。
struct DataRestoreInfo: Codable, Equatable {
    let restored: Bool
}

// MARK: - drifter / 云端训练

/// `drifter.discover` 的 data：`{url}`。
struct DrifterInfo: Codable, Equatable {
    let url: String
}

/// `train_online.run` 的 data：`{exit_code}`。
struct TrainOnlineInfo: Codable, Equatable {
    let exitCode: Int

    private enum CodingKeys: String, CodingKey {
        case exitCode = "exit_code"
    }
}
