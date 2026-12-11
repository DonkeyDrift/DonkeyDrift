import Foundation

// MARK: - 菜单模型（对应 op=menu 的 data）

struct MenuOption: Codable, Equatable, Identifiable {
    let name: String
    let prompt: String
    let `default`: String?
    let required: Bool
    let help: String

    var id: String { name }
}

enum MenuItemKind: String, Codable, Equatable {
    case generic
    case custom
}

struct MenuItem: Codable, Equatable, Identifiable {
    let no: Int
    let id: String
    let category: String
    let name: String
    let description: String
    let kind: MenuItemKind
    let options: [MenuOption]
}

struct MenuData: Codable, Equatable {
    let items: [MenuItem]
}

// MARK: - preview / run 的结果

struct PreviewData: Codable, Equatable {
    let command: [String]
}

struct RunData: Codable, Equatable {
    let exitCode: Int
    let command: [String]

    private enum CodingKeys: String, CodingKey {
        case exitCode = "exit_code"
        case command
    }
}
