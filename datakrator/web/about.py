"""Help ▸ About: the program, where its data and log are, and what it has of what the databases need – the Python
drivers, the client library of Firebird, the ODBC drivers of the system, the web view (WebView2). Nothing is loaded
for that: a client library loaded only to look at it could not be chosen by a connection any more."""
from __future__ import annotations

import ctypes.util
import glob
import importlib.metadata
import importlib.util
import os
import platform
import sys

from .. import __version__
from ..core import config

LINKS = {
    "firebird": "https://firebirdsql.org/download",
    "odbc-mssql": "https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server",
    "access": "https://support.microsoft.com/en-us/office/download-and-install-microsoft-365-access-runtime-185c5a32-8ba9-491e-ac76-91cbe3ea09c9",
    "webview2": "https://developer.microsoft.com/microsoft-edge/webview2/",
}

# a database: the Python modules (one is enough), what to install
PYTHON = [
    ("Firebird / InterBase", ["firebird.driver", "fdb"], "firebird-driver"),
    ("MS SQL Server", ["pyodbc", "pymssql"], "pyodbc"),
    ("MySQL / MariaDB", ["pymysql", "mysql.connector"], "pymysql"),
    ("PostgreSQL", ["psycopg2", "psycopg"], "psycopg2-binary"),
    ("Oracle", ["oracledb", "cx_Oracle"], "oracledb"),
    ("MS Access / ODBC", ["pyodbc"], "pyodbc"),
    ("Excel workbooks (.xlsx)", ["openpyxl"], "openpyxl"),
    ("Old Excel workbooks (.xls)", ["xlrd"], "xlrd"),
    ("Cross-database queries", ["apsw"], "apsw"),
    ("Passwords in the safe of the system", ["keyring"], "keyring"),
]


def _dist_version(mod: str) -> str:
    names = {"firebird.driver": "firebird-driver", "psycopg2": "psycopg2-binary", "mysql.connector": "mysql-connector-python"}
    for n in (names.get(mod), mod.split(".")[0], mod):
        if not n:
            continue
        try:
            return importlib.metadata.version(n)
        except importlib.metadata.PackageNotFoundError:
            continue
    return ""


def _found(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def fbclient() -> dict:
    """the client library of Firebird: the one in use (a connection loaded it) or the ones this computer has"""
    try:
        from ..drivers import firebird as fb
        from firebird.driver import fbapi
        if fbapi.api is not None:
            if fb._KIT:
                return {"status": "ok", "detail": f"in use: the Firebird kit of the program ({fb._KIT['lib']})"}
            return {"status": "ok", "detail": f"in use: {fb._CLIENT or 'the one installed on this computer'}"}
        if fb.fb_kit():
            return {"status": "ok", "detail": "the Firebird kit of the program (see below)"}
    except Exception:  # noqa: BLE001 – no firebird-driver: said by its own line
        pass
    found = []
    if sys.platform.startswith("win"):
        cands = [os.path.join(d, "fbclient.dll") for d in os.environ.get("PATH", "").split(os.pathsep) if d]
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                cands += glob.glob(os.path.join(base, "Firebird", "*", "fbclient.dll"))
        exe_dir = os.path.dirname(sys.executable)
        cands.append(os.path.join(exe_dir, "fbclient.dll"))
        found = [c for c in dict.fromkeys(cands) if os.path.isfile(c)]
    else:
        lib = ctypes.util.find_library("fbclient")
        if lib:
            found = [lib]
        found += [p for p in glob.glob("/opt/firebird*/lib/libfbclient.so*") + glob.glob("/usr/lib/*/libfbclient.so*")
                  if p not in found][:4]
    if found:
        return {"status": "ok", "detail": "found: " + ", ".join(found[:4])}
    return {"status": "missing", "detail": "fbclient is not found – install the Firebird client (or the server), or choose "
                                           "the library in the connection (Client library)", "link": LINKS["firebird"]}


def fbkit() -> dict | None:
    """the Firebird kit of the program (Windows: an optional component of the installer): which files it opens
    without a server – the engine decides that, not the version of fbclient"""
    try:
        from ..drivers import firebird as fb
        k = fb.fb_kit()
    except Exception:  # noqa: BLE001
        return None
    if k:
        eng = ", ".join(f"{e} {v}" for e, v in (k.get("engines") or {}).items())
        ods = ", ".join(fb.ods_label(o) for o in k.get("ods") or [])
        return {"status": "ok", "detail": f"client {k.get('client', '?')}; {eng or 'engines ?'} – without a server it opens "
                                          f"{ods or 'the files of its engines'}; through a server: every server from Firebird 3 on"}
    if sys.platform.startswith("win") and getattr(sys, "frozen", False):
        return {"status": "missing", "detail": "not installed (a component of the installer) – then Firebird files without a "
                                               "server open only with the Firebird installed on this computer, and only its own versions"}
    return None


def odbc_drivers() -> list[str]:
    try:
        import pyodbc
        return list(pyodbc.drivers())
    except Exception:  # noqa: BLE001
        return []


def webview2() -> dict | None:
    """the WebView2 Runtime (Windows): its version from the registry, as Microsoft describes"""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
    except ImportError:
        return None
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + key), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + key),
                       (winreg.HKEY_CURRENT_USER, "Software\\" + key)):
        try:
            with winreg.OpenKey(root, path) as k:
                v = winreg.QueryValueEx(k, "pv")[0]
                if v and v != "0.0.0.0":
                    return {"status": "ok", "detail": f"version {v}"}
        except OSError:
            continue
    return {"status": "missing", "detail": "not installed – the program opens in Edge (app mode)", "link": LINKS["webview2"]}


