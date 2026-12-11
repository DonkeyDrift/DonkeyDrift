#!/usr/bin/env bash
# 组装 build/DonkeyLauncher.app（可直接 open 运行）。
set -euo pipefail

cd "$(dirname "$0")"

xcrun swift build -c release

BIN_DIR="$(xcrun swift build -c release --show-bin-path)"
APP="build/DonkeyLauncher.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cp "$BIN_DIR/DonkeyLauncher" "$APP/Contents/MacOS/DonkeyLauncher"
chmod +x "$APP/Contents/MacOS/DonkeyLauncher"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key>
    <string>com.donkeydrift.launcher</string>
    <key>CFBundleName</key>
    <string>DonkeyDrift 启动器</string>
    <key>CFBundleDisplayName</key>
    <string>DonkeyDrift 启动器</string>
    <key>CFBundleExecutable</key>
    <string>DonkeyLauncher</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>0.1.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSPrincipalClass</key>
    <string>NSApplication</string>
</dict>
</plist>
PLIST

# 开发用 ad-hoc 签名（可选；失败不影响本机运行）
codesign --force --deep -s - "$APP" 2>/dev/null || true

echo "构建完成: $APP"
echo "运行: open $APP"
