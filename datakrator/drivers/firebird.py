"""Firebird / InterBase driver (firebird-driver for FB 3+, falls back to fdb)."""
from __future__ import annotations

import re

from .base import Column, DbObject, Driver, ForeignKey, Index, M, ParamSpec, require, text_value

FB_TYPES = {7: "SMALLINT", 8: "INTEGER", 10: "FLOAT", 12: "DATE", 13: "TIME", 14: "CHAR",
            16: "BIGINT", 23: "BOOLEAN", 24: "DECFLOAT(16)", 25: "DECFLOAT(34)", 26: "INT128",
            27: "DOUBLE PRECISION", 28: "TIME WITH TIME ZONE", 29: "TIMESTAMP WITH TIME ZONE",
            35: "TIMESTAMP", 37: "VARCHAR", 40: "CSTRING", 261: "BLOB"}

FIELD_TYPE_SQL = """
f.RDB$FIELD_TYPE, f.RDB$FIELD_SUB_TYPE, f.RDB$FIELD_LENGTH, f.RDB$CHARACTER_LENGTH,
f.RDB$FIELD_PRECISION, f.RDB$FIELD_SCALE, f.RDB$SEGMENT_LENGTH
"""


def fb_type(ftype, sub, length, charlen, prec, scale, seglen=None) -> str:
    scale = -(scale or 0)
    if ftype in (7, 8, 16, 26, 27) and (sub in (1, 2) or scale > 0):
        kw = "NUMERIC" if sub == 1 else "DECIMAL" if sub == 2 else "NUMERIC"
        p = prec or {7: 4, 8: 9, 16: 18, 26: 38, 27: 15}.get(ftype)
        return f"{kw}({p},{scale})"
    t = FB_TYPES.get(ftype, f"TYPE_{ftype}")
    if ftype in (14, 37, 40):
        return f"{t}({charlen or length})"
    if ftype == 261:
        if sub == 1:
            return "BLOB SUB_TYPE TEXT"
        return f"BLOB SUB_TYPE {sub or 0}"
    return t


def decode_trigger_type(t: int) -> str:
    if t is None:
        return ""
    if t & 0x2000:  # database trigger
        return {8192: "ON CONNECT", 8193: "ON DISCONNECT", 8194: "ON TRANSACTION START",
                8195: "ON TRANSACTION COMMIT", 8196: "ON TRANSACTION ROLLBACK"}.get(t, f"/* type {t} */")
    if t & 0x4000:
        return f"/* DDL trigger type {t} */"
    when = "BEFORE" if ((t + 1) & 1) == 0 else "AFTER"
    events = []
    for slot in (1, 2, 3):
        ev = ((t + 1) >> (slot * 2 - 1)) & 3
        if ev:
            events.append({1: "INSERT", 2: "UPDATE", 3: "DELETE"}[ev])
    return f"{when} {' OR '.join(events)}"


_CLIENT = None          # the client library the program loaded ("" = the installed one)
_KIT = None             # the Firebird kit of the program it was loaded from (its kit.json), else None

# ---------------------------------------------------------------- ODS: which Firebird made a file, which opens it
# The version of the engine decides which database files it opens – the ODS (On-Disk Structure) in the header of
# the file – not the version of fbclient. Through a server the server opens the file (any fbclient from 3 on talks
# to any server from 3 on); without a server (embedded) the engine next to fbclient opens it.
ODS_MADE_BY = {"10.0": "Firebird 1.0", "10.1": "Firebird 1.5", "11.0": "Firebird 2.0", "11.1": "Firebird 2.1",
               "11.2": "Firebird 2.5", "12.0": "Firebird 3", "13.0": "Firebird 4", "13.1": "Firebird 5"}
ODS_OPENED_BY = {"12.0": "Firebird 3", "13.0": "Firebird 4 or 5", "13.1": "Firebird 5"}
_ODS_ERR = re.compile(r"unsupported on-disk structure for file (.*?); found (\d+\.\d+), support (\d+\.\d+)", re.I | re.S)


def read_ods(path: str) -> str | None:
    """the ODS of a database file from its header page ('12.0', '13.1' …), None when it is not a Firebird database
    (or not readable here – a path on the server, an alias)"""
    import struct
    try:
        with open(path, "rb") as f:
            b = f.read(68)
    except OSError:
        return None
    if len(b) < 66 or b[0] != 1:                       # (page type 1: the header page)
        return None
    major = struct.unpack_from("<H", b, 18)[0]
    if not major & 0x8000:                             # (ODS_FIREBIRD_FLAG – an InterBase file has no flag)
        return None
    major &= 0x7FFF
    if major >= 12:
        minor = struct.unpack_from("<H", b, 64)[0]
    elif major in (10, 11):                            # (ODS 10 and 11 keep the minor 2 bytes earlier)
        minor = struct.unpack_from("<H", b, 62)[0]
    else:
        return f"{major}"
    return f"{major}.{minor}"


def ods_label(ods: str | None) -> str:
    if not ods:
        return ""
    made = ODS_MADE_BY.get(ods) or next((v for k, v in ODS_MADE_BY.items() if k.startswith(ods + ".")), "")
    return f"ODS {ods}" + (f" ({made})" if made else "")


