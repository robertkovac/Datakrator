"""Firebird's own backup format (.fbk, gbak) through the Services API of the server.

backup():  the server writes the backup (with its messages, shown while it runs) right where the file is to be; for
           a ZIP, or when it may not write there, next to it or in the temporary folder of the system, from where this
           program packs / copies it. When the server can not write anywhere this program can read (it runs as its
           own user of the operating system), or is on another computer, the backup comes through the connection
           (the server sends no messages then).
restore(): the server reads the backup (an .fbk, or the .fbk in a .zip) and creates a new database or replaces an
           existing one, with its messages. Same fallback through the connection when the server can not read the file.
"""
from __future__ import annotations

import collections
import os
import re
import secrets
import shutil
import socket
import tempfile
import time
import zipfile

from . import dbtools as T

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}
BACKUP_OPTIONS = {
    "path": "", "zip": False,
    "metadata_only": False,     # structure only, no data
    "no_garbage_collect": False,
    "ignore_checksums": False,
    "ignore_limbo": False,
    "non_transportable": False,
    "counts": None,             # {table: rows} – the expected amount of work, for the progress bar
}
RESTORE_OPTIONS = {
    "target": "new",            # new (a new database file) | replace (the database of the connection)
    "database": "",             # new: the path of the new database on the server
    "page_size": 0,             # 0 = as in the backup
    "deactivate_indexes": False,
    "no_validity": False,       # without CHECK / NOT NULL validation of the data
    "one_at_a_time": False,     # commit after each table
    "metadata_only": False,
    "read_only": False,
    "use_all_space": False,
}


def _opts(o, d):
    out = dict(d)
    out.update({k: v for k, v in (o or {}).items() if k in d})
    return out


def is_local(params) -> bool:
    h = (params.get("host") or "").strip().lower()
    return h in LOCAL_HOSTS or h in {socket.gethostname().lower(), socket.getfqdn().lower()}


def _server(params):
    """the services manager of the server – always over the network (without a host the client library would run the
    backup in its own embedded engine, as the user of this program, not on the server)"""
    from firebird.driver import connect_server, driver_config
    host = (params.get("host") or "").strip() or "localhost"
    port = str(params.get("port") or "").strip()
    name = f"dbw-{host}-{port or 3050}"
    cfg = driver_config.get_server(name) or driver_config.register_server(name)
    cfg.host.value = host
    cfg.port.value = port or "3050"       # (always: else the port of the firebird.conf of the client library)
    # the server's text (trace output with SQL and parameter values, names of files) as UTF-8: a character outside
    # ASCII must not end the reading
    srv = connect_server(name, user=params.get("user") or "SYSDBA", password=params.get("password") or "",
                         encoding="utf-8", encoding_errors="replace")
    # line by line: the messages arrive while gbak works (by default the driver collects the output up to the end)
    try:
        from firebird.driver import SrvInfoCode
        srv.mode = SrvInfoCode.LINE
    except Exception:      # noqa: BLE001
        pass
    return srv


def _reachable(path) -> bool:
    """can another operating system user (the server) read the file: readable by others, folders passable"""
    try:
        if not os.stat(path).st_mode & 0o004:
            return False
        d = os.path.dirname(os.path.abspath(path))
        while True:
            if not os.stat(d).st_mode & 0o001:
                return False
            nd = os.path.dirname(d)
            if nd == d:
                return True
            d = nd
    except OSError:
        return False


_TABLE_RE = re.compile(r"(?:writing|restoring) data for table (\S+)", re.I)
_RECS_RE = re.compile(r"^\s*(\d+) records (?:written|restored)", re.I)


