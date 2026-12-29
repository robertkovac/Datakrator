"""Datakrator in its own window: the web interface (all its functions) in a desktop window – no browser needed.

The server of the web interface runs inside this program on a free port of this computer (127.0.0.1); the window
shows it with Qt WebEngine (PySide6). Downloads (export, reports, logs) ask where to save the file; links to other
sites and "Open in the browser" open in the browser of the system; the window keeps its size and position.

    python -m datakrator.window              (or run-window.sh / run-window.bat)
    python -m datakrator.window --shortcut   a shortcut on the desktop and in the menu of the system, then quit

The window has its own menu (File, View, Help: reload, open in the browser, a desktop shortcut, zoom, full screen,
the user guide) and its own icon in the taskbar.
"""
from __future__ import annotations

import json
import os
import sys
import threading


HERE = os.path.dirname(os.path.abspath(__file__))
ICON_DIR = os.path.join(HERE, "web", "static")
APP_ID = "datakrator.window"


def _desktop_dir() -> str:
    """the desktop folder of the user (XDG on Linux, also a localised name such as ~/Namizje)"""
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        return os.path.join(os.environ.get("USERPROFILE", home), "Desktop")
    try:
        cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(home, ".config")), "user-dirs.dirs")
        for line in open(cfg, encoding="utf-8"):
            if line.startswith("XDG_DESKTOP_DIR="):
                return os.path.expandvars(line.split("=", 1)[1].strip().strip('"').replace("$HOME", home))
    except OSError:
        pass
    return os.path.join(home, "Desktop")


