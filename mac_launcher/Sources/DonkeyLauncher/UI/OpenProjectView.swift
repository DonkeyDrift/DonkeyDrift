import SwiftUI

/// No.2 Open：projects.scan 列表点击切换 + 手动路径回退 + 当前项目展示。
struct OpenProjectView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var projects: [ProjectInfo] = []
    @State private var currentProject: String? = nil
    @State private var manualPath: String = ""
    @State private var busy = false
    @State private var resultText: String? = nil
    @State private var errorText: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ItemHeader(item: item)
                .padding(.bottom, 12)

            if let currentProject {
                Label("当前项目：\(currentProject)", systemImage: "folder")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .lineLimit(2)
                    .textSelection(.enabled)
                    .padding(.bottom, 8)
            }

            HStack(spacing: 12) {
                Button("扫描项目") {
                    Task { await scan() }
                }
                .disabled(busy)

                if busy {
                    ProgressView().controlSize(.small)
                }
                Spacer()
            }

            if let errorText {
                ResultBanner(text: errorText, isError: true)
                    .padding(.top, 8)
            }
            if let resultText {
                ResultBanner(text: resultText, isError: false)
                    .padding(.top, 8)
            }

            Divider().padding(.vertical, 10)

            projectList

            Divider().padding(.vertical, 10)

            manualOpen
        }
        .padding(16)
        .task {
            await scan()
        }
    }

    // MARK: - 项目列表

    @ViewBuilder
    private var projectList: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("已发现的项目")
                .font(.headline)
            if projects.isEmpty {
                Text("未发现项目——可使用下方手动输入路径。")
                    .font(.caption)
                    .foregroundColor(.secondary)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 4) {
                        ForEach(projects) { project in
                            Button {
                                Task { await open(path: project.path) }
                            } label: {
                                HStack {
                                    Image(systemName: "folder")
                                        .foregroundColor(.accentColor)
                                    VStack(alignment: .leading, spacing: 1) {
                                        Text(project.name)
                                            .font(.body.bold())
                                        Text(project.path)
                                            .font(.system(.caption, design: .monospaced))
                                            .foregroundColor(.secondary)
                                            .lineLimit(1)
                                            .truncationMode(.middle)
                                    }
                                    Spacer()
                                    if currentProject == project.path {
                                        Image(systemName: "checkmark.circle.fill")
                                            .foregroundColor(.green)
                                    } else {
                                        Text("打开")
                                            .font(.caption)
                                    }
                                }
                                .contentShape(Rectangle())
                                .padding(.vertical, 6)
                                .padding(.horizontal, 8)
                                .background(
                                    Color.secondary.opacity(0.07),
                                    in: RoundedRectangle(cornerRadius: 6)
                                )
                            }
                            .buttonStyle(.plain)
                            .disabled(busy)
                        }
                    }
                }
                .frame(maxHeight: 220)
            }
        }
    }

    // MARK: - 手动路径

    private var manualOpen: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("手动输入路径")
                .font(.headline)
            HStack(spacing: 8) {
                TextField("/path/to/mycar", text: $manualPath)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.caption, design: .monospaced))
                Button("打开") {
                    let path = manualPath.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !path.isEmpty else { return }
                    Task { await open(path: path) }
                }
                .disabled(busy || manualPath.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
            Text("需为有效 mycar 项目（含 manage.py 与 myconfig.py/config.py）")
                .font(.caption)
                .foregroundColor(.secondary)
        }
    }

    // MARK: - 逻辑

    private func scan() async {
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            let data = try await appState.request("projects.scan")
            projects = try data.decoded(ProjectsInfo.self).projects
            if projects.isEmpty {
                resultText = "未扫描到项目"
            } else {
                resultText = nil
            }
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }

    private func open(path: String) async {
        busy = true
        errorText = nil
        resultText = nil
        defer { busy = false }
        do {
            let data = try await appState.request(
                "project.open",
                params: .object(["path": .string(path)])
            )
            let info = try data.decoded(ProjectOpenInfo.self)
            currentProject = info.project
            resultText = "已切换项目：\(info.project)"
        } catch {
            errorText = BridgeErrorText.describe(error)
        }
    }
}