class _Lines:
    """the messages of the server: in the log, the current one as the phase, and per table in the items"""

    def __init__(self, progress: T.Progress, counts=None):
        self.p = progress
        self.counts = {str(k).upper(): v for k, v in (counts or {}).items() if isinstance(v, int)}
        if self.counts:
            progress.total = sum(self.counts.values())
        self.table = None
        self.rows = 0
        self.errors: list = []
        self.count = 0
        self.text: list = []        # the last messages (with the result; all of them are in the log of the run)
        self.tail = collections.deque(maxlen=40)     # the very last ones – for the closing message of gbak

    def __call__(self, line):
        self.p.check()
        if not isinstance(line, str):           # e.g. the driver's TIMEOUT marker: no new message yet
            return
        line = line.rstrip()
        if not line:
            return
        self.count += 1
        text = re.sub(r"^gbak:\s*", "", line)
        self.tail.append(text)
        self.text.append(text)
        if len(self.text) > 6000:                 # a large database: hundreds of thousands of messages
            del self.text[:1000]
        err = "ERROR" in line.upper() and ("gbak: ERROR" in line or line.upper().startswith("ERROR"))
        if err:
            self.errors.append(text)
        self.p.log(text, "error" if err else "info")
        self.p.set_phase(text[:160])
        m = _TABLE_RE.search(text)
        if m:
            if self.table:
                self.p.item("t:" + self.table, state="ok")
            self.rows = 0
            self.table = m.group(1).strip('"')
            self.p.item("t:" + self.table, name=self.table, state="run", total=self.counts.get(self.table.upper()))
            return
        m = _RECS_RE.match(text)
        if m and self.table:
            # gbak reports every 10 000 rows and the total at the end, all alike: the table stays open until the next one
            n = int(m.group(1))
            self.p.total_done += max(0, n - self.rows)
            self.rows = n
            self.p.item("t:" + self.table, done=n, msg=f"{n} rows")

    def finish(self):
        if self.table:
            self.p.item("t:" + self.table, state="ok")

    def tables(self):
        return [{"name": it["name"], "rows": it.get("done") or 0} for k, it in
                ((k, self.p.items[k]) for k in self.p.order) if k.startswith("t:")]


class _Counter:
    """a file that counts what is written / read (progress of a transfer through the connection)"""

    def __init__(self, f, progress, key):
        self.f, self.p, self.k, self.n, self.t = f, progress, key, 0, 0.0

    def write(self, b):
        self.p.check()
        self.n += len(b)
        self._show()
        return self.f.write(b)

    def read(self, size=-1):
        self.p.check()
        b = self.f.read(size)
        self.n += len(b)
        self._show()
        return b

    def _show(self):
        now = time.time()
        if now - self.t > 0.3:
            self.t = now
            self.p.item(self.k, done=self.n, msg=f"{self.n / 1048576:.1f} MB")


BACKUP_DONE = "closing file, committing, and finishing"
RESTORE_DONE = "finishing, closing, and going home"


def _unfinished(lines, marker, what):
    """the server reports an error of gbak (a damaged / incomplete file, a failed statement …) not always as an error:
    its messages then simply stop. Only the closing message of gbak says that the work is complete."""
    if any(marker in t for t in lines.tail):
        return
    last = next((t for t in reversed(lines.tail) if t.strip()), "")
    raise RuntimeError(f"The {what} did not finish: the server stopped after “{last}” without its closing message. "
                       + ("The backup file is probably damaged or incomplete, or the server could not create an object – "
                          "see the messages of the server." if what == "restore" else
                          "The database could not be read completely – see the messages of the server."))


def verify(params: dict, database: str) -> dict:
    """what the restored database contains (it is opened like any connection)"""
    d = T.open_copy({"driver": "firebird"}, dict(params, database=database))
    try:
        q = lambda sql: int(d.scalar(sql) or 0)       # noqa: E731
        return {
            "tables": q("SELECT COUNT(*) FROM RDB$RELATIONS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0 AND RDB$VIEW_BLR IS NULL"),
            "views": q("SELECT COUNT(*) FROM RDB$RELATIONS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0 AND RDB$VIEW_BLR IS NOT NULL"),
            "procedures": q("SELECT COUNT(*) FROM RDB$PROCEDURES WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0"),
            "triggers": q("SELECT COUNT(*) FROM RDB$TRIGGERS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0"),
            "generators": q("SELECT COUNT(*) FROM RDB$GENERATORS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0"),
            "domains": q("SELECT COUNT(*) FROM RDB$FIELDS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0 AND RDB$FIELD_NAME NOT STARTING WITH 'RDB$'"),
            "indexes": q("SELECT COUNT(*) FROM RDB$INDICES WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0"),
            "shutdown": int(T._try(lambda: d.scalar("SELECT MON$SHUTDOWN_MODE FROM MON$DATABASE"), 0) or 0),
        }
    finally:
        T.close_quietly(d)


