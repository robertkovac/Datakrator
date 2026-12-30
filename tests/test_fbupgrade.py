"""Tools ▸ Upgrade a Firebird database file: the plan (who backs up, who restores) and real upgrades.

Unit part (always): the plan with made-up tools, the hint of the connection dialog (firebird/ods).
Live part (when the Firebird of the tests is there: 2.5 in /opt/fb25, 5 in /opt/fb5, the server of Firebird 3 on 3050
and its gbak): files of Firebird 2.5 and 3 upgraded to ODS 13.1, their data read back with Firebird 5."""
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile

import pytest

from datakrator.core import dbtools as T
from datakrator.core import fbupgrade as U
from fbfiles import open_to_all


def _file(path, major, minor):
    b = bytearray(1024)
    b[0] = 1
    struct.pack_into("<H", b, 16, 8192)
    struct.pack_into("<H", b, 18, major | 0x8000)
    struct.pack_into("<H", b, 64 if major >= 12 else 62, minor)
    with open(path, "wb") as f:
        f.write(bytes(b))
    return str(path)


KIT = {"name": "Firebird kit of the program", "root": "/kit", "gbak": "/kit/gbak", "version": "WI-V5.0.4.1812", "major": 5,
       "ods": ["12.0", "13.0", "13.1"], "source": "kit"}
FB25 = {"name": "Firebird 2.5 of the kit", "root": "/kit/fb25", "gbak": "/kit/fb25/gbak", "version": "WI-V2.5.9.27139", "major": 2,
        "ods": U.ODS_OF[2], "source": "kit"}
FB3 = {"name": "Firebird 3.0", "root": None, "gbak": "/usr/bin/gbak", "version": "LI-V3.0.11", "major": 3, "ods": ["12.0"], "source": "installed"}
FB4 = {"name": "Firebird 4.0", "root": "/opt/fb4", "gbak": "/opt/fb4/bin/gbak", "version": "LI-V4.0.5", "major": 4, "ods": ["13.0"], "source": "installed"}


def test_plan_with_the_kit(tmp_path):
    p = U.plan(_file(tmp_path / "a.fdb", 12, 0), [FB3, KIT, FB25])
    assert p["made_by"] == "ODS 12.0 (Firebird 3)" and p["target"] == "13.1" and p["target_label"] == "ODS 13.1 (Firebird 5)"
    assert p["backup"]["name"] == "Firebird kit of the program" and p["restore"]["name"] == "Firebird kit of the program"
    p = U.plan(_file(tmp_path / "b.fdb", 11, 2), [FB3, KIT, FB25])
    assert p["made_by"] == "ODS 11.2 (Firebird 2.5)" and p["backup"]["name"] == "Firebird 2.5 of the kit"
    assert p["restore"]["name"] == "Firebird kit of the program"
    p = U.plan(_file(tmp_path / "c.fdb", 10, 1), [KIT, FB25])
    assert p["made_by"] == "ODS 10.1 (Firebird 1.5)" and p["backup"]["name"] == "Firebird 2.5 of the kit"


def test_plan_without_the_kit(tmp_path):
    p = U.plan(_file(tmp_path / "a.fdb", 12, 0), [FB3, FB4])
    assert p["backup"]["gbak"] == "/usr/bin/gbak" and p["restore"]["gbak"] == "/opt/fb4/bin/gbak" and p["target"] == "13.0"
    with pytest.raises(U.UpgradeError, match="Firebird 2.5 is needed"):
        U.plan(_file(tmp_path / "b.fdb", 11, 2), [FB3, FB4])
    with pytest.raises(U.UpgradeError, match="nothing to upgrade"):
        U.plan(_file(tmp_path / "c.fdb", 13, 1), [KIT])
    with pytest.raises(U.UpgradeError, match="nothing to upgrade"):
        U.plan(_file(tmp_path / "d.fdb", 13, 0), [FB3, FB4])
    with pytest.raises(U.UpgradeError, match="No Firebird with gbak"):
        U.plan(_file(tmp_path / "e.fdb", 12, 0), [])
    (tmp_path / "x.txt").write_text("not a database")
    with pytest.raises(U.UpgradeError, match="not a Firebird database"):
        U.plan(str(tmp_path / "x.txt"), [KIT])


def test_default_target(tmp_path):
    src = _file(tmp_path / "firma.fdb", 12, 0)
    assert U.default_target(src, "13.1") == str(tmp_path / "firma_fb5.fdb")
    (tmp_path / "firma_fb5.fdb").write_bytes(b"x")
    assert U.default_target(src, "13.1") == str(tmp_path / "firma_fb5_2.fdb")
    assert U.default_target(_file(tmp_path / "old.gdb", 10, 1), "13.0") == str(tmp_path / "old_fb4.gdb")


