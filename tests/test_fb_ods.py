"""Which Firebird opens which database file (ODS) – and the Firebird kit of the program (the client of Firebird 5 with
the engines of Firebird 5 and 3).

Unit part (always): the ODS from the header of a file, the explanation of 'unsupported on-disk structure', the kit.
Live part (when the servers of the tests run: Firebird 3 on 3050, 4 on 3054, 5 on 3055, the libraries in /opt/fb4,
/opt/fb5 and the engine of Firebird 3 of the system): files of Firebird 3, 4 and 5 against every client and engine –
each case in its own process (a process loads one fbclient)."""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys

import pytest

from datakrator.drivers import firebird as fbm
from fbfiles import open_to_all

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _header(major, minor, flag=True, page_type=1):
    b = bytearray(1024)
    b[0] = page_type
    struct.pack_into("<H", b, 16, 8192)
    struct.pack_into("<H", b, 18, major | (0x8000 if flag else 0))
    struct.pack_into("<H", b, 64 if major >= 12 else 62, minor)     # (ODS 10 / 11: the minor 2 bytes earlier)
    return bytes(b)


@pytest.mark.parametrize("major,minor,want,label", [
    (12, 0, "12.0", "ODS 12.0 (Firebird 3)"), (13, 0, "13.0", "ODS 13.0 (Firebird 4)"), (13, 1, "13.1", "ODS 13.1 (Firebird 5)"),
    (11, 2, "11.2", "ODS 11.2 (Firebird 2.5)"), (10, 1, "10.1", "ODS 10.1 (Firebird 1.5)"), (9, 0, "9", "ODS 9")])
def test_read_ods(tmp_path, major, minor, want, label):
    p = tmp_path / "x.fdb"
    p.write_bytes(_header(major, minor))
    assert fbm.read_ods(str(p)) == want
    assert fbm.ods_label(want) == label


def test_read_ods_not_firebird(tmp_path):
    (tmp_path / "a").write_bytes(_header(13, 1, flag=False))          # (InterBase: no flag)
    (tmp_path / "b").write_bytes(_header(13, 1, page_type=5))
    (tmp_path / "c").write_bytes(b"SQLite format 3\0")
    for n in "abc":
        assert fbm.read_ods(str(tmp_path / n)) is None
    assert fbm.read_ods(str(tmp_path / "missing.fdb")) is None


def test_explain_embedded_old_file(monkeypatch):
    monkeypatch.setattr(fbm, "fb_kit", lambda: None)
    t = fbm.explain_ods_error("Error while connecting to database:\n- SQLCODE: -820\n- unsupported on-disk structure for file "
                              "C:\\DATA\\OLD.FDB; found 12.0, support 13.1", remote=False)
    assert t.startswith("The engine of the client library (embedded – no server) is Firebird 5 (it opens ODS 13.0–13.1)")
    assert "C:\\DATA\\OLD.FDB was made by Firebird 3 (ODS 12.0)" in t
    assert "through a Firebird 3 server" in t and "gbak -b with Firebird 3, then gbak -c with Firebird 5" in t


def test_explain_embedded_with_kit(monkeypatch):
    monkeypatch.setattr(fbm, "fb_kit", lambda: {"ods": ["12.0", "13.0", "13.1"], "root": "x", "lib": "y"})
    monkeypatch.setattr(fbm, "_KIT", None)
    t = fbm.explain_ods_error("unsupported on-disk structure for file /d/a.fdb; found 12.0, support 13.0", remote=False)
    assert "is Firebird 4 (it opens ODS 13.0)" in t and "The Firebird kit of the program opens it" in t


def test_explain_server_newer_file():
    t = fbm.explain_ods_error("unsupported on-disk structure for file /d/new.fdb; found 13.1, support 12.2", remote=True)
    assert t.startswith("The server is Firebird 3 (it opens ODS 12.x)") and "made by Firebird 5" in t
    assert "Connect to a Firebird 5 server" in t and "an older Firebird never opens the files of a newer one" in t
    assert fbm.explain_ods_error("connection refused", True) is None


def test_server_address_always_has_the_port():
    """without the port the client library takes the RemoteServicePort of its own firebird.conf – maybe not 3050"""
    sa = fbm.server_address
    assert sa("localhost", 3050) == "localhost/3050" and sa("srv", "") == "srv/3050" and sa("srv", None) == "srv/3050"
    assert sa("srv/3051", 3050) == "srv/3051" and sa("[::1]", 3055) == "[::1]/3055" and sa("[fe80::1]/3052", 1) == "[fe80::1]/3052"


