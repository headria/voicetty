#!/bin/sh
# Build the voxterm menu bar app.  Usage: macos/build.sh [--install]
#   --install  copy it to ~/Applications and start it
set -eu
cd "$(dirname "$0")"
APP=build/VoxtermMenu.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
swiftc -O -swift-version 5 -o "$APP/Contents/MacOS/VoxtermMenu" VoxtermMenu/main.swift \
  -framework Cocoa -framework Carbon
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>voxterm Menu</string>
  <key>CFBundleIdentifier</key><string>dev.voxterm.menu</string>
  <key>CFBundleExecutable</key><string>VoxtermMenu</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST
codesign --force --sign - "$APP" >/dev/null 2>&1 || true   # ad-hoc signature
echo "built $(pwd)/$APP"

if [ "${1:-}" = "--install" ]; then
  mkdir -p "$HOME/Applications"
  pkill -x VoxtermMenu 2>/dev/null || true
  rm -rf "$HOME/Applications/VoxtermMenu.app"
  cp -R "$APP" "$HOME/Applications/"
  open "$HOME/Applications/VoxtermMenu.app"
  echo "installed and started ~/Applications/VoxtermMenu.app"
fi
