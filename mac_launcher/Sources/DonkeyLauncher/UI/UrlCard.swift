import AppKit
import SwiftUI

/// URL 卡可测逻辑（复制内容 / 可打开性）。
struct UrlCardModel: Equatable {
    let raw: String?

    init(_ raw: String?) {
        self.raw = raw
    }

    /// 非空、能构成 URL 且带 scheme（http/https 还必须有 host）。
    /// 注：Foundation 的 `URL(string:)` 会宽松接受 "not a url"（自动 percent 编码）
    /// 与 "http://"（空 authority），需显式校验。
    var isValid: Bool {
        guard let raw, !raw.isEmpty, let url = URL(string: raw) else { return false }
        guard let scheme = url.scheme, !scheme.isEmpty else { return false }
        switch scheme.lowercased() {
        case "http", "https":
            return !(url.host ?? "").isEmpty
        default:
            return true
        }
    }

    /// 展示文本：无效显示占位。
    var display: String {
        guard let raw, !raw.isEmpty else { return "—" }
        return raw
    }

    /// 要复制到剪贴板的内容（无效为 nil）。
    var copyText: String? {
        isValid ? raw : nil
    }

    /// 要交给浏览器的 URL。
    var openURL: URL? {
        guard isValid, let raw else { return nil }
        return URL(string: raw)
    }
}

/// URL 卡片：显示 url + 「复制」（NSPasteboard）+「在浏览器打开」（NSWorkspace）。
struct UrlCard: View {
    let url: String?

    private var model: UrlCardModel { UrlCardModel(url) }

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "link")
                .foregroundColor(model.isValid ? .accentColor : .secondary)
            Text(model.display)
                .font(.system(.caption, design: .monospaced))
                .lineLimit(1)
                .truncationMode(.middle)
                .textSelection(.enabled)
            Spacer(minLength: 8)
            Button("复制") {
                guard let text = model.copyText else { return }
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(text, forType: .string)
            }
            .disabled(!model.isValid)
            Button("在浏览器打开") {
                guard let target = model.openURL else { return }
                NSWorkspace.shared.open(target)
            }
            .disabled(!model.isValid)
        }
        .padding(10)
        .background(Color.secondary.opacity(0.1), in: RoundedRectangle(cornerRadius: 6))
    }
}
