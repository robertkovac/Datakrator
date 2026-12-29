"""Datakrator as a program of its own – the web interface in a window of the operating system.

The server of the web version runs inside this program, on 127.0.0.1 with a free port and a secret token: the user
sees only the window (no console, no address bar, no port to type). Two ways to show the window:

* pywebview (the default) – the web view of the system: WebView2 (Edge) on Windows, WebKit on macOS, GTK WebKit or
  Qt WebEngine on Linux. The program opens, focuses and closes its windows, shows the dialogs of the system, saves the
  downloads and passes the messages between the windows (their web views may not share a profile).
* app mode (the fallback, or --shell appmode) – Edge / Chrome / Chromium with --app=… and a profile of its own: a
  window without toolbars. The program ends when the window is closed (no requests of its page for a while).

Only one copy runs: a second start brings the window that is open to the front and ends.

    python -m datakrator.desktop [--shell auto|pywebview|appmode] [--gui qt|gtk|edgechromium|cocoa] [--debug]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlparse

from . import __version__

log = logging.getLogger("datakrator.desktop")


def _set_home(home: str):
    """the data folder of the program and the files of this module in it (~/.datakrator, or data next to the
    portable program)"""
    global HOME, LOCK_FILE, WINDOW_FILE, LOG_DIR, PORT_FILE
    HOME = os.path.abspath(home)
    LOCK_FILE = os.path.join(HOME, "desktop.json")            # (port, token, pid of the copy that runs)
    WINDOW_FILE = os.path.join(HOME, "desktop-window.json")   # (where the main window was)
    LOG_DIR = os.path.join(HOME, "logs")
    PORT_FILE = os.path.join(HOME, "desktop-port")            # (the port of the last time)


from .home import default_home  # noqa: E402

_set_home(default_home(copy_old=False))      # (main: the portable program first – its data is not copied from ~)


def _base_dir() -> str:
    """the folder of the program (frozen: the folder of the .exe), for the icon and a bundled WebView2"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


PORTABLE_MARK = "portable.txt"


def setup_portable(base: str | None = None, force: bool = False) -> str | None:
    """the portable program: a file portable.txt next to it (or --portable) – its data are in the folder data next to
    it (connections, workspace, logs, the profile of the window), nothing in the home folder, no passwords in the
    safe of the system. Before the server is loaded (core.config reads DBW_HOME when it is loaded)."""
    if not base:                           # (an AppImage: portable.txt next to the .AppImage file, not inside it)
        base = os.path.dirname(os.environ["APPIMAGE"]) if os.environ.get("APPIMAGE") else _base_dir()
    mark = os.path.join(base, PORTABLE_MARK)
    if not (force or os.environ.get("DBW_PORTABLE") or os.path.isfile(mark)):
        return None
    folder = "data"
    try:                                   # (portable.txt may name another folder: data=…, relative to the program)
        with open(mark, encoding="utf-8") as f:
            for ln in f:
                if ln.strip().lower().startswith("data="):
                    folder = ln.split("=", 1)[1].strip() or folder
    except OSError:
        pass
    home = os.path.normpath(os.path.join(base, os.path.expanduser(folder)))
    os.makedirs(home, exist_ok=True)       # (OSError: a folder that can not be written – said by main)
    probe = os.path.join(home, ".write-test")
    with open(probe, "w", encoding="utf-8") as f:
        f.write("ok")
    os.remove(probe)
    os.environ["DBW_HOME"] = home
    os.environ["DBW_PORTABLE"] = "1"
    os.environ["DBW_NO_KEYRING"] = "1"
    if "datakrator.core.config" in sys.modules:      # (loaded already – by a test: its paths follow)
        import importlib
        importlib.reload(sys.modules["datakrator.core.config"])
    _set_home(home)
    return home


def _setup_logging(debug: bool):
    """no console: what would be printed goes to ~/.datakrator/logs/desktop.log"""
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, "desktop.log")
    try:
        if os.path.exists(path) and os.path.getsize(path) > 2_000_000:
            os.replace(path, path + ".1")
    except OSError:
        pass
    handlers = [logging.FileHandler(path, encoding="utf-8")]
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if sys.stdout is None or sys.stderr is None:       # (a program without a console: print() must not fail)
        f = open(path, "a", encoding="utf-8", buffering=1)   # noqa: SIM115
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