def test_run_refuses_same_or_existing(tmp_path):
    src = _file(tmp_path / "a.fdb", 12, 0)
    with pytest.raises(U.UpgradeError, match="another file"):
        U.run(T.Progress("x"), src, src)
    (tmp_path / "b.fdb").write_bytes(b"x")
    with pytest.raises(U.UpgradeError, match="exists already"):
        U.run(T.Progress("x"), src, str(tmp_path / "b.fdb"))


def test_api_ods_hint(tmp_path, monkeypatch):
    from datakrator.web.server import App
    app = App()
    monkeypatch.setattr(U, "find_tools", lambda: [FB3, KIT, FB25])
    from datakrator.drivers import firebird as fbm
    monkeypatch.setattr(fbm, "fb_kit", lambda: {"root": "/kit", "lib": "/kit/fbclient.dll", "ods": ["12.0", "13.0", "13.1"]})
    monkeypatch.setattr(fbm, "_CLIENT", None)
    r = app.api_firebird_ods({"path": _file(tmp_path / "a.fdb", 12, 0), "host": "", "embedded": True})
    assert r["label"] == "ODS 12.0 (Firebird 3)" and r["engine"] == "the Firebird kit of the program" and r["opens"] is True
    assert r["upgrade"] == {"target": "13.1", "label": "ODS 13.1 (Firebird 5)"}
    r = app.api_firebird_ods({"path": _file(tmp_path / "b.fdb", 11, 2), "host": "srv", "embedded": False})
    assert r["remote"] is True and "engine" not in r and r["upgrade"]["target"] == "13.1"
    assert app.api_firebird_ods({"path": str(tmp_path / "none.fdb")}) == {"ods": None}
    r = app.api_firebird_upgrade_plan({"src": _file(tmp_path / "c.fdb", 13, 0)})
    assert r["dst"].endswith("c_fb5.fdb") and [t["name"] for t in r["tools"]] == [FB3["name"], KIT["name"], FB25["name"]]
    assert "error" in app.api_firebird_upgrade_plan({"src": _file(tmp_path / "d.fdb", 13, 1)})


# ------------------------------------------------------------------ live
def _port(p):
    try:
        socket.create_connection(("127.0.0.1", p), 1).close()
        return True
    except OSError:
        return False


FB25_ROOT, FB5_ROOT = "/opt/fb25", "/opt/fb5"
LIVE = (sys.platform.startswith("linux") and os.path.isfile(f"{FB25_ROOT}/bin/gbak") and os.path.isfile(f"{FB5_ROOT}/bin/gbak")
        and shutil.which("gbak") and _port(3050))
live = pytest.mark.skipif(not LIVE, reason="needs Firebird 2.5 in /opt/fb25, 5 in /opt/fb5 and the Firebird 3 server")


def _env(root):
    # the environment of the program (core.fbupgrade): with its own lock folder when /tmp/firebird belongs to the
    # server – as an ordinary user (GitHub Actions) the embedded Firebird 2.5 can not use that one
    return U._env(root)


