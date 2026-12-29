#!/bin/sh
# Datakrator – the program for Linux (a folder: dist/Datakrator/Datakrator). The window: GTK WebKit of the system
# (packages: python3-gi gir1.2-webkit2-4.1) – or, without it, Edge / Chrome / Chromium in app mode.
# DBW_BUNDLE_QT=1 sh tools/packaging/build-linux.sh – with Qt WebEngine (PySide6) instead: larger, no system packages.
set -e
cd "$(dirname "$0")/../.."
python3 -m venv .venv-build
. .venv-build/bin/activate
python -m pip install --upgrade pip
python -m pip install -r tools/packaging/requirements-desktop.txt
if [ "$DBW_BUNDLE_QT" = "1" ]; then python -m pip install "PySide6>=6.5" qtpy; fi
pyinstaller --noconfirm --clean tools/packaging/datakrator-desktop.spec
# the program checks itself (server, pages, drivers) without a window
dist/Datakrator/Datakrator --selftest --selftest-out dist/selftest.json > /dev/null
python tools/packaging/make_portable.py
echo "Done: dist/Datakrator/Datakrator and the portable ZIP in dist/"