# ------------------------------------------------------------------ one copy only
def _post(port: int, token: str, api: str, body: dict | None = None, timeout: float = 3.0) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{api}", data=json.dumps(body or {}).encode(),
                                 headers={"X-DBW-Token": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def other_copy_raised() -> bool:
    """a copy of the program runs already: its window comes to the front (True) – else this one starts"""
    try:
        with open(LOCK_FILE, encoding="utf-8") as f:
            d = json.load(f)
        r = _post(int(d["port"]), d["token"], "desktop/raise")
    except Exception:  # noqa: BLE001 – no file, an old one, nobody answers: this copy starts
        return False
    if r.get("shell") == "appmode":
        # the window is one of Edge / Chrome: the copy that runs can not bring it to the front (Windows lets only the
        # program the user just started take the focus) – this one, started by the user, does it
        try:
            log.info("app mode: the window to the front – %s", raise_appmode_window() or "not found")
        except Exception as e:  # noqa: BLE001
            log.warning("app mode: the window was not raised: %s", e)
    return True


APP_TITLE = "Datakrator"


def _win_raise(user32=None, title: str = APP_TITLE) -> str | None:
    """Windows: the window of Edge / Chrome (class Chrome_WidgetWin_1) whose title ends with Datakrator (the main
    window: 'Datakrator' or 'workspace – Datakrator'): restored if minimized, then in front"""
    import ctypes
    from ctypes import wintypes
    if user32 is None:
        user32 = ctypes.windll.user32
    found = []

    def each(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value != "Chrome_WidgetWin_1":
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        t = buf.value
        if t == title or t.endswith(" – " + title) or t.endswith(" - " + title):
            found.append((hwnd, t))
            return False
        return True

    proc = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each)
    user32.EnumWindows(proc, 0)
    if not found:
        return None
    hwnd, t = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)            # SW_RESTORE
    user32.AllowSetForegroundWindow(-1)        # ASFW_ANY
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    return t


def _x11_raise(title: str = APP_TITLE) -> str | None:
    """Linux (X11): wmctrl or xdotool, when one of them is there"""
    if shutil.which("wmctrl"):
        r = subprocess.run(["wmctrl", "-a", title], capture_output=True, timeout=5)
        if r.returncode == 0:
            return "wmctrl"
    if shutil.which("xdotool"):
        r = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", f"{title}$", "windowactivate"],
                           capture_output=True, timeout=5)
        if r.returncode == 0:
            return "xdotool"
    return None


def raise_appmode_window(title: str = APP_TITLE) -> str | None:
    if sys.platform.startswith("win"):
        return _win_raise(title=title)
    if sys.platform.startswith("linux"):
        return _x11_raise(title)
    if sys.platform == "darwin":
        for name in ("Microsoft Edge", "Google Chrome", "Chromium"):
            r = subprocess.run(["osascript", "-e", f'tell application "{name}" to activate'], capture_output=True, timeout=5)
            if r.returncode == 0:
                return name
    return None


def _write_lock(port: int, token: str):
    os.makedirs(HOME, exist_ok=True)
    tmp = LOCK_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"port": port, "token": token, "pid": os.getpid(), "version": __version__}, f)
    try:
        os.chmod(tmp, 0o600)                          # (the token: only for this user)
    except OSError:
        pass
    os.replace(tmp, LOCK_FILE)


def _remove_lock():
    try:
        with open(LOCK_FILE, encoding="utf-8") as f:
            if json.load(f).get("pid") != os.getpid():
                return
        os.remove(LOCK_FILE)
    except (OSError, ValueError):
        pass


# ------------------------------------------------------------------ the windows of pywebview
def _file_types(qt_filter: str) -> tuple:
    """'Firebird (*.fdb *.gdb);;All files (*)' → ('Firebird (*.fdb;*.gdb)', 'All files (*.*)') for pywebview"""
    out = []
    for part in (qt_filter or "").split(";;"):
        part = part.strip()
        if "(" not in part or not part.endswith(")"):
            continue
        desc, pats = part[: part.index("(")].strip(), part[part.index("(") + 1: -1].split()
        pats = ["*.*" if p == "*" else p for p in pats if p.startswith("*")]
        if desc and pats:
            out.append(f"{desc} ({';'.join(pats)})")
    return tuple(out)


