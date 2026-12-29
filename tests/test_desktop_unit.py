"""1.57: the portable program, Help ▸ About, Help ▸ Check for updates, the window of the app mode to the front,
the portable ZIP – without a window and without the internet (a GitHub of our own on 127.0.0.1)."""
import hashlib
import importlib
import json
import os
import stat
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from datakrator import __version__, desktop
from datakrator.core import config
from datakrator.web import about, updates

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ------------------------------------------------------------------ the portable program
@pytest.fixture
def clean_env(monkeypatch):
    for k in ("DBW_HOME", "DBW_PORTABLE", "DBW_NO_KEYRING"):
        monkeypatch.delenv(k, raising=False)
    home0 = desktop.HOME
    saved = {k: v for k, v in vars(config).items() if k.isupper() or k == "keyring"}   # (other tests set them by hand)
    yield monkeypatch
    for k in ("DBW_HOME", "DBW_PORTABLE", "DBW_NO_KEYRING"):
        os.environ.pop(k, None)
    importlib.reload(config)
    for k, v in saved.items():
        setattr(config, k, v)
    desktop._set_home(home0)


def test_not_portable_without_the_file(tmp_path, clean_env):
    assert desktop.setup_portable(str(tmp_path)) is None
    assert "DBW_HOME" not in os.environ
    importlib.reload(config)                          # (other tests may have set CONFIG_DIR by hand)
    assert config.CONFIG_DIR == os.path.join(os.path.expanduser("~"), ".datakrator")


def test_portable_with_the_file(tmp_path, clean_env):
    (tmp_path / "portable.txt").write_text("Datakrator – portable\n")
    home = desktop.setup_portable(str(tmp_path))
    assert home == str(tmp_path / "data") and os.path.isdir(home)
    assert os.environ["DBW_HOME"] == home and os.environ["DBW_PORTABLE"] == "1"
    assert config.CONFIG_DIR == home and config.CONN_FILE == os.path.join(home, "connections.json")
    assert config.keyring is None                       # (no passwords in the safe of this computer)
    assert desktop.LOCK_FILE == os.path.join(home, "desktop.json") and desktop.PORT_FILE == os.path.join(home, "desktop-port")
    assert desktop.LOG_DIR == os.path.join(home, "logs")
    assert about.program_info()["kind"] == "portable" and about.program_info()["paths"]["data"] == home
    assert updates.kind() == "portable"


def test_portable_other_folder(tmp_path, clean_env):
    (tmp_path / "portable.txt").write_text("text\ndata=../podatki\n")
    home = desktop.setup_portable(str(tmp_path / "."))
    assert home == os.path.normpath(str(tmp_path / ".." / "podatki"))


@pytest.mark.skipif(sys.platform.startswith("win") or os.geteuid() == 0, reason="root writes everywhere")
def test_portable_read_only(tmp_path, clean_env):
    (tmp_path / "portable.txt").write_text("x")
    tmp_path.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(OSError):
            desktop.setup_portable(str(tmp_path))
    finally:
        tmp_path.chmod(0o755)