def _vt(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def _engine_of(support: str) -> str:
    """the Firebird of an engine by the highest ODS it supports ('support 12.2' – Firebird 3)"""
    major, minor = _vt(support)[:2]
    if major == 12:
        return "Firebird 3"
    if major == 13:
        return "Firebird 4" if minor == 0 else f"Firebird {4 + minor}"
    return ODS_MADE_BY.get(support, f"an engine of ODS {support}")


def explain_ods_error(msg: str, remote: bool) -> str | None:
    """'unsupported on-disk structure' in words: who opened the file, which Firebird made it, what to do"""
    m = _ODS_ERR.search(msg or "")
    if not m:
        return None
    path, found, support = m.group(1).strip(), m.group(2), m.group(3)
    made = ODS_MADE_BY.get(found, f"a Firebird of ODS {found}")
    engine = _engine_of(support)
    who = "The server" if remote else "The engine of the client library (embedded – no server)"
    major, minor = _vt(support)[:2]
    opens = f"{major}.x" if major == 12 else (f"{major}.0–{support}" if minor else support)
    lines = [f"{who} is {engine} (it opens ODS {opens}); the file {path} was made by {made} (ODS {found}) – {engine} can not open it.",
             "It is the engine that opens the file that matters, not the version of fbclient."]
    opener = ODS_OPENED_BY.get(found)
    if remote:
        lines.append(f"• Connect to a {opener or made} server that has this file, or")
    else:
        kit = fb_kit()
        if kit and found in kit.get("ods", []) and _KIT is None:
            lines.append("• The Firebird kit of the program opens it: clear 'Client library' in the connection "
                         "(empty = the kit) and restart the program, or")
        elif not (kit and found in kit.get("ods", [])):
            lines.append(f"• Open it through a {opener or made} server (enter the server), or choose the client "
                         f"library of {opener or made} with its engine (Client library), or")
    if _vt(found) < _vt(support):
        lines.append(f"• Upgrade the file: gbak -b with {made}, then gbak -c with {engine} (the backup is a new file – keep the old one).")
    else:
        lines.append(f"• Use {made} or newer – an older Firebird never opens the files of a newer one.")
    return "\n".join(lines)


def server_address(host: str, port) -> str:
    """host/port – always with the port: without it the client library takes the port of its own firebird.conf
    (RemoteServicePort), which need not be 3050 (a second Firebird on this computer, the kit of another program)"""
    host = (host or "").strip()
    if "/" in host.split("]")[-1]:          # (the port typed into the host: server/3051)
        return host
    return f"{host}/{str(port or '').strip() or 3050}"


def _program_dir() -> str:
    import os
    import sys
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def fb_kit() -> dict | None:
    """the Firebird kit of the program: the folder firebird next to it (Windows: fbclient.dll of Firebird 5 with the
    engines of Firebird 5 and 3 – an optional component of the installer), DBW_FB_KIT for another folder"""
    import json
    import os
    import sys
    root = os.environ.get("DBW_FB_KIT") or os.path.join(_program_dir(), "firebird")
    if sys.platform.startswith("win"):
        lib = os.path.join(root, "fbclient.dll")
    elif sys.platform == "darwin":
        lib = os.path.join(root, "lib", "libfbclient.dylib")
    else:
        lib = os.path.join(root, "lib", "libfbclient.so")
    if not os.path.isfile(lib):
        return None
    info = {"root": root, "lib": lib, "client": "?", "engines": {}, "ods": []}
    try:
        with open(os.path.join(root, "kit.json"), encoding="utf-8") as f:
            info.update(json.load(f))
    except (OSError, ValueError):
        pass
    info["root"], info["lib"] = root, lib
    return info


def default_lock_dir() -> str:
    """where Firebird keeps its lock files when FIREBIRD_LOCK is not set: %ProgramData%\\firebird on Windows
    (2.5 to 5), /tmp/firebird elsewhere"""
    import os
    import sys
    if sys.platform.startswith("win"):
        return os.path.join(os.environ.get("ProgramData") or r"C:\ProgramData", "firebird")
    return "/tmp/firebird"


def _writable_dir(d: str) -> bool:
    """can this user make files in d (made when it is not there)? Tried for real: on Windows os.access does not read
    the ACL of a folder, and the folder made by a Firebird service may not let a user write"""
    import os
    import tempfile
    try:
        os.makedirs(d, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix="dbw-probe-", dir=d)
        os.close(fd)
        os.remove(path)
        return True
    except OSError:
        return False


def own_lock_dir(environ=None) -> str | None:
    """FIREBIRD_LOCK for an embedded Firebird of the program (the kit, the tools of the upgrade): None when the
    default folder works (or FIREBIRD_LOCK is set already), else a folder of this user. A file that a server has
    open is not opened by the embedded engine anyway (the server holds it exclusively), so a lock folder of its own
    does no harm."""
    import os
    import tempfile
    env = os.environ if environ is None else environ
    if env.get("FIREBIRD_LOCK") or _writable_dir(default_lock_dir()):
        return None
    if os.environ.get("LOCALAPPDATA"):                                 # (Windows: the folder of this user)
        own = os.path.join(os.environ["LOCALAPPDATA"], "Datakrator", "firebird-lock")
    else:
        own = os.path.join(tempfile.gettempdir(), f"dbw-firebird-{os.getuid()}")
    os.makedirs(own, exist_ok=True)
    return own


def _load_kit(kit: dict):
    """the kit: its folder is the root of Firebird (firebird.conf with the providers, plugins, intl, tzdata) – also
    for the plugins it loads (the engine of Firebird 3 and its runtime are in plugins)"""
    import os
    import sys
    from firebird.driver import fbapi
    os.environ["FIREBIRD"] = kit["root"]
    lock = own_lock_dir()                         # (the lock folder of Firebird may belong to a service – then our own)
    if lock:
        os.environ["FIREBIRD_LOCK"] = lock
    if sys.platform.startswith("win"):
        extra = [kit["root"], os.path.join(kit["root"], "plugins")]
        os.environ["PATH"] = os.pathsep.join(extra + [os.environ.get("PATH", "")])
        for d in extra:
            try:
                os.add_dll_directory(d)
            except (OSError, AttributeError):
                pass
    fbapi.load_api(kit["lib"])


def use_client_library(path) -> str | None:
    """load the client library of Firebird (fbclient) before the first connection; it serves the whole program run,
    so another one asked for later only gives a warning. Empty: the Firebird kit of the program when it has one,
    else the one installed on this computer; 'system': the installed one; else the file given."""
    global _CLIENT, _KIT
    import os
    from firebird.driver import fbapi
    path = (path or "").strip().strip('"')
    want = path
    kit = None
    if not path:
        kit = fb_kit()
        want = kit["lib"] if kit else ""
    elif path.lower() == "system":
        want = ""
    if fbapi.api is None:
        if kit:
            _load_kit(kit)
            _KIT = kit
        elif want:
            if not os.path.isfile(want):
                raise RuntimeError(f"The client library {want} does not exist")
            fbapi.load_api(want)
        _CLIENT = want
        return None
    if path and _CLIENT is not None and os.path.normcase(want) != os.path.normcase(_CLIENT):
        return (f"The client library {want or 'installed on this computer'} is not used: the program already uses "
                f"{_CLIENT or 'the one installed on this computer'} (it is chosen by the first Firebird connection – "
                "restart the program to change it)")
    return None


class FirebirdDriver(Driver):
    key = "firebird"
    display = "Firebird / InterBase"
    dialect = "firebird"
    identifier_case = "upper"
    native_autocommit = False
    module_hint = "pip install firebird-driver   (or: pip install fdb for Firebird 2.5)"
    object_types = [M.TABLE, M.VIEW, M.PROCEDURE, M.FUNCTION, M.TRIGGER, M.SEQUENCE, M.DOMAIN,
                    M.EXCEPTION, M.INDEX]
    params = [
        ParamSpec("host", "Server", "localhost"),
        ParamSpec("port", "Port", 3050, "int"),
        ParamSpec("database", "Database path / alias", "", "file",
                  file_filter="Firebird (*.fdb *.gdb *.ib);;All files (*)"),
        ParamSpec("user", "User", "SYSDBA"),
        ParamSpec("password", "Password", "masterkey", "password"),
        ParamSpec("charset", "Character set", "UTF8", "choice",
                  choices=["UTF8", "WIN1250", "WIN1252", "WIN1251", "ISO8859_1", "ISO8859_2", "DOS852", "NONE"],
                  help="Character set of the connection – UTF8 suits almost every database"),
        ParamSpec("role", "Role", ""),
        # read committed: every statement sees what other programs have committed (snapshot: the data as it was
        # when the transaction started – changes of others are seen only after Commit / Rollback or reconnecting)
        ParamSpec("isolation", "Transaction isolation", "read committed", "choice",
                  choices=["read committed", "snapshot", "snapshot table stability"], strict=True,
                  help="read committed: every query sees what other programs have committed. snapshot: the data as "
                       "it was when the transaction started"),
        ParamSpec("embedded", "Embedded server", False, "bool", help="Open the database file directly, without a Firebird server"),
        ParamSpec("client_library", "Client library (fbclient)", "", "file",
                  file_filter="fbclient (fbclient.dll libfbclient.so* libfbclient.dylib);;All files (*)",
                  help="Empty: the Firebird kit of the program (when installed with it – it opens the files of Firebird 3, 4 "
                       "and 5 without a server), else the one installed on this computer; 'system': always the installed one. "
                       "The first Firebird connection of the program decides it"),
    ]
    identity_clause = "GENERATED BY DEFAULT AS IDENTITY"
    type_catalog = [("SMALLINT", ""), ("INTEGER", ""), ("BIGINT", ""), ("INT128", ""), ("NUMERIC", "PS"), ("DECIMAL", "PS"),
                    ("FLOAT", ""), ("DOUBLE PRECISION", ""), ("DECFLOAT", "P"), ("CHAR", "L"), ("VARCHAR", "L"),
                    ("DATE", ""), ("TIME", ""), ("TIMESTAMP", ""), ("TIME WITH TIME ZONE", ""),
                    ("TIMESTAMP WITH TIME ZONE", ""), ("BOOLEAN", ""), ("BLOB SUB_TYPE TEXT", ""),
                    ("BLOB SUB_TYPE BINARY", ""), ("BLOB SUB_TYPE 0", "")]
    data_types = ["INTEGER", "SMALLINT", "BIGINT", "INT128", "NUMERIC(15,2)", "DECIMAL(18,4)",
                  "FLOAT", "DOUBLE PRECISION", "DECFLOAT(34)", "CHAR(10)", "VARCHAR(100)", "DATE", "TIME",
                  "TIMESTAMP", "BOOLEAN", "BLOB SUB_TYPE TEXT", "BLOB SUB_TYPE BINARY"]
    extra_keywords = ["SET TERM", "SUSPEND", "RETURNING_VALUES", "GEN_ID", "GENERATOR", "FIRST", "SKIP",
                      "ROWS", "EXECUTE BLOCK", "EXECUTE STATEMENT", "RECREATE", "DOMAIN", "EXCEPTION",
                      "POSITION", "ACTIVE", "INACTIVE", "NEW", "OLD", "INSERTING", "UPDATING", "DELETING",
                      "RDB$DATABASE", "CONTAINING", "STARTING WITH", "SIMILAR TO", "LIST", "IIF", "DECODE",
                      "MATCHING", "UPDATE OR INSERT", "MERGE", "BLOB", "SUB_TYPE", "CHARACTER SET",
                      "DO", "WHILE", "INTO", "VARIABLE", "LEAVE", "BREAK", "AUTONOMOUS TRANSACTION"]
    functions = Driver.functions + ["GEN_ID", "IIF", "LIST", "DATEADD", "DATEDIFF", "EXTRACT",
                                    "LPAD", "RPAD", "POSITION", "CHAR_LENGTH", "HASH", "UUID_TO_CHAR",
                                    "GEN_UUID", "RDB$GET_CONTEXT", "RDB$SET_CONTEXT", "REPLACE"]


    def cancel(self):
        """fb_cancel_operation(fb_cancel_raise): the running statement ends with an error, the connection stays usable"""
        try:
            self.conn._att.cancel_operation(3)
            return True
        except Exception:      # noqa: BLE001
            return False

    def connect(self, params):
        self.params_used = dict(params)
        db = params.get("database", "")
        host = (params.get("host") or "").strip()
        port = params.get("port") or 3050
        if params.get("embedded") or not host:
            dsn = db
        else:
            dsn = f"{server_address(host, port)}:{db}"
        kw = dict(user=params.get("user") or None, password=params.get("password") or None,
                  charset=params.get("charset") or "UTF8")
        if params.get("role"):
            kw["role"] = params["role"]
        try:
            mod = require("firebird.driver")
            self._new_api = True
            self.load_errors = [w for w in [use_client_library(params.get("client_library"))] if w]
        except RuntimeError:
            raise
        except Exception:
            mod = require("fdb", "firebird.driver")
            self._new_api = False
        self.module = mod
        iso = (params.get("isolation") or "read committed").lower()
        remote = bool(host) and not params.get("embedded")
        if self._new_api:
            try:
                self.conn = mod.connect(dsn, **kw)
            except Exception as e:
                why = explain_ods_error(str(e), remote)
                if why:
                    raise RuntimeError(why) from e
                raise
            self._set_isolation(mod, iso)
            try:
                self.server_version = "Firebird " + str(self.conn.info.server_version)
            except Exception:
                self.server_version = "Firebird"
            try:
                info = self.conn.info
                self.ods = f"{info.ods_version}.{info.ods_minor_version}"
                self.server_version += f" · {ods_label(self.ods)}"
            except Exception:      # noqa: BLE001
                self.ods = None
            self._legacy_binding()
        else:
            self.conn = mod.connect(dsn=dsn, **kw)
            self._set_isolation(mod, iso)
            self.server_version = "Firebird " + str(getattr(self.conn, "server_version", ""))
        self.after_connect()

    def _legacy_binding(self):
        """a Firebird 4 / 5 server with a client library of Firebird 3 (or older): the client does not know the new
        data types (INT128, DECFLOAT, TIME / TIMESTAMP WITH TIME ZONE) – the server sends them as the older types"""
        self.legacy_types = False
        try:
            from firebird.driver import get_api
            client = get_api().master.get_util_interface().get_client_version()
            client = client[0] if isinstance(client, tuple) else client >> 8
            server = float(self.conn.info.engine_version or 0)
        except Exception:      # noqa: BLE001
            return
        if server >= 4 and client < 4:
            for st in ("SET BIND OF INT128 TO LEGACY", "SET BIND OF DECFLOAT TO LEGACY", "SET BIND OF TIME ZONE TO LEGACY"):
                try:
                    self.conn.execute_immediate(st)
                except Exception:      # noqa: BLE001
                    pass
            self.legacy_types = True
            self.server_version += " (client library of Firebird %d: INT128, DECFLOAT and time zones read as older types)" % client

    def _set_isolation(self, mod, iso):
        """Isolation of the main transaction. firebird-driver starts it as SNAPSHOT by default: then a long-running
        session (with autocommit the transaction is only committed with RETAINING) never sees rows that other programs
        commit later – not even after Refresh. READ COMMITTED (record version) sees them with every statement."""
        if getattr(self, "_new_api", True):
            level = {"snapshot": "SNAPSHOT", "snapshot table stability": "SERIALIZABLE"}.get(iso, "READ_COMMITTED_RECORD_VERSION")
            tpb = mod.tpb(getattr(mod.Isolation, level))
        else:
            tpb = {"snapshot": getattr(mod, "ISOLATION_LEVEL_SNAPSHOT", None),
                   "snapshot table stability": getattr(mod, "ISOLATION_LEVEL_SERIALIZABLE", None)}.get(iso) \
                or mod.ISOLATION_LEVEL_READ_COMMITED
        self.conn.default_tpb = tpb
        main = getattr(self.conn, "main_transaction", None)
        if main is not None:
            try:
                if main.is_active():          # not expected right after connecting – end it, the next one uses the TPB
                    main.commit()
            except Exception:
                pass
            main.default_tpb = tpb

    def check_sql(self, sql):
        from ..core.sqlparams import replace_params
        q, _ = replace_params(sql.strip().rstrip(";"), lambda i, name: "?")
        if re.match(r"^\s*(SET|COMMIT|ROLLBACK|CONNECT|CREATE\s+DATABASE|DROP\s+DATABASE)\b", q, re.I):
            return None
        cur = self.conn.cursor()
        try:
            if getattr(self, "_new_api", True):
                st = cur.prepare(q)
                try:
                    st.free()
                except Exception:
                    pass
            else:
                cur.prep(q)
        except Exception as e:  # noqa: BLE001
            return str(e)
        finally:
            try:
                cur.close()
            except Exception:
                pass
        return None

    def commit(self):
        if self.conn is not None:
            try:
                self.conn.commit(retaining=True)
            except TypeError:
                self.conn.commit()

    def rollback(self):
        if self.conn is not None:
            self.conn.rollback()

    def _rows(self, sql, params=()):
        rows = self.query(sql, params)
        return [tuple(v.strip() if isinstance(v, str) else v for v in r) for r in rows]

    # ------------------------------------------------------------- catalog
    def list_objects(self, otype, schema=None):
        sysf = "COALESCE(RDB$SYSTEM_FLAG, 0) = 0"
        q = {
            M.TABLE: f"SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$VIEW_BLR IS NULL AND {sysf} ORDER BY 1",
            M.VIEW: f"SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$VIEW_BLR IS NOT NULL AND {sysf} ORDER BY 1",
            M.PROCEDURE: f"SELECT RDB$PROCEDURE_NAME FROM RDB$PROCEDURES WHERE {sysf} ORDER BY 1",
            M.FUNCTION: f"SELECT RDB$FUNCTION_NAME FROM RDB$FUNCTIONS WHERE {sysf} ORDER BY 1",
            M.SEQUENCE: f"SELECT RDB$GENERATOR_NAME FROM RDB$GENERATORS WHERE {sysf} ORDER BY 1",
            M.DOMAIN: "SELECT RDB$FIELD_NAME FROM RDB$FIELDS WHERE RDB$FIELD_NAME NOT STARTING WITH 'RDB$' "
                      "AND RDB$FIELD_NAME NOT STARTING WITH 'MON$' AND RDB$FIELD_NAME NOT STARTING WITH 'SEC$' "
                      f"AND {sysf} ORDER BY 1",
            M.EXCEPTION: f"SELECT RDB$EXCEPTION_NAME FROM RDB$EXCEPTIONS WHERE {sysf} ORDER BY 1",
        }
        if otype == M.TRIGGER:
            rows = self._rows(f"SELECT RDB$TRIGGER_NAME, RDB$RELATION_NAME FROM RDB$TRIGGERS WHERE {sysf} ORDER BY 1")
            return [DbObject(r[0], M.TRIGGER, parent=r[1]) for r in rows]
        if otype == M.INDEX:
            rows = self._rows(f"SELECT RDB$INDEX_NAME, RDB$RELATION_NAME FROM RDB$INDICES WHERE {sysf} ORDER BY 1")
            return [DbObject(r[0], M.INDEX, parent=r[1]) for r in rows]
        sql = q.get(otype)
        if not sql:
            return []
        try:
            rows = self._rows(sql)
        except Exception:
            if otype == M.FUNCTION:  # Firebird < 3
                return []
            raise
        return [DbObject(r[0], otype) for r in rows]

    def system_objects(self, schema=None):
        rows = self._rows("SELECT RDB$RELATION_NAME, RDB$VIEW_BLR IS NULL FROM RDB$RELATIONS "
                          "WHERE COALESCE(RDB$SYSTEM_FLAG, 0) <> 0 ORDER BY 1")
        return [DbObject(r[0], M.TABLE if r[1] else M.VIEW) for r in rows]

    def get_referencing(self, table, schema=None):
        rows = self._rows(
            "SELECT rc.RDB$CONSTRAINT_NAME, CAST(NULL AS VARCHAR(1)), rc.RDB$RELATION_NAME, s.RDB$FIELD_NAME, s2.RDB$FIELD_NAME "
            "FROM RDB$RELATION_CONSTRAINTS rc "
            "JOIN RDB$REF_CONSTRAINTS ref ON ref.RDB$CONSTRAINT_NAME = rc.RDB$CONSTRAINT_NAME "
            "JOIN RDB$RELATION_CONSTRAINTS rc2 ON rc2.RDB$CONSTRAINT_NAME = ref.RDB$CONST_NAME_UQ "
            "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
            "JOIN RDB$INDEX_SEGMENTS s2 ON s2.RDB$INDEX_NAME = rc2.RDB$INDEX_NAME "
            " AND s2.RDB$FIELD_POSITION = s.RDB$FIELD_POSITION "
            "WHERE rc.RDB$CONSTRAINT_TYPE = 'FOREIGN KEY' AND rc2.RDB$RELATION_NAME = ? "
            "ORDER BY rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_POSITION", (table,))
        return self._group_referencing(rows)

    def get_pk_name(self, table, schema=None):
        return self.scalar("SELECT TRIM(RDB$CONSTRAINT_NAME) FROM RDB$RELATION_CONSTRAINTS "
                           "WHERE RDB$RELATION_NAME = ? AND RDB$CONSTRAINT_TYPE = 'PRIMARY KEY'", (table,))

    def get_columns(self, table, schema=None):
        pk = set(self.get_primary_key(table))
        try:   # Firebird 3+: identity columns
            ident = {r[0].strip() for r in self.query(
                "SELECT RDB$FIELD_NAME FROM RDB$RELATION_FIELDS WHERE RDB$RELATION_NAME = ? AND RDB$IDENTITY_TYPE IS NOT NULL",
                (table,))}
        except Exception:
            ident = set()
        return self._columns_of(self._column_rows("WHERE rf.RDB$RELATION_NAME = ?", (table,)), pk, ident)

    def catalog_bulk(self, schema=None) -> dict:
        """columns, primary keys and foreign keys of all tables in a few queries (instead of several per table – over a
        network the list of a database with hundreds of tables otherwise takes minutes): {table: (columns, pk, fks)}"""
        tables = [o.name for o in self.list_objects(M.TABLE, schema)]
        sysf = "COALESCE(r.RDB$SYSTEM_FLAG, 0) = 0 AND r.RDB$VIEW_BLR IS NULL"
        rows = self._column_rows(f"JOIN RDB$RELATIONS r ON r.RDB$RELATION_NAME = rf.RDB$RELATION_NAME WHERE {sysf}", (),
                                 with_table=True)
        pks: dict = {}
        for t, c in self._rows(
                "SELECT rc.RDB$RELATION_NAME, s.RDB$FIELD_NAME FROM RDB$RELATION_CONSTRAINTS rc "
                "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
                "WHERE rc.RDB$CONSTRAINT_TYPE = 'PRIMARY KEY' ORDER BY rc.RDB$RELATION_NAME, s.RDB$FIELD_POSITION"):
            pks.setdefault(t, []).append(c)
        try:
            ident_rows = self._rows("SELECT RDB$RELATION_NAME, RDB$FIELD_NAME FROM RDB$RELATION_FIELDS WHERE RDB$IDENTITY_TYPE IS NOT NULL")
        except Exception:
            ident_rows = []
        idents: dict = {}
        for t, c in ident_rows:
            idents.setdefault(t, set()).add(c)
        fks: dict = {}
        for t, name, col, rt, rcol, od, ou in self._rows(
                "SELECT rc.RDB$RELATION_NAME, rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_NAME, rc2.RDB$RELATION_NAME, s2.RDB$FIELD_NAME, "
                "ref.RDB$DELETE_RULE, ref.RDB$UPDATE_RULE "
                "FROM RDB$RELATION_CONSTRAINTS rc "
                "JOIN RDB$REF_CONSTRAINTS ref ON ref.RDB$CONSTRAINT_NAME = rc.RDB$CONSTRAINT_NAME "
                "JOIN RDB$RELATION_CONSTRAINTS rc2 ON rc2.RDB$CONSTRAINT_NAME = ref.RDB$CONST_NAME_UQ "
                "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
                "JOIN RDB$INDEX_SEGMENTS s2 ON s2.RDB$INDEX_NAME = rc2.RDB$INDEX_NAME "
                " AND s2.RDB$FIELD_POSITION = s.RDB$FIELD_POSITION "
                "WHERE rc.RDB$CONSTRAINT_TYPE = 'FOREIGN KEY' "
                "ORDER BY rc.RDB$RELATION_NAME, rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_POSITION"):
            fk = fks.setdefault(t, {}).setdefault(name, ForeignKey(name, [], rt, [], None, od, ou))
            fk.columns.append(col)
            fk.ref_columns.append(rcol)
        by_table: dict = {}
        for r in rows:
            by_table.setdefault(r[0].strip(), []).append(r[1:])
        return {t: (self._columns_of(by_table.get(t, []), set(pks.get(t, [])), idents.get(t, set())), pks.get(t, []),
                    list(fks.get(t, {}).values())) for t in tables}

    def _column_rows(self, where, params, with_table=False):
        return self.query(
            "SELECT " + ("rf.RDB$RELATION_NAME, " if with_table else "") + "rf.RDB$FIELD_NAME, " + FIELD_TYPE_SQL + ", "
            "COALESCE(rf.RDB$NULL_FLAG, f.RDB$NULL_FLAG, 0), "
            "COALESCE(rf.RDB$DEFAULT_SOURCE, f.RDB$DEFAULT_SOURCE), rf.RDB$FIELD_SOURCE, "
            "rf.RDB$FIELD_POSITION, f.RDB$COMPUTED_SOURCE, rf.RDB$DESCRIPTION, cs.RDB$CHARACTER_SET_NAME, co.RDB$COLLATION_NAME "
            "FROM RDB$RELATION_FIELDS rf JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE "
            "LEFT JOIN RDB$CHARACTER_SETS cs ON cs.RDB$CHARACTER_SET_ID = f.RDB$CHARACTER_SET_ID "
            "LEFT JOIN RDB$COLLATIONS co ON co.RDB$COLLATION_ID = COALESCE(rf.RDB$COLLATION_ID, f.RDB$COLLATION_ID) "
            " AND co.RDB$CHARACTER_SET_ID = f.RDB$CHARACTER_SET_ID "
            f"{where} ORDER BY " + ("rf.RDB$RELATION_NAME, " if with_table else "") + "rf.RDB$FIELD_POSITION", params)

    def _columns_of(self, rows, pk, ident):
        cols = []
        for r in rows:
            name = r[0].strip()
            typ = fb_type(*r[1:8])
            src = (r[10] or "").strip()
            if src and not src.startswith("RDB$"):
                typ = src  # domain based column
            default = text_value(r[9])
            if default:
                default = default.strip()
                if default.upper().startswith("DEFAULT"):
                    default = default[7:].strip()
            computed = (text_value(r[12]) or "").strip() or None
            cs = (r[14] or "").strip() or None
            co = (r[15] or "").strip() or None
            textual = r[1] in (14, 37, 40) or (r[1] == 261 and r[2] == 1)
            domain = bool(src and not src.startswith("RDB$"))
            charset = cs if textual and not domain else None
            collation = co if textual and co and co != cs else None
            cols.append(Column(name, typ, not r[8], None if computed else default, name in pk,
                               autoinc=name in ident and not computed, position=(r[11] or 0) + 1,
                               comment=text_value(r[13]), computed=computed, charset=charset, collation=collation))
        return cols

    def get_primary_key(self, table, schema=None):
        rows = self._rows(
            "SELECT s.RDB$FIELD_NAME FROM RDB$RELATION_CONSTRAINTS rc "
            "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
            "WHERE rc.RDB$CONSTRAINT_TYPE = 'PRIMARY KEY' AND rc.RDB$RELATION_NAME = ? "
            "ORDER BY s.RDB$FIELD_POSITION", (table,))
        return [r[0] for r in rows]

    def get_indexes(self, table, schema=None):
        rows = self._rows(
            "SELECT i.RDB$INDEX_NAME, s.RDB$FIELD_NAME, i.RDB$UNIQUE_FLAG, "
            "(SELECT COUNT(*) FROM RDB$RELATION_CONSTRAINTS rc WHERE rc.RDB$INDEX_NAME = i.RDB$INDEX_NAME "
            " AND rc.RDB$CONSTRAINT_TYPE = 'PRIMARY KEY') "
            "FROM RDB$INDICES i LEFT JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = i.RDB$INDEX_NAME "
            "WHERE i.RDB$RELATION_NAME = ? ORDER BY i.RDB$INDEX_NAME, s.RDB$FIELD_POSITION", (table,))
        out: dict = {}
        for name, col, uniq, prim in rows:
            i = out.setdefault(name, Index(name, [], bool(uniq), bool(prim)))
            if col:
                i.columns.append(col)
        return list(out.values())

    domain_editor = True

    def domain_info(self, name, schema=None):
        r = self._rows("SELECT f.RDB$FIELD_NAME, " + FIELD_TYPE_SQL + ", f.RDB$NULL_FLAG, f.RDB$DEFAULT_SOURCE, "
                       "f.RDB$VALIDATION_SOURCE FROM RDB$FIELDS f WHERE f.RDB$FIELD_NAME = ?", (name,))
        if not r:
            raise LookupError(f"Domain {name} does not exist.")
        r = r[0]
        dflt = (text_value(r[9]) or "").strip()
        dflt = re.sub(r"^DEFAULT\s+", "", dflt, flags=re.I)
        chk = (text_value(r[10]) or "").strip()
        chk = re.sub(r"^CHECK\s*", "", chk, flags=re.I)
        return {"name": (r[0] or "").strip(), "type": fb_type(*r[1:8]), "nullable": not r[8],
                "default": dflt or None, "check": self.paren_expr(chk)[1:-1] if chk else None}

    def domain_def(self, d, schema=None):
        s = super().domain_def(d, schema)
        return s.replace(" CHECK (", " CHECK (", 1)

    def alter_domain_sql(self, old, new, schema=None):
        q = self.quote(old["name"])
        out = []
        if (new.get("type") or "").replace(" ", "").upper() != (old.get("type") or "").replace(" ", "").upper():
            out.append(f"ALTER DOMAIN {q} TYPE {new['type']}")
        nd, od = (new.get("default") or "").strip(), (old.get("default") or "").strip()
        if nd != od:
            out.append(f"ALTER DOMAIN {q} SET DEFAULT {nd}" if nd else f"ALTER DOMAIN {q} DROP DEFAULT")
        if bool(new.get("nullable", True)) != bool(old.get("nullable", True)):
            out.append(f"ALTER DOMAIN {q} {'DROP' if new.get('nullable', True) else 'SET'} NOT NULL")
        nc, oc = (new.get("check") or "").strip(), (old.get("check") or "").strip()
        if nc != oc:
            if oc:
                out.append(f"ALTER DOMAIN {q} DROP CONSTRAINT")
            if nc:
                out.append(f"ALTER DOMAIN {q} ADD CONSTRAINT CHECK {self.paren_expr(nc)}")
        if new["name"] != old["name"]:
            out.append(f"ALTER DOMAIN {q} TO {self.quote(new['name'])}")
        return out

    def fk_index_names(self, table, schema=None):
        """indexes behind PRIMARY KEY, FOREIGN KEY and UNIQUE constraints are not shown in the index list"""
        rows = self._rows("SELECT RDB$INDEX_NAME FROM RDB$RELATION_CONSTRAINTS WHERE RDB$RELATION_NAME = ? "
                          "AND RDB$CONSTRAINT_TYPE IN ('PRIMARY KEY', 'FOREIGN KEY', 'UNIQUE')", (table,))
        return {(r[0] or "").strip() for r in rows if r[0]} | super().fk_index_names(table, schema)

    # ------------------------------------------------------------- table designer: extras, constraints
    like_param = "CAST(? AS VARCHAR(255))"
    selectable_types = ("procedure",)

    def proc_params(self, name):
        """parameters of a procedure with everything that can be set on them:
        [{name, output, type (as written in the DDL), base_type, not_null, default, charset, collation, comment}]"""
        try:
            rows = self._rows(
                "SELECT p.RDB$PARAMETER_NAME, p.RDB$PARAMETER_TYPE, " + FIELD_TYPE_SQL + ", p.RDB$FIELD_SOURCE, "
                "p.RDB$NULL_FLAG, COALESCE(p.RDB$DEFAULT_SOURCE, CASE WHEN p.RDB$FIELD_SOURCE STARTING WITH 'RDB$' "
                "THEN f.RDB$DEFAULT_SOURCE END), p.RDB$PARAMETER_MECHANISM, p.RDB$RELATION_NAME, p.RDB$FIELD_NAME, "
                "cs.RDB$CHARACTER_SET_NAME, co.RDB$COLLATION_NAME, p.RDB$DESCRIPTION, f.RDB$CHARACTER_SET_ID "
                "FROM RDB$PROCEDURE_PARAMETERS p JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = p.RDB$FIELD_SOURCE "
                "LEFT JOIN RDB$CHARACTER_SETS cs ON cs.RDB$CHARACTER_SET_ID = f.RDB$CHARACTER_SET_ID "
                "LEFT JOIN RDB$COLLATIONS co ON co.RDB$COLLATION_ID = COALESCE(p.RDB$COLLATION_ID, f.RDB$COLLATION_ID) "
                "  AND co.RDB$CHARACTER_SET_ID = f.RDB$CHARACTER_SET_ID "
                "WHERE p.RDB$PROCEDURE_NAME = ? ORDER BY p.RDB$PARAMETER_TYPE, p.RDB$PARAMETER_NUMBER", (name,))
            full = True
        except Exception:     # Firebird before 2.1: no NULL_FLAG / DEFAULT_SOURCE / MECHANISM / COLLATION_ID
            rows = self._rows(
                "SELECT p.RDB$PARAMETER_NAME, p.RDB$PARAMETER_TYPE, " + FIELD_TYPE_SQL + ", p.RDB$FIELD_SOURCE, "
                "CASE WHEN p.RDB$FIELD_SOURCE STARTING WITH 'RDB$' THEN f.RDB$DEFAULT_SOURCE END "
                "FROM RDB$PROCEDURE_PARAMETERS p JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = p.RDB$FIELD_SOURCE "
                "WHERE p.RDB$PROCEDURE_NAME = ? ORDER BY p.RDB$PARAMETER_TYPE, p.RDB$PARAMETER_NUMBER", (name,))
            full = False
        try:
            db_cs = (self._rows("SELECT RDB$CHARACTER_SET_NAME FROM RDB$DATABASE")[0][0] or "").strip() or None
        except Exception:
            db_cs = None
        out = []
        for r in rows:
            base = fb_type(*r[2:9])
            src = (r[9] or "").strip()
            user_domain = bool(src) and not src.startswith("RDB$")
            p = {"name": (r[0] or "").strip(), "output": r[1] == 1, "base_type": base, "type": base,
                 "not_null": False, "default": None, "charset": "", "collation": "", "comment": None}
            if full:
                null_flag, dsrc, mech, rel, fld, cs, co, desc = r[10:18]
                p["not_null"] = bool(null_flag)
                d = (text_value(dsrc) or "").strip()
                d = re.sub(r"^(DEFAULT\b|=)\s*", "", d, flags=re.I).strip()
                p["default"] = d or None
                p["comment"] = text_value(desc) or None
                if rel and fld:
                    p["type"] = f"TYPE OF COLUMN {self.quote(rel.strip())}.{self.quote(fld.strip())}"
                elif user_domain:
                    p["type"] = ("TYPE OF " if mech == 1 else "") + self.quote(src)
                else:
                    text_type = bool(self.TEXT_TYPE_RE.match(base))
                    if text_type and cs and cs.strip() not in ("NONE",) and cs.strip() != db_cs:
                        p["charset"] = cs.strip()
                    if text_type and co and cs and co.strip() != cs.strip():
                        p["collation"] = co.strip()
            else:
                if user_domain:
                    p["type"] = self.quote(src)
                d = re.sub(r"^(DEFAULT\b|=)\s*", "", (text_value(r[10]) or "").strip(), flags=re.I).strip() if len(r) > 10 else ""
                p["default"] = d or None
            if p["output"]:
                p["default"] = None
            out.append(p)
        return out

    def param_comment_sql(self, proc, param, comment):
        val = "NULL" if not comment else "'" + comment.replace("'", "''") + "'"
        return f"COMMENT ON PARAMETER {self.quote(proc)}.{self.quote(param)} IS {val}"

    def get_routine_columns(self, name, schema=None):
        prm = self.proc_params(name)
        ins = [{"name": p["name"], "type": p["base_type"], "default": p["default"]} for p in prm if not p["output"]]
        outs = [{"name": p["name"], "type": p["base_type"]} for p in prm if p["output"]]
        try:     # RDB$PROCEDURE_TYPE: 1 = selectable (contains SUSPEND), 2 = executable
            pt = self._rows("SELECT RDB$PROCEDURE_TYPE FROM RDB$PROCEDURES WHERE RDB$PROCEDURE_NAME = ?", (name,))
            selectable = bool(outs) and (not pt or pt[0][0] in (None, 1))
        except Exception:
            selectable = bool(outs)
        return {"inputs": ins, "outputs": outs, "selectable": selectable}
    column_extras = ("charset", "collation", "comment")
    constraint_editor = True
    dual = " FROM RDB$DATABASE"
    context_defaults = {
        "date": ["CURRENT_DATE", "'TODAY'", "'TOMORROW'", "'YESTERDAY'", "'NOW'"],
        "time": ["CURRENT_TIME", "LOCALTIME", "'NOW'"],
        "timestamp": ["CURRENT_TIMESTAMP", "LOCALTIMESTAMP", "'NOW'", "'TODAY'", "'TOMORROW'", "'YESTERDAY'"],
        "text": ["CURRENT_USER", "CURRENT_ROLE", "USER"],
        "integer": ["CURRENT_CONNECTION", "CURRENT_TRANSACTION"],
        "any": ["NULL"],
    }
    TEXT_TYPE_RE = re.compile(r"^\s*(VAR)?CHAR|^\s*CHARACTER|^\s*NCHAR|^\s*NATIONAL|^\s*BLOB\s+SUB_TYPE\s+(TEXT|1)\b", re.I)

    def charset_catalog(self):
        rows = self._rows("SELECT cs.RDB$CHARACTER_SET_NAME, co.RDB$COLLATION_NAME FROM RDB$CHARACTER_SETS cs "
                          "LEFT JOIN RDB$COLLATIONS co ON co.RDB$CHARACTER_SET_ID = cs.RDB$CHARACTER_SET_ID "
                          "ORDER BY cs.RDB$CHARACTER_SET_NAME, co.RDB$COLLATION_NAME")
        out: dict = {}
        for cs, co in rows:
            out.setdefault(cs, [])
            if co:
                out[cs].append(co)
        try:
            dflt = (self._rows("SELECT RDB$CHARACTER_SET_NAME FROM RDB$DATABASE")[0][0] or "").strip() or None
        except Exception:
            dflt = None
        return {"default": dflt, "charsets": [{"name": k, "collations": v} for k, v in out.items()]}

    def get_unique_constraints(self, table, schema=None):
        rows = self._rows("SELECT rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_NAME FROM RDB$RELATION_CONSTRAINTS rc "
                          "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
                          "WHERE rc.RDB$RELATION_NAME = ? AND rc.RDB$CONSTRAINT_TYPE = 'UNIQUE' "
                          "ORDER BY rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_POSITION", (table,))
        out: dict = {}
        for n, c in rows:
            out.setdefault(n, []).append(c)
        return [{"name": k, "columns": v} for k, v in out.items()]

    def get_check_constraints(self, table, schema=None):
        rows = self.query("SELECT rc.RDB$CONSTRAINT_NAME, t.RDB$TRIGGER_SOURCE FROM RDB$RELATION_CONSTRAINTS rc "
                          "JOIN RDB$CHECK_CONSTRAINTS cc ON cc.RDB$CONSTRAINT_NAME = rc.RDB$CONSTRAINT_NAME "
                          "JOIN RDB$TRIGGERS t ON t.RDB$TRIGGER_NAME = cc.RDB$TRIGGER_NAME "
                          "WHERE rc.RDB$RELATION_NAME = ? AND rc.RDB$CONSTRAINT_TYPE = 'CHECK' "
                          "ORDER BY rc.RDB$CONSTRAINT_NAME", (table,))
        out = {}
        for n, src in rows:      # every CHECK has an insert and an update trigger with the same source
            n = (n or "").strip()
            if n in out:
                continue
            expr = re.sub(r"^\s*CHECK\s*", "", text_value(src) or "", flags=re.I).strip()
            out[n] = self.paren_expr(expr)[1:-1].strip() if expr else ""
        return [{"name": k, "expr": v} for k, v in out.items()]

    # built-in types that are not text: CHARACTER SET / COLLATE are not allowed on them
    NON_TEXT_TYPE_RE = re.compile(r"^\s*(SMALLINT|INTEGER|INT|BIGINT|INT128|NUMERIC|DECIMAL|FLOAT|DOUBLE|REAL|DECFLOAT|DATE|TIME|"
                                  r"TIMESTAMP|BOOLEAN|BLOB(?!\s+SUB_TYPE\s+(TEXT|1)\b))\b", re.I)

    def _collate_ok(self, typ) -> bool:
        """COLLATE may follow a text type or a domain (a domain of a text type), never a number, date or binary BLOB"""
        return bool(self.TEXT_TYPE_RE.match(typ or "")) or not self.NON_TEXT_TYPE_RE.match(typ or "")

    def _charset_part(self, c) -> str:
        s = ""
        if c.charset and self.TEXT_TYPE_RE.match(c.type or ""):
            s += f" CHARACTER SET {c.charset}"
        return s

    def col_def(self, c):
        if c.computed:
            return self.computed_def(c)
        s = f"{self.quote(c.name)} {c.type}{self._charset_part(c)}"
        if c.autoinc and self.identity_clause:
            s += " " + self.identity_clause
        if c.default not in (None, ""):
            s += f" DEFAULT {c.default}"
        if not c.nullable:
            s += " NOT NULL"
        if c.collation and self._collate_ok(c.type):
            s += f" COLLATE {c.collation}"
        return s

    def comment_sql(self, table, col, comment) -> str:
        val = "NULL" if not comment else "'" + comment.replace("'", "''") + "'"
        return f"COMMENT ON COLUMN {self.quote(table)}.{self.quote(col)} IS {val}"

    def create_table_sql(self, name, schema, cols, fks=None, uniques=None, checks=None):
        out = super().create_table_sql(name, schema, cols, fks, uniques, checks)
        return out + [self.comment_sql(name, c.name, c.comment) for c in cols if c.comment]

    def add_column_sql(self, table, schema, col):
        out = [f"ALTER TABLE {self.quote(table)} ADD {self.col_def(col)}"]
        return out + ([self.comment_sql(table, col.name, col.comment)] if col.comment else [])

    def alter_column_sql(self, table, schema, old, new):
        text = not new.computed and bool(self.TEXT_TYPE_RE.match(new.type or ""))
        if text and (old.collation or "") != (new.collation or ""):
            # ALTER COLUMN … TYPE does not accept COLLATE – the structure editor changes the collation with a process
            # that replaces the column (core.migrate); a plain script can not do it
            raise NotImplementedError(f"{self.display} can not change the collation of an existing column with ALTER TABLE "
                                      f"(the column has to be replaced – Apply prepares the process).")
        cs_changed = text and (old.charset or "") != (new.charset or "")
        o2 = old.copy()
        o2.charset, o2.collation, o2.comment = new.charset, new.collation, new.comment
        if cs_changed:
            o2.type = "\x00"            # forces ALTER … TYPE with the new character set
        out = super().alter_column_sql(table, schema, o2, new)
        if (old.comment or "") != (new.comment or ""):
            out.append(self.comment_sql(table, new.name, new.comment))
        return out

    def alter_type_sql(self, table, schema, col):
        # no COLLATE: Firebird's ALTER COLUMN … TYPE does not accept it (the column keeps its collation)
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(col.name)} TYPE {col.type}{self._charset_part(col)}"]

    def computed_def(self, c):
        typ = f" {c.type}" if c.type and c.type.strip() else ""
        return f"{self.quote(c.name)}{typ} COMPUTED BY {self.paren_expr(c.computed)}"

    def alter_computed_sql(self, table, schema, old, new):
        if old.computed and new.computed:     # Firebird can change the expression in place
            out = self.rename_column_sql(table, schema, old.name, new.name) if new.name != old.name else []
            typ = f" TYPE {new.type}" if new.type and new.type.replace(" ", "").upper() != old.type.replace(" ", "").upper() else ""
            return out + [f"ALTER TABLE {self.qname(table, schema)} ALTER COLUMN {self.quote(new.name)}{typ} "
                          f"COMPUTED BY {self.paren_expr(new.computed)}"]
        return super().alter_computed_sql(table, schema, old, new)

    def get_foreign_keys(self, table, schema=None):
        rows = self._rows(
            "SELECT rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_NAME, rc2.RDB$RELATION_NAME, s2.RDB$FIELD_NAME, "
            "ref.RDB$DELETE_RULE, ref.RDB$UPDATE_RULE "
            "FROM RDB$RELATION_CONSTRAINTS rc "
            "JOIN RDB$REF_CONSTRAINTS ref ON ref.RDB$CONSTRAINT_NAME = rc.RDB$CONSTRAINT_NAME "
            "JOIN RDB$RELATION_CONSTRAINTS rc2 ON rc2.RDB$CONSTRAINT_NAME = ref.RDB$CONST_NAME_UQ "
            "JOIN RDB$INDEX_SEGMENTS s ON s.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
            "JOIN RDB$INDEX_SEGMENTS s2 ON s2.RDB$INDEX_NAME = rc2.RDB$INDEX_NAME "
            " AND s2.RDB$FIELD_POSITION = s.RDB$FIELD_POSITION "
            "WHERE rc.RDB$CONSTRAINT_TYPE = 'FOREIGN KEY' AND rc.RDB$RELATION_NAME = ? "
            "ORDER BY rc.RDB$CONSTRAINT_NAME, s.RDB$FIELD_POSITION", (table,))
        fks: dict = {}
        for name, col, rt, rcol, od, ou in rows:
            fk = fks.setdefault(name, ForeignKey(name, [], rt, [], None, od, ou))
            fk.columns.append(col)
            fk.ref_columns.append(rcol)
        return list(fks.values())

    def _proc_param_sql(self, p) -> str:
        """one parameter of CREATE PROCEDURE with NOT NULL, CHARACTER SET, COLLATE and the default"""
        s = f"  {self.quote(p['name'])} {p['type']}"
        if p.get("charset"):
            s += f" CHARACTER SET {p['charset']}"
        if p.get("not_null"):
            s += " NOT NULL"
        if p.get("collation") and self._collate_ok(p["type"]):
            s += f" COLLATE {p['collation']}"
        if p.get("default") and not p.get("output"):
            s += f" = {p['default']}"
        return s

    def _params_sql(self, rows) -> list:
        out = []
        for r in rows:
            name = r[0].strip()
            src = (r[8] or "").strip() if len(r) > 8 else ""
            typ = src if src and not src.startswith("RDB$") else fb_type(*r[1:8])
            out.append(f"  {self.quote(name)} {typ}")
        return out

    def get_ddl(self, obj):
        n = obj.name
        if obj.type == M.TABLE:
            return self.table_ddl(n)
        if obj.type == M.VIEW:
            src = text_value(self.scalar("SELECT RDB$VIEW_SOURCE FROM RDB$RELATIONS WHERE RDB$RELATION_NAME = ?", (n,)))
            cols = [r[0] for r in self._rows("SELECT RDB$FIELD_NAME FROM RDB$RELATION_FIELDS WHERE RDB$RELATION_NAME = ? "
                                             "ORDER BY RDB$FIELD_POSITION", (n,))]
            return (f"CREATE OR ALTER VIEW {self.quote(n)} ({', '.join(self.quote(c) for c in cols)})\nAS\n"
                    f"{(src or '').strip()}")
        if obj.type == M.PROCEDURE:
            src = text_value(self.scalar("SELECT RDB$PROCEDURE_SOURCE FROM RDB$PROCEDURES WHERE RDB$PROCEDURE_NAME = ?", (n,))) or ""
            prm = self.proc_params(n)
            ins = [self._proc_param_sql(p) for p in prm if not p["output"]]
            outs = [self._proc_param_sql(p) for p in prm if p["output"]]
            s = f"CREATE OR ALTER PROCEDURE {self.quote(n)}"
            if ins:
                s += " (\n" + ",\n".join(ins) + "\n)"
            if outs:
                s += "\nRETURNS (\n" + ",\n".join(outs) + "\n)"
            body = src.strip()
            if not body.upper().startswith("AS"):
                body = "AS\n" + body
            return s + "\n" + body
        if obj.type == M.FUNCTION:
            src = text_value(self.scalar("SELECT RDB$FUNCTION_SOURCE FROM RDB$FUNCTIONS WHERE RDB$FUNCTION_NAME = ?", (n,))) or ""
            ret = self.scalar("SELECT RDB$RETURN_ARGUMENT FROM RDB$FUNCTIONS WHERE RDB$FUNCTION_NAME = ?", (n,))
            args = self.query(
                "SELECT a.RDB$ARGUMENT_NAME, " + FIELD_TYPE_SQL + ", a.RDB$FIELD_SOURCE, a.RDB$ARGUMENT_POSITION "
                "FROM RDB$FUNCTION_ARGUMENTS a LEFT JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = a.RDB$FIELD_SOURCE "
                "WHERE a.RDB$FUNCTION_NAME = ? ORDER BY a.RDB$ARGUMENT_POSITION", (n,))
            ins = self._params_sql([r for r in args if r[9] != ret and r[0]])
            rt = [r for r in args if r[9] == ret]
            rtype = self._params_sql([("X",) + tuple(rt[0][1:])])[0].split(" ", 3)[-1] if rt else "INTEGER"
            if not src:
                return f"-- External (UDF) function {n}: source code is not available"
            body = src.strip()
            if not body.upper().startswith("AS"):
                body = "AS\n" + body
            return (f"CREATE OR ALTER FUNCTION {self.quote(n)} (\n" + ",\n".join(ins) +
                    f"\n)\nRETURNS {rtype}\n{body}")
        if obj.type == M.TRIGGER:
            r = self.query("SELECT RDB$RELATION_NAME, RDB$TRIGGER_TYPE, RDB$TRIGGER_SEQUENCE, "
                           "RDB$TRIGGER_INACTIVE, RDB$TRIGGER_SOURCE FROM RDB$TRIGGERS WHERE RDB$TRIGGER_NAME = ?", (n,))
            if not r:
                return ""
            rel, typ, seq, inactive, src = r[0]
            src = (text_value(src) or "").strip()
            if not src.upper().startswith("AS"):
                src = "AS\n" + src
            head = f"CREATE OR ALTER TRIGGER {self.quote(n)}"
            if rel:
                head += f" FOR {self.quote(rel.strip())}"
            head += f"\n{'INACTIVE' if inactive else 'ACTIVE'} {decode_trigger_type(typ)} POSITION {seq or 0}"
            return head + "\n" + src
        if obj.type == M.SEQUENCE:
            val = self.scalar(f"SELECT GEN_ID({self.quote(n)}, 0) FROM RDB$DATABASE")
            return f"CREATE SEQUENCE {self.quote(n)};\nALTER SEQUENCE {self.quote(n)} RESTART WITH {val};"
        if obj.type == M.DOMAIN:
            r = self.query("SELECT f.RDB$FIELD_NAME, " + FIELD_TYPE_SQL + ", f.RDB$NULL_FLAG, f.RDB$DEFAULT_SOURCE, "
                           "f.RDB$VALIDATION_SOURCE FROM RDB$FIELDS f WHERE f.RDB$FIELD_NAME = ?", (n,))
            if not r:
                return ""
            r = r[0]
            s = f"CREATE DOMAIN {self.quote(n)} AS {fb_type(*r[1:8])}"
            if text_value(r[9]):
                s += " " + text_value(r[9]).strip()
            if r[8]:
                s += " NOT NULL"
            if text_value(r[10]):
                s += " " + text_value(r[10]).strip()
            return s + ";"
        if obj.type == M.EXCEPTION:
            msg = self.scalar("SELECT RDB$MESSAGE FROM RDB$EXCEPTIONS WHERE RDB$EXCEPTION_NAME = ?", (n,))
            return f"CREATE OR ALTER EXCEPTION {self.quote(n)} '{(msg or '').replace(chr(39), chr(39) * 2)}';"
        if obj.type == M.INDEX:
            r = self._rows("SELECT RDB$RELATION_NAME, RDB$UNIQUE_FLAG, RDB$INDEX_TYPE FROM RDB$INDICES WHERE RDB$INDEX_NAME = ?", (n,))
            cols = [c[0] for c in self._rows("SELECT RDB$FIELD_NAME FROM RDB$INDEX_SEGMENTS WHERE RDB$INDEX_NAME = ? "
                                             "ORDER BY RDB$FIELD_POSITION", (n,))]
            if not r:
                return ""
            rel, uniq, itype = r[0]
            return (f"CREATE {'UNIQUE ' if uniq else ''}{'DESCENDING ' if itype == 1 else ''}INDEX {self.quote(n)} "
                    f"ON {self.quote(rel)} ({', '.join(self.quote(c) for c in cols)});")
        return super().get_ddl(obj)

    def object_source(self, obj):
        return self.get_ddl(obj)

    def apply_source(self, obj, source):
        return [source.strip().rstrip(";").rstrip("^")]

    # ------------------------------------------------------------- DDL generation
    def drop_column_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.quote(table)} DROP {self.quote(col)}"]

    def rename_column_sql(self, table, schema, old, new):
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(old)} TO {self.quote(new)}"]

    def alter_null_sql(self, table, schema, col):
        act = "DROP NOT NULL" if col.nullable else "SET NOT NULL"
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(col.name)} {act}"]

    def reorder_columns_sql(self, table, schema, cols):
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(c.name)} POSITION {i + 1}"
                for i, c in enumerate(cols)]

    def script_item(self, sql, code):
        if not code:
            return super().script_item(sql, code)
        body = sql.strip().rstrip("^").rstrip().rstrip(";").rstrip()
        return f"SET TERM ^ ;\n{body}^\nSET TERM ; ^"

    def rename_table_sql(self, table, schema, new):
        raise NotImplementedError("Firebird does not support renaming tables.")

    def drop_sql(self, obj):
        if obj.type == M.SEQUENCE:
            return [f"DROP SEQUENCE {self.quote(obj.name)}"]
        return super().drop_sql(obj)

    def new_object_template(self, otype, schema=None):
        t = {
            M.PROCEDURE: "CREATE OR ALTER PROCEDURE NEW_PROCEDURE (\n  P_ID INTEGER\n)\nRETURNS (\n  RESULT VARCHAR(100)\n)\nAS\n"
                         "BEGIN\n  RESULT = 'OK';\n  SUSPEND;\nEND",
            M.FUNCTION: "CREATE OR ALTER FUNCTION NEW_FUNCTION (\n  A INTEGER\n)\nRETURNS INTEGER\nAS\nBEGIN\n  RETURN A * 2;\nEND",
            M.TRIGGER: "CREATE OR ALTER TRIGGER NEW_TRIGGER FOR <TABLE>\nACTIVE BEFORE INSERT POSITION 0\nAS\nBEGIN\n"
                       "  IF (NEW.ID IS NULL) THEN NEW.ID = GEN_ID(GEN_<TABLE>_ID, 1);\nEND",
            M.VIEW: "CREATE OR ALTER VIEW NEW_VIEW\nAS\nSELECT 1 AS X FROM RDB$DATABASE",
            M.SEQUENCE: "CREATE SEQUENCE NEW_SEQUENCE",
            M.DOMAIN: "CREATE DOMAIN D_NEW AS VARCHAR(100) NOT NULL",
            M.EXCEPTION: "CREATE EXCEPTION E_NEW 'Error message'",
        }
        return t.get(otype, super().new_object_template(otype, schema))

    def explain(self, sql):
        cur = self.conn.cursor()
        try:
            if getattr(self, "_new_api", False):
                stmt = cur.prepare(sql)
                plan = stmt.plan
            else:
                plan = cur.prep(sql).plan  # pragma: no cover
        finally:
            cur.close()
        from .base import ResultSet
        return [ResultSet(["PLAN"], [(line,) for line in str(plan).splitlines()])]