def test_about_shows_the_kit(tmp_path, monkeypatch):
    from datakrator.web import about
    monkeypatch.setenv("DBW_FB_KIT", str(tmp_path))
    lib = tmp_path / ("fbclient.dll" if sys.platform.startswith("win") else os.path.join("lib", "libfbclient.so"))
    lib.parent.mkdir(exist_ok=True)
    lib.write_bytes(b"")
    (tmp_path / "kit.json").write_text(json.dumps({"client": "5.0.4.1812", "engines": {"Engine13": "5.0.4.1812", "Engine12": "3.0.14.33856"},
                                                   "ods": ["12.0", "13.0", "13.1"]}))
    names = {c["name"]: c for c in about.report()["components"]}
    k = names["Firebird kit of the program"]
    assert k["status"] == "ok" and "Engine12 3.0.14.33856" in k["detail"]
    assert "ODS 12.0 (Firebird 3), ODS 13.0 (Firebird 4), ODS 13.1 (Firebird 5)" in k["detail"]


def test_kit_found(tmp_path, monkeypatch):
    monkeypatch.setenv("DBW_FB_KIT", str(tmp_path))
    assert fbm.fb_kit() is None
    lib = tmp_path / ("fbclient.dll" if sys.platform.startswith("win") else os.path.join("lib", "libfbclient.so"))
    lib.parent.mkdir(exist_ok=True)
    lib.write_bytes(b"")
    (tmp_path / "kit.json").write_text(json.dumps({"client": "5.0.4.1812", "engines": {"Engine13": "5.0.4", "Engine12": "3.0.14"},
                                                   "ods": ["12.0", "13.0", "13.1"]}))
    k = fbm.fb_kit()
    assert k["root"] == str(tmp_path) and k["lib"] == str(lib) and k["ods"] == ["12.0", "13.0", "13.1"]