@pytest.fixture(scope="module")
def olds():
    d = tempfile.mkdtemp(prefix="dbw_up_", dir="/tmp")
    os.chmod(d, 0o777)
    f25 = f"{d}/old25.fdb"
    sql = (f"CREATE DATABASE '{f25}' USER 'SYSDBA' PASSWORD 'masterkey' DEFAULT CHARACTER SET UTF8;\n"
           "CREATE TABLE KUPCI (ID INTEGER NOT NULL PRIMARY KEY, IME VARCHAR(40));\n"
           "INSERT INTO KUPCI VALUES (1, 'Žiga Čuk');\nINSERT INTO KUPCI VALUES (2, 'Špela');\nCOMMIT;\n")
    with open(f"{d}/make25.sql", "w", encoding="utf-8") as f:        # (isql of 2.5: a script file, not the input)
        f.write(sql)
    r = subprocess.run([f"{FB25_ROOT}/bin/isql", "-q", "-i", f"{d}/make25.sql"], text=True, capture_output=True,
                       env=dict(_env(FB25_ROOT), TERM="dumb"), timeout=60)
    assert r.returncode == 0 and os.path.isfile(f25), r.stdout + r.stderr
    f3 = f"{d}/old3.fdb"
    code = ("from firebird.driver import create_database\n"
            f"with create_database('inet://127.0.0.1:3050/{f3}', user='SYSDBA', password='masterkey', charset='UTF8') as c:\n"
            "    cur = c.cursor(); cur.execute('CREATE TABLE ARTIKLI (ID INTEGER, NAZIV VARCHAR(30))'); c.commit()\n"
            "    cur.execute(\"INSERT INTO ARTIKLI VALUES (7, 'Kolo')\"); c.commit()\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd="/tmp", timeout=60)
    assert r.returncode == 0, r.stderr
    open_to_all(f3)                                 # (made by the Firebird 3 server: its user owns it)
    yield {"25": f25, "3": f3, "dir": d}
    shutil.rmtree(d, ignore_errors=True)


def _read(path, sql):
    r = subprocess.run([f"{FB5_ROOT}/bin/isql", "-q", "-user", "SYSDBA", path], input=sql, text=True, capture_output=True,
                       env=_env(FB5_ROOT), timeout=60)
    return r.stdout + r.stderr


@live
def test_upgrade_firebird_25_and_3(olds, monkeypatch):
    from datakrator.drivers import firebird as fbm
    monkeypatch.setattr(fbm, "fb_kit", lambda: None)
    monkeypatch.setenv("DBW_FB_TOOLS", os.pathsep.join([FB25_ROOT, FB5_ROOT]))
    tools = {t["name"]: t for t in U.find_tools()}
    assert any(t["major"] == 2 for t in tools.values()) and any(t["major"] == 5 for t in tools.values())
    # Firebird 2.5 → 5 (on Linux the embedded Firebird 2.5 checks the password in its security2.fdb)
    p = T.Progress("x")
    dst = U.default_target(olds["25"], "13.1")
    r = U.run(p, olds["25"], dst, "SYSDBA", "masterkey")
    assert r["ods"] == "13.1" and r["from"] == "ODS 11.2 (Firebird 2.5)" and fbm.read_ods(dst) == "13.1"
    assert fbm.read_ods(olds["25"]) == "11.2"                      # (the old file stays as it is)
    out = _read(dst, "SELECT LIST(IME, '|') FROM KUPCI;")
    assert "Žiga Čuk|Špela" in out, out
    assert [i["state"] for i in p.snapshot()["items"]] == ["ok", "ok"]
    assert not os.path.exists(dst + ".fbk.part")
    # Firebird 3 → 5: the backup with the Firebird 3 of this computer, the restore with Firebird 5
    p = T.Progress("y")
    dst3 = U.default_target(olds["3"], "13.1")
    r = U.run(p, olds["3"], dst3)
    assert r["ods"] == "13.1" and "Kolo" in _read(dst3, "SELECT NAZIV FROM ARTIKLI;")
    log = " ".join(x[2] for x in p.log_lines)
    assert "Backup: Firebird 3.0" in log and "restore: Firebird 5.0" in log


@live
def test_upgrade_error_and_cancel(olds, monkeypatch):
    from datakrator.drivers import firebird as fbm
    monkeypatch.setattr(fbm, "fb_kit", lambda: None)
    monkeypatch.setenv("DBW_FB_TOOLS", os.pathsep.join([FB25_ROOT, FB5_ROOT]))
    dst = os.path.join(olds["dir"], "wrong_pw.fdb")
    with pytest.raises(U.UpgradeError, match="Backup failed"):
        U.run(T.Progress("z"), olds["25"], dst, "SYSDBA", "not-this-one")
    assert not os.path.exists(dst) and not os.path.exists(dst + ".fbk.part")
    p = T.Progress("c")
    p.cancelled = True
    with pytest.raises(T.Cancelled):
        U.run(p, olds["3"], os.path.join(olds["dir"], "cancelled.fdb"))
    assert not os.path.exists(os.path.join(olds["dir"], "cancelled.fdb"))


def test_own_lock_folder_when_the_default_is_not_writable(tmp_path, monkeypatch):
    """the lock folder of Firebird made by a server or a service (Windows: %ProgramData%\\firebird, Program Files,
    no rights of an administrator) – the embedded tools and the kit use one of this user"""
    from datakrator.drivers import firebird as fbm
    monkeypatch.delenv("FIREBIRD_LOCK", raising=False)
    monkeypatch.setattr(fbm, "_writable_dir", lambda d: True)
    assert fbm.own_lock_dir() is None and "FIREBIRD_LOCK" not in U._env("/opt/x")
    monkeypatch.setattr(fbm, "_writable_dir", lambda d: False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    own = fbm.own_lock_dir()
    assert own and own.startswith(str(tmp_path)) and os.path.isdir(own)
    assert U._env("/opt/x")["FIREBIRD_LOCK"] == own
    assert fbm.own_lock_dir({"FIREBIRD_LOCK": "/somewhere"}) is None, "a FIREBIRD_LOCK of the user stays"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))                       # (Windows)
    assert fbm.own_lock_dir() == str(tmp_path / "Local" / "Datakrator" / "firebird-lock")


def test_default_lock_folder_and_the_probe(tmp_path, monkeypatch):
    from datakrator.drivers import firebird as fbm
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("ProgramData", r"C:\ProgramData")
    assert fbm.default_lock_dir().endswith("firebird") and fbm.default_lock_dir().startswith(r"C:\ProgramData")
    monkeypatch.setattr(sys, "platform", "linux")
    assert fbm.default_lock_dir() == "/tmp/firebird"
    assert fbm._writable_dir(str(tmp_path / "new")) and not os.listdir(tmp_path / "new"), "the probe leaves nothing"
    blocked = tmp_path / "file"
    blocked.write_text("x")
    assert not fbm._writable_dir(str(blocked / "sub")), "a folder that can not be made"