def program_info(app=None) -> dict:
    frozen = bool(getattr(sys, "frozen", False))
    data = config.CONFIG_DIR
    exe_dir = os.path.dirname(sys.executable) if frozen else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    portable = bool(os.environ.get("DBW_PORTABLE"))
    if portable:
        kind = "portable"
    elif frozen:
        kind = "installed"
    else:
        kind = "source"
    shell = getattr(app, "shell_kind", "") or ""
    return {
        "version": __version__, "python": platform.python_version(), "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "kind": kind, "shell": shell or "browser",
        "paths": {"data": data, "log": os.path.join(data, "logs"), "program": exe_dir},
    }


def report(app=None) -> dict:
    out = program_info(app)
    comps = []
    for name, mods, pip in PYTHON:
        have = next((m for m in mods if _found(m)), None)
        comps.append({"group": "Python", "name": name, "status": "ok" if have else "missing",
                      "detail": f"{have} {_dist_version(have)}".strip() if have else f"pip install {pip}"})
    fb = fbclient()
    comps.append({"group": "System", "name": "Firebird client library (fbclient)", **fb})
    k = fbkit()
    if k:
        comps.append({"group": "System", "name": "Firebird kit of the program", **k})
    drv = odbc_drivers()
    sql = [d for d in drv if "SQL Server" in d]
    acc = [d for d in drv if "Access" in d]
    if sys.platform.startswith("win") or drv:
        comps.append({"group": "System", "name": "ODBC driver for SQL Server", "status": "ok" if sql else "missing",
                      "detail": ", ".join(sql) if sql else "not installed (or connect with pymssql)",
                      **({} if sql else {"link": LINKS["odbc-mssql"]})})
        comps.append({"group": "System", "name": "ODBC driver for MS Access", "status": "ok" if acc else "missing",
                      "detail": ", ".join(acc) if acc else "not installed – the Microsoft 365 Access Runtime has it",
                      **({} if acc else {"link": LINKS["access"]})})
    wv = webview2()
    if wv:
        comps.append({"group": "System", "name": "Microsoft Edge WebView2 (the window)", **wv})
    if out["shell"] == "pywebview" or _found("webview"):
        comps.append({"group": "Python", "name": "The window of the program (pywebview)", "status": "ok" if _found("webview") else "missing",
                      "detail": f"pywebview {_dist_version('webview') or _dist_version('pywebview')}".strip()})
    from .. import __author__, __copyright__
    out["author"], out["copyright"] = __author__, __copyright__
    out["components"] = comps
    out["odbc"] = drv
    return out


def as_text(r: dict) -> str:
    """the report as text – to copy into a message (support)"""
    lines = [f"Datakrator {r['version']} ({r['kind']}, {r['shell']})", f"Author: {r.get('author', '')}",
             f"Python {r['python']}, {r['os']}",
             f"Data: {r['paths']['data']}", f"Log: {r['paths']['log']}", f"Program: {r['paths']['program']}", ""]
    for c in r.get("components", []):
        mark = {"ok": "OK  ", "missing": "--  "}.get(c["status"], "    ")
        lines.append(f"{mark}{c['name']}: {c.get('detail', '')}")
    if r.get("odbc"):
        lines += ["", "ODBC drivers: " + ", ".join(r["odbc"])]
    return "\n".join(lines)