def test_make_fbkit(tmp_path):
    """the kit from (miniature) official ZIP kits: the files, firebird.conf with both engines, kit.json"""
    import zipfile
    sys.path.insert(0, os.path.join(ROOT, "tools", "packaging"))
    try:
        import make_fbkit
    finally:
        sys.path.pop(0)
    z5 = tmp_path / "Firebird-5.0.4.1812-0-windows-x64.zip"
    with zipfile.ZipFile(z5, "w") as z:
        for f in make_fbkit.FB5_FILES:
            z.writestr(f, b"x")
        z.writestr("firebird.conf", "#Providers = Remote, Engine13, Loopback\nServerMode = Super\n")
        z.writestr("intl/fbintl.dll", b"i")
        z.writestr("tzdata/ids.dat", b"t")
        z.writestr("firebird.exe", b"server - not in the kit")
    z3 = tmp_path / "Firebird-3.0.14.33856-0-x64.zip"
    with zipfile.ZipFile(z3, "w") as z:
        for f in make_fbkit.FB3_FILES:
            z.writestr(f, b"y")
    z25e = tmp_path / "Firebird-2.5.9.27139-0_x64_embed.zip"
    with zipfile.ZipFile(z25e, "w") as z:
        for f in ("fbembed.dll", "firebird.msg", "icuuc30.dll", "msvcr80.dll", "Microsoft.VC80.CRT.manifest", "intl/fbintl.dll"):
            z.writestr(f, b"e-" + f.encode())
    z25f = tmp_path / "Firebird-2.5.9.27139-0_x64.zip"
    with zipfile.ZipFile(z25f, "w") as z:
        z.writestr("bin/gbak.exe", b"gbak25")
        z.writestr("bin/fbserver.exe", b"server")
    out = tmp_path / "firebird"
    info = make_fbkit.build(str(z5), str(z3), str(out), (str(z25e), str(z25f)))
    assert info["legacy"] == {"fb25": "2.5.9.27139", "ods": ["10.0", "10.1", "11.0", "11.1", "11.2"], "use": "the upgrade of old files (backup)"}
    for f in ("fb25/gbak.exe", "fb25/fbembed.dll", "fb25/msvcr80.dll", "fb25/Microsoft.VC80.CRT.manifest", "fb25/intl/fbintl.dll"):
        assert (out / f).exists(), f
    assert (out / "fb25" / "fbclient.dll").read_bytes() == b"e-fbembed.dll" and not (out / "fb25" / "fbserver.exe").exists()
    assert (out / "gbak.exe").exists()
    assert info["client"] == "5.0.4.1812" and info["engines"] == {"Engine13": "5.0.4.1812", "Engine12": "3.0.14.33856"}
    assert info["ods"] == ["12.0", "13.0", "13.1"]
    for f in ("fbclient.dll", "plugins/engine13.dll", "plugins/engine12.dll", "plugins/msvcr100.dll", "plugins/msvcp100.dll",
              "icuuc52.dll", "icuuc63.dll", "intl/fbintl.dll", "tzdata/ids.dat", "IPLicense.txt", "kit.json", "README.txt"):
        assert (out / f).exists(), f
    assert not (out / "firebird.exe").exists()
    conf = (out / "firebird.conf").read_text()
    assert "\nProviders = Remote, Engine13, Engine12, Loopback\n" in conf.replace("\r\n", "\n")
    assert "# ServerMode = Super" in conf                         # (the defaults of Firebird 5: only as comments)
    only5 = make_fbkit.build(str(z5), None, str(tmp_path / "k5"))
    assert only5["ods"] == ["13.0", "13.1"] and "Engine12" not in (tmp_path / "k5" / "firebird.conf").read_text().split("#")[0]
    z_bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(z_bad, "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(SystemExit, match="fbclient.dll is not in"):
        make_fbkit.build(str(z_bad), None, str(tmp_path / "k6"))


# ------------------------------------------------------------------ live: real servers and engines
SYS_ENGINE12 = "/usr/lib/x86_64-linux-gnu/firebird/3.0/plugins/libEngine12.so"
SYS_CLIENT = "/usr/lib/x86_64-linux-gnu/libfbclient.so.2"


def _port(p):
    try:
        socket.create_connection(("127.0.0.1", p), 1).close()
        return True
    except OSError:
        return False


LIVE = (sys.platform.startswith("linux") and all(_port(p) for p in (3050, 3054, 3055))
        and os.path.isfile("/opt/fb5/lib/libfbclient.so") and os.path.isfile("/opt/fb4/lib/libfbclient.so")
        and os.path.isfile(SYS_ENGINE12) and os.path.isfile(SYS_CLIENT))
live = pytest.mark.skipif(not LIVE, reason="needs the Firebird 3 / 4 / 5 test servers and libraries")

RUN = r"""
import json, sys
sys.path.insert(0, ROOT)
from datakrator.drivers import firebird as fbm
out = {}
for name, p in CASES:
    d = fbm.FirebirdDriver()
    try:
        d.connect(dict(p, user="SYSDBA", password="masterkey", charset="UTF8"))
        out[name] = "OK " + d.server_version
        d.conn.close()
    except Exception as e:
        out[name] = "ERR " + str(e)
out["_kit"] = bool(fbm._KIT)
print("RESULT" + json.dumps(out))
"""


def _run(cases, client="", env=None):
    code = RUN.replace("ROOT", repr(ROOT)).replace("CASES", repr([(n, dict(p, client_library=client)) for n, p in cases]))
    e = dict(os.environ, **(env or {}))
    e.pop("DBW_FB_KIT", None) if not (env or {}).get("DBW_FB_KIT") else None
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=e, cwd="/tmp")
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")), None)
    assert line, r.stdout + r.stderr
    return json.loads(line[6:])


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """a database file made by each Firebird (its own server makes it)"""
    import pathlib
    import tempfile
    from firebird.driver import create_database
    d = pathlib.Path(tempfile.mkdtemp(prefix="dbw_ods_", dir="/tmp"))   # (the servers run as other users)
    os.chmod(d, 0o777)
    made = {}
    for v, port in ((3, 3050), (4, 3054), (5, 3055)):
        path = str(d / f"fb{v}.fdb")
        code = ("from firebird.driver import create_database, driver_config\n"
                f"create_database('inet://127.0.0.1:{port}/{path}', user='SYSDBA', password='masterkey').close()")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd="/tmp")
        assert r.returncode == 0, r.stderr
        open_to_all(path)                          # (it belongs to the user of the server)
        made[v] = path
    assert create_database is not None
    yield made
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def kit(tmp_path_factory):
    """a kit like the one of the Windows program, from the Firebird 5 of the tests and the engine of Firebird 3"""
    k = tmp_path_factory.mktemp("kit") / "firebird"
    shutil.copytree("/opt/fb5", k, ignore=shutil.ignore_patterns("bin", "doc", "examples", "include", "firebird.log", "*.fdb"))
    shutil.copy(SYS_ENGINE12, k / "plugins")
    with open(k / "firebird.conf", "a") as f:
        f.write("\nProviders = Remote, Engine13, Engine12, Loopback\n")
    (k / "kit.json").write_text(json.dumps({"client": "5", "engines": {"Engine13": "5", "Engine12": "3"}, "ods": ["12.0", "13.0", "13.1"]}))
    return str(k)


