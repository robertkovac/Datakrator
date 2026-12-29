@echo off
rem Datakrator in its own window (the web interface without a browser; needs PySide6)
cd /d "%~dp0"
python -m datakrator.window
