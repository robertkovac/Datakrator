"""Datakrator Web – local HTTP/JSON server (Python standard library only).

The browser UI talks to this server; the server talks to the databases through the same
drivers as the desktop application.  By default it listens on 127.0.0.1 only and every API
request must carry the per-start token, so other web pages cannot use it.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import mimetypes
import os
import re
import secrets
import threading
import time
import traceback
import uuid
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .. import __version__, drivers
from ..core import config
from ..core import model as M
from ..core.completion import CompletionProvider, MetadataCache
from ..core.model import Column, DbObject, ForeignKey, Index
from ..core.values import coerce
from ..core.sqlsplit import statement_at
from ..core.sqlparams import bind_named, param_names, param_targets, statement_tables, ui_type

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_STORED_RESULTS = 40
RESULT_IDLE_SECONDS = 15 * 60   # open cursors are closed after 15 minutes without use


class ListCursor:
    """Remaining rows held in memory (used where open cursors would lock the database file)."""

    def __init__(self, rows):
        self.rows = rows
        self.pos = 0

    def fetchmany(self, n):
        out = self.rows[self.pos:self.pos + n]
        self.pos += len(out)
        return out

    def fetchall(self):
        out = self.rows[self.pos:]
        self.pos = len(self.rows)
        return out

    def close(self):
        self.rows = []


SQLITE_KEEP_ROWS = 20000   # larger SQLite results are read again page by page instead of held in memory


class RequeryCursor:
    """Remaining rows of a large SQLite result, read on demand with LIMIT/OFFSET.

    Every page is a complete statement, so the database file is not left locked
    and the server does not hold hundreds of thousands of rows in memory."""

    def __init__(self, conn, sql, params, offset):
        self.conn, self.sql, self.params, self.pos = conn, sql, tuple(params or ()), offset

    @staticmethod
    def wrap(sql):
        body = re.sub(r";\s*(?:(?:--[^\n]*|/\*.*?\*/)\s*)*$", "", sql.rstrip(), flags=re.S)
        return f"SELECT * FROM (\n{body}\n) LIMIT ? OFFSET ?"

    @classmethod
    def make(cls, conn, rs, offset):
        sql = rs.statement or ""
        if not re.match(r"\s*(SELECT|WITH|VALUES)\b", re.sub(r"^(\s*(--[^\n]*\n|/\*.*?\*/))*", "", sql, flags=re.S), re.I):
            return None
        params = tuple(rs.params or ())
        try:
            conn.execute(cls.wrap(sql), params + (0, 0)).fetchall()
        except Exception:
            return None
        return cls(conn, sql, params, offset)

    def _read(self, limit):
        rows = self.conn.execute(self.wrap(self.sql), self.params + (limit, self.pos)).fetchall()
        self.pos += len(rows)
        return rows

    def fetchmany(self, n):
        return self._read(int(n))

    def fetchall(self):
        return self._read(-1)

    def close(self):
        self.conn = None


# ============================================================================ serialisation
def ser(v):
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return v if abs(v) < 2 ** 53 else str(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, Decimal):
        if not v.is_finite():
            return str(v)
        f = float(v)
        return f if abs(f) < 1e15 else str(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ", timespec="microseconds" if v.microsecond else "seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        label, _ = blob_kind(b)
        size = f"{len(b)} B" if len(b) < 10240 else f"{len(b) / 1024:.1f} KB" if len(b) < 10485760 else f"{len(b) / 1048576:.1f} MB"
        if label == "text":
            t = b[:200].decode("utf-8", "replace").replace("\r", " ").replace("\n", " ")
            return f"(BLOB {size}) {t}"
        return f"(BLOB {size} · {label})"
    if hasattr(v, "read"):
        try:
            return ser(v.read())
        except Exception:
            return "(LOB)"
    return str(v)


def kind_of(v) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float, Decimal)):
        return "number"
    if isinstance(v, dt.datetime):
        return "datetime"
    if isinstance(v, dt.date):
        return "date"
    if isinstance(v, dt.time):
        return "time"
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "blob"
    return "text"


_BOOL_T = re.compile(r"^\s*(BOOL|BOOLEAN|YESNO|LOGICAL|BIT(\s*\(\s*1\s*\))?)\s*$", re.I)
_BLOB_T = re.compile(r"BLOB|BYTEA|BINARY|IMAGE|\bRAW\b|LONGVARBINARY|OLEOBJECT|VARBINARY", re.I)


def kind_from_type(t: str):
    """display kind from the declared column type (None = decide from the values)"""
    t = (t or "").strip()
    if not t:
        return None
    u = t.upper()
    if _BOOL_T.match(u):
        return "bool"
    if re.search(r"SUB_TYPE\s+(TEXT|1)\b", u) or re.search(r"TEXT|CLOB|CHAR", u):
        return None
    if _BLOB_T.search(u):
        return "blob"
    if re.match(r"^(TIMESTAMP|DATETIME|SMALLDATETIME|DATETIME2|DATETIMEOFFSET)\b", u):
        return "datetime"
    if re.match(r"^DATE\b", u):
        return "date"
    if re.match(r"^TIME\b", u):
        return "time"
    return None


def blob_kind(b: bytes):
    """(label, mime) guessed from the first bytes"""
    sig = [(b"\x89PNG", "PNG image", "image/png"), (b"\xff\xd8\xff", "JPEG image", "image/jpeg"), (b"GIF8", "GIF image", "image/gif"),
           (b"BM", "BMP image", "image/bmp"), (b"%PDF", "PDF document", "application/pdf"), (b"PK\x03\x04", "ZIP archive", "application/zip"),
           (b"RIFF", "RIFF (WEBP/WAV)", "application/octet-stream"), (b"<svg", "SVG image", "image/svg+xml"), (b"\x1f\x8b", "GZIP", "application/gzip")]
    for s, label, mime in sig:
        if b.startswith(s):
            if s == b"RIFF" and b[8:12] == b"WEBP":
                return "WEBP image", "image/webp"
            return label, mime
    head = b[:4096]
    try:
        txt = head.decode("utf-8")
        if all(ch.isprintable() or ch in "\r\n\t" for ch in txt[:2000]):
            return "text", "text/plain"
    except UnicodeDecodeError:
        if len(head) < 4096 or True:
            pass
    return "binary", "application/octet-stream"


def column_kinds(columns, rows) -> list:
    kinds = []
    for i in range(len(columns)):
        k = "text"
        for r in rows[:200]:
            if r[i] is not None:
                k = kind_of(r[i])
                break
        kinds.append(k)
    return kinds


def column_scales(columns, rows) -> list:
    """number of decimal places of numeric columns, from the values: 0 = whole numbers, n = decimal places,
    -1 = decimal number of unknown scale (float), None = not a number"""
    out = []
    for i in range(len(columns)):
        sc = None
        for r in rows[:200]:
            v = r[i]
            if v is None or isinstance(v, bool):
                continue
            if isinstance(v, int):
                sc = 0 if sc is None else sc
            elif isinstance(v, Decimal):
                e = v.as_tuple().exponent if v.is_finite() else 0
                d = max(0, -e) if isinstance(e, int) else 0
                sc = d if sc in (None, 0) or (sc >= 0 and d > sc) else sc
            elif isinstance(v, float):
                sc = -1
            else:
                sc = None
                break
        out.append(sc)
    return out


_NUM_T = re.compile(r"^\s*(NUMERIC|DECIMAL|DEC|NUMBER|MONEY|SMALLMONEY)\b\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?", re.I)
_INT_T = re.compile(r"^\s*(INT|INTEGER|SMALLINT|BIGINT|TINYINT|MEDIUMINT|INT2|INT4|INT8|INT64|SERIAL|BIGSERIAL|SMALLSERIAL|COUNTER|AUTOINCREMENT|LONG)\b", re.I)
_FLOAT_T = re.compile(r"^\s*(FLOAT|DOUBLE|REAL|DOUBLE\s+PRECISION|BINARY_FLOAT|BINARY_DOUBLE|SINGLE|D_FLOAT)\b", re.I)


def scale_from_type(t: str):
    """decimal places from the declared column type (None = not a number / unknown)"""
    t = t or ""
    if _INT_T.match(t):
        return 0
    m = _NUM_T.match(t)
    if m:
        if m.group(1).upper() in ("MONEY", "SMALLMONEY"):
            return 4
        if m.group(3) is not None:
            return int(m.group(3))
        return 0 if m.group(2) else -1
    if _FLOAT_T.match(t):
        return -1
    return None


def obj_to_dict(o: DbObject) -> dict:
    return dataclasses.asdict(o)


def dict_to_obj(d: dict) -> DbObject:
    return DbObject(d.get("name"), d.get("type"), d.get("schema"), d.get("extra"), d.get("parent"))


class ApiError(Exception):
    pass


# ============================================================================ sessions
class WebSession:
    def __init__(self, cfg):
        self.cfg = cfg
        self.driver = None
        self.meta = None
        self.lock = threading.RLock()
        self.results: dict = {}

    @property
    def connected(self):
        return self.driver is not None and self.driver.connected

    def public(self):
        c = json.loads(json.dumps(self.cfg, default=str))
        c.get("params", {}).pop("password", None)
        cls = drivers.BY_KEY.get(c.get("driver"))
        c["driver_name"] = cls.display if cls else c.get("driver")
        c["connected"] = self.connected
        c["has_password"] = bool(self.cfg.get("params", {}).get("password"))
        if self.connected:
            d = self.driver
            c["server_version"] = d.server_version
            c["autocommit"] = d.autocommit
            c["supports_schemas"] = d.supports_schemas
            c["dialect"] = d.dialect
            c["default_schema"] = _safe(d.default_schema) if d.supports_schemas else None
            c["object_types"] = list(d.object_types)
            c["domain_editor"] = bool(d.domain_editor)
            c["selectable_types"] = list(d.selectable_types)
        return c

    def store(self, rs) -> str:
        if self.driver is not None and self.driver.key == "sqlite" and rs.cursor is not None:
            # an unfinished SQLite statement keeps the file locked for other programs
            real = rs.cursor
            held = [tuple(r) for r in real.fetchmany(SQLITE_KEEP_ROWS + 1)]
            rq = None
            if len(held) > SQLITE_KEEP_ROWS:
                rq = RequeryCursor.make(self.driver.conn, rs, len(rs.rows))
                if rq is None:
                    held += [tuple(r) for r in real.fetchall()]
            rs.cursor = rq or ListCursor(held)
            del held
            _safe(real.close)
        rid = uuid.uuid4().hex[:12]
        rs.touched = time.time()
        self.results[rid] = rs
        now = time.time()
        for old in [k for k, v in self.results.items() if now - getattr(v, "touched", now) > RESULT_IDLE_SECONDS]:
            self.close_result(old)
        while len(self.results) > MAX_STORED_RESULTS:
            self.close_result(next(iter(self.results)))
        return rid

    def close_result(self, rid):
        rs = self.results.pop(rid, None)
        if rs is not None and rs.cursor is not None:
            try:
                rs.cursor.close()
            except Exception:
                pass

    def close(self):
        for rid in list(self.results):
            self.close_result(rid)
        if self.driver:
            self.driver.close()
        self.driver = None
        self.meta = None


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


def call_sql(d, obj: DbObject) -> str:
    q = d.qname(obj.name if not isinstance(obj.extra, dict) or "name" not in obj.extra else obj.extra["name"],
                obj.schema)
    if obj.type == M.FUNCTION:
        args = "()"
        if isinstance(obj.extra, dict) and obj.extra.get("args"):
            args = "(" + ", ".join(f"/* {a.strip()} */ NULL" for a in obj.extra["args"].split(",")) + ")"
        return f"SELECT {q}{args}" + (" FROM DUAL" if d.dialect == "oracle" else
                                      " FROM RDB$DATABASE" if d.dialect == "firebird" else "")
    return {
        "mssql": f"EXEC {q}",
        "mysql": f"CALL {q}()",
        "postgres": f"CALL {q}()",
        "oracle": f"BEGIN\n  {q};\nEND;",
        "firebird": f"SELECT * FROM {q}\n-- or for non-selectable procedures: EXECUTE PROCEDURE {q}",
        "access": f"EXEC {q}",
    }.get(d.dialect, f"CALL {q}")


# ============================================================================ application
from .tools_api import ToolsApi  # noqa: E402


class App(ToolsApi):
    shell_kind = ""                  # (defaults of the class: the program in a window of its own – see __init__)
    shell = None
    last_seen = 0.0
    quit_event = threading.Event()

    def __init__(self):
        self.token = secrets.token_urlsafe(24)
        self.sessions: dict = {}
        # the program in a window of its own (datakrator.desktop): "pywebview" / "appmode" and the object that opens,
        # focuses and closes its windows, shows the dialogs of the system and saves downloads (None: a browser)
        self.shell_kind = ""
        self.shell = None
        self.last_seen = 0.0                 # (the last request of a page – X-DBW-Page: the app-mode window is still open)
        self.quit_event = threading.Event()  # (the program should end: an update is being installed)
        self.glock = threading.Lock()
        self._ws_lock = threading.Lock()
        for c in config.load_connections():
            self.sessions[c["id"]] = WebSession(c)

    def save(self):
        config.save_connections([s.cfg for s in self.sessions.values() if not s.cfg.get("transient")])

    def sess(self, cid, need_connection=True) -> WebSession:
        s = self.sessions.get(cid)
        if s is None:
            raise ApiError("Unknown connection")
        if need_connection and not s.connected:
            raise ApiError(f"Connection '{s.cfg.get('name')}' is not open")
        return s

    # ------------------------------------------------------------------ meta
    def api_info(self, body):
        return {"version": __version__}

    # ---- Help ▸ About and Help ▸ Check for updates
    def api_app_about(self, body):
        from . import about
        r = about.report(self)
        r["text"] = about.as_text(r)
        r["update_repo"] = __import__("datakrator.web.updates", fromlist=["x"]).default_repo()
        return r

    def api_app_check_update(self, body):
        from . import updates
        try:
            return updates.check(str(body.get("repo") or "").strip())
        except updates.UpdateError as e:
            # (not an error of the request: no GitHub, no internet – said in the answer, so the quiet check at the
            # start leaves no failed request in the console of the page)
            return {"error": str(e), "unavailable": True}

    def api_app_update_install(self, body):
        """downloads the installer of the newest release (checked again here – the page names no file) and starts it;
        the program closes so that the installer can replace it"""
        from . import updates
        try:
            info = updates.check(str(body.get("repo") or "").strip())
            if not info["newer"]:
                raise ApiError(f"This is the newest version ({info['current']})")
            if not info["asset"]:
                raise ApiError("The release has no file for this program – open its page")
            if info["kind"] == "appimage" and info["can_install"]:
                path = updates.replace_appimage(info)      # (the new AppImage in the place of this one, then it starts)
                updates.restart_appimage(path)
                self.quit_soon()
                return {"path": path, "started": True, "restart": True}
            path = updates.download(info)
            if not info["can_install"]:          # (the portable program, not on Windows: the file only)
                self.__dict__.setdefault("_saved_files", set()).add(os.path.abspath(path))
                return {"path": path, "started": False}
            updates.run_installer(path)
        except updates.UpdateError as e:
            raise ApiError(str(e)) from e
        self.quit_soon()
        return {"path": path, "started": True}

    def quit_soon(self, delay: float = 1.5):
        """the program ends (the installer replaces it): its windows close, the app mode stops waiting"""
        import threading as _th

        def go():
            time.sleep(delay)
            self.quit_event.set()
            if self.shell is not None:
                try:
                    self.shell.close("main")
                except Exception:  # noqa: BLE001
                    pass
        _th.Thread(target=go, daemon=True).start()

    # ------------------------------------------------------------------ workspaces
    def api_workspace(self, body):
        """current (auto-saved) workspace + names of the saved ones"""
        with self._ws_lock:
            w = config.load_workspaces()
        return {"current": w["current"], "saved": sorted(
            [{"name": k, "saved_at": v.get("saved_at"), "tabs": len(v.get("tabs") or [])} for k, v in w["saved"].items()],
            key=lambda x: x["name"].lower())}

    # ---- data of another table for lookups in computed columns (Table[Column] in formulas)
    LOOKUP_LIMIT = 200000

    def api_lookup_table(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        name = str(body.get("table") or "").strip()
        schema = body.get("schema") or None
        if "." in name:
            sch, _, tbl = name.rpartition(".")
            if sch:
                schema, name = sch, tbl
        name = name.strip('"[]`')
        with s.lock:
            cols, real = [], name
            for cand in dict.fromkeys([name, name.upper(), name.lower()]):
                cols = _safe(d.get_columns, cand, schema) or []
                if cols:
                    real = cand
                    break
            if not cols:
                raise ApiError(f"The table {name} does not exist (lookup in a computed column).")
            use = [c for c in cols if kind_from_type(c.type) != "blob"]
            sql = f"SELECT {', '.join(d.quote(c.name) for c in use)} FROM {d.qname(real, schema)}"
            rs = d.execute(sql, max_rows=self.LOOKUP_LIMIT)[0]
            truncated = bool(rs.more)
            if rs.cursor is not None:
                _safe(rs.cursor.close)
        return {"table": real, "names": [c.name for c in use], "rows": [[ser(v) for v in r] for r in rs.rows],
                "truncated": truncated, "limit": self.LOOKUP_LIMIT}

    # ---- SQL files on this computer (open / save with real paths, recent files)
    FILE_EXT = (".sql", ".txt", ".ddl")
    MAX_FILE = 20 * 1024 * 1024

    def _file_path(self, p: str, must_exist=True) -> str:
        p = os.path.abspath(os.path.expanduser(str(p or "").strip()))
        if not p.lower().endswith(self.FILE_EXT):
            raise ApiError("Only .sql, .txt and .ddl files can be opened or saved here.")
        if must_exist and not os.path.isfile(p):
            raise ApiError(f"The file {p} does not exist.")
        return p

    def api_files_list(self, body):
        import string
        path = str(body.get("path") or "").strip()
        if not path:
            recent = config.load_recent_files()
            path = os.path.dirname(recent[0]) if recent and os.path.isdir(os.path.dirname(recent[0])) else os.path.expanduser("~")
        path = os.path.abspath(os.path.expanduser(path))
        if os.path.isfile(path):
            path = os.path.dirname(path)
        if not os.path.isdir(path):
            raise ApiError(f"The folder {path} does not exist.")
        dirs, files = [], []
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name.lower())
        except OSError as e:
            raise ApiError(f"The folder {path} can not be read: {e.strerror or e}")
        show_all = bool(body.get("all"))
        # extensions of the files to list (e.g. database files for the connection dialog), else SQL files
        exts = tuple(e.lower() for e in (body.get("ext") or []) if isinstance(e, str) and re.fullmatch(r"\.[\w.]{1,12}", e))
        file_ext = exts or self.FILE_EXT
        for e in entries:
            if e.name.startswith(".") and not body.get("hidden"):
                continue
            try:
                if e.is_dir():
                    dirs.append(e.name)
                elif e.is_file() and (show_all or e.name.lower().endswith(file_ext)):
                    st = e.stat()
                    files.append({"name": e.name, "size": st.st_size, "mtime": int(st.st_mtime)})
            except OSError:
                pass
        parent = os.path.dirname(path)
        roots = [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")] if os.name == "nt" else ["/"]
        return {"path": path, "parent": parent if parent != path else None, "dirs": dirs, "files": files,
                "sep": os.sep, "home": os.path.expanduser("~"), "roots": roots}

    def api_files_native(self, body):
        """file / folder dialog of the operating system (the server runs on the user's computer)"""
        from . import nativedlg
        if not body.get("_local", True) or os.environ.get("DBW_NO_NATIVE_DIALOG"):
            return {"unsupported": True}
        mode = body.get("mode") if body.get("mode") in ("open", "folder", "save") else "open"
        if self.shell is not None and hasattr(self.shell, "file_dialog"):     # (the window of the program: its own dialog)
            return self.shell.file_dialog(mode, str(body.get("title") or "")[:200], str(body.get("filter") or "")[:300],
                                          str(body.get("path") or "")[:2000], str(body.get("wid") or "main"))
        return nativedlg.ask({"mode": mode, "title": str(body.get("title") or "")[:200],
                              "filter": str(body.get("filter") or "")[:300], "path": str(body.get("path") or "")[:2000]})

    def api_files_read(self, body):
        p = self._file_path(body.get("path"))
        if os.path.getsize(p) > self.MAX_FILE:
            raise ApiError("The file is larger than 20 MB.")
        with open(p, "rb") as f:
            raw = f.read()
        for enc in ("utf-8-sig", "cp1250", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        config.touch_recent_file(p)
        return {"path": p, "name": os.path.basename(p), "text": text.replace("\r\n", "\n")}

    def api_files_write(self, body):
        log = body.get("kind") == "log"             # a log of a tool (.log / .txt), not an SQL file: not in the recent files
        if log:
            p = os.path.abspath(os.path.expanduser(str(body.get("path") or "").strip()))
            if not p.lower().endswith((".log", ".txt")):
                raise ApiError("A log is saved as a .log or .txt file.")
        else:
            p = self._file_path(body.get("path"), must_exist=False)
        if not os.path.isdir(os.path.dirname(p)):
            raise ApiError(f"The folder {os.path.dirname(p)} does not exist.")
        if os.path.exists(p) and not body.get("overwrite"):
            return {"exists": True, "path": p}
        text = str(body.get("text") or "")
        if os.name == "nt":
            text = text.replace("\n", "\r\n")
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if not log:
            config.touch_recent_file(p)
        return {"path": p, "name": os.path.basename(p), "saved": True}

    def api_files_recent(self, body):
        out = []
        for p in config.load_recent_files():
            ok = os.path.isfile(p)
            out.append({"path": p, "name": os.path.basename(p), "dir": os.path.dirname(p), "exists": ok,
                        "mtime": int(os.path.getmtime(p)) if ok else None})
        return {"files": out}

    def api_files_forget(self, body):
        config.touch_recent_file(str(body.get("path") or ""), remove=True)
        return self.api_files_recent({})

    # ---- sets of query parameter values (shared by all queries, matched by parameter names)
    def api_param_sets(self, body):
        with self._ws_lock:
            return {"sets": config.load_param_sets()}

    def api_param_sets_save(self, body):
        import datetime
        with self._ws_lock:
            return {"sets": config.store_param_set(body.get("values") or {}, body.get("name"),
                                                   datetime.datetime.now().isoformat(timespec="seconds"))}

    def api_param_sets_update(self, body):
        with self._ws_lock:
            return {"sets": config.update_param_set(str(body.get("id") or ""), body.get("name"), bool(body.get("delete")))}

    def api_workspace_autosave(self, body):
        with self._ws_lock:
            w = config.load_workspaces()
            w["current"] = body.get("state")
            config.save_workspaces(w)
        return {"ok": True}

    def api_workspace_save(self, body):
        name = (body.get("name") or "").strip()
        if not name:
            raise ApiError("The workspace needs a name.")
        st = dict(body.get("state") or {})
        st["saved_at"] = time.strftime("%Y-%m-%d %H:%M")
        with self._ws_lock:
            w = config.load_workspaces()
            w["saved"][name] = st
            config.save_workspaces(w)
        return {"ok": True}

    def api_workspace_load(self, body):
        with self._ws_lock:
            w = config.load_workspaces()
        st = w["saved"].get(body.get("name") or "")
        if st is None:
            raise ApiError(f"Workspace \"{body.get('name')}\" does not exist.")
        return st

    def api_workspace_delete(self, body):
        with self._ws_lock:
            w = config.load_workspaces()
            w["saved"].pop(body.get("name") or "", None)
            config.save_workspaces(w)
        return {"ok": True}

    def api_drivers(self, body):
        return [{"key": d.key, "name": d.display, "hint": d.module_hint, "dialect": d.dialect,
                 "params": [dataclasses.asdict(p) for p in d.params]} for d in drivers.DRIVERS]

    # ------------------------------------------------------------------ connections
    # ---- a tab moved to another window: its whole state (also the rows of results) waits here for the new page
    def api_filedb_status(self, body):
        """a file connection: is a file of the table open in another program now, or changed since it was read"""
        s = self.sess(body.get("conn"))
        d = s.driver
        if not hasattr(d, "open_elsewhere"):
            return {}
        with s.lock:
            if body.get("sql") is not None:
                # the tables a statement names (a word of the statement, quoted or not): the files it would write
                import re as _re
                words = {w.lower() for w in _re.findall(r'[\w$]+', body["sql"], _re.UNICODE)}
                info = getattr(d, "tables_info", None)
                names = [t for t in (info or {}) if t.lower() in words]
                paths = d._paths_of(names) if info is not None else d._files()
            else:
                paths = d._paths_of([body["table"]]) if body.get("table") else d._files()
            stamp = d._stamp_now()
            return {"writable": bool(getattr(d, "writable", False)), "busy": [list(x) for x in d.open_elsewhere(paths)],
                    "changed": stamp != d._stamp}

    # ---- windows of single tabs (?tab=): reopened at the next start when they were open as the program closed
    WINDOW_ALIVE = 10          # s without a sign of life: the window is gone
    WINDOW_TOGETHER = 3        # s: windows closed this close to the main window were closed with it (the program closed)

    def _windows(self):
        return self.__dict__.setdefault("_wins", {})

    def api_windows_put(self, body):
        import time as _time
        wid = str(body.get("wid") or "")
        if not wid:
            raise ApiError("wid")
        if wid in self.__dict__.setdefault("_wins_dropped", set()):
            return {"ok": False}               # (closed on purpose: a late sign of life of its page does not bring it back)
        self._windows()[wid] = {"state": body.get("state"), "seen": _time.time(), "closed": _time.time() if body.get("closed") else None}
        return {"ok": True}

    # ---- the program in a window of its own (datakrator.desktop): its windows are opened, focused and closed by it
    def _shell(self):
        if self.shell is None:
            raise ApiError("Not in the window of the program")
        return self.shell

    def api_desktop_open_window(self, body):
        url = str(body.get("url") or "")
        if not (url.startswith("/?tab=") or url.startswith("/static/docs/")):
            raise ApiError("Only a window of a tab of this program (or of its user guide)")
        geo = body.get("geo") if isinstance(body.get("geo"), list) and len(body.get("geo")) == 4 else None
        self._shell().open_window(url, [int(x) for x in geo] if geo else None, str(body.get("title") or "Datakrator")[:200])
        return {"ok": True}

    def api_desktop_focus(self, body):
        return {"ok": bool(self._shell().focus(str(body.get("wid") or "main")))}

    def api_desktop_close(self, body):
        self._shell().close(str(body.get("wid") or ""))
        return {"ok": True}

    def api_desktop_title(self, body):
        self._shell().title(str(body.get("wid") or "main"), str(body.get("title") or "Datakrator")[:200])
        return {"ok": True}

    def api_desktop_save_download(self, body):
        """a download of the page (an export, a file): the Save dialog of the system, then written here – not over a
        file that is open in another program"""
        import base64
        from ..drivers.filedb import lock_owners
        shell = self._shell()
        name = os.path.basename(str(body.get("name") or "download"))
        data = base64.b64decode(body.get("data") or "")
        r = shell.file_dialog("save", "Save the file", "", "", str(body.get("wid") or "main"), save_name=name)
        path = r.get("path") if isinstance(r, dict) else None
        if not path:
            return {"path": None}
        busy = lock_owners([path]) if os.path.isfile(path) else []
        if busy:
            raise ApiError(f"{busy[0][0]} is open in {busy[0][1]} – close it there first (it can not be written while it is open, "
                           f"or that program would save its own copy over it)")
        try:
            with open(path, "wb") as f:
                f.write(data)
        except PermissionError as e:
            raise ApiError(f"The file can not be written (is it open in another program?): {e}") from e
        self.__dict__.setdefault("_saved_files", set()).add(os.path.abspath(path))
        return {"path": path, "bytes": len(data)}

    def api_desktop_post(self, body):
        """a message to the other windows of the program (what a BroadcastChannel does in a browser)"""
        self._shell().post(str(body.get("from") or ""), body.get("msg"))
        return {"ok": True}

    def api_desktop_raise(self, body):
        """a second start of the program: the window that is open comes to the front instead"""
        if self.shell is not None:
            self.shell.focus("main")
        return {"ok": True, "shell": self.shell_kind, "page_idle": round(time.time() - self.last_seen, 1) if self.last_seen else None}

    def api_windows_list(self, body):
        """the windows of single tabs open now (for the Window menu): their id and title"""
        import time as _time
        now = _time.time()
        return {"windows": [{"wid": k, "title": (w.get("state") or {}).get("title") or "", "tabs": len((w.get("state") or {}).get("tabs") or [])}
                            for k, w in self._windows().items() if w["closed"] is None and now - w["seen"] < self.WINDOW_ALIVE]}

    def api_windows_get(self, body):
        w = self._windows().get(str(body.get("wid") or ""))
        return {"state": w["state"] if w else None}

    def api_windows_drop(self, body):
        wid = str(body.get("wid") or "")
        self._windows().pop(wid, None)
        if wid:
            self.__dict__.setdefault("_wins_dropped", set()).add(wid)
        return {"ok": True}

    def api_windows_main_closed(self, body):
        """the main window closes: the windows open now (or closing with it) are remembered for the next start"""
        import time as _time
        now = _time.time()
        wins = self._windows()
        geo = body.get("geo") or {}             # (the program in its own window: where each window was, {wid: [x, y, w, h]})
        keep = [dict(w["state"], geo=geo.get(k)) for k, w in wins.items() if w.get("state") and (
            (w["closed"] is None and now - w["seen"] < self.WINDOW_ALIVE) or (w["closed"] and abs(now - w["closed"]) <= self.WINDOW_TOGETHER))]
        for k in [k for k, w in wins.items() if w["closed"]]:
            del wins[k]
        with self._ws_lock:
            w = config.load_workspaces()
            w["windows"] = [{"state": st} for st in keep]
            config.save_workspaces(w)
        return {"ok": True, "windows": len(keep)}

    def api_windows_reopen(self, body):
        """at the start of the main window: the windows to open again (once) – not those still open"""
        import time as _time
        now = _time.time()
        alive = [w for w in self._windows().values() if w["closed"] is None and now - w["seen"] < self.WINDOW_ALIVE]
        with self._ws_lock:
            w = config.load_workspaces()
            saved = w.pop("windows", None) or []
            if saved:
                config.save_workspaces(w)
        return {"windows": [] if alive else [x["state"] for x in saved if x.get("state")]}

    def api_handoff_put(self, body):
        import secrets
        import time as _time
        box = self.__dict__.setdefault("_handoffs", {})
        now = _time.time()
        for k in [k for k, (t, _) in box.items() if now - t > 600]:      # (not taken in 10 minutes)
            box.pop(k, None)
        hid = secrets.token_urlsafe(12)
        box[hid] = (now, body.get("data"))
        return {"id": hid}

    def api_handoff_take(self, body):
        box = self.__dict__.setdefault("_handoffs", {})
        item = box.pop(body.get("id") or "", None)
        return {"data": item[1] if item else None}

    def api_os_open(self, body):
        """opens the folder (or the file) of a file connection in the program of the system – this computer only"""
        import subprocess
        import sys as _sys
        if body.get("path"):          # a file the export saved (only those: opening a file can run a program)
            path = os.path.abspath(os.path.expanduser(str(body["path"])))
            if path not in self.__dict__.setdefault("_saved_files", set()):
                raise ApiError("Only a file saved by an export can be opened here")
            drv, p = "export", {}
            file, folder = path, os.path.dirname(path)
        else:
            s = self.sessions.get(body.get("conn"))
            if s is None:
                raise ApiError("Unknown connection")
            p = s.cfg.get("params", {})
            drv = s.cfg.get("driver")
        if drv == "export":
            pass
        elif drv in ("csv", "dbase"):
            folder, file = p.get("folder"), None
        elif drv in ("excel", "sqlite", "access"):
            file = p.get("file") or p.get("database")
            folder = os.path.dirname(os.path.abspath(file)) if file else None
        else:
            raise ApiError("This connection has no file on this computer")
        target = file if body.get("what") == "file" else folder
        if not target or not os.path.exists(target):
            raise ApiError(f"{target or 'The file'} does not exist")
        cmd = os.environ.get("DBW_OPEN_COMMAND")          # (tests: a command that only records the call)
        try:
            if cmd:
                subprocess.Popen([cmd, target])
            elif _sys.platform.startswith("win"):
                if body.get("what") != "file" and file:
                    subprocess.Popen(["explorer", "/select,", os.path.abspath(file)])
                else:
                    os.startfile(target)          # noqa: S606
            elif _sys.platform == "darwin":
                subprocess.Popen(["open", "-R", file] if body.get("what") != "file" and file else ["open", target])
            else:
                subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise ApiError(f"The folder could not be opened ({e}) – it is {target}") from e
        return {"opened": target}

    def api_fs_locks(self, body):
        """is a file open in another program (Excel, LibreOffice: its lock file)? → busy: [[name, program]]"""
        from ..drivers.filedb import lock_owners
        path = os.path.abspath(os.path.expanduser((body.get("path") or "").strip().strip('"')))
        out = {"busy": [list(x) for x in lock_owners([path])] if os.path.isfile(path) else [], "exists": os.path.isfile(path),
               "folder": os.path.isdir(os.path.dirname(path) or "."), "path": path}
        if body.get("head") and out["exists"]:          # (the first line: the columns of a CSV file to append to)
            try:
                with open(path, "rb") as f:
                    raw = f.read(65536)
                line = raw.split(b"\n", 1)[0].rstrip(b"\r")
                if line.startswith(b"\xef\xbb\xbf"):
                    line = line[3:]
                try:
                    out["head"] = line.decode("utf-8")
                except UnicodeDecodeError:
                    out["head"] = line.decode("cp1250", errors="replace")
            except OSError:
                out["head"] = None
        return out

    def api_export_save_file(self, body):
        """the export written to a file on disk (the web version too, not only a download of the browser); not over a
        file open in another program; an existing file only with overwrite (else exists: true, nothing written)"""
        import base64
        import tempfile
        from ..drivers.filedb import lock_owners
        path = os.path.abspath(os.path.expanduser((body.get("path") or "").strip().strip('"')))
        if not body.get("path") or os.path.isdir(path):
            raise ApiError("Choose the file to save to (a folder and a file name)")
        folder = os.path.dirname(path)
        if not os.path.isdir(folder):
            raise ApiError(f"The folder {folder} does not exist")
        if os.path.isfile(path):
            busy = lock_owners([path])
            if busy:
                raise ApiError(f"{busy[0][0]} is open in {busy[0][1]} – close it there first (it can not be written while it is open, "
                               f"or that program would save its own copy over it)")
            if not body.get("overwrite") and not body.get("append"):
                return {"exists": True, "path": path}
        data = base64.b64decode(body.get("data") or "")
        appended = False
        compress = body.get("compress") or ""
        if compress:
            if body.get("append"):
                raise ApiError("A compressed file can not be appended to")
            inner = os.path.basename(path)
            inner = inner[: -len("." + compress)] if inner.lower().endswith("." + compress) else inner
            if compress == "gz":
                import gzip
                data = gzip.compress(data, compresslevel=6, mtime=0)
            elif compress == "zip":
                import io
                import zipfile
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    z.writestr(zipfile.ZipInfo(inner, date_time=__import__("time").localtime()[:6]), data, compress_type=zipfile.ZIP_DEFLATED)
                data = buf.getvalue()
            else:
                raise ApiError(f"Unknown compression: {compress}")
        if body.get("append") and os.path.isfile(path):
            # the rows at the end of the file that is there (a CSV export without its header): on a new line, in the
            # line ending of the file
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 4096))
                tail = f.read()
            nl = b"\r\n" if b"\r\n" in tail or (not tail and b"\r\n" in data) else b"\n"
            if data.startswith(b"\xef\xbb\xbf"):
                data = data[3:]
            if tail and not tail.endswith(b"\n"):
                data = nl + data
            try:
                with open(path, "ab") as f:
                    f.write(data)
            except PermissionError as e:
                raise ApiError(f"The file can not be written (is it open in another program?): {e}") from e
            self.__dict__.setdefault("_saved_files", set()).add(path)
            return {"path": path, "bytes": len(data), "appended": True}
        fd, tmp = tempfile.mkstemp(prefix=".dbw-", dir=folder)     # (written whole, then put in place: never half a file)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            if os.path.isfile(path):                                  # (the permissions of the file it replaces …)
                mode = os.stat(path).st_mode & 0o7777
            else:                                                     # (… or the usual ones of a new file)
                um = os.umask(0)
                os.umask(um)
                mode = 0o666 & ~um
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        except PermissionError as e:
            raise ApiError(f"The file can not be written (is it open in another program?): {e}") from e
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.__dict__.setdefault("_saved_files", set()).add(path)
        return {"path": path, "bytes": len(data), "appended": appended}

    def api_export_add_sheet(self, body):
        """the export to Excel as a new sheet of an existing workbook (the workbook made in the page, base64)"""
        import base64
        from ..drivers.filedb import add_sheet
        path = os.path.abspath(os.path.expanduser((body.get("path") or "").strip().strip('"')))
        if not path.lower().endswith((".xlsx", ".xlsm")):
            raise ApiError("Choose an Excel workbook (.xlsx / .xlsm)")
        if not os.path.isfile(path):
            raise ApiError(f"The workbook {path} does not exist")
        from ..drivers.filedb import lock_owners
        busy = lock_owners([path])
        if busy:      # (that program would save its own copy over the new sheet)
            raise ApiError(f"{busy[0][0]} is open in {busy[0][1]} – close it there first (when it saves, the new sheet would be lost)")
        try:
            name, replaced = add_sheet(path, base64.b64decode(body.get("data") or ""), body.get("sheet") or "Sheet", bool(body.get("replace")))
        except ImportError as e:
            raise ApiError("Adding a sheet needs the Python package openpyxl (pip install openpyxl)") from e
        except PermissionError as e:
            raise ApiError(f"The workbook can not be written (is it open in Excel?): {e}") from e
        except RuntimeError as e:
            raise ApiError(str(e)) from e
        return {"path": path, "sheet": name, "replaced": replaced}

    def api_connections(self, body):
        return [s.public() for s in self.sessions.values() if not s.cfg.get("transient")]

    def api_save_connection(self, body):
        cfg = body["cfg"]
        cid = cfg.get("id")
        if cid and cid in self.sessions:
            s = self.sessions[cid]
            old_pw = s.cfg.get("params", {}).get("password")
            if not cfg.get("params", {}).get("password") and old_pw:
                cfg.setdefault("params", {})["password"] = old_pw
            s.cfg.update(cfg)
        else:
            base = config.new_connection(cfg.get("driver", "sqlite"))
            base.update(cfg)
            base["id"] = base.get("id") or str(uuid.uuid4())
            s = WebSession(base)
            self.sessions[base["id"]] = s
        self.save()  # the password is written to disk only when save_password is set
        return s.public()

    def api_delete_connection(self, body):
        s = self.sess(body["id"], False)
        with s.lock:
            s.close()
        self.sessions.pop(body["id"], None)
        self.save()
        return {"ok": True}

    def api_test_connection(self, body):
        cfg = body["cfg"]
        d = drivers.create(cfg["driver"])
        if hasattr(d, "bind_server"):
            d.bind_server(self)
        params = dict(cfg.get("params", {}))
        if not params.get("password") and cfg.get("id") in self.sessions:
            params["password"] = self.sessions[cfg["id"]].cfg.get("params", {}).get("password", "")
        d.connect(params)
        v = d.server_version
        d.close()
        return {"server_version": v}

    def api_connect(self, body):
        s = self.sess(body["id"], False)
        with s.lock:
            if s.connected:
                return s.public()
            params = dict(s.cfg.get("params", {}))
            if body.get("password") is not None:
                params["password"] = body["password"]
            d = drivers.create(s.cfg["driver"])
            d.autocommit = s.cfg.get("autocommit", True)
            if hasattr(d, "bind_server"):          # a cross-database connection uses the other connections
                d.bind_server(self)
            d.connect(params)
            s.driver = d
            s.params = params              # the tools open their own connections with the same settings
            s.meta = MetadataCache(d)
            info = s.public()
            info["load_errors"] = getattr(d, "load_errors", [])
            return info

    def api_disconnect(self, body):
        s = self.sess(body["id"], False)
        with s.lock:
            s.close()
        return s.public()

    # ------------------------------------------------------------------ navigator
    def api_tree(self, body):
        s = self.sess(body["conn"])
        n = body.get("node") or {"kind": "conn"}
        d = s.driver
        out = []
        with s.lock:
            kind = n.get("kind")
            system = bool(body.get("system"))
            if kind == "conn" and d.supports_schemas:
                default = _safe(d.default_schema)
                schemas = d.list_schemas(True) if system else s.meta.schemas()
                label = getattr(d, "schema_label", None)
                for sc in sorted(schemas, key=lambda x: (x != default, x.lower())) if not label else schemas:
                    out.append({"kind": "schema", "label": label(sc) if label else sc, "schema": sc, "default": sc == default})
            elif kind in ("conn", "schema"):
                for t in d.object_types:
                    # the numbers of objects are read afterwards, in the background (tree_names)
                    out.append({"kind": "folder", "label": M.TYPE_LABELS.get(t, t), "otype": t, "schema": n.get("schema"),
                                "counted": True})
                if system and type(d).system_objects is not drivers.Driver.system_objects:
                    out.append({"kind": "folder", "label": "System tables", "otype": "system",
                                "schema": n.get("schema"), "system": True, "counted": True})
            elif kind == "folder":
                objs = d.system_objects(n.get("schema")) if n["otype"] == "system" else d.list_objects(n["otype"], n.get("schema"))
                for o in objs:
                    if n["otype"] == "system" and o.extra is None:
                        o.extra = {"system": True}
                    st = o.extra.get("status") if isinstance(o.extra, dict) else None
                    out.append({"kind": "object", "label": o.name, "obj": obj_to_dict(o),
                                "invalid": st == "INVALID", "leaf": o.type not in M.DATA_TYPES})
            elif kind == "object":
                o = dict_to_obj(n["obj"])
                for c in d.get_columns(o.name, o.schema):
                    out.append({"kind": "column", "label": c.name, "type": c.type, "pk": c.pk,
                                "nullable": c.nullable, "leaf": True})
        return out

    def api_tree_names(self, body):
        """names of the objects of one group – the navigator counts them in the background before the group is opened"""
        s = self.sess(body["conn"])
        d = s.driver
        otype = str(body.get("otype") or "")
        if otype != "system" and otype not in d.object_types:
            raise ApiError(f"Unknown object type {otype}")
        with s.lock:
            objs = d.system_objects(body.get("schema")) if otype == "system" else d.list_objects(otype, body.get("schema"))
        return {"otype": otype, "names": [o.name for o in objs]}

    # ------------------------------------------------------------------ data
    def _result_payload(self, s, rs, extra=None):
        rid = s.store(rs) if rs.more else None
        p = {"columns": rs.columns, "kinds": column_kinds(rs.columns, rs.rows), "scales": column_scales(rs.columns, rs.rows),
             "rows": [[ser(v) for v in r] for r in rs.rows], "more": rs.more, "rid": rid,
             "rowcount": rs.rowcount, "message": rs.message, "elapsed": round(rs.elapsed, 4)}
        if rid:
            rs.rows = []   # the client has them; only the cursor position is kept
        if extra:
            kk = extra.pop("_kinds", None)
            ss = extra.pop("_scales", None)
            p.update(extra)
            if kk:
                p["kinds"] = [kk.get(c) or k for c, k in zip(rs.columns, p["kinds"])]
            if ss:   # the declared column type knows the scale better than the values
                p["scales"] = [ss.get(c) if ss.get(c) is not None else v for c, v in zip(rs.columns, p["scales"])]
        return p

    def api_open(self, body):
        """Data of a table or view."""
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        limit = int(body.get("limit") or 5000)
        with s.lock:
            cols = []
            try:
                cols = d.get_columns(o.name, o.schema)
            except Exception:
                pass
            types = {c.name: c.type for c in cols}
            where = (body.get("where") or "").strip()
            params = []
            match = body.get("match") or {}
            if match:
                mw, params = d.build_where(list(match), [self._coerce(v, types.get(k, "")) for k, v in match.items()])
                where = f"({where}) AND {mw}" if where else mw
            sql = d.select_sql(o.name, o.schema, where, body.get("order") or "")
            rs = d.execute(sql, params or None, max_rows=limit)[0]
            fkmap = {}
            fks = []
            if o.type == M.TABLE:
                try:
                    fks = d.get_foreign_keys(o.name, o.schema)
                except Exception:
                    fks = []
                for fk in fks:
                    for i, c in enumerate(fk.columns):
                        fkmap.setdefault(c, {"name": fk.name, "table": fk.ref_table, "schema": fk.ref_schema or o.schema,
                                             "column": fk.ref_columns[i], "columns": fk.columns, "ref_columns": fk.ref_columns})
            meta = [{"name": c.name, "type": c.type, "pk": c.pk, "nullable": c.nullable, "fk": fkmap.get(c.name),
                     "autoinc": c.autoinc, "default": c.default, "computed": c.computed} for c in cols]
            pk = [c.name for c in cols if c.pk]
            if o.type == M.TABLE and not pk:
                pk = _safe(d.get_primary_key, o.name, o.schema) or []
            editable = o.type == M.TABLE and not (isinstance(o.extra, dict) and o.extra.get("system"))
            payload_kinds = {c.name: kind_from_type(c.type) for c in cols}
            return self._result_payload(s, rs, {"sql": sql, "col_meta": meta, "pk": pk, "editable": editable, "_kinds": payload_kinds,
                                                "_scales": {c.name: scale_from_type(c.type) for c in cols},
                                                "match": match})

    def _statements_to_run(self, d, body):
        stmts = d.split(body.get("sql", ""))
        if body.get("mode", "current") == "current":
            st = statement_at(stmts, int(body.get("pos") or 0))
            stmts = [st] if st else []
        return stmts

    def api_query_params(self, body):
        """names of the :parameters used by the statements that would run (procedural code is skipped)
        and the data type guessed for each one"""
        s = self.sess(body["conn"])
        d = s.driver
        names = []
        for st in self._statements_to_run(d, body):
            if d.is_code(st.text):
                continue
            for n in param_names(st.text):
                if n.upper() not in [x.upper() for x in names]:
                    names.append(n)
        types, errors = {}, []
        if names:
            stmts = self._statements_to_run(d, body)
            with s.lock:
                # is the SQL valid? (compiled without running; after DDL the later statements may depend on it)
                for st in stmts:
                    if d.is_code(st.text):
                        continue
                    err = None
                    try:
                        err = d.check_sql(st.text)
                    except Exception:  # noqa: BLE001 – a failing check must not block the query
                        err = None
                    if err:
                        errors.append({"sql": st.text, "start": st.start, "end": st.end, "error": err})
                    if re.match(r"^\s*(CREATE|ALTER|DROP|RECREATE|TRUNCATE|RENAME)\b", st.text, re.I):
                        break
                try:
                    types = self._param_types(d, [st.text for st in stmts if not d.is_code(st.text)])
                except Exception:   # the guess is only a convenience
                    pass
        return {"names": names, "types": types, "errors": errors}

    @staticmethod
    def _param_types(d, texts) -> dict:
        """{NAME: {type, sql_type, source}} guessed from where each parameter stands (column compared with, CAST …)"""
        cols_cache, rout_cache, fk_cache, names, dom_cache = {}, {}, {}, {}, {}
        domains = None

        def base_type(ty):
            """(type, domain|None): the data type of a domain instead of its name"""
            nonlocal domains
            if domains is None:
                domains = {str(x).upper() for x in (_safe(d.list_domains, None) or [])}
            key = (ty or "").strip().strip('"[]`').upper()
            if not key or key not in domains:
                return ty, None
            if key not in dom_cache:
                base = None
                for cand in dict.fromkeys([ty.strip().strip('"[]`'), key, key.lower()]):
                    base = _safe(d.domain_base_type, cand, None)
                    if base:
                        break
                dom_cache[key] = base
            return (dom_cache[key], ty) if dom_cache[key] else (ty, None)

        def fk_of(table, col):
            """rows to choose from: the referenced table when table.col is a one-column foreign key,
            the table itself when table.col is its (one-column) primary key"""
            key = table.upper()
            if key not in fk_cache:
                fk_cache[key] = _safe(d.get_foreign_keys, names.get(key, table), None) or []
            for fk in fk_cache[key]:
                if len(fk.columns) == 1 and fk.columns[0].upper() == col.upper():
                    return {"table": fk.ref_table, "schema": fk.ref_schema, "column": fk.ref_columns[0]}
            cols = cols_cache.get(key) or {}
            pks = [c for c in cols.values() if c.pk]
            if len(pks) == 1 and pks[0].name.upper() == col.upper():
                return {"table": names.get(key, table), "schema": None, "column": pks[0].name, "pk": True}
            return None

        def columns(table):
            if table.upper() not in cols_cache:
                cols = []
                for cand in dict.fromkeys([table, table.upper(), table.lower()]):
                    cols = _safe(d.get_columns, cand, None) or []
                    if cols:
                        names[table.upper()] = cand
                        break
                cols_cache[table.upper()] = {c.name.upper(): c for c in cols}
            return cols_cache[table.upper()]

        def routine(name):
            if name.upper() not in rout_cache:
                r = None
                for cand in dict.fromkeys([name, name.upper(), name.lower()]):
                    r = _safe(d.get_routine_columns, cand, None)
                    if r:
                        break
                rout_cache[name.upper()] = r or {}
            return rout_cache[name.upper()]

        out = {}
        for text in texts:
            tables = statement_tables(text)
            for pname, targets in param_targets(text).items():
                best = None   # (priority, sql_type, source)
                for tg in targets:
                    found = None
                    if tg[0] == "type":
                        found = (4, tg[1], "CAST")
                    elif tg[0] == "text":
                        found = (3, None, "text pattern (LIKE, ||)")
                    elif tg[0] in ("col", "insert"):
                        if tg[0] == "insert":
                            cands = [tg[1]]
                        elif tg[1]:
                            cands = [t for t, a in tables if (a or "").upper() == tg[1].upper()] or [tg[1]]
                        else:
                            cands = [t for t, _ in tables]
                        for t in cands:
                            c = columns(t).get(tg[2].upper())
                            if c:
                                found = (2, c.type, f"{t}.{tg[2]}", fk_of(t, tg[2]))
                                break
                    elif tg[0] == "routine":
                        ins = routine(tg[1]).get("inputs") or []
                        if tg[2] < len(ins):
                            found = (2, ins[tg[2]]["type"], f"{tg[1]}({ins[tg[2]]['name']})")
                    if found and (best is None or found[0] > best[0]):
                        best = found
                    if found and len(found) > 3 and found[3] and (best is None or len(best) < 4 or not best[3]):
                        fk = found[3]                       # a foreign key column gives the lookup even after LIKE
                        best = (best[0], best[1], best[2], fk) if best and best[0] > found[0] else found
                if best and pname not in out:
                    base, dom = base_type(best[1]) if best[1] else (best[1], None)
                    out[pname] = {"type": "text" if best[0] == 3 else ui_type(base), "sql_type": base or "", "source": best[2]}
                    if dom:
                        out[pname]["domain"] = dom
                    if len(best) > 3 and best[3]:
                        out[pname]["fk"] = best[3]
        return out

    def api_query(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        limit = int(body.get("limit") or 5000)
        offset = int(body.get("offset") or 0)
        params = body.get("params") or {}
        stmts = self._statements_to_run(d, body)
        out = []
        with s.lock:
            for rid in body.get("close", []) or []:
                s.close_result(rid)
            for st in stmts:
                t0 = time.perf_counter()
                item = {"sql": st.text, "start": st.start + offset, "end": st.end + offset}
                try:
                    sql, vals = (st.text, None) if d.is_code(st.text) else bind_named(st.text, params)
                    res = d.execute(sql, vals, max_rows=limit) if vals is not None else d.execute(sql, max_rows=limit)
                    item["results"] = [self._result_payload(s, r) for r in res]
                except Exception as e:  # noqa: BLE001
                    item["error"] = str(e)
                    if d.dialect == "postgres" and not d.autocommit:
                        _safe(d.rollback)
                item["elapsed"] = round(time.perf_counter() - t0, 4)
                out.append(item)
                if "error" in item and not body.get("continue_on_error"):
                    break
        ddl = any(re.match(r"\s*(CREATE|ALTER|DROP|RENAME|RECREATE)\b", i["sql"], re.I) and "error" not in i
                  for i in out)
        if ddl:
            s.meta.clear()
        return {"statements": out, "ddl": ddl}

    def api_xdb_estimate(self, body):
        """cross-database: the number of rows of a table from the statistics of its database (the designer)"""
        s = self.sess(body["conn"])
        d = s.driver
        if not hasattr(d, "row_estimate"):
            return {"rows": None}
        try:
            return {"rows": d.row_estimate(str(body.get("table") or ""), body.get("schema"))}
        except Exception:      # noqa: BLE001
            return {"rows": None}

    def api_fetch(self, body):
        s = self.sess(body["conn"])
        rid = body["rid"]
        rs = s.results.get(rid)
        if rs is None:
            raise ApiError("The result is no longer available – run the query again")
        n = body.get("n")
        rs.touched = time.time()
        with s.lock:
            rows = s.driver.fetch_more(rs, None if n is None else int(n))
            rs.rows = []   # already sent – do not accumulate them on the server
        if not rs.more:
            s.results.pop(rid, None)
        return {"rows": [[ser(v) for v in r] for r in rows], "more": rs.more}

    def api_close_result(self, body):
        s = self.sess(body["conn"], False)
        with s.lock:
            for rid in body.get("rids", []):
                s.close_result(rid)
        return {"ok": True}

    def api_count(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        with s.lock:
            where = (body.get("where") or "").strip()
            params = []
            if body.get("match"):
                types = {c.name: c.type for c in d.get_columns(o.name, o.schema)}
                mw, params = d.build_where(list(body["match"]), [self._coerce(v, types.get(k, "")) for k, v in body["match"].items()])
                where = f"({where}) AND {mw}" if where else mw
            return {"count": d.scalar(d.count_sql(o.name, o.schema, where), params)}

    # ------------------------------------------------------------------ editing data
    @staticmethod
    def _coerce(v, coltype):
        if isinstance(v, float) and any(k in (coltype or "").upper() for k in ("NUMERIC", "DECIMAL", "NUMBER", "MONEY", "CURRENCY")):
            return Decimal(repr(v))
        if isinstance(v, bool) and not re.search(r"BOOL|BIT|LOGICAL|YESNO", (coltype or "").upper()):
            return int(v)
        return coerce(v, coltype)

    def _edit_statements(self, d, o, changes):
        cols = d.get_columns(o.name, o.schema)
        types = {c.name: c.type for c in cols}
        pk = [c.name for c in cols if c.pk] or (_safe(d.get_primary_key, o.name, o.schema) or [])
        blob = {c.name for c in cols if re.search(r"BLOB|BINARY|BYTEA|IMAGE|RAW|OLE", (c.type or "").upper())}
        out = []
        for ch in changes:
            op = ch["op"]
            try:
                if op in ("update", "delete"):
                    orig = ch.get("orig") or {}
                    keys = [k for k in (pk or [k for k in orig if k not in blob]) if k in orig]
                    if not keys:
                        raise ApiError("The row cannot be identified (no primary key)")
                    kv = [self._coerce(orig[k], types.get(k, "")) for k in keys]
                    if op == "delete":
                        out.append(d.delete_row_sql(o.name, o.schema, keys, kv))
                    else:
                        vals = {k: self._coerce(v, types.get(k, "")) for k, v in (ch.get("values") or {}).items()}
                        if vals:
                            out.append(d.update_row_sql(o.name, o.schema, keys, kv, vals))
                elif op == "insert":
                    vals = {k: self._coerce(v, types.get(k, "")) for k, v in (ch.get("values") or {}).items() if v is not None}
                    if not vals:
                        raise ApiError("The new row is empty")
                    out.append(d.insert_row_sql(o.name, o.schema, vals))
            except ValueError as e:
                raise ApiError(f"Invalid value: {e}")
        return out

    def api_edits_sql(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        with s.lock:
            st = self._edit_statements(s.driver, o, body.get("changes") or [])
        return {"statements": [f"{sql};   -- {', '.join(repr(ser(p)) for p in params)}" if params else sql + ";"
                               for sql, params in st]}

    def api_apply_edits(self, body):
        """Write all pending grid changes in ONE transaction (the client's Commit button)."""
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        with s.lock:
            st = self._edit_statements(d, o, body.get("changes") or [])
            was_auto = d.autocommit
            try:
                if was_auto:
                    d.set_autocommit(False)
                for i, (sql, params) in enumerate(st):
                    rc = d.run(sql, params)
                    if rc == 0:
                        raise ApiError(f"Change {i + 1}: the row was not found (it may have been changed "
                                       f"or deleted by another user meanwhile). Nothing was saved.\n{sql}")
                d.commit()
            except Exception:
                _safe(d.rollback)
                raise
            finally:
                if was_auto:
                    _safe(d.set_autocommit, True)
        return {"ok": True, "count": len(st)}

    # ------------------------------------------------------------------ structure
    @staticmethod
    def _col(d):
        if not d:
            return None
        return Column(d.get("name", ""), d.get("type", ""), bool(d.get("nullable", True)), d.get("default") or None,
                      bool(d.get("pk")), bool(d.get("autoinc")), d.get("comment") or None,
                      computed=(d.get("computed") or "").strip() or None,
                      charset=(d.get("charset") or "").strip() or None, collation=(d.get("collation") or "").strip() or None)

    def api_structure(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        with s.lock:
            cols = d.get_columns(o.name, o.schema)
            out = {"columns": [dataclasses.asdict(c) for c in cols], "data_types": d.data_types,
                   "type_catalog": [{"name": n, "params": p} for n, p in d.type_catalog],
                   "domains": _safe(d.list_domains, o.schema) or [], "identity": bool(d.identity_clause) or d.dialect in ("mysql", "mssql", "sqlite"),
                   "indexes": [], "fks": [], "triggers": [], "referencing": [], "uniques": [], "checks": [],
                   **self._designer_caps(d)}
            if o.type == M.TABLE:
                if d.constraint_editor:
                    out["uniques"] = _safe(d.get_unique_constraints, o.name, o.schema) or []
                    out["checks"] = _safe(d.get_check_constraints, o.name, o.schema) or []
                fk_ix = _safe(d.fk_index_names, o.name, o.schema) or set()
                out["indexes"] = [dataclasses.asdict(i) for i in (_safe(d.get_indexes, o.name, o.schema) or [])
                                  if i.name not in fk_ix]
                out["fks"] = [dataclasses.asdict(f) for f in (_safe(d.get_foreign_keys, o.name, o.schema) or [])]
                out["triggers"] = [obj_to_dict(t) for t in (_safe(d.get_table_triggers, o.name, o.schema) or [])]
                out["tables"] = [t.name for t in (_safe(d.list_objects, M.TABLE, o.schema) or [])]
                out["referencing"] = _safe(d.get_referencing, o.name, o.schema) or []
            return out

    @staticmethod
    def _designer_caps(d) -> dict:
        """what the table designer offers for this database"""
        return {"column_extras": list(d.column_extras), "constraint_editor": bool(d.constraint_editor),
                "context_defaults": d.context_defaults,
                "charsets": (_safe(d.charset_catalog) or {"default": None, "charsets": []}) if "charset" in d.column_extras else None}

    def api_routine_columns(self, body):
        """input parameters and output columns of a procedure / function that can be used in FROM"""
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        with s.lock:
            r = s.driver.get_routine_columns(o.name, o.schema)
        if r is None:
            raise ApiError(f"{o.name} cannot be used as a table in this database.")
        return r

    def api_fk_lookup(self, body):
        """rows of the referenced table for a foreign key column: search (q) or the row of one value"""
        s = self.sess(body["conn"])
        d = s.driver
        table, schema, col = body["table"], body.get("schema"), body["column"]
        limit = min(int(body.get("limit") or 50), 500)
        with s.lock:
            cols = d.get_columns(table, schema)
            types = {c.name: c.type for c in cols}
            if "value" in body:                                  # the referenced row (hover preview)
                where, params = d.build_where([col], [self._coerce(body["value"], types.get(col, ""))])
                rs = d.execute(d.select_sql(table, schema, where), params, max_rows=1)[0]
                return {"columns": rs.columns, "rows": [[ser(v) for v in r] for r in rs.rows], "key": col,
                        "kinds": [kind_from_type(types.get(c, "")) for c in rs.columns]}
            def _len(t):
                m = re.search(r"\(\s*(\d+)", t or "")
                return int(m.group(1)) if m else 1000
            binary = re.compile(r"BLOB|CLOB|IMAGE|BYTEA|BINARY|\bRAW\b|LONGVARBINARY|OLEOBJECT|XML|JSON|GEOMETRY|GEOGRAPHY", re.I)
            # columns that can be shown and searched (no BLOB / binary values)
            plain = [c for c in cols if kind_from_type(c.type) != "blob" and not binary.search(c.type or "")]
            textual = [c.name for c in plain if c.name != col and re.search(r"CHAR|TEXT|STRING", c.type or "", re.I) and _len(c.type) > 2]
            if body.get("all"):                                  # Ctrl+Space: every column of the referenced table
                long_text = re.compile(r"SUB_TYPE\s+(TEXT|1)\b|CLOB", re.I)  # shown, but not searched
                show = [col] + [c.name for c in cols if c.name != col and (c in plain or long_text.search(c.type or ""))]
            else:                                                # while typing: the key + up to 3 descriptive columns
                show = [col] + textual[:3]
                if len(show) == 1:
                    show += [c.name for c in plain if c.name != col][:3]
            q = (body.get("q") or "").strip()
            conds, params = [], []
            key_only = bool(body.get("key_only"))
            if q and key_only:                                   # typing in the cell: search in the key column only
                conds.append(f"UPPER({d.cast_text(d.quote(col))}) LIKE {d.like_param}")
                params.append(q.upper()[:250] + "%")
            elif q:
                lp = d.like_param
                pat = "%" + q.upper()[:250] + "%"
                for c in plain:                                  # the text is searched in all columns
                    is_text = re.search(r"CHAR|TEXT|STRING", c.type or "", re.I)
                    expr = d.quote(c.name) if is_text else d.cast_text(d.quote(c.name))
                    conds.append(f"UPPER({expr}) LIKE {lp}")
                    params.append(pat)
            order = col if key_only else (textual[0] if textual else col)
            sql = (f"SELECT {', '.join(d.quote(c) for c in show)} FROM {d.qname(table, schema)}"
                   + (f" WHERE {' OR '.join(conds)}" if conds else "") + f" ORDER BY {d.quote(order)}")
            rs = d.execute(sql, params or None, max_rows=limit)[0]
            return {"columns": rs.columns, "rows": [[ser(v) for v in r] for r in rs.rows], "key": col, "more": rs.more,
                    "kinds": [kind_from_type(types.get(c, "")) for c in rs.columns]}

    def api_blob(self, body):
        """content of one BLOB cell, identified by the key values of its row"""
        import base64
        s = self.sess(body["conn"])
        d = s.driver
        o = dict_to_obj(body["obj"])
        key = body.get("key") or {}
        if not key:
            raise ApiError("The row cannot be identified.")
        with s.lock:
            types = {c.name: c.type for c in (_safe(d.get_columns, o.name, o.schema) or [])}
            where, params = d.build_where(list(key), [self._coerce(v, types.get(k, "")) for k, v in key.items()])
            sql = f"SELECT {d.quote(body['column'])} FROM {d.qname(o.name, o.schema)} WHERE {where}"
            rs = d.execute(sql, params or None, max_rows=2)[0]
        if not rs.rows:
            raise ApiError("The row was not found (it may have been changed or deleted).")
        v = rs.rows[0][0]
        if v is None:
            return {"null": True}
        if hasattr(v, "read"):
            v = v.read()
        b = v.encode("utf-8") if isinstance(v, str) else bytes(v)
        label, mime = blob_kind(b)
        out = {"size": len(b), "label": label, "mime": mime}
        limit = 10 * 1024 * 1024
        out["truncated"] = len(b) > limit
        part = b[:limit]
        out["b64"] = base64.b64encode(part).decode("ascii")
        if label == "text" or isinstance(v, str):
            out["text"] = part.decode("utf-8", "replace")
        return out

    def api_check_expr(self, body):
        """check a computed-column / CHECK expression against the columns being designed (nothing is read)"""
        s = self.sess(body["conn"])
        d = s.driver
        cols = [self._col(c) for c in body.get("columns") or [] if c.get("name")]
        expr = (body.get("expr") or "").strip()
        if not expr:
            return {"ok": False, "error": "The expression is empty."}
        sql = d.check_expression_sql(cols, expr)
        with s.lock:
            try:
                d.query(sql)
                return {"ok": True, "sql": sql}
            except Exception as e:      # noqa: BLE001 – the database message is the answer
                try:
                    d.rollback()
                except Exception:       # noqa: BLE001
                    pass
                return {"ok": False, "error": str(e).strip(), "sql": sql}

    def _structure_changes(self, body):
        ch = body.get("changes") or {}
        return {
            "columns": [{"op": c["op"], "old": self._col(c.get("old")), "new": self._col(c.get("new"))}
                        for c in ch.get("columns") or []],
            "pk": ch.get("pk"),
            "add_indexes": [Index(i["name"], i["columns"], bool(i.get("unique"))) for i in ch.get("add_indexes") or []],
            "drop_indexes": ch.get("drop_indexes") or [],
            "add_fks": [ForeignKey(f["name"], f["columns"], f["ref_table"], f["ref_columns"], f.get("ref_schema"),
                                   f.get("on_delete"), f.get("on_update")) for f in ch.get("add_fks") or []],
            "drop_fks": ch.get("drop_fks") or [],
            "drop_constraints": ch.get("drop_constraints") or [],
            "add_uniques": [{"name": u["name"], "columns": u["columns"]} for u in ch.get("add_uniques") or []],
            "add_checks": [{"name": c["name"], "expr": c["expr"]} for c in ch.get("add_checks") or []],
            "rename": ch.get("rename"),
            "order": [self._col(c) for c in ch.get("order") or []] or None,
            "drop_triggers": [dict_to_obj(t) for t in ch.get("drop_triggers") or []],
            "triggers": [{"obj": dict_to_obj(t["obj"]) if t.get("obj") and t["obj"].get("name") else DbObject(None, M.TRIGGER, t.get("schema")),
                          "source": t["source"]} for t in ch.get("triggers") or []],
        }

    def api_structure_sql(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        try:
            with s.lock:
                st = s.driver.structure_sql(o.name, o.schema, self._structure_changes(body))
        except NotImplementedError as e:
            raise ApiError(str(e))
        return {"statements": st, "script": s.driver.make_script(st)}

    # ------------------------------------------------------------------ structure changes that need a process
    def api_structure_plan(self, body):
        """check a structure change: data, dependent objects, what the database can not do directly → plan in steps"""
        from ..core.migrate import Planner
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        ch = self._structure_changes(body)
        with s.lock:
            try:
                plan = Planner(s.driver, o.name, o.schema, ch, body.get("options") or {}).plan()
            except NotImplementedError as e:
                raise ApiError(str(e))
            finally:
                try:
                    s.driver.commit()
                except Exception:      # noqa: BLE001
                    pass
        plan["script"] = self._plan_script(s.driver, plan)
        return plan

    @staticmethod
    def _plan_script(d, plan) -> str:
        from ..core.migrate import plan_script
        return plan_script(d, plan)

    def api_migration_save(self, body):
        """save the whole process (with the sources of every dropped object) before it runs"""
        folder = os.path.join(config.CONFIG_DIR, "migrations")
        os.makedirs(folder, exist_ok=True)
        table = re.sub(r"[^\w\-]+", "_", str(body.get("table") or "table"))[:60]
        path = os.path.join(folder, f"{dt.datetime.now():%Y%m%d_%H%M%S}_{table}.sql")
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(body.get("script") or ""))
        return {"path": path}

    def api_migration_step(self, body):
        """run one step of a structure change plan; a repeated copy works for at most ~2 s per call (progress)"""
        s = self.sess(body["conn"])
        d = s.driver
        st = body["step"]
        sql = [x for x in st.get("sql") or [] if x and x.strip()]
        kind = st.get("kind") or "sql"
        hard = d.dialect == "firebird"
        for rid in list(s.results):           # open result sets keep the table "in use" (Firebird)
            _safe(s.close_result, rid)

        def commit():
            if hard and d.conn is not None:
                d.conn.commit()               # a full commit – other connections must see the new metadata
            else:
                d.commit()
        with s.lock:
            t0 = time.time()
            done = 0
            try:
                if kind == "expect_zero":
                    n = int(d.scalar(sql[0]) or 0)
                    commit()
                    if n:
                        raise ApiError(f"The check found {n} row{'s' if n != 1 else ''} that do not match – the process stops here.")
                    return {"ok": True, "rows": 0}
                if kind == "repeat":
                    while time.time() - t0 < 2.0:
                        rc = d.run(sql[0])
                        commit()
                        if not rc or rc < 0:
                            return {"ok": True, "rows": done, "more": False}
                        done += rc
                    return {"ok": True, "rows": done, "more": True}
                if st.get("tx") and d.dialect != "firebird":
                    d.run("BEGIN TRANSACTION" if d.dialect == "mssql" else "BEGIN")
                    try:
                        for x in sql:
                            d.run(x)
                        if st.get("verify"):
                            n = int(d.scalar(st["verify"]) or 0)
                            if n:
                                raise ApiError(f"The check found {n} row{'s' if n != 1 else ''} that do not match – nothing was changed.")
                        d.run("COMMIT")
                    except Exception:
                        try:
                            d.run("ROLLBACK")
                        except Exception:      # noqa: BLE001
                            pass
                        raise
                else:
                    for i, x in enumerate(sql):
                        try:
                            d.run(x)
                            commit()
                        except Exception as e:
                            try:
                                d.rollback()
                            except Exception:  # noqa: BLE001
                                pass
                            raise ApiError(f"Statement {i + 1} of {len(sql)}: {e}\n\n{x[:500]}")
                return {"ok": True, "rows": done}
            finally:
                s.meta.clear()

    def api_create_table_sql(self, body):
        s = self.sess(body["conn"])
        cols = [self._col(c) for c in body.get("columns") or [] if c.get("name")]
        if not body.get("name") or not cols:
            raise ApiError("Enter a table name and at least one column")
        ch = self._structure_changes({"changes": body.get("changes") or {}})
        d = s.driver
        sc = body.get("schema")
        try:
            # foreign keys go into CREATE TABLE (works on every database, also SQLite); then indexes and triggers
            st = d.create_table_sql(body["name"], sc, cols, ch["add_fks"], ch["add_uniques"], ch["add_checks"])
            for i in ch["add_indexes"]:
                st += d.create_index_sql(body["name"], sc, i)
            for t in ch["triggers"]:
                st += d.apply_source(t["obj"], t["source"])
        except NotImplementedError as e:
            raise ApiError(str(e))
        return {"statements": st, "script": d.make_script(st)}

    def api_type_info(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        with s.lock:
            return {"type_catalog": [{"name": n, "params": p} for n, p in d.type_catalog],
                    "domains": _safe(d.list_domains, body.get("schema")) or [],
                    "identity": bool(d.identity_clause) or d.dialect in ("mysql", "mssql", "sqlite"),
                    "tables": [t.name for t in (_safe(d.list_objects, M.TABLE, body.get("schema")) or [])],
                    **self._designer_caps(d)}

    def api_domain(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        with s.lock:
            info = d.domain_info(body["name"], body.get("schema")) if body.get("name") else None
            return {"domain": info, "type_catalog": [{"name": n, "params": p} for n, p in d.type_catalog],
                    "domains": _safe(d.list_domains, body.get("schema")) or []}

    def api_domain_sql(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        try:
            st = d.domain_sql(body.get("old"), body.get("new"), body.get("schema"))
        except NotImplementedError as e:
            raise ApiError(str(e))
        return {"statements": st, "script": d.make_script(st)}

    def api_drop_sql(self, body):
        s = self.sess(body["conn"])
        return {"script": s.driver.make_script(s.driver.drop_sql(dict_to_obj(body["obj"])))}

    def api_referencing(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        with s.lock:
            try:
                refs = s.driver.get_referencing(o.name, o.schema)
            except Exception:
                refs = drivers.Driver.get_referencing(s.driver, o.name, o.schema)
        return {"referencing": refs}

    def api_foreign_keys(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        with s.lock:
            return {"fks": [dataclasses.asdict(f) for f in (_safe(s.driver.get_foreign_keys, o.name, o.schema) or [])]}

    # ------------------------------------------------------------------ objects
    def api_source(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        with s.lock:
            src = d.object_source(o) if o.type in M.CODE_TYPES else d.get_ddl(o)
            out = {"source": src, "editable": o.type in M.CODE_TYPES}
            if o.type in (M.PROCEDURE, M.FUNCTION):
                out["call_sql"] = call_sql(d, o)
            elif o.type in M.DATA_TYPES:
                out["call_sql"] = d.select_sql(o.name, o.schema)
            return out

    def api_apply(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        src = body["source"]
        with s.lock:
            for st in d.apply_source(o, src):
                d.run(st)
            msg = _safe(d.after_apply, o, src) or ""
            # descriptions of procedure parameters (set after the procedure exists with these parameters)
            proc = body.get("proc_name") or o.name
            for pc in body.get("param_comments") or []:
                sql = d.param_comment_sql(proc, pc["name"], pc.get("comment"))
                if sql:
                    d.run(sql)
            s.meta.clear()
        return {"ok": True, "message": msg}

    def api_routine_params(self, body):
        """what the parameter editor of a procedure needs: types, domains, character sets, tables and the
        descriptions of the parameters (they are not part of the source)"""
        s = self.sess(body["conn"])
        d = s.driver
        o = dict_to_obj(body["obj"]) if body.get("obj") and body["obj"].get("name") else None
        with s.lock:
            prm = _safe(d.proc_params, o.name) if o and hasattr(d, "proc_params") else None
            return {
                "dialect": d.dialect,
                "type_catalog": [{"name": n, "params": p} for n, p in d.type_catalog],
                "domains": _safe(d.list_domains, body.get("schema")) or [],
                "charsets": (_safe(d.charset_catalog) or {"default": None, "charsets": []}) if "charset" in d.column_extras else None,
                "tables": [t.name for t in (_safe(d.list_objects, M.TABLE, body.get("schema")) or [])],
                "comments": [{"name": p["name"], "output": p["output"], "comment": p["comment"]} for p in prm] if prm else [],
                "param_comments": d.param_comment_sql("P", "X", "x") is not None,
            }

    def api_new_template(self, body):
        s = self.sess(body["conn"])
        return {"source": s.driver.new_object_template(body["otype"], body.get("schema"))}

    def api_generate(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        d = s.driver
        with s.lock:
            q = d.qname(o.name, o.schema)
            kind = body["kind"]
            if kind == "DDL":
                return {"sql": d.get_ddl(o)}
            if kind == "CALL":
                return {"sql": call_sql(d, o)}
            cols = d.get_columns(o.name, o.schema)
            names = [d.quote(c.name) for c in cols]
            pk = [d.quote(c.name) for c in cols if c.pk] or names[:1]
            if kind == "SELECT":
                sql = "SELECT " + ",\n       ".join(names) + f"\nFROM {q}"
            elif kind == "INSERT":
                sql = (f"INSERT INTO {q} (\n  " + ",\n  ".join(names) + "\n) VALUES (\n  " +
                       ",\n  ".join(f"/* {c.name} {c.type} */ NULL" for c in cols) + "\n)")
            elif kind == "UPDATE":
                sql = (f"UPDATE {q} SET\n  " + ",\n  ".join(f"{n} = NULL" for n in names if n not in pk) +
                       "\nWHERE " + " AND ".join(f"{p} = NULL" for p in pk))
            else:
                sql = f"DELETE FROM {q}\nWHERE " + " AND ".join(f"{p} = NULL" for p in pk)
            return {"sql": sql}

    def api_drop(self, body):
        s = self.sess(body["conn"])
        o = dict_to_obj(body["obj"])
        with s.lock:
            for st in s.driver.drop_sql(o):
                s.driver.run(st)
            s.meta.clear()
        return {"ok": True}

    # ------------------------------------------------------------------ editor support
    def api_complete(self, body):
        s = self.sess(body["conn"])
        if not s.lock.acquire(timeout=0.5):
            return {"prefix": "", "items": [], "busy": True}
        try:
            p = CompletionProvider(s.meta, lambda: body.get("schema"))
            prefix, items, clause = p.complete_ex(body.get("text", ""), int(body.get("pos", 0)), limit=200)
        finally:
            s.lock.release()
        return {"prefix": prefix, "items": [{"text": t, "kind": k} for t, k in items], "clause": clause}

    def api_keywords(self, body):
        s = self.sess(body["conn"])
        return {"keywords": s.driver.keywords(), "functions": s.driver.functions, "data_types": s.driver.data_types}

    def api_schema(self, body):
        s = self.sess(body["conn"])
        with s.lock:
            s.driver.set_current_schema(body["schema"])
        return {"ok": True}

    def api_tx(self, body):
        s = self.sess(body["conn"])
        a = body["action"]
        with s.lock:
            if a == "commit":
                s.driver.commit()
            elif a == "rollback":
                s.driver.rollback()
            elif a == "autocommit":
                s.driver.set_autocommit(bool(body.get("value")))
        return s.public()

    def api_cancel(self, body):
        s = self.sess(body["conn"])
        return {"ok": s.driver.cancel()}

    def api_explain(self, body):
        s = self.sess(body["conn"])
        d = s.driver
        text = body.get("sql", "")
        st = statement_at(d.split(text), int(body.get("pos") or 0))
        if not st:
            raise ApiError("No statement")
        with s.lock:
            res = d.explain(st.text)
        return {"results": [self._result_payload(s, r) for r in res]}


# ============================================================================ HTTP layer
ROUTES = {
    "info": "api_info", "drivers": "api_drivers", "connections": "api_connections",
    "connections/save": "api_save_connection", "connections/delete": "api_delete_connection",
    "connections/test": "api_test_connection", "connect": "api_connect", "disconnect": "api_disconnect",
    "tree": "api_tree", "open": "api_open", "query": "api_query", "fetch": "api_fetch", "xdb/estimate": "api_xdb_estimate", "tools/import_source": "api_tools_import_source", "trace/baselines": "api_trace_baselines",
    "trace/baseline_save": "api_trace_baseline_save", "trace/baseline_open": "api_trace_baseline_open", "trace/baseline_delete": "api_trace_baseline_delete", "export/add_sheet": "api_export_add_sheet", "windows/put": "api_windows_put", "windows/get": "api_windows_get", "windows/list": "api_windows_list", "windows/drop": "api_windows_drop", "windows/main_closed": "api_windows_main_closed",
    "windows/reopen": "api_windows_reopen", "fs/locks": "api_fs_locks", "desktop/open_window": "api_desktop_open_window", "app/about": "api_app_about", "app/check_update": "api_app_check_update", "app/update_install": "api_app_update_install", "desktop/focus": "api_desktop_focus",
    "desktop/close": "api_desktop_close", "desktop/title": "api_desktop_title", "desktop/save_download": "api_desktop_save_download",
    "desktop/raise": "api_desktop_raise", "desktop/post": "api_desktop_post", "export/save_file": "api_export_save_file", "handoff/put": "api_handoff_put", "filedb/status": "api_filedb_status", "handoff/take": "api_handoff_take", "os/open": "api_os_open",
    "close_result": "api_close_result", "count": "api_count", "source": "api_source", "apply": "api_apply",
    "new_template": "api_new_template", "generate": "api_generate", "drop": "api_drop",
    "complete": "api_complete", "keywords": "api_keywords", "schema": "api_schema", "tx": "api_tx",
    "cancel": "api_cancel", "explain": "api_explain",
    "edits_sql": "api_edits_sql", "apply_edits": "api_apply_edits", "structure": "api_structure",
    "structure_sql": "api_structure_sql", "create_table_sql": "api_create_table_sql",
    "referencing": "api_referencing", "foreign_keys": "api_foreign_keys", "type_info": "api_type_info",
    "drop_sql": "api_drop_sql",
    "structure_plan": "api_structure_plan", "migration_step": "api_migration_step", "migration_save": "api_migration_save",
    "files/list": "api_files_list", "files/native": "api_files_native", "files/read": "api_files_read", "files/write": "api_files_write",
    "files/recent": "api_files_recent", "files/forget": "api_files_forget",
    "lookup_table": "api_lookup_table", "tree_names": "api_tree_names", "routine_params": "api_routine_params",
    "param_sets": "api_param_sets", "param_sets/save": "api_param_sets_save", "param_sets/update": "api_param_sets_update",
    "workspace": "api_workspace", "workspace/autosave": "api_workspace_autosave", "workspace/save": "api_workspace_save",
    "domain": "api_domain", "domain_sql": "api_domain_sql", "check_expr": "api_check_expr", "query_params": "api_query_params", "routine_columns": "api_routine_columns", "fk_lookup": "api_fk_lookup", "blob": "api_blob",
    "workspace/load": "api_workspace_load", "workspace/delete": "api_workspace_delete",
    "tools/tables": "api_tools_tables", "tools/count": "api_tools_count", "tools/plan": "api_tools_plan",
    "firebird/ods": "api_firebird_ods", "firebird/upgrade_plan": "api_firebird_upgrade_plan", "firebird/upgrade_start": "api_firebird_upgrade_start",
    "tools/start": "api_tools_start", "tools/status": "api_tools_status", "tools/result": "api_tools_result",
    "tools/cancel": "api_tools_cancel", "tools/sync": "api_tools_sync", "tools/dumpinfo": "api_tools_dumpinfo",
    "tools/createdb": "api_tools_createdb",
    "trace/attachments": "api_trace_attachments", "trace/start": "api_trace_start", "trace/events": "api_trace_events",
    "trace/stop": "api_trace_stop", "trace/parse_file": "api_trace_parse_file", "audit/status": "api_audit_status", "audit/enable": "api_audit_enable",
    "audit/disable": "api_audit_disable", "audit/read": "api_audit_read",
    "gtt/list": "api_gtt_list", "gtt/analyze": "api_gtt_analyze", "gtt/start": "api_gtt_start", "gtt/state": "api_gtt_state",
    "gtt/stop": "api_gtt_stop", "gtt/run": "api_gtt_run", "gtt/query": "api_gtt_query",
    "gtt/clear": "api_gtt_clear",
}


def make_handler(app: App, allow_any_host: bool):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Datakrator/" + __version__
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quieter console
            if os.environ.get("DBW_DEBUG"):
                super().log_message(fmt, *args)

        def _host_ok(self):
            if allow_any_host:
                return True
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return host in ("localhost", "127.0.0.1", "::1")

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False, default=ser).encode("utf-8"))

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"Forbidden host", "text/plain")
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
                    html = f.read().replace("{{TOKEN}}", app.token).replace("{{VERSION}}", __version__).replace("{{SHELL}}", app.shell_kind)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8",
                                  {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                              "img-src 'self' data:; frame-ancestors 'none'"})
            if path in ("/docs", "/docs/"):          # the user guide (sl / en)
                self.send_response(302)
                self.send_header("Location", "/static/docs/index.html")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path.startswith("/static/"):
                rel = os.path.normpath(path[len("/static/"):]).lstrip("/\\")
                full = os.path.join(STATIC, rel)
                if ".." in rel.split(os.sep) or not os.path.isfile(full):
                    return self._send(404, b"Not found", "text/plain")
                ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
                if full.endswith(".js"):
                    ctype = "text/javascript"
                elif full.endswith(".svg"):                  # (Windows may know .svg differently – or not at all)
                    ctype = "image/svg+xml"
                with open(full, "rb") as f:
                    data = f.read()
                return self._send(200, data, ctype + ("; charset=utf-8" if ctype.startswith("text") else ""))
            return self._send(404, b"Not found", "text/plain")

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"Forbidden host", "text/plain")
            path = urlparse(self.path).path
            if not path.startswith("/api/"):
                return self._send(404, b"Not found", "text/plain")
            if not secrets.compare_digest(self.headers.get("X-DBW-Token", ""), app.token):
                return self._json(403, {"error": "Invalid token – reload the page"})
            if self.headers.get("X-DBW-Page"):          # (a page asks – not another program: its window is open)
                app.last_seen = time.time()
            method = ROUTES.get(path[5:])
            if not method:
                return self._json(404, {"error": "Unknown API"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                if method == "api_files_native":   # a system dialog only for the browser on the same computer
                    body["_local"] = self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
                result = getattr(app, method)(body)
                self._json(200, result)
            except ApiError as e:
                self._json(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001
                if os.environ.get("DBW_DEBUG"):
                    traceback.print_exc()
                self._json(400, {"error": str(e) or e.__class__.__name__})

    return Handler


class _Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return                     # (the page was closed while it waited for an answer)
        super().handle_error(request, client_address)


def start_server(host="127.0.0.1", port=8765):
    """the server object, not yet serving: (app, httpd, url) – port 0 = a free port"""
    app = App()
    allow_any = host not in ("127.0.0.1", "localhost", "::1")
    httpd = _Server((host, port), make_handler(app, allow_any))
    httpd.daemon_threads = True
    url = f"http://{'localhost' if not allow_any else host}:{httpd.server_address[1]}/"
    return app, httpd, url


def serve(host="127.0.0.1", port=8765, open_browser=True):
    app, httpd, url = start_server(host, port)
    allow_any = host not in ("127.0.0.1", "localhost", "::1")
    print(f"Datakrator Web {__version__} running at {url}  (Ctrl+C to stop)")
    if allow_any:
        print("WARNING: the server is reachable from other computers. Use it only on a trusted network.")
    if open_browser:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for s in app.sessions.values():
            _safe(s.close)
        httpd.server_close()
    return app
