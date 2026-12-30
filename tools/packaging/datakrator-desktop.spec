# PyInstaller spec – Datakrator as a program of its own (datakrator.desktop): the web interface in a window of the
# system (pywebview: WebView2 on Windows), the server hidden inside, no console.
#
#   pyinstaller --noconfirm tools/packaging/datakrator-desktop.spec          → dist/Datakrator/Datakrator(.exe)
#
# A folder (onedir), not one file: it starts faster, antivirus programs trust it more, and the libraries stay
# replaceable (LGPL). The installer (datakrator.iss) packs that folder.
#
# Without Qt by default: the window is the web view of the system, not Qt WebEngine (hundreds of MB less).
# DBW_BUNDLE_QT=1 keeps PySide6 – on Linux the Qt engine of pywebview when GTK WebKit is missing.
import importlib.util
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
WIN = sys.platform.startswith("win")
BUNDLE_QT = os.environ.get("DBW_BUNDLE_QT") == "1"


def have(mod):
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


# the program: all its modules – the drivers are loaded by name (importlib), PyInstaller can not see them
# (not the separate Qt desktop interface – datakrator.ui: the program shows the web interface in its window)
hidden = [m for m in collect_submodules("datakrator")
          if not (m.startswith("datakrator.ui") or m in ("datakrator.window", "datakrator.app"))]
# the drivers that are installed where the program is built (requirements-desktop.txt)
DRIVERS = ["firebird.driver", "fdb", "pyodbc", "pymssql", "pymysql", "mysql.connector", "psycopg2", "psycopg",
           "oracledb", "cx_Oracle", "apsw", "openpyxl", "xlrd", "keyring"]
def loads(mod):
    """the module imports for real (in a Python of its own): a driver with a C part may be found but not load – pyodbc
    on macOS needs libodbc of Homebrew (brew install unixodbc), and PyInstaller's hook would stop the build then"""
    import subprocess
    r = subprocess.run([sys.executable, "-c", f"import {mod}"], capture_output=True, text=True)
    if r.returncode:
        print(f"WARNING: {mod} is installed but does not load – the program is built without it:\n"
              f"  {(r.stderr.strip().splitlines() or ['?'])[-1]}", file=sys.stderr)
    return r.returncode == 0


NOT_LOADING = []
for d in DRIVERS:
    if have(d) and d in ("pyodbc", "pymssql", "apsw", "psycopg2", "oracledb") and not loads(d):
        NOT_LOADING.append(d)
        continue
    if have(d):
        hidden.append(d)
        if d in ("firebird.driver", "oracledb", "keyring", "mysql.connector"):
            hidden += collect_submodules(d)
hidden += ["tkinter", "tkinter.filedialog"]           # (the system dialog in app mode, run as the program itself)

datas = [(os.path.join(ROOT, "datakrator", "web", "static"), os.path.join("datakrator", "web", "static"))]
if have("webview"):
    hidden += collect_submodules("webview")
    datas += collect_data_files("webview")           # (its JavaScript; on Windows the WebView2 loader DLLs)
for d in ("firebird.driver", "oracledb"):
    if have(d):
        datas += collect_data_files(d)

excludes = ["PyQt5", "PyQt6", "PySide2", "matplotlib", "numpy", "pandas", "IPython", "pytest"] + NOT_LOADING
if not BUNDLE_QT:
    excludes += ["PySide6", "shiboken6", "qtpy", "webview.platforms.qt"]
else:
    # Qt WebEngine for the window (pywebview: qtpy → PySide6); the rest of Qt stays out
    hidden += ["webview.platforms.qt", "qtpy", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "PySide6.QtWebChannel"]
    excludes += ["PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
                 "PySide6.QtMultimedia", "PySide6.QtQuick3D", "PySide6.QtSql", "PySide6.QtBluetooth", "PySide6.QtNfc",
                 "PySide6.QtSerialPort", "PySide6.QtSensors", "PySide6.QtLocation", "PySide6.QtDesigner", "PySide6.QtHelp",
                 "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtWebView"]

a = Analysis(
    [os.path.join(SPECPATH, "datakrator_desktop.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    excludes=excludes,
    noarchive=False,
)


def _slim_qt(a):
    """Qt WebEngine pulls in QtQuick, and with it the whole QML: 3D, Charts, Multimedia … (hundreds of MB) that the
    window never uses. Kept: the Qt libraries that the window, its plugins and QtWebEngineProcess need (readelf),
    the translations of WebEngine; dropped: the rest, the QML folder, the plugins of QML tools and the virtual keyboard."""
    import re
    import shutil
    import subprocess

    def under(dest, part):
        return dest.replace("\\", "/").startswith("PySide6/Qt/" + part)

    def dropped(dest):
        d = dest.replace("\\", "/")
        return (under(d, "qml/") or under(d, "plugins/qmltooling/") or "virtualkeyboard" in d.lower()
                or (under(d, "translations/") and not under(d, "translations/qtwebengine_locales")))
    a.binaries = [x for x in a.binaries if not dropped(x[0])]
    a.datas = [x for x in a.datas if not dropped(x[0])]
    if not shutil.which("readelf"):
        print("slim Qt: no readelf – only the QML folder and the translations are left out")
        return
    libs = {os.path.basename(x[0]): x for x in a.binaries if under(x[0], "lib/libQt6")}
    roots = [x[1] for x in a.binaries + a.datas
             if under(x[0], "plugins/") or under(x[0], "libexec/") or (x[0].startswith("PySide6") and x[0].endswith(".abi3.so"))]
    roots += [libs[n][1] for n in ("libQt6WebEngineWidgets.so.6", "libQt6WebEngineCore.so.6", "libQt6WebChannel.so.6",
                                   "libQt6Widgets.so.6", "libQt6XcbQpa.so.6", "libQt6WaylandClient.so.6") if n in libs]
    need, todo = set(), list(roots)
    while todo:
        f = todo.pop()
        if f in need or not os.path.isfile(f):
            continue
        need.add(f)
        out = subprocess.run(["readelf", "-d", f], capture_output=True, text=True).stdout
        todo += [libs[m][1] for m in re.findall(r"\[(libQt6[^\]]+)\]", out) if m in libs]
    gone = [n for n, x in libs.items() if x[1] not in need]
    a.binaries = [x for x in a.binaries if not (under(x[0], "lib/libQt6") and os.path.basename(x[0]) in gone)]
    print(f"slim Qt: {len(libs) - len(gone)} Qt libraries kept, {len(gone)} left out")


if BUNDLE_QT and sys.platform.startswith("linux"):
    _slim_qt(a)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Datakrator",
    console=False,                                     # (no console window: the server is not seen)
    icon=os.path.join(ROOT, "datakrator", "web", "static", "icon.ico"),
    version=os.path.join(SPECPATH, "version_info.txt") if WIN and os.path.isfile(os.path.join(SPECPATH, "version_info.txt")) else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Datakrator")

if sys.platform == "darwin":
    # macOS: dist/Datakrator.app (tools/packaging/build-macos.sh makes the icon and the .dmg)
    import re
    with open(os.path.join(ROOT, "datakrator", "__init__.py"), encoding="utf-8") as f:
        VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)
    icns = os.path.join(SPECPATH, "icon.icns")
    app = BUNDLE(
        coll,
        name="Datakrator.app",
        icon=icns if os.path.isfile(icns) else None,
        bundle_identifier="si.datakrator.desktop",
        version=VERSION,
        info_plist={
            "CFBundleName": "Datakrator",
            "CFBundleDisplayName": "Datakrator",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "NSHumanReadableCopyright": "© 2026 Robert Kovač",
        },
    )