def _wid_of(url: str) -> str:
    return (parse_qs(urlparse(url).query).get("tab") or [""])[0]


class PywebviewShell:
    """the windows of the program for the server (App.shell): open, focus, close, titles, dialogs, messages"""

    def __init__(self, app, base_url: str, webview):
        self.app, self.base, self.webview = app, base_url.rstrip("/"), webview
        self.windows: dict = {}                 # wid ("main", the id of a tab window, "docs-…") → the pywebview window
        self.closing_all = False
        self.lock = threading.Lock()
        self.dialog_answer = os.environ.get("DBW_DESKTOP_DIALOG_ANSWER")    # (tests: no dialog – this answer)

    # -- windows
    def create_main(self):
        geo = _load_main_geometry()
        w = self.webview.create_window(
            f"Datakrator {__version__}", self.base + "/", width=geo[2] if geo else 1400, height=geo[3] if geo else 900,
            x=geo[0] if geo else None, y=geo[1] if geo else None, min_size=(760, 480), maximized=bool(geo and geo[4]),
            text_select=True, background_color="#FFFFFF")
        self._register("main", w)
        w.events.closing += lambda: self._main_closing(w)
        return w

    def open_window(self, url: str, geo, title: str):
        wid = _wid_of(url) or f"docs-{int(time.time() * 1000)}"
        main = self.windows.get("main")
        kw = {"width": 1280, "height": 840}
        if geo and geo[2] >= 300 and geo[3] >= 200 and self._on_screen(geo):
            kw = {"x": geo[0], "y": geo[1], "width": geo[2], "height": geo[3]}
        elif main is not None:                  # (next to the window it came from)
            try:
                kw.update(x=int(main.x) + 40, y=int(main.y) + 40)
            except Exception:  # noqa: BLE001
                pass
        w = self.webview.create_window(title or "Datakrator", self.base + url, min_size=(600, 400), text_select=True, **kw)
        self._register(wid, w)
        w.events.closed += lambda: self._window_closed(wid)
        return w

    def _register(self, wid, w):
        with self.lock:
            self.windows[wid] = w

    def _on_screen(self, geo) -> bool:
        try:
            cx, cy = geo[0] + geo[2] // 2, geo[1] + 20
            return any(s.x <= cx < s.x + s.width and s.y <= cy < s.y + s.height for s in self.webview.screens)
        except Exception:  # noqa: BLE001
            return True

    def _window_closed(self, wid):
        with self.lock:
            self.windows.pop(wid, None)
        if not self.closing_all and not wid.startswith("docs-"):
            # closed by itself (not with the main window): not opened again at the next start
            try:
                self.app.api_windows_drop({"wid": wid})
            except Exception:  # noqa: BLE001
                pass

    def _main_closing(self, main):
        """the main window closes: the windows open now are remembered (with where they are), then they close too"""
        self.closing_all = True
        try:
            _save_main_geometry(main)
        except Exception:  # noqa: BLE001
            log.exception("main geometry")
        geo = {}
        for wid, w in list(self.windows.items()):
            if wid == "main" or wid.startswith("docs-"):
                continue
            try:
                geo[wid] = [int(w.x), int(w.y), int(w.width), int(w.height)]
            except Exception:  # noqa: BLE001
                pass
        try:
            self.app.api_windows_main_closed({"geo": geo})
        except Exception:  # noqa: BLE001
            log.exception("windows/main_closed")
        for wid, w in list(self.windows.items()):
            if wid != "main":
                try:
                    w.destroy()
                except Exception:  # noqa: BLE001
                    pass

    def focus(self, wid: str) -> bool:
        w = self.windows.get(wid)
        if w is None:
            return False
        try:
            w.restore()
            w.show()
            w.on_top = True                    # (to the front – then back to normal)
            w.on_top = False
        except Exception:  # noqa: BLE001
            log.exception("focus")
        return True

    def close(self, wid: str):
        w = self.windows.get(wid)
        if w is not None:
            w.destroy()

    def title(self, wid: str, title: str):
        w = self.windows.get(wid)
        if w is not None:
            w.set_title(title)        # (the property waits for the "loaded" event of pywebview – set_title only for "shown")

    def post(self, sender: str, msg):
        """a message of one window to all the others (a BroadcastChannel)"""
        data = json.dumps(msg)
        for wid, w in list(self.windows.items()):
            if wid == sender or wid.startswith("docs-"):
                continue
            try:
                # (run as it is – evaluate_js would wrap it in eval(), which the page does not allow: CSP)
                w.run_js(f"window.__dbwMessage && window.__dbwMessage({data})")
            except Exception:  # noqa: BLE001
                log.debug("post to %s failed", wid, exc_info=True)

    # -- dialogs of the system
    def file_dialog(self, mode: str, title: str, qt_filter: str, path: str, wid: str = "main", save_name: str = "") -> dict:
        if self.dialog_answer is not None:
            return {"path": self.dialog_answer or None}
        w = self.windows.get(wid) or self.windows.get("main")
        if w is None:
            return {"unsupported": True}
        FD = self.webview.FileDialog
        kind = {"open": FD.OPEN, "folder": FD.FOLDER, "save": FD.SAVE}[mode]
        path = os.path.expanduser(path or "")
        directory = path if os.path.isdir(path) else os.path.dirname(path)
        name = save_name or (os.path.basename(path) if mode == "save" and not os.path.isdir(path) else "")
        try:
            r = w.create_file_dialog(kind, directory=directory if os.path.isdir(directory or "-") else "",
                                     save_filename=name, file_types=_file_types(qt_filter) if mode == "open" else ())
        except Exception as e:  # noqa: BLE001
            log.exception("file dialog")
            return {"unsupported": True, "error": str(e)}
        if not r:
            return {"path": None}
        return {"path": r if isinstance(r, str) else r[0]}