def create_shortcut() -> list:
    """a shortcut that starts this window: on the desktop and in the menu of the system (Start menu / applications).
    Returns the files made."""
    import shlex
    import subprocess
    root = os.path.dirname(HERE)
    made = []
    if sys.platform.startswith("win"):
        py = sys.executable
        pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
        target = pyw if os.path.exists(pyw) else py
        places = [_desktop_dir(), os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")]
        for folder in places:
            if not os.path.isdir(folder):
                continue
            lnk = os.path.join(folder, "Datakrator.lnk")
            ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:DBW_LNK); $s.TargetPath = $env:DBW_TARGET; "
                  "$s.Arguments = '-m datakrator.window'; $s.WorkingDirectory = $env:DBW_ROOT; $s.IconLocation = $env:DBW_ICON; "
                  "$s.Description = 'Datakrator'; $s.Save()")
            env = dict(os.environ, DBW_LNK=lnk, DBW_TARGET=target, DBW_ROOT=root, DBW_ICON=os.path.join(ICON_DIR, "icon.ico"))
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            made.append(lnk)
        return made
    if sys.platform == "darwin":
        path = os.path.join(_desktop_dir(), "Datakrator.command")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\ncd {shlex.quote(root)}\nexec {shlex.quote(sys.executable)} -m datakrator.window\n")
        os.chmod(path, 0o755)
        return [path]
    entry = ("[Desktop Entry]\nType=Application\nName=Datakrator\nComment=Databases: SQL, data, structure, tools\n"
             f"Exec={shlex.quote(sys.executable)} -m datakrator.window\nPath={root}\nIcon={os.path.join(ICON_DIR, 'icon.png')}\n"
             "Terminal=false\nCategories=Development;Database;\nStartupWMClass=datakrator\n")
    apps = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.join(os.path.expanduser("~"), ".local", "share")), "applications")
    for folder in (apps, _desktop_dir()):
        os.makedirs(folder, exist_ok=True)
        old = os.path.join(folder, "dbworkbench.desktop")             # (DB Workbench, up to 1.59)
        if os.path.isfile(old):
            try:
                os.remove(old)
            except OSError:
                pass
        path = os.path.join(folder, "datakrator.desktop")
        with open(path, "w", encoding="utf-8") as f:
            f.write(entry)
        os.chmod(path, 0o755)
        made.append(path)
        try:                               # (GNOME: a launcher on the desktop must be trusted)
            subprocess.run(["gio", "set", path, "metadata::trusted", "true"], capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass
    return made


def _qt():
    try:
        from PySide6.QtCore import QSettings, QUrl, Qt  # noqa: F401
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: F401
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    except ImportError as e:
        print("This window needs PySide6 with Qt WebEngine:  pip install PySide6\n"
              f"({e})\nWithout it: python -m datakrator.web  (the same program in your browser)")
        sys.exit(1)


OPEN = []                                   # the open windows (kept here so that Python does not drop them)
# the server of the program: the main window closes → the windows of single tabs open now are opened again at the next
# start (main_closed); one of them closed alone → it is not (drop, by the ?tab= of its address)
HOOKS = {"main_closed": None, "drop": None}


def _query(url: str, key: str) -> str:
    from urllib.parse import parse_qs, urlparse
    return (parse_qs(urlparse(url).query).get(key) or [""])[0]


def _wid(url: str) -> str:
    return _query(url, "tab")


def build(url: str):
    """the main window showing url (separate from main() for the tests)"""
    from PySide6.QtCore import QSettings, QUrl
    from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox

    from . import __version__, __author__, __copyright__

    origin = QUrl(url)

    def ours(u: QUrl) -> bool:
        return u.scheme() in ("http", "https") and u.host() == origin.host() and u.port() == origin.port() \
            and not u.path().startswith("/static/docs") and not u.path().startswith("/docs")

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, u, kind, main_frame):
            if main_frame and kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked and not ours(u) \
                    and u.scheme() not in ("blob", "data", "about"):
                QDesktopServices.openUrl(u)          # (another site: the browser of the system)
                return False
            return super().acceptNavigationRequest(u, kind, main_frame)

        def createWindow(self, kind):
            # window.open / target=_blank: a page of this program (a tab opened in a new window) gets a new window of
            # the program; other addresses (e.g. the user guide "Open in the browser") go to the browser of the system
            helper = QWebEnginePage(self.profile(), self)

            def go(u, helper=helper):
                if not u.isValid() or u.toString() in ("", "about:blank"):
                    return
                helper.urlChanged.disconnect()
                if ours(u):
                    w = Window(None)
                    w.view.load(u)
                    owner = self.parent().window() if self.parent() is not None else None
                    geo = [int(x) for x in _query(u.toString(), "geo").split(",") if x.strip().lstrip("-").isdigit()]
                    from PySide6.QtCore import QPoint
                    from PySide6.QtGui import QGuiApplication
                    on_screen = len(geo) == 4 and QGuiApplication.screenAt(QPoint(geo[0] + geo[2] // 2, geo[1] + 20)) is not None
                    if on_screen and geo[2] >= 200 and geo[3] >= 150:     # (opened again: where it was – if that screen is still there)
                        w.setGeometry(*geo)
                    elif owner is not None:
                        place = owner.geometry()
                        w.resize(max(900, int(place.width() * 0.8)), max(600, int(place.height() * 0.8)))
                        w.move(place.x() + 40, place.y() + 40)
                    else:
                        w.resize(1200, 800)
                    w.show()
                else:
                    QDesktopServices.openUrl(u)
                helper.deleteLater()
            helper.urlChanged.connect(go)
            return helper

        def javaScriptConsoleMessage(self, level, message, line, source):
            if message == "dbw:raise":                   # (Window ▸ a window of the list: its window comes to the front)
                view = self.parent()
                if view is not None:
                    w = view.window()
                    if w.isMinimized():
                        w.showNormal()
                    w.raise_()
                    w.activateWindow()
                return
            if os.environ.get("DBW_WINDOW_CONSOLE"):
                print(f"[js] {message} ({source}:{line})", file=sys.stderr)

    class Window(QMainWindow):
        def __init__(self, start=url):
            super().__init__()
            self.main = start is not None              # (the first window; the others show one tab each)
            OPEN.append(self)
            self.setWindowTitle(f"Datakrator {__version__}")
            self.setWindowIcon(QIcon(os.path.join(ICON_DIR, "icon.png")))
            # one storage for all windows (the settings of the interface stay); owned by the application so that it
            # outlives the pages
            app = QApplication.instance()
            self.profile = getattr(app, "_dbw_profile", None)
            if self.profile is None:
                self.profile = app._dbw_profile = QWebEngineProfile("datakrator", app)
                self.profile.downloadRequested.connect(lambda item: (QApplication.activeWindow() if isinstance(QApplication.activeWindow(), Window) else self)._download(item))
            self.view = QWebEngineView(self)
            self.page = Page(self.profile, self.view)
            self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)     # (windows opened again at the start)
            self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
            self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanPaste, True)
            self.view.setPage(self.page)
            self.page.titleChanged.connect(lambda t: self.setWindowTitle(t or f"Datakrator {__version__}"))
            self.setCentralWidget(self.view)
            self.settings = QSettings("datakrator", "window")
            geo = self.settings.value("geometry")
            if geo is not None and start is not None:
                self.restoreGeometry(geo)
            else:
                self.resize(1440, 900)
            self.downloads = []
            self.refused = []                                   # (tests: saving refused, the file was open elsewhere)
            self.view.setZoomFactor(float(self.settings.value("zoom", 1.0) or 1.0))
            self.page.windowCloseRequested.connect(self.close)       # (window.close() of the page: its last tab closed)
            self._menus()
            if start is not None:
                self.view.load(QUrl(start))

        # ---- the menu of the window (keys that the web interface does not use)
        def _menus(self):
            def act(menu, text, fn, keys=None):
                a = QAction(text, self)
                if keys:
                    a.setShortcut(QKeySequence(keys))
                    a.setShortcutContext(Qt.ApplicationShortcut)
                a.triggered.connect(fn)
                menu.addAction(a)
                return a
            from PySide6.QtCore import Qt
            mb = self.menuBar()
            m = mb.addMenu("&File")
            act(m, "Reload the page", lambda: self.view.reload(), "Ctrl+Shift+R")
            act(m, "Open in the browser", lambda: QDesktopServices.openUrl(QUrl(url)))
            m.addSeparator()
            act(m, "Create a desktop shortcut", self.shortcut)
            m.addSeparator()
            act(m, "Quit", self.close, "Ctrl+Q")
            m = mb.addMenu("&View")
            act(m, "Zoom in", lambda: self.zoom(+0.1), "Ctrl++")
            act(m, "Zoom out", lambda: self.zoom(-0.1), "Ctrl+-")
            act(m, "Actual size", lambda: self.zoom(0), "Ctrl+0")
            m.addSeparator()
            self.full = act(m, "Full screen", lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(), "F11")
            m = mb.addMenu("&Help")
            act(m, "User guide (in the browser)", lambda: QDesktopServices.openUrl(QUrl(url.rstrip("/") + "/docs")))
            act(m, "About Datakrator", lambda: QMessageBox.about(self, "Datakrator",
                f"<b>Datakrator {__version__}</b><br>The web interface in its own window.<br><br>"
                f"Author: <b>{__author__}</b><br>{__copyright__}<br><br>"
                f"Server: {url}<br>Settings: ~/.datakrator"))

        def zoom(self, step):
            z = 1.0 if step == 0 else min(3.0, max(0.3, round(self.view.zoomFactor() + step, 2)))
            self.view.setZoomFactor(z)
            self.settings.setValue("zoom", z)

        def shortcut(self):
            try:
                made = create_shortcut()
            except Exception as e:      # noqa: BLE001
                QMessageBox.warning(self, "Desktop shortcut", f"The shortcut could not be made:\n{e}")
                return
            if not os.environ.get("DBW_WINDOW_DOWNLOADS"):
                QMessageBox.information(self, "Desktop shortcut", "Made:\n" + "\n".join(made))
            self.made_shortcuts = made

        def _not_locked(self, path):
            """the file to save to is open in another program: it could not be written (Windows), or that program
            would save its own copy over it – try again once it is closed there, another name, or not at all"""
            from .drivers.filedb import lock_owners
            while path and os.path.exists(path):
                busy = lock_owners([path])
                if not busy:
                    break
                msg = (f"{busy[0][0]} is open in {busy[0][1]}. Close it there first – the file can not be written while it "
                       f"is open, or that program would save its own copy over it.")
                if os.environ.get("DBW_WINDOW_DOWNLOADS"):        # (tests: no dialog – not saved, said in the page)
                    self.refused.append(msg)
                    self.page.runJavaScript(f"window.dispatchEvent(new CustomEvent('dbw-download-refused', {{detail: {json.dumps(msg)}}}))")
                    return None
                box = QMessageBox(QMessageBox.Icon.Warning, "The file is open in another program", msg, parent=self)
                again = box.addButton("Try again", QMessageBox.ButtonRole.AcceptRole)
                other = box.addButton("Another name…", QMessageBox.ButtonRole.ActionRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.exec()
                if box.clickedButton() is again:
                    continue
                if box.clickedButton() is other:
                    path, _ = QFileDialog.getSaveFileName(self, "Save the file", path)
                    continue
                return None
            return path

        def _download(self, item):
            name = item.downloadFileName() or "download"
            folder = self.settings.value("download_dir") or os.path.expanduser("~")
            if os.environ.get("DBW_WINDOW_DOWNLOADS"):            # (tests: no dialog)
                path = os.path.join(os.environ["DBW_WINDOW_DOWNLOADS"], name)
            else:
                path, _ = QFileDialog.getSaveFileName(self, "Save the file", os.path.join(folder, name))
            if not path:
                item.cancel()
                return
            path = self._not_locked(path)                      # (an existing file open in Excel / LibreOffice)
            if not path:
                item.cancel()
                return
            self.settings.setValue("download_dir", os.path.dirname(path))
            item.setDownloadDirectory(os.path.dirname(path))
            item.setDownloadFileName(os.path.basename(path))
            item.accept()
            self.downloads.append(path)

        def closeEvent(self, e):
            if self.main:
                self.settings.setValue("geometry", self.saveGeometry())
                if HOOKS["main_closed"]:
                    try:
                        geo = {}
                        for x in OPEN:
                            if x is not self:
                                g = x.geometry()
                                geo[_wid(x.page.url().toString())] = [g.x(), g.y(), g.width(), g.height()]
                        HOOKS["main_closed"](geo)
                    except Exception:      # noqa: BLE001
                        pass
                for w in [x for x in OPEN if x is not self]:       # (the windows of single tabs close with it)
                    w.with_main = True
                    w.close()
            elif not getattr(self, "with_main", False) and HOOKS["drop"]:
                wid = _wid(self.page.url().toString())
                try:
                    HOOKS["drop"](wid)
                except Exception:      # noqa: BLE001
                    pass
            self.view.setUrl(QUrl("about:blank"))     # (its page stops: no signs of life, it takes no tabs of other windows)
            if self in OPEN:
                OPEN.remove(self)
            super().closeEvent(e)

    return Window()


def connect_hooks(app):
    HOOKS["main_closed"] = lambda geo=None: app.api_windows_main_closed({"geo": geo or {}})
    HOOKS["drop"] = lambda wid: app.api_windows_drop({"wid": wid})


def main(argv=None):
    _qt()
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if hasattr(os, "geteuid") and os.geteuid() == 0 and "--no-sandbox" not in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] += " --no-sandbox"       # (Chromium does not run as root with its sandbox)
    from PySide6.QtWidgets import QApplication

    from .web.server import start_server

    args = sys.argv[1:] if argv is None else argv[1:]
    if "--shortcut" in args:
        for p in create_shortcut():
            print("made:", p)
        return 0
    if sys.platform.startswith("win"):          # (its own button in the taskbar, with its icon, not the one of Python)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:      # noqa: BLE001
            pass
    from PySide6.QtGui import QIcon
    app_qt = QApplication(sys.argv if argv is None else argv)
    app_qt.setApplicationName("Datakrator")
    app_qt.setOrganizationName("datakrator")
    from .qtmigrate import copy_settings, copy_web_storage                           # (DB Workbench, up to 1.59)
    copy_settings(("dbworkbench", "window"), ("datakrator", "window"))
    copy_web_storage(app_qt, "DB Workbench", "dbworkbench", "datakrator")
    app_qt.setDesktopFileName("datakrator")     # (Linux: the taskbar finds datakrator.desktop and its icon)
    app_qt.setWindowIcon(QIcon(os.path.join(ICON_DIR, "icon.png")))
    app, httpd, url = start_server("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, name="dbw-server", daemon=True).start()
    connect_hooks(app)
    w = build(url)
    w.show()
    rc = app_qt.exec()
    httpd.shutdown()
    for s in list(app.sessions.values()):
        try:
            s.close()
        except Exception:      # noqa: BLE001
            pass
    httpd.server_close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
