import SwiftUI

/// kind=custom 的占位视图（open/clear_data/backup_data/restore_data/drive/
/// drifter_console/web/train_online）：Wave 2 直接替换此视图。
struct CustomItemPlaceholderView: View {
    let item: MenuItem

    var body: some View {
        VStack(spacing: 12) {
            Text("No. \(item.no)  \(item.name)")
                .font(.title3.monospaced().bold())
            Text(item.description)
                .foregroundColor(.secondary)
            Text("此功能在下一里程碑接入")
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