def _load_main_geometry():
    try:
        with open(WINDOW_FILE, encoding="utf-8") as f:
            g = json.load(f)
        return [int(g["x"]), int(g["y"]), max(760, int(g["width"])), max(480, int(g["height"])), bool(g.get("maximized"))]
    except Exception:  # noqa: BLE001
        return None


def _save_main_geometry(w):
    os.makedirs(HOME, exist_ok=True)
    with open(WINDOW_FILE, "w", encoding="utf-8") as f:
        json.dump({"x": int(w.x), "y": int(w.y), "width": int(w.width), "height": int(w.height)}, f)


_QT_PROFILES: dict = {}


def _share_qt_profile():
    """the Qt engine of pywebview (6.2) makes a new QWebEngineProfile("pywebview") for every window – two profiles with
    the same storage are not supported by Qt: the page of the second window never loads. One profile for all."""
    try:
        from webview.platforms import qt as pq
    except Exception:  # noqa: BLE001
        return
    orig = getattr(pq, "QWebEngineProfile", None)
    if orig is None or getattr(orig, "_dbw_shared", False):
        return
    shared = _QT_PROFILES

    def profile(*args, **kw):
        if args and isinstance(args[0], str):           # (a named – persistent – profile: one for all windows)
            if args[0] not in shared:
                shared[args[0]] = orig(*args, **kw)
            return shared[args[0]]
        return orig(*args, **kw)
    profile._dbw_shared = True
    pq.QWebEngineProfile = profile


def _qt_no_sandbox_reason() -> str:
    """why Qt WebEngine (Chromium) can not use its sandbox here – '' when it can: as root; Ubuntu 23.10+ forbids the
    user namespaces it needs to programs without an AppArmor profile (an AppImage has none); a kernel without them"""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return "it runs as root"
    for path, bad, what in (("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", "1", "AppArmor forbids user namespaces"),
                            ("/proc/sys/kernel/unprivileged_userns_clone", "0", "the kernel forbids user namespaces")):
        try:
            with open(path, encoding="ascii") as f:
                if f.read().strip() == bad:
                    return what
        except OSError:
            continue
    return ""


