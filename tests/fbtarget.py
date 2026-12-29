"""The Firebird server the Firebird tests use: 3.0 (the service, default) or 4.0 / 5.0 (installed in /opt/fb4, /opt/fb5,
started by the tests' own command).  DBW_FB=4 or DBW_FB=5 chooses it; run such tests with the client library of that
version: LD_LIBRARY_PATH=/opt/fb5/lib DBW_FB=5 python -m pytest tests/test_fbtrace.py tests/test_fbgtt.py"""
import glob
import os
import shutil
import subprocess
import time

VERSION = os.environ.get("DBW_FB", "3")
if VERSION == "3":
    PORT = 3050
    DATABASE = "/var/lib/firebird/data/dbw.fdb"
    HOME = "/etc/firebird/3.0"
    LOCK = "/tmp/firebird"
else:
    PORT = 3050 + int(VERSION)                  # 3054 / 3055
    DATABASE = f"/var/lib/fb{VERSION}/dbw.fdb"
    HOME = f"/opt/fb{VERSION}"
    LOCK = f"/tmp/fb{VERSION}lock"
CONF = os.path.join(HOME, "firebird.conf")
FB = {"host": "localhost", "port": PORT, "database": DATABASE, "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}
DSN = f"localhost/{PORT}:{DATABASE}"


def connect(**kw):
    from firebird.driver import connect as _c
    return _c(DSN, user="SYSDBA", password="masterkey", charset="UTF8", **kw)


def available():
    try:
        connect().close()
        return True
    except Exception:      # noqa: BLE001
        return False


def _pid():
    """the server process listening on the port"""
    out = subprocess.run(["ss", "-ltnpH", f"sport = :{PORT}"], capture_output=True, text=True).stdout
    for part in out.split("pid=")[1:]:
        return int(part.split(",")[0])
    return None


def can_restart():
    if os.geteuid() != 0:
        return False
    return shutil.which("service") is not None and os.path.exists(CONF) if VERSION == "3" else os.path.exists(CONF)


def restart():
    """stop the server, wait until it has really ended, clear its trace storage, start it again"""
    pid = _pid()
    if VERSION == "3":
        subprocess.run("service firebird3.0 stop", shell=True, capture_output=True)
    elif pid:
        subprocess.run(["kill", str(pid)])
    for _ in range(40):
        if _pid() is None:
            break
        time.sleep(0.5)
    else:
        p = _pid()
        if p:
            subprocess.run(["kill", "-9", str(p)])
        if VERSION == "3":
            subprocess.run("pkill -9 -x fbguard", shell=True)
        time.sleep(1)
    # the trace storage of the previous server: after some test sequences (restores) the new server would not start
    # the audit session with it (a server started after a reboot has none)
    for f in set(glob.glob(f"{LOCK}/fb*_trace*")):
        try:
            os.remove(f)
        except OSError:
            pass
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}
    if VERSION == "3":
        subprocess.run("service firebird3.0 start", shell=True, capture_output=True, cwd="/", env=env)
    else:
        env.update(FIREBIRD=HOME, FIREBIRD_LOCK=LOCK, LD_LIBRARY_PATH=f"{HOME}/lib")
        subprocess.Popen([f"{HOME}/bin/firebird"], cwd="/", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(40):
        if available():
            return
        time.sleep(0.5)
