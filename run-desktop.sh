#!/bin/sh
# Datakrator as a program of its own: the web version in a window of the system (pywebview), the server hidden inside
cd "$(dirname "$0")"
exec python3 -m datakrator.desktop "$@"