def _err(e) -> str:
    """the message of the server, without gbak's closing line"""
    lines = [x.strip().lstrip("-").strip() for x in str(e).splitlines() if x.strip()]
    lines = [x for x in lines if not x.lower().startswith("exiting before completion")] or lines
    return "; ".join(lines) or e.__class__.__name__


def _flags_backup(o):
    from firebird.driver import SrvBackupFlag as F
    f = F.NONE
    for k, flag in (("metadata_only", "METADATA_ONLY"), ("no_garbage_collect", "NO_GARBAGE_COLLECT"),
                    ("ignore_checksums", "IGNORE_CHECKSUMS"), ("ignore_limbo", "IGNORE_LIMBO"),
                    ("non_transportable", "NON_TRANSPORTABLE")):
        if o.get(k) and hasattr(F, flag):
            f |= getattr(F, flag)
    return f


def _flags_restore(o):
    from firebird.driver import SrvRestoreFlag as F
    f = F.REPLACE if o["target"] == "replace" else F.CREATE
    for k, flag in (("deactivate_indexes", "DEACTIVATE_IDX"), ("no_validity", "NO_VALIDITY"), ("one_at_a_time", "ONE_AT_A_TIME"),
                    ("metadata_only", "METADATA_ONLY"), ("use_all_space", "USE_ALL_SPACE")):
        if o.get(k) and hasattr(F, flag):
            f |= getattr(F, flag)
    return f


# ============================================================================ backup
def _own_tmpdir(base=None):
    """a temporary folder the server (another user of the operating system) may write into and read from.
    Not tempfile.mkdtemp: on Windows (Python 3.13+) its folder is accessible only by this user."""
    base = base or tempfile.gettempdir()
    for _i in range(20):
        d = os.path.join(base, ".dbw-fbk-" + secrets.token_hex(4))
        try:
            os.mkdir(d)
        except FileExistsError:
            continue
        T._try(lambda: os.chmod(d, 0o777), None)
        return d
    raise OSError("No folder for the temporary backup file")


def _remove(p):
    T._try(lambda: os.remove(p), None)


