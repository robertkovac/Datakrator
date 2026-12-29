#!/usr/bin/env bash
# Datakrator – the macOS program: dist/Datakrator.app and dist/Datakrator-<version>-macos-<arm64|x86_64>.dmg
#
#   bash tools/packaging/build-macos.sh                     (on a Mac, with requirements-desktop.txt installed)
#
# Its window: WKWebView of macOS (pywebview). Signed and notarized only when these are set (else unsigned:
# Gatekeeper then asks – right click ▸ Open, or System Settings ▸ Privacy & Security ▸ Open Anyway):
#   MACOS_SIGN_IDENTITY   "Developer ID Application: Name (TEAMID)" – a certificate in the keychain
#   APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD   – notarization (an app-specific password of the Apple ID)
set -euo pipefail
cd "$(dirname "$0")/../.."
VER=$(python3 -c "import re;print(re.search(r'__version__\s*=\s*\"([^\"]+)\"',open('datakrator/__init__.py').read()).group(1))")
ARCH=$(uname -m)
APP="dist/Datakrator.app"
DMG="dist/Datakrator-$VER-macos-$ARCH.dmg"

# the icon: branding/datakrator.icns (tools/branding/make_brand.py – each size from its own drawing, up to 1024 px);
# with iconutil from the PNGs of branding/png when the .icns is missing
if [ -f branding/datakrator.icns ]; then
  cp branding/datakrator.icns tools/packaging/icon.icns
else
  rm -rf build/icon.iconset && mkdir -p build/icon.iconset
  for s in 16 32 128 256 512; do
    cp "branding/png/datakrator-$s.png" "build/icon.iconset/icon_${s}x${s}.png"
    cp "branding/png/datakrator-$((s * 2)).png" "build/icon.iconset/icon_${s}x${s}@2x.png"
  done
  iconutil -c icns build/icon.iconset -o tools/packaging/icon.icns
fi

pyinstaller --noconfirm --clean tools/packaging/datakrator-desktop.spec
"$APP/Contents/MacOS/Datakrator" --selftest --selftest-out dist/selftest-macos.json > /dev/null

if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  # the hardened runtime (needed for notarization); Python and WebKit need these exceptions
  codesign --force --deep --timestamp --options runtime \
    --entitlements tools/packaging/macos-entitlements.plist --sign "$MACOS_SIGN_IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
fi

rm -rf build/dmg "$DMG" && mkdir -p build/dmg
cp -R "$APP" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "Datakrator" -srcfolder build/dmg -ov -format UDZO "$DMG"

if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  codesign --force --timestamp --sign "$MACOS_SIGN_IDENTITY" "$DMG"
  if [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_APP_PASSWORD:-}" ]; then
    xcrun notarytool submit "$DMG" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
    xcrun stapler staple "$DMG"
  fi
fi
ls -la "$DMG"