def run_pywebview(app, httpd, url: str, gui: str | None, debug: bool, on_started=None) -> bool:
    """the windows of pywebview; False when no web view can be shown here (→ app mode)"""
    try:
        import webview
    except ImportError:
        log.info("pywebview is not installed")
        return False
    # (downloads: the page hands them to the program – desktop/save_download; ALLOW_DOWNLOADS also breaks every window
    #  after the first one with the Qt engine of pywebview 6.2)
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True   # (a link to the web: the browser of the user)
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = debug
    bundled = os.path.join(_base_dir(), "webview2")             # (a fixed version of WebView2 next to the program)
    if os.path.isdir(bundled):
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = bundled
    if gui is None and sys.platform.startswith("win"):
        gui = "edgechromium"                                     # (never the old Internet Explorer engine)
    if gui is None and sys.platform.startswith("linux") and getattr(sys, "frozen", False):
        gui = "qt"                    # (the built Linux program brings Qt WebEngine; it can not use the GTK of the system)
    why = _qt_no_sandbox_reason() if gui == "qt" or (gui is None and sys.platform.startswith("linux")) else ""
    if why:
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        if "--no-sandbox" not in flags:
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " --no-sandbox").strip()
            log.info("Qt WebEngine without the sandbox of Chromium: %s (the window shows only the pages of this program)", why)
    if gui == "qt" or (gui is None and sys.platform.startswith("linux")):
        _share_qt_profile()
    shell = PywebviewShell(app, url, webview)
    app.shell_kind, app.shell = "pywebview", shell
    shell.create_main()
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "static",
                        "icon.ico" if sys.platform.startswith("win") else "icon.png")
    try:
        webview.start(func=on_started, args=(shell, app) if on_started else None, gui=gui, debug=debug,
                      private_mode=False, storage_path=os.path.join(HOME, "webview"),
                      icon=icon if os.path.isfile(icon) else None)
    except Exception:  # noqa: BLE001 – no web view (e.g. WebView2 missing)
        log.exception("pywebview could not start")
        app.shell_kind, app.shell = "", None
        return False
    return True


# ------------------------------------------------------------------ app mode: Edge / Chrome without toolbars
def find_browser() -> str | None:
    """Edge, Chrome or Chromium of this computer"""
    cands = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if base:
                cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                          os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    elif sys.platform == "darwin":
        cands += ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            cands.append(p)
    env = os.environ.get("DBW_APPMODE_BROWSER")
    if env:
        cands.insert(0, env)
    return next((c for c in cands if c and os.path.isfile(c)), None)