def _readable(p) -> bool:
    try:
        with open(p, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def backup(progress: T.Progress, params: dict, opts: dict, source_name: str = "") -> dict:
    """The server writes the backup – where the file is to be (a plain .fbk: no copying at all), next to it (for the
    ZIP) or in the temporary folder of the system; whichever it can write and this program can read. Without
    that – or with a server on another computer – the backup comes through the connection (no messages then)."""
    o = _opts(opts, BACKUP_OPTIONS)
    path = os.path.abspath((o["path"] or "").strip()) if (o["path"] or "").strip() else ""
    if not path:
        raise ValueError("Choose the file")
    if o["zip"] and not path.lower().endswith(".zip"):
        path += ".zip"
    t0 = time.time()
    db = params["database"]
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise ValueError(f"The folder {folder} does not exist")
    fbk_name = re.sub(r"\.zip$", "", os.path.basename(path), flags=re.I)
    if not fbk_name.lower().endswith((".fbk", ".gbk")):
        fbk_name += ".fbk"
    progress.item("server", name="Firebird server", state="run")
    lines = _Lines(progress, o.get("counts"))
    mode, written, cleanup = "stream", None, []
    try:
        if is_local(params):
            attempts = [("there", path) if not o["zip"] else ("next to it", os.path.join(folder, f".{fbk_name}.{secrets.token_hex(3)}.part"))]
            attempts.append(("temp", None))
            for kind, target in attempts:
                if target is None:
                    tdir = _own_tmpdir()
                    cleanup.append(tdir)
                    target = os.path.join(tdir, fbk_name)
                progress.set_phase("The server is writing the backup")
                lines = _Lines(progress, o.get("counts"))
                try:
                    with _server(params) as srv:
                        srv.database.backup(database=db, backup=target, flags=_flags_backup(o), verbose=True, callback=lines)
                except T.Cancelled:
                    _remove(target)
                    raise
                except Exception as e:      # noqa: BLE001
                    _remove(target)
                    if target not in str(e) and os.path.dirname(target) not in str(e):
                        raise RuntimeError(_err(e)) from e
                    progress.log(f"The server can not write into {os.path.dirname(target)} ({_err(e)})", "warn")
                    continue
                if lines.errors:
                    _remove(target)
                    raise RuntimeError("; ".join(lines.errors[:3]))
                if not any(BACKUP_DONE in t for t in lines.tail):
                    # gbak reports a failure as an error; a missing last line alone is no reason to throw the file away
                    progress.log("The server did not send its closing message (“closing file, committing, and finishing”). "
                                 "The file is kept – to be sure, try a restore into a new database.", "warn")
                if kind == "there" and os.path.exists(target):
                    written, mode = target, "server"            # the server wrote the file itself, where it belongs
                    break
                if os.path.exists(target) and _readable(target):
                    written, mode = target, "server"
                    if kind != "temp":
                        cleanup.append(target)
                    break
                progress.log(f"This program may not read the file the server wrote in {os.path.dirname(target)}", "warn")
                _remove(target)
            if mode == "stream":
                progress.log("The backup is sent through the connection instead (the server sends no messages then)", "warn")
        else:
            progress.log("The server is on another computer: the backup is sent through the connection (the server sends no messages then)")
        if mode == "stream":
            lines = _Lines(progress, o.get("counts"))
            tdir = tempfile.mkdtemp(prefix=".dbw-fbk-")            # only this program writes here
            cleanup.append(tdir)
            written = os.path.join(tdir, fbk_name)
            progress.item("transfer", name="Backup through the connection", state="run")
            progress.set_phase("Receiving the backup from the server")
            with open(written, "wb") as f, _server(params) as srv:
                srv.database.local_backup(database=db, backup_stream=_Counter(f, progress, "transfer"), flags=_flags_backup(o))
            progress.item("transfer", state="ok", done=os.path.getsize(written), msg=f"{os.path.getsize(written) / 1048576:.1f} MB")
        lines.finish()
        progress.item("server", state="ok", msg=f"{lines.count} messages" if lines.count else "")
        # ---- into place
        fbk_size = os.path.getsize(written)
        if written != path:
            part = path + ".part"
            cleanup.append(part)
            if o["zip"]:
                progress.item("zip", name="Compressing (ZIP)", state="run")
                progress.set_phase("Compressing")
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
                    z.write(written, fbk_name)
                progress.item("zip", state="ok")
            else:
                shutil.copyfile(written, part)
            os.replace(part, path)
    finally:
        for c in cleanup:
            if os.path.isdir(c):
                shutil.rmtree(c, ignore_errors=True)
            else:
                _remove(c)
    return {"path": path, "format": "fbk", "zip": bool(o["zip"]), "size": os.path.getsize(path), "fbk_size": fbk_size,
            "seconds": round(time.time() - t0, 2), "mode": mode, "messages": lines.count, "server_messages": lines.text,
            "source": source_name, "tables": len(lines.tables()), "rows": progress.total_done,
            "per_table": {t["name"]: t["rows"] for t in lines.tables()}}


# ============================================================================ restore
def fbk_in(path: str):
    """(is a Firebird backup, name of the .fbk inside a zip or None)"""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".fbk", ".gbk"))]
            if "manifest.json" not in z.namelist() and names:
                return True, names[0]
        return False, None
    with open(path, "rb") as f:
        head = f.read(64)
    # gbak files start with a record of the backup format (attribute 1 = rec_burp) – and usually end in .fbk
    return path.lower().endswith((".fbk", ".gbk")) or head[:3] == b"\x00\x02\x04", None


def info(path: str) -> dict:
    ok, inner = fbk_in(path)
    if not ok:
        raise ValueError("Not a Firebird backup")
    size = os.path.getsize(path)
    inner_size = None
    if inner:
        with zipfile.ZipFile(path) as z:
            inner_size = z.getinfo(inner).file_size
    return {"format": "fbk", "zip": bool(inner), "inner": inner, "size": size, "fbk_size": inner_size or size, "path": path,
            "complete": True, "tables": [], "objects": [], "source": {"dialect": "firebird"}}


