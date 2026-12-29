#!/bin/sh
# Datakrator in its own window (the web interface without a browser; needs PySide6)
cd "$(dirname "$0")"
exec python3 -m datakrator.window "$@"
