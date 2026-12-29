@echo off
rem Datakrator – the program and its installer for Windows (run on Windows, in the folder of the project)
rem Needs: Python 3.10+ (python.org, with tkinter), Inno Setup 6 (iscc in PATH or in Program Files), curl (Windows 10+)
setlocal
cd /d "%~dp0\..\.."

for /f "tokens=2 delims==" %%v in ('findstr /b "__version__" datakrator\__init__.py') do set VER=%%~v
set VER=%VER: =%
set VER=%VER:"=%
echo Datakrator %VER%

if not exist .venv-build (
  python -m venv .venv-build || goto :error
)
call .venv-build\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r tools\packaging\requirements-desktop.txt || goto :error

rem the version of the .exe (Properties ▸ Details)
python tools\packaging\make_version_info.py %VER% || goto :error

pyinstaller --noconfirm --clean tools\packaging\datakrator-desktop.spec || goto :error

rem the Firebird kit (client 5 with the engines of Firebird 5 and 3) from the official ZIP kits – set DBW_NO_FBKIT=1
rem to build without it; the ZIPs are downloaded once into build\fb
if not defined DBW_NO_FBKIT (
  if not exist build\fb mkdir build\fb
  if not exist build\fb\fb5.zip curl -fL -o build\fb\fb5.zip https://github.com/FirebirdSQL/firebird/releases/download/v5.0.4/Firebird-5.0.4.1812-0-windows-x64.zip || goto :error
  if not exist build\fb\fb3.zip curl -fL -o build\fb\fb3.zip https://github.com/FirebirdSQL/firebird/releases/download/v3.0.14/Firebird-3.0.14.33856-0-x64.zip || goto :error
  if not exist build\fb\fb25e.zip curl -fL -o build\fb\fb25e.zip https://github.com/FirebirdSQL/firebird/releases/download/R2_5_9/Firebird-2.5.9.27139-0_x64_embed.zip || goto :error
  if not exist build\fb\fb25.zip curl -fL -o build\fb\fb25.zip https://github.com/FirebirdSQL/firebird/releases/download/R2_5_9/Firebird-2.5.9.27139-0_x64.zip || goto :error
  python tools\packaging\make_fbkit.py build\fb\fb5.zip build\fb\fb3.zip dist\firebird --fb25 build\fb\fb25e.zip build\fb\fb25.zip || goto :error
)

rem the program checks itself (server, pages, drivers) – the report in dist\selftest.json
start "" /wait dist\Datakrator\Datakrator.exe --selftest --selftest-out dist\selftest.json
if errorlevel 1 (
  type dist\selftest.json
  goto :error
)

rem signed when a certificate is given: set DBW_SIGN_PFX=C:\path\cert.pfx and DBW_SIGN_PASSWORD=…
if defined DBW_SIGN_PFX (
  powershell -NoProfile -ExecutionPolicy Bypass -File tools\packaging\sign.ps1 dist\Datakrator\Datakrator.exe || goto :error
)

set ISCC=iscc
where iscc >nul 2>nul || set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
%ISCC% /DAppVersion=%VER% tools\packaging\datakrator.iss || goto :error
if defined DBW_SIGN_PFX (
  powershell -NoProfile -ExecutionPolicy Bypass -File tools\packaging\sign.ps1 dist\Datakrator-Setup-%VER%.exe || goto :error
)

rem the portable program: the same folder with portable.txt in a ZIP
python tools\packaging\make_portable.py || goto :error

echo.
echo Done: dist\Datakrator\Datakrator.exe, dist\Datakrator-Setup-%VER%.exe and dist\Datakrator-%VER%-portable.zip
exit /b 0

:error
echo.
echo The build stopped – see the messages above.
exit /b 1