def restore(progress: T.Progress, params: dict, opts: dict, backup_path: str) -> dict:
    """params: connection parameters of the Firebird server (host, user, password, and for 'replace' the database)"""
    o = _opts(opts, RESTORE_OPTIONS)
    target = params["database"] if o["target"] == "replace" else (o["database"] or "").strip()
    if not target:
        raise ValueError("Enter the path of the new database (on the server)")
    ok, inner = fbk_in(backup_path)
    if not ok:
        raise ValueError("The file is not a Firebird backup (.fbk)")
    t0 = time.time()
    lines = _Lines(progress)
    progress.item("server", name="Firebird server", state="run")
    tmpdir = None
    src = backup_path
    mode = "server"
    kw = {"flags": _flags_restore(o)}
    if o["page_size"]:
        kw["page_size"] = int(o["page_size"])
    if o["read_only"]:
        from firebird.driver import DbAccessMode
        kw["access_mode"] = DbAccessMode.READ_ONLY
    try:
        if inner:
            progress.set_phase("Unpacking the ZIP")
            tmpdir = _own_tmpdir()
            with zipfile.ZipFile(backup_path) as z, z.open(inner) as fi, open(os.path.join(tmpdir, os.path.basename(inner)), "wb") as fo:
                shutil.copyfileobj(fi, fo, 1 << 20)
            src = os.path.join(tmpdir, os.path.basename(inner))
            os.chmod(src, 0o644)
        elif is_local(params) and not _reachable(backup_path):
            progress.set_phase("Copying the backup where the server can read it")
            tmpdir = _own_tmpdir()
            src = os.path.join(tmpdir, os.path.basename(backup_path))
            shutil.copyfile(backup_path, src)
            os.chmod(src, 0o644)
        if is_local(params):
            progress.set_phase("The server is restoring the database")
            try:
                with _server(params) as srv:
                    srv.database.restore(backup=src, database=target, verbose=True, callback=lines, **kw)
            except T.Cancelled:
                raise
            except Exception as e:      # noqa: BLE001
                msg = _err(e)
                if lines.count > 3 or src not in str(e):
                    raise RuntimeError(msg) from e
                progress.log(f"The server could not read the backup ({msg}) – it is sent through the connection instead "
                             "(without the server's messages)", "warn")
                mode = "stream"
            if mode == "server" and lines.errors:
                raise RuntimeError("; ".join(lines.errors[:3]))
        else:
            mode = "stream"
            progress.log("The server is on another computer: the backup is sent through the connection (the server sends no messages then)")
        if mode == "stream":
            progress.item("transfer", name="Backup through the connection", state="run", total=os.path.getsize(src))
            progress.set_phase("Sending the backup to the server")
            with open(src, "rb") as f, _server(params) as srv:
                kw.pop("verbose", None)
                srv.database.local_restore(backup_stream=_Counter(f, progress, "transfer"), database=target, **kw)
            progress.item("transfer", state="ok")
        lines.finish()
        progress.item("server", state="ok", msg=f"{lines.count} messages" if lines.count else "")
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    # ---- check: open the restored database, count what is in it
    progress.set_phase("Checking the restored database")
    progress.item("check", name="Check of the restored database", state="run")
    try:
        objects = verify(params, target)
    except Exception as e:      # noqa: BLE001
        progress.item("check", state="error")
        if mode == "server" and not any(RESTORE_DONE in t for t in lines.tail):
            _unfinished(lines, RESTORE_DONE, "restore")
        raise RuntimeError(f"The restored database can not be opened: {_err(e)}") from e
    # gbak keeps the new database shut down until its very last step: still shut down = the restore did not finish
    shutdown = objects.pop("shutdown", 0)
    if shutdown:
        progress.item("check", state="error")
        if lines.count:
            _unfinished(lines, RESTORE_DONE, "restore")
        raise RuntimeError("The restore did not finish: the restored database is still shut down. The backup file is "
                           "probably damaged or incomplete.")
    if lines.count and not any(RESTORE_DONE in t for t in lines.tail):
        progress.log("The server did not send its closing message, but the restored database is complete and online.", "warn")
    summary = ", ".join(f"{v} {k}" for k, v in objects.items() if v)
    progress.log(f"Restored database: {summary or 'empty – no tables, views or procedures'}", "info" if summary else "error")
    progress.item("check", state="ok" if objects["tables"] or o["metadata_only"] and summary else "error", msg=summary)
    if lines.tables() and not objects["tables"]:
        raise RuntimeError("The restored database has no tables although the backup contains them")
    return {"format": "fbk", "objects": objects, "database": target, "target": o["target"], "mode": mode, "messages": lines.count,
            "server_messages": lines.text, "seconds": round(time.time() - t0, 2), "errors_total": 0, "errors": [],
            "skipped": [], "tables": lines.tables(), "rows": progress.total_done, "path": backup_path}
