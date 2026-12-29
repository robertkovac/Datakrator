#!/usr/bin/env bash
# Datakrator – the Linux program from the folder of PyInstaller (dist/Datakrator):
#   dist/Datakrator-<version>-x86_64.AppImage      one file: chmod +x and start (no installation)
#   dist/Datakrator-<version>-linux-x86_64.tar.gz  the same folder, for those who prefer it
#
#   bash tools/packaging/build-appimage.sh           (after pyinstaller tools/packaging/datakrator-desktop.spec)
#
# appimagetool (github.com/AppImage/appimagetool) is downloaded once into build/; APPIMAGETOOL=/path for another.
# Its window: Edge / Chrome / Chromium in app mode (a frozen Linux program can not use the GTK WebKit of the system).
# Built on the oldest Linux it should run on (the workflow: ubuntu-22.04) – an AppImage runs on newer ones, not older.
set -euo pipefail
cd "$(dirname "$0")/../.."
VER=$(python3 -c "import re;print(re.search(r'__version__\s*=\s*\"([^\"]+)\"',open('datakrator/__init__.py').read()).group(1))")
ARCH=${ARCH:-x86_64}
SRC=${SRC:-dist/Datakrator}
[ -x "$SRC/Datakrator" ] || { echo "$SRC/Datakrator is missing – run pyinstaller first" >&2; exit 1; }

APPDIR=build/AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$APPDIR/usr/share/applications"
cp -a "$SRC" "$APPDIR/usr/lib/datakrator"
cp datakrator/web/static/icon.png "$APPDIR/datakrator.png"
cp datakrator/web/static/icon.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/datakrator.png"
cat > "$APPDIR/datakrator.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Datakrator
Comment=Database workbench: Firebird, MS SQL, MySQL, PostgreSQL, Oracle, SQLite, Access, ODBC
Exec=Datakrator %F
Icon=datakrator
Categories=Development;Database;
Terminal=false
StartupWMClass=Datakrator
X-AppImage-Version=$VER
EOF
cp "$APPDIR/datakrator.desktop" "$APPDIR/usr/share/applications/"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/datakrator/Datakrator" "$@"
EOF
chmod +x "$APPDIR/AppRun"

TOOL=${APPIMAGETOOL:-build/appimagetool-x86_64.AppImage}
if [ ! -x "$TOOL" ]; then
  mkdir -p build
  curl -fsSL --retry 3 -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
OUT="dist/Datakrator-$VER-$ARCH.AppImage"
rm -f "$OUT"
# (without FUSE – containers, CI – the tool unpacks itself and runs)
ARCH=$ARCH APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" "$OUT"
chmod +x "$OUT"

TGZ="dist/Datakrator-$VER-linux-$ARCH.tar.gz"
tar czf "$TGZ" -C "$(dirname "$SRC")" "$(basename "$SRC")"
ls -la "$OUT" "$TGZ"