def test_make_portable_zip(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tools", "packaging"))
    try:
        import make_portable
    finally:
        sys.path.pop(0)
    src = tmp_path / "Datakrator"
    (src / "_internal").mkdir(parents=True)
    (src / "Datakrator.exe").write_bytes(b"MZ")
    (src / "_internal" / "x.dll").write_bytes(b"dll")
    (src / "data").mkdir()
    (src / "data" / "connections.json").write_text("[]")        # (data of a test run: not packed)
    out = tmp_path / "out" / "Datakrator-9.9.9-portable.zip"
    make_portable.build(str(src), str(out))
    names = zipfile.ZipFile(out).namelist()
    assert sorted(names) == ["Datakrator/Datakrator.exe", "Datakrator/_internal/x.dll", "Datakrator/portable.txt"]
    assert "data=data" in zipfile.ZipFile(out).read("Datakrator/portable.txt").decode()
    sums = (tmp_path / "out" / "SHA256SUMS-portable.txt").read_text()
    assert sums.split() == [hashlib.sha256(out.read_bytes()).hexdigest(), out.name]


# ------------------------------------------------------------------ Help ▸ About
def test_about_report():
    r = about.report()
    assert r["version"] == __version__ and r["paths"]["data"] == config.CONFIG_DIR
    names = {c["name"]: c for c in r["components"]}
    assert "Firebird / InterBase" in names and "Firebird client library (fbclient)" in names
    for c in r["components"]:
        assert c["status"] in ("ok", "missing")
        if c["status"] == "missing" and c["group"] == "Python":
            assert c["detail"].startswith("pip install ")
    fb = names["Firebird client library (fbclient)"]
    assert fb["status"] == "ok" or fb["link"] == about.LINKS["firebird"]
    t = about.as_text(r)
    assert t.startswith(f"Datakrator {__version__}") and "Data: " in t


def test_about_missing_links(monkeypatch):
    monkeypatch.setattr(about.sys, "platform", "win32")
    monkeypatch.setattr(about, "odbc_drivers", lambda: ["SQL Server"])
    monkeypatch.setattr(about, "webview2", lambda: {"status": "missing", "detail": "x", "link": about.LINKS["webview2"]})
    monkeypatch.setattr(about, "fbclient", lambda: {"status": "missing", "detail": "no", "link": about.LINKS["firebird"]})
    names = {c["name"]: c for c in about.report()["components"]}
    assert names["ODBC driver for SQL Server"]["status"] == "ok"          # (the old driver of Windows counts)
    acc = names["ODBC driver for MS Access"]
    assert acc["status"] == "missing" and acc["link"] == about.LINKS["access"]
    assert names["Microsoft Edge WebView2 (the window)"]["link"].startswith("https://developer.microsoft.com/")
    assert names["Firebird client library (fbclient)"]["link"] == "https://firebirdsql.org/download"


# ------------------------------------------------------------------ updates: a GitHub of our own
class FakeGitHub:
    def __init__(self, tag="v99.0.0", payload=b"MZ-installer" * 1000, bad_sum=False, assets=True):
        self.payload, self.calls = payload, []
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                gh.calls.append((self.path, self.headers.get("User-Agent")))
                if self.path == "/latest":
                    base = f"http://127.0.0.1:{gh.port}"
                    rel = {"tag_name": tag, "html_url": base + "/page", "body": "- new things", "published_at": "2027-01-01T00:00:00Z",
                           "assets": [] if not assets else [
                               {"name": "Datakrator-99.0.0-portable.zip", "browser_download_url": base + "/zip", "size": 3},
                               {"name": "Datakrator-Setup-99.0.0.exe", "browser_download_url": base + "/setup", "size": len(gh.payload)},
                               {"name": "SHA256SUMS.txt", "browser_download_url": base + "/sums", "size": 100}]}
                    body = json.dumps(rel).encode()
                elif self.path == "/setup":
                    body = gh.payload
                elif self.path == "/zip":
                    body = b"PK!"
                elif self.path == "/sums":
                    d = hashlib.sha256(b"other" if bad_sum else gh.payload).hexdigest()
                    body = f"{d}  Datakrator-Setup-99.0.0.exe\n{hashlib.sha256(b'PK!').hexdigest()} *Datakrator-99.0.0-portable.zip\n".encode()
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def gh(monkeypatch, tmp_path):
    made = []

    def make(**kw):
        g = FakeGitHub(**kw)
        made.append(g)
        monkeypatch.setenv("DBW_UPDATE_URL", f"http://127.0.0.1:{g.port}/latest")
        monkeypatch.setenv("DBW_UPDATE_PLATFORM", "win32")
        return g
    monkeypatch.setattr(config, "CONFIG_DIR", str(tmp_path / "home"))
    yield make
    for g in made:
        g.close()


def test_versions():
    assert updates.vtuple("v1.57.0") > updates.vtuple("1.56.9")
    assert updates.vtuple("1.57.10") > updates.vtuple("1.57.9")
    assert updates.vtuple("1.58.0") > updates.vtuple("1.58.0-rc1") > updates.vtuple("1.57.0")
    assert updates.vtuple("1.57") < updates.vtuple("1.57.0") or updates.vtuple("1.57") != updates.vtuple("1.58")


def test_no_repository(monkeypatch):
    monkeypatch.delenv("DBW_UPDATE_URL", raising=False)
    monkeypatch.delenv("DBW_UPDATE_REPO", raising=False)
    monkeypatch.setattr(updates, "UPDATE_REPO", "")
    with pytest.raises(updates.UpdateError, match="Settings"):
        updates.check("")
    with pytest.raises(updates.UpdateError):
        updates.check("not a repo; rm -rf")
    assert updates._url("me/db-workbench") == "https://api.github.com/repos/me/db-workbench/releases/latest"


def test_check_newer(gh):
    g = gh()
    r = updates.check("me/x")
    assert r["newer"] and r["latest"] == "99.0.0" and r["current"] == __version__
    assert r["kind"] == "source" and r["asset"]["name"] == "Datakrator-Setup-99.0.0.exe"
    assert r["notes"] == "- new things" and r["page"].endswith("/page") and r["sums"].endswith("/sums")
    assert g.calls[0][1].startswith("Datakrator/")
    gh(tag="v1.0.0")
    assert updates.check("me/x")["newer"] is False


def test_portable_gets_the_zip(gh, monkeypatch):
    gh()
    monkeypatch.setenv("DBW_PORTABLE", "1")
    r = updates.check("")
    assert r["asset"]["name"] == "Datakrator-99.0.0-portable.zip" and r["kind"] == "portable"


NO_SH = pytest.mark.skipif(sys.platform.startswith("win"), reason="the recorder is a shell script")


@NO_SH
def test_download_and_install(gh, monkeypatch, tmp_path):
    g = gh()
    rec = tmp_path / "ran.txt"
    script = tmp_path / "rec.sh"
    script.write_text(f'#!/bin/sh\necho "$@" > {rec}\n')
    script.chmod(0o755)
    monkeypatch.setenv("DBW_UPDATE_RUN", str(script))
    info = updates.check("")
    assert info["can_install"]
    path = updates.download(info)
    assert path == os.path.join(config.CONFIG_DIR, "updates", "Datakrator-Setup-99.0.0.exe")
    assert open(path, "rb").read() == g.payload and not os.path.exists(path + ".part")
    args = updates.run_installer(path)
    assert args[1:] == ["/SILENT", "/SUPPRESSMSGBOXES", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS", "/NORESTART"]
    for _ in range(50):
        if rec.exists():
            break
        threading.Event().wait(0.1)
    assert rec.read_text().split()[0] == path


def test_download_wrong_checksum(gh):
    gh(bad_sum=True)
    info = updates.check("")
    with pytest.raises(updates.UpdateError, match="SHA-256"):
        updates.download(info)
    assert not os.listdir(os.path.join(config.CONFIG_DIR, "updates"))


def test_strange_asset_name():
    with pytest.raises(updates.UpdateError):
        updates._safe_name("..\\..\\evil.exe")
    with pytest.raises(updates.UpdateError):
        updates._safe_name("a b.exe")
    for bad in ("../evil.exe", "dir/Datakrator.exe", "dir\\Datakrator.exe", "C:evil.exe", ".hidden", ""):
        with pytest.raises(updates.UpdateError):          # (a folder in the name – on every system the same)
            updates._safe_name(bad)
    assert updates._safe_name("Datakrator-Setup-1.57.0.exe") == "Datakrator-Setup-1.57.0.exe"


@NO_SH
def test_api(gh, monkeypatch, tmp_path):
    from datakrator.web.server import App, ApiError
    app = App()
    r = app.api_app_about({})
    assert r["version"] == __version__ and "text" in r and isinstance(r["components"], list)
    gh(assets=False)
    assert app.api_app_check_update({})["asset"] is None
    with pytest.raises(ApiError, match="no file"):
        app.api_app_update_install({})
    gh(tag="v0.1")
    with pytest.raises(ApiError, match="newest"):
        app.api_app_update_install({})
    gh()
    monkeypatch.delenv("DBW_UPDATE_RUN", raising=False)
    monkeypatch.setattr(updates.sys, "platform", "linux")
    r = app.api_app_update_install({})          # (not Windows, not installed: the file only, offered to open)
    assert r["started"] is False and os.path.abspath(r["path"]) in app._saved_files
    rec = tmp_path / "ran2.txt"
    script = tmp_path / "rec2.sh"
    script.write_text(f'#!/bin/sh\necho "$@" > {rec}\n')
    script.chmod(0o755)
    monkeypatch.setenv("DBW_UPDATE_RUN", str(script))
    r = app.api_app_update_install({})
    assert r["started"] is True
    assert app.quit_event.wait(5)                  # (the program ends for the installer)


# ------------------------------------------------------------------ app mode: the window to the front
def test_win_raise_finds_the_main_window():
    import ctypes

    class U:
        def __init__(self):
            self.wins = {1: ("Chrome_WidgetWin_1", "Google – News"), 2: ("Notepad", "Datakrator"),
                         3: ("Chrome_WidgetWin_1", "Firma – Datakrator"), 4: ("Chrome_WidgetWin_1", "Datakrator")}
            self.done = []

        def IsWindowVisible(self, h):
            return True

        def GetClassNameW(self, h, buf, n):
            buf.value = self.wins[h][0]

        def GetWindowTextLengthW(self, h):
            return len(self.wins[h][1])

        def GetWindowTextW(self, h, buf, n):
            buf.value = self.wins[h][1]

        def EnumWindows(self, proc, lp):
            for h in self.wins:
                if not proc(h, 0):
                    break

        def IsIconic(self, h):
            return True

        def ShowWindow(self, h, cmd):
            self.done.append(("show", h, cmd))

        def AllowSetForegroundWindow(self, pid):
            self.done.append(("allow", pid))

        def SetForegroundWindow(self, h):
            self.done.append(("front", h))

        def BringWindowToTop(self, h):
            self.done.append(("top", h))
    u = U()
    assert ctypes is not None
    assert desktop._win_raise(u) == "Firma – Datakrator"
    assert ("show", 3, 9) in u.done and ("front", 3) in u.done
    u.wins = {1: ("Chrome_WidgetWin_1", "Something else")}
    assert desktop._win_raise(u) is None


@pytest.mark.skipif(sys.platform.startswith("win"), reason="X11")
def test_x11_raise(tmp_path, monkeypatch):
    rec = tmp_path / "wm.txt"
    tool = tmp_path / "wmctrl"
    tool.write_text(f'#!/bin/sh\necho "$@" > {rec}\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert desktop._x11_raise() == "wmctrl"
    assert rec.read_text().strip() == "-a Datakrator"


def test_second_start_raises_appmode(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop, "_post", lambda port, tok, api, body=None, timeout=3.0: {"ok": True, "shell": "appmode"})
    monkeypatch.setattr(desktop, "raise_appmode_window", lambda: calls.append(1) or "x")
    monkeypatch.setattr(desktop, "open", lambda *a, **k: __import__("io").StringIO('{"port": 1, "token": "t"}'), raising=False)
    assert desktop.other_copy_raised() is True and calls == [1]
    monkeypatch.setattr(desktop, "_post", lambda *a, **k: {"ok": True, "shell": "pywebview"})
    assert desktop.other_copy_raised() is True and calls == [1]        # (pywebview raises its own window)


def test_check_without_a_place_is_not_a_failed_request(monkeypatch):
    """the quiet check at the start: no GitHub to ask is an answer (200 with error), not a failed request (the console
    of the page would show it)"""
    import urllib.request as ur
    from datakrator.web.server import start_server
    monkeypatch.delenv("DBW_UPDATE_URL", raising=False)
    monkeypatch.delenv("DBW_UPDATE_REPO", raising=False)
    monkeypatch.setattr(updates, "UPDATE_REPO", "")
    app, httpd, url = start_server("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        req = ur.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/app/check_update", data=b"{}",
                         headers={"X-DBW-Token": app.token, "Content-Type": "application/json"})
        with ur.urlopen(req, timeout=10) as r:
            assert r.status == 200
            d = json.load(r)
        assert d["unavailable"] is True and "Settings" in d["error"]
    finally:
        httpd.shutdown()


def test_the_file_for_each_system():
    rel = [{"name": n} for n in ("Datakrator-Setup-1.58.0.exe", "Datakrator-1.58.0-portable.zip", "Datakrator-1.58.0-x86_64.AppImage",
                                 "Datakrator-1.58.0-linux-x86_64.tar.gz", "Datakrator-1.58.0-macos-arm64.dmg", "SHA256SUMS.txt")]
    pick = lambda k, p, m="x86_64": (updates.pick_asset(rel, k, p, m) or {}).get("name")  # noqa: E731
    assert pick("installed", "win32", "AMD64") == "Datakrator-Setup-1.58.0.exe"
    assert pick("portable", "win32", "AMD64") == "Datakrator-1.58.0-portable.zip"
    assert pick("installed", "linux") == "Datakrator-1.58.0-x86_64.AppImage"
    assert pick("installed", "linux", "aarch64") is None                  # (no build for ARM Linux)
    assert pick("installed", "darwin", "arm64") == "Datakrator-1.58.0-macos-arm64.dmg"
    assert pick("installed", "darwin", "x86_64") is None                  # (an Intel Mac: the release page)
    assert updates.pick_asset([{"name": "Datakrator-1.58.0-linux-x86_64.tar.gz"}], "installed", "linux", "x86_64")["name"].endswith(".tar.gz")


# ------------------------------------------------------------------ 1.59: the AppImage replaces itself
class FakeAppImageRelease:
    def __init__(self, payload=b"\x7fELF new AppImage " * 500, bad_sum=False):
        rel = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                base = f"http://127.0.0.1:{rel.port}"
                if self.path == "/latest":
                    body = json.dumps({"tag_name": "v99.1.0", "html_url": base, "body": "new", "assets": [
                        {"name": "Datakrator-99.1.0-x86_64.AppImage", "browser_download_url": base + "/ai", "size": len(payload)},
                        {"name": "Datakrator-Setup-99.1.0.exe", "browser_download_url": base + "/exe", "size": 3},
                        {"name": "SHA256SUMS.txt", "browser_download_url": base + "/sums", "size": 80}]}).encode()
                elif self.path == "/ai":
                    body = payload
                elif self.path == "/sums":
                    d = hashlib.sha256(b"x" if bad_sum else payload).hexdigest()
                    body = f"{d}  Datakrator-99.1.0-x86_64.AppImage\n".encode()
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.payload = payload
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def appimage(tmp_path, monkeypatch):
    made = []

    def make(**kw):
        rel = FakeAppImageRelease(**kw)
        made.append(rel)
        old = tmp_path / "apps" / "Datakrator-1.58.0-x86_64.AppImage"
        old.parent.mkdir(exist_ok=True)
        old.write_bytes(b"old AppImage")
        old.chmod(0o755)
        monkeypatch.setenv("APPIMAGE", str(old))
        monkeypatch.setenv("DBW_UPDATE_URL", f"http://127.0.0.1:{rel.port}/latest")
        monkeypatch.setenv("DBW_UPDATE_PLATFORM", "linux")
        monkeypatch.setattr(config, "CONFIG_DIR", str(tmp_path / "home"))
        rec = tmp_path / "restart.txt"
        script = tmp_path / "rec.sh"
        script.write_text(f'#!/bin/sh\necho "$@" > {rec}\n')
        script.chmod(0o755)
        monkeypatch.setenv("DBW_UPDATE_RUN", str(script))
        return rel, old, rec
    yield make
    for r in made:
        r.httpd.shutdown()


@NO_SH
def test_appimage_replaces_itself(appimage):
    from datakrator.web.server import App
    rel, old, rec = appimage()
    info = updates.check("")
    assert info["kind"] == "appimage" and info["asset"]["name"].endswith(".AppImage") and info["can_install"] is True
    app = App()
    r = app.api_app_update_install({})
    assert r == {"path": str(old), "started": True, "restart": True}
    assert old.read_bytes() == rel.payload and os.access(old, os.X_OK)            # (the same name, the new content)
    assert [p.name for p in old.parent.iterdir()] == [old.name]                     # (nothing left next to it)
    for _ in range(50):
        if rec.exists():
            break
        threading.Event().wait(0.1)
    assert rec.read_text().split() == [str(old), "--wait-pid", str(os.getpid())]
    assert app.quit_event.wait(5)


@NO_SH
def test_appimage_wrong_checksum_keeps_the_old_one(appimage):
    from datakrator.web.server import ApiError, App
    rel, old, rec = appimage(bad_sum=True)
    with pytest.raises(ApiError, match="SHA-256"):
        App().api_app_update_install({})
    assert old.read_bytes() == b"old AppImage" and [p.name for p in old.parent.iterdir()] == [old.name]
    assert not rec.exists()


def test_qt_sandbox_reason(monkeypatch, tmp_path):
    import builtins
    real_open = builtins.open
    files = {}

    def fake_open(path, *a, **k):
        if str(path) in files:
            import io
            return io.StringIO(files[str(path)])
        if str(path).startswith("/proc/sys/kernel/"):
            raise FileNotFoundError(path)
        return real_open(path, *a, **k)
    monkeypatch.setattr(builtins, "open", fake_open)
    monkeypatch.setattr(desktop.os, "geteuid", lambda: 1000, raising=False)
    assert desktop._qt_no_sandbox_reason() == ""
    files["/proc/sys/kernel/apparmor_restrict_unprivileged_userns"] = "1\n"
    assert desktop._qt_no_sandbox_reason() == "AppArmor forbids user namespaces"
    files["/proc/sys/kernel/apparmor_restrict_unprivileged_userns"] = "0\n"
    files["/proc/sys/kernel/unprivileged_userns_clone"] = "0"
    assert desktop._qt_no_sandbox_reason() == "the kernel forbids user namespaces"
    monkeypatch.setattr(desktop.os, "geteuid", lambda: 0, raising=False)
    assert desktop._qt_no_sandbox_reason() == "it runs as root"


@NO_SH
def test_wait_for_the_old_copy():
    import subprocess
    import time
    p = subprocess.Popen(["sleep", "1"])
    t0 = time.time()
    assert desktop._pid_alive(p.pid)
    threading.Thread(target=p.wait, daemon=True).start()          # (reaped: else a zombie counts as alive)
    desktop._wait_for_pid(p.pid, seconds=10)
    assert 0.8 < time.time() - t0 < 5 and not desktop._pid_alive(p.pid)
