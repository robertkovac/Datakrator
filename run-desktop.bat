@echo off
rem Datakrator as a program of its own: the web version in a window of the system (pywebview), the server hidden inside
cd /d "%~dp0"
start "" pythonw -m datakrator.desktop %*
