#!/usr/bin/env bash
# 组装 build/DonkeyLauncher.app（可直接 open 运行）。
set -euo pipefail

cd "$(dirname "$0")"

xcrun swift build -c release

# 图标：Resources/AppIcon-source.png → 圆形遮罩 1024 → .icns
( cd Resources
  /Users/hwp/Dev/DKC/DonkeyDrift/.venv/bin/python -I make_icon.py
  ICONSET=AppIcon.iconset
  rm -rf "$ICONSET" && mkdir -p "$ICONSET"
  for spec in "16 16x16" "32 16x16@2x" "32 32x32" "64 32x32@2x" \
              "128 128x128" "256 128x128@2x" "256 256x256" "512 256x256@2x" \
              "512 512x512" "1024 512x512@2x"; do
    set -- $spec
    sips -z "$1" "$1" AppIcon-1024.png --out "$ICONSET/icon_$2.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o AppIcon.icns
  rm -rf "$ICONSET"
)

BIN_DIR="$(xcrun swift build -c release --show-bin-path)"
APP="build/DonkeyLauncher.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cp "$BIN_DIR/DonkeyLauncher" "$APP/Contents/MacOS/DonkeyLauncher"
chmod +x "$APP/Contents/MacOS/DonkeyLauncher"
cp Resources/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"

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
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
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