def _cases(files, remote=True):
    c = []
    if remote:
        for v, port in ((3, 3050), (4, 3054), (5, 3055)):
            for f in (3, 4, 5):
                c.append((f"server{v}<-fb{f}", {"host": "127.0.0.1", "port": port, "database": files[f]}))
    for f in (3, 4, 5):
        c.append((f"embedded<-fb{f}", {"host": "", "embedded": True, "database": files[f]}))
    return c


@live
def test_every_client_talks_to_every_server_the_server_decides(files):
    """through a server the version of fbclient does not matter: the server opens what its engine supports"""
    for client, env in ((SYS_CLIENT, {}), ("/opt/fb4/lib/libfbclient.so", {"FIREBIRD": "/opt/fb4"}),
                        ("/opt/fb5/lib/libfbclient.so", {"FIREBIRD": "/opt/fb5"})):
        r = _run(_cases(files)[:9], client, env)
        for v in (3, 4, 5):
            for f in (3, 4, 5):
                ok = (v == f) or (v == 5 and f == 4)                 # (Firebird 5 opens the files of Firebird 4)
                got = r[f"server{v}<-fb{f}"]
                assert got.startswith("OK" if ok else "ERR"), (client, v, f, got)
                if not ok:
                    assert got.startswith("ERR The server is Firebird %d" % v), got
        assert "ODS 12.0 (Firebird 3)" in r["server3<-fb3"] and "ODS 13.1 (Firebird 5)" in r["server5<-fb5"]


@live
def test_embedded_the_engine_of_the_client_decides(files):
    """without a server the engine next to fbclient opens the file: Firebird 5 refuses the files of Firebird 3"""
    r = _run(_cases(files, remote=False), "/opt/fb5/lib/libfbclient.so", {"FIREBIRD": "/opt/fb5", "FIREBIRD_LOCK": f"/tmp/dbw_ods_lock5-{os.getuid()}"})
    assert r["embedded<-fb5"].startswith("OK") and r["embedded<-fb4"].startswith("OK")
    e = r["embedded<-fb3"]
    assert e.startswith("ERR The engine of the client library (embedded – no server) is Firebird 5"), e
    assert "made by Firebird 3 (ODS 12.0)" in e
    r = _run(_cases(files, remote=False), SYS_CLIENT, {"FIREBIRD_LOCK": f"/tmp/dbw_ods_lock3-{os.getuid()}"})
    assert r["embedded<-fb3"].startswith("OK") and r["embedded<-fb4"].startswith("ERR") and r["embedded<-fb5"].startswith("ERR")
    assert "an older Firebird never opens the files of a newer one" in r["embedded<-fb5"]


@live
def test_the_kit_opens_every_file_and_talks_to_every_server(files, kit):
    """the kit (client of Firebird 5, engines 13 and 12): embedded files of Firebird 3, 4 and 5 – and every server"""
    r = _run(_cases(files), "", {"DBW_FB_KIT": kit, "FIREBIRD_LOCK": f"/tmp/dbw_ods_lockkit-{os.getuid()}"})
    assert r["_kit"] is True
    assert r["embedded<-fb3"].startswith("OK") and "ODS 12.0 (Firebird 3)" in r["embedded<-fb3"], r["embedded<-fb3"]
    assert "ODS 13.0 (Firebird 4)" in r["embedded<-fb4"] and "ODS 13.1 (Firebird 5)" in r["embedded<-fb5"]
    for v in (3, 4, 5):
        assert r[f"server{v}<-fb{v}"].startswith("OK"), r
    # 'system' – the installed client even with a kit there
    r = _run(_cases(files, remote=False)[:1], "system", {"DBW_FB_KIT": kit, "FIREBIRD_LOCK": f"/tmp/dbw_ods_lock3b-{os.getuid()}"})
    assert r["_kit"] is False and r["embedded<-fb3"].startswith("OK")
