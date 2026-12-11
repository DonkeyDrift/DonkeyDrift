import SwiftUI

/// kind=generic 的功能视图（create_car / donkey_ui / train_local）：
/// 按 options 动态生成表单 + 预览/执行 + 实时日志。
struct GenericCommandView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var values: [String: String] = [:]
    @State private var previewCommand: String? = nil
    @State private var isRunning = false
    @State private var exitCode: Int? = nil
    @State private var operationError: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            if !item.options.isEmpty {
                form
                Divider()
            }
            actionArea
            Divider()
            LogViewer(lines: appState.logLines, isRunning: isRunning, exitCode: exitCode)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .padding(16)
    }

    // MARK: - 头部

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("No. \(item.no)  \(item.name)")
                .font(.title3.monospaced().bold())
            Text(item.description)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.bottom, 12)
    }

    // MARK: - 表单

    private var form: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(item.options) { option in
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 2) {
                        Text(option.prompt)
                        if option.required {
                            Text("*")
                                .foregroundColor(.red)
                        }
                    }
                    TextField(option.default ?? "", text: binding(for: option.name))
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 420)
                    if !option.help.isEmpty {
                        Text(option.help)
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }
                }
            }
            Text("带 * 的为必填项（无默认值时必填）")
                .font(.caption)
                .foregroundColor(.secondary)
        }
        .padding(.vertical, 12)
    }

    // MARK: - 操作区

    private var actionArea: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Button("预览") {
                    Task { await doPreview() }
                }
                .disabled(isRunning || hasMissingRequired)

                Button(isRunning ? "执行中…" : "执行") {
                    Task { await doRun() }
                }
                .disabled(isRunning || hasMissingRequired)

                if hasMissingRequired {
                    Text("请先填写必填项")
                        .font(.caption)
                        .foregroundColor(.red)
                }
            }

            if let command = previewCommand {
                VStack(alignment: .leading, spacing: 4) {
                    Text("命令预览")
                        .font(.caption)
                        .foregroundColor(.secondary)
                    Text(command)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .padding(8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 6))
                }
            }

            if let error = operationError {
                Text(error)
                    .font(.caption)
                    .foregroundColor(.red)
            }
        }
        .padding(.vertical, 12)
    }

    // MARK: - 逻辑

    private func binding(for name: String) -> Binding<String> {
        Binding(
            get: { values[name] ?? "" },
            set: { values[name] = $0 }
        )
    }

    /// 只把非空值交给 bridge；留空的项由 bridge 应用默认值（与 TUI 行为一致）。
    private var collectedValues: [String: String] {
        values.filter { !$0.value.isEmpty }
    }

    private var hasMissingRequired: Bool {
        item.options.contains { option in
            option.required
                && option.default == nil
                && (values[option.name] ?? "").isEmpty
        }
    }

    private func doPreview() async {
        operationError = nil
        do {
            let data = try await appState.preview(itemId: item.id, values: collectedValues)
            previewCommand = data.command.joined(separator: " ")
        } catch {
            operationError = describe(error)
        }
    }

    private func doRun() async {
        operationError = nil
        exitCode = nil
        isRunning = true
        do {
            let data = try await appState.run(itemId: item.id, values: collectedValues)
            exitCode = data.exitCode
            if previewCommand == nil {
                previewCommand = data.command.joined(separator: " ")
            }
        } catch {
            operationError = describe(error)
        }
        isRunning = false
    }

    private func describe(_ error: Error) -> String {
        if let requestError = error as? BridgeRequestError {
            return "bridge 返回错误 [\(requestError.code)]：\(requestError.message)"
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
