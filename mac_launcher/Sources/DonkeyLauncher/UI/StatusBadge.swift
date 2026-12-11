import SwiftUI

/// 运行状态徽章：绿点=运行中，灰点=未运行。
struct StatusBadge: View {
    let running: Bool
    var runningText: String = "运行中"
    var stoppedText: String = "未运行"

    var body: some View {
        HStack(spacing: 5) {
            Circle()
                .fill(running ? Color.green : Color.secondary.opacity(0.5))
                .frame(width: 8, height: 8)
            Text(running ? runningText : stoppedText)
                .foregroundColor(running ? .primary : .secondary)
        }
        .font(.caption)
    }
}

/// 功能详情页统一头部：`No. N  名称` + 描述。
struct ItemHeader: View {
    let item: MenuItem

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("No. \(item.no)  \(item.name)")
                .font(.title3.monospaced().bold())
            Text(item.description)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// 结果提示条（成功/失败文案）。
struct ResultBanner: View {
    let text: String
    let isError: Bool

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: isError ? "xmark.circle.fill" : "checkmark.circle.fill")
                .foregroundColor(isError ? .red : .green)
            Text(text)
                .font(.caption)
                .lineLimit(3)
                .textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(8)
        .background(
            (isError ? Color.red : Color.green).opacity(0.1),
            in: RoundedRectangle(cornerRadius: 6)
        )
    }
}