def run_appmode(app, url: str, idle: float | None = None, extra_args=None) -> bool:
    """a window of Edge / Chrome without toolbars, with a profile of its own; returns when it is closed"""
    exe = find_browser()
    if not exe:
        log.error("no Edge / Chrome / Chromium for the app mode")
        return False
    app.shell_kind, app.shell = "appmode", None
    idle = idle if idle is not None else float(os.environ.get("DBW_APPMODE_IDLE") or 20)
    profile = os.path.join(HOME, "appmode-profile")
    args = [exe, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate", "--class=Datakrator"] + list(extra_args or [])
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        args.append("--no-sandbox")                     # (Chromium does not run as root with its sandbox)
    log.info("app mode: %s", exe)
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    app.last_seen = time.time()            # (the time to load the page – then its own requests)
    # its pages ask the server every few seconds: when the browser has ended and nothing asked for a while, the
    # window is closed (a browser may also hand the window to a copy of itself and end at once)
    while True:
        time.sleep(1.0)
        if p.poll() is not None and time.time() - app.last_seen > idle:
            break
        if app.quit_event.is_set():           # (an update is installed: the page said goodbye and closed its window)
            break
    return True


# ------------------------------------------------------------------ the program
def _start_on_own_port(start_server):
    """the same port as the last time: the data a page keeps (localStorage – settings of the export, the language of
    the guide …) belongs to its origin, and the port is part of it. Another one only when that one is taken."""
    try:
        with open(PORT_FILE, encoding="utf-8") as f:
            port = int(f.read().strip())
    except (OSError, ValueError):
        port = 0
    for p in ([port] if port else []) + [0]:
        try:
            app, httpd, url = start_server("127.0.0.1", p)
        except OSError:
            log.info("port %s is taken – another one (the data kept by the pages starts empty)", p)
            continue
        if httpd.server_address[1] != port:
            os.makedirs(HOME, exist_ok=True)
            with open(PORT_FILE, "w", encoding="utf-8") as f:
                f.write(str(httpd.server_address[1]))
        return app, httpd, url
    raise OSError("no port for the server")


def main(argv=None, on_started=None) -> int:
    # (a frozen program runs the system dialog of the browser version as itself: python -m … is not there)
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:2] == ["-m", "datakrator.web.nativedlg"]:
        from .web import nativedlg
        print(json.dumps(nativedlg.run_dialog(json.loads(argv[2]) if len(argv) > 2 else {})), flush=True)
        return 0
    ap = argparse.ArgumentParser(prog="datakrator", description="Datakrator – the program in a window of its own")
    ap.add_argument("--shell", choices=("auto", "pywebview", "appmode"), default=os.environ.get("DBW_SHELL", "auto"))
    ap.add_argument("--gui", default=os.environ.get("DBW_GUI") or None, help="pywebview: qt, gtk, edgechromium, cocoa")
    ap.add_argument("--debug", action="store_true", help="the developer tools of the web view, more in the log")
    ap.add_argument("--new-copy", action="store_true", help="start even when a copy runs already")
    ap.add_argument("--portable", action="store_true", help="the data in the folder data next to the program")
    ap.add_argument("--wait-pid", type=int, default=0, help="first wait until this program has ended (an update restarts)")
    ap.add_argument("--selftest", action="store_true", help="check the program (server, pages, drivers) and end – no window")
    ap.add_argument("--selftest-out", default="", help="the report of --selftest to this file (JSON)")
    ap.add_argument("--selftest-require", default="", help="--selftest: these Python modules must load (comma separated)")
    a = ap.parse_args(argv)
    try:
        if not setup_portable(force=a.portable):
            _set_home(default_home())                   # (~/.datakrator – the first time copied from ~/.dbworkbench)
    except OSError as e:
        _no_window_message(f"Datakrator (portable) can not write its data next to the program: {e}. "
                           "Copy the folder of the program to a place you can write to (a USB stick, Documents).")
        return 1
    _setup_logging(a.debug)
    if a.wait_pid:
        _wait_for_pid(a.wait_pid)
    if a.selftest:
        return selftest(a.selftest_out, [m.strip() for m in a.selftest_require.split(",") if m.strip()])
    if not a.new_copy and other_copy_raised():
        log.info("a copy runs already – its window comes to the front")
        return 0

    from .web.server import start_server
    app, httpd, url = _start_on_own_port(start_server)
    url = url.replace("localhost", "127.0.0.1")
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, name="dbw-server", daemon=True).start()
    _write_lock(port, app.token)
    log.info("Datakrator %s – server on 127.0.0.1:%s (%s)", __version__, port, a.shell)
    try:
        shown = False
        if a.shell in ("auto", "pywebview"):
            shown = run_pywebview(app, httpd, url, a.gui, a.debug, on_started)
        if not shown and a.shell in ("auto", "appmode"):
            shown = run_appmode(app, url)
        if not shown:
            _no_window_message()
            return 1
        return 0
    finally:
        _remove_lock()
        httpd.shutdown()
        for s in list(app.sessions.values()):
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass


def _pid_alive(pid: int) -> bool:
    if sys.platform.startswith("win"):
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259                                        # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_for_pid(pid: int, seconds: float = 60):
    """an update: the old copy ends first (its windows save themselves), then this one takes over its data"""
    t0 = time.time()
    while _pid_alive(pid) and time.time() - t0 < seconds:
        time.sleep(0.2)
    log.info("waited %.1f s for the old copy (%d) to end%s", time.time() - t0, pid, "" if not _pid_alive(pid) else " – it still runs")


