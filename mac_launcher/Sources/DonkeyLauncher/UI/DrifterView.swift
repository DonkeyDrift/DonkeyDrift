import SwiftUI

/// No.7 Drifter Console：drifter.discover → URL 卡（复制/浏览器打开）；
/// error code=not_found 显示友好提示。
struct DrifterView: View {
    @ObservedObject var appState: AppState
    let item: MenuItem

    @State private var url: String? = nil
    @State private var busy = false
    @State private var errorText: String? = nil
    @State private var searched = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ItemHeader(item: item)

            VStack(alignment: .leading, spacing: 6) {
                Text("在局域网内查找 Drifter Console 服务。")
                    .foregroundColor(.secondary)
                Text("请确认车辆已开机并与本机在同一局域网。")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }

            HStack(spacing: 12) {
                Button {
                    Task { await discover() }
                } label: {
                    if busy {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text("查找中…")
                        }
                    } else {
                        Text("查找 Drifter Console")
                    }
                }
                .disabled(busy)
                Spacer()
            }

            if let url {
                VStack(alignment: .leading, spacing: 6) {
                    Text("已找到")
                        .font(.headline)
                        .foregroundColor(.green)
                    UrlCard(url: url)
                }
            } else if searched, errorText == nil {
                Text("未找到 Drifter Console（请确认车辆已开机并与本机在同一局域网）")
                    .font(.caption)
                    .foregroundColor(.orange)
            }

            if let errorText {
                ResultBanner(text: errorText, isError: true)
            }
        }
        .padding(16)
    }

    private func discover() async {
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            let data = try await appState.request("drifter.discover")
            url = try data.decoded(DrifterInfo.self).url
            searched = true
        } catch {
            url = nil
            searched = true
            // not_found：bridge 自带友好 message（经 BridgeErrorText 透传）。
            errorText = BridgeErrorText.describe(error)
        }
    }
}