def selftest(out: str = "", require=None) -> int:
    """--selftest: the built program checks itself without a window (the workflow runs it on Windows): the server
    answers, the pages and the scripts are there, the drivers load, the report of Help ▸ About can be made"""
    from .web.server import start_server
    rep = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "python": sys.version.split()[0],
           "platform": sys.platform, "data": HOME, "checks": []}

    def check(name, fn):
        try:
            detail = fn()
            rep["checks"].append({"name": name, "ok": True, "detail": detail})
        except Exception as e:  # noqa: BLE001
            rep["checks"].append({"name": name, "ok": False, "detail": f"{type(e).__name__}: {e}"})

    app, httpd, url = start_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def get(path):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as r:
            return r.status, r.read()
    try:
        def page():
            st, body = get("/")
            assert st == 200 and b"dbw-token" in body, "the page has no token"
            return f"{len(body)} bytes"
        check("page", page)
        for js in ("/static/js/app.js", "/static/js/util.js", "/static/js/export.js", "/static/app.css", "/static/docs/sl/index.html"):
            check(js, lambda js=js: f"{len(get(js)[1])} bytes")
        check("api info", lambda: _post(port, app.token, "info")["version"])
        check("api drivers", lambda: f"{len(_post(port, app.token, 'drivers'))} drivers")

        def about():
            r = _post(port, app.token, "app/about", timeout=20)
            return {c["name"]: c["status"] for c in r["components"]}
        check("about", about)

        def drv():
            import importlib
            bad, good = [], []
            for m in require or []:
                try:
                    importlib.import_module(m)
                    good.append(m)
                except Exception as e:  # noqa: BLE001 – (also a DLL that does not load)
                    bad.append(f"{m}: {e}")
            if bad:
                raise ImportError("; ".join(bad))
            return ", ".join(good) or "none required"
        check("python modules", drv)

        from .drivers import firebird as fbm
        if fbm.fb_kit():
            def fbkit():
                """the Firebird kit: a new database without a server (Engine13) and the files of DBW_SELFTEST_FDB
                (e.g. one made by Firebird 3 – Engine12) opened without a server"""
                import shutil
                import tempfile
                fbm.use_client_library("")
                if not fbm._KIT:
                    raise RuntimeError("the kit is not the client library in use")
                from firebird.driver import connect, create_database
                tmp = tempfile.mkdtemp(prefix="dbw-selftest-")
                try:
                    p = os.path.join(tmp, "selftest.fdb")
                    create_database(p, user="SYSDBA").close()
                    got = {"new file": fbm.ods_label(fbm.read_ods(p))}
                    for f in filter(None, os.environ.get("DBW_SELFTEST_FDB", "").split(os.pathsep)):
                        with connect(f, user="SYSDBA") as c:
                            got[os.path.basename(f)] = fbm.ods_label(f"{c.info.ods_version}.{c.info.ods_minor_version}")
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                return got
            check("firebird kit", fbkit)

        if os.environ.get("DBW_SELFTEST_UPGRADE"):
            def upgrade():
                """Tools ▸ Upgrade a Firebird database file on the files of DBW_SELFTEST_UPGRADE (made by old Firebirds)"""
                import shutil
                import tempfile
                from .core import dbtools as T
                from .core import fbupgrade as U
                tmp = tempfile.mkdtemp(prefix="dbw-selftest-up-")
                got = {}
                try:
                    for f in filter(None, os.environ["DBW_SELFTEST_UPGRADE"].split(os.pathsep)):
                        r = U.run(T.Progress("selftest"), f, os.path.join(tmp, "up-" + os.path.basename(f)),
                                  "SYSDBA", os.environ.get("DBW_SELFTEST_FB_PASSWORD", ""))
                        got[os.path.basename(f)] = f"{r['from']} → {r['label']}"
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                return got
            check("firebird upgrade", upgrade)
    finally:
        httpd.shutdown()
    rep["ok"] = all(c["ok"] for c in rep["checks"])
    text = json.dumps(rep, indent=2, ensure_ascii=False)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    if sys.stdout is not None:
        try:
            print(text, flush=True)
        except OSError:
            pass
    log.info("selftest: %s", "OK" if rep["ok"] else "FAILED")
    return 0 if rep["ok"] else 2


def _no_window_message(msg: str = ""):
    msg = msg or ("Datakrator could not open its window: neither the web view of the system (WebView2 on Windows) nor "
                  "Edge / Chrome was found. Install the Microsoft Edge WebView2 Runtime (or Edge / Chrome) and start it again.")
    log.error(msg)
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "Datakrator", 0x10)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    sys.exit(main())
