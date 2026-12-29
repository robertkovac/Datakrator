"""Common parts of the database tools (Tools menu): schema compare, data compare, data pump, search in database.

  * Progress   – state of a running tool (items, counters, log) read by the user interface while it runs
  * open_copy  – an own connection for a tool, so that a long run neither blocks nor mixes with the user's work
  * TableInfo  – columns, key, foreign keys, indexes … of a table (read_table)
  * load_order – the order in which tables can be filled: parents before the tables that reference them; foreign keys
                 in a cycle (and to the table itself) are reported so that they can be filled in two passes
  * map_type   – a column type of one database for another one (by type family, length, precision)
  * converter  – a value read from one database as the other database expects it
"""
from __future__ import annotations

import os
import datetime as _dt
import re
import threading
import time
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Callable, Optional

from . import model as M
from .migrate import TypeInfo, type_info
from .model import Column


class Cancelled(Exception):
    pass


# ============================================================================ progress of a running tool
class Progress:
    """thread safe state of a tool run: phase, items (one per table / object), counters, log lines, result"""

    def __init__(self, title: str = ""):
        self.lock = threading.Lock()
        self.title = title
        self.phase = ""
        self.items: dict = {}           # key → {name, state: wait|run|ok|warn|error|skip, done, total, msg}
        self.order: list = []
        self.log_lines: list = []        # (time, level, text)
        self.cancelled = False
        self.done = False
        self.error: Optional[str] = None
        self.result = None
        self.started = time.time()
        self.finished: Optional[float] = None
        self.total = 0                   # overall amount of work (rows) – for the overall bar
        self.total_done = 0

    def interrupt(self):
        """cancel: also the statement that runs now on the tool's connections (a long query does not wait for its end)"""
        self.cancelled = True
        for d in list(getattr(self, "drivers", []) or []):
            _try(d.cancel, None)

    def check(self):
        if self.cancelled:
            raise Cancelled("Cancelled")

    def set_phase(self, text: str):
        with self.lock:
            self.phase = text

    def log(self, text: str, level: str = "info"):
        with self.lock:
            self.log_lines.append((round(time.time() - self.started, 1), level, text))

    def item(self, key: str, **kw):
        with self.lock:
            it = self.items.get(key)
            if it is None:
                it = self.items[key] = {"key": key, "name": kw.get("name", key), "state": "wait", "done": 0, "total": None, "msg": ""}
                self.order.append(key)
            it.update(kw)

    def add_done(self, key: str, n: int):
        with self.lock:
            it = self.items.get(key)
            if it is not None:
                it["done"] = (it.get("done") or 0) + n
            self.total_done += n

    def finish(self, result=None, error: Optional[str] = None):
        with self.lock:
            self.result = result
            self.error = error
            self.done = True
            self.finished = time.time()

    def snapshot(self, since: int = 0) -> dict:
        with self.lock:
            return {
                "title": self.title, "phase": self.phase, "done": self.done, "error": self.error,
                "cancelled": self.cancelled, "elapsed": round((self.finished or time.time()) - self.started, 1),
                "total": self.total, "total_done": self.total_done,
                "items": [dict(self.items[k]) for k in self.order],
                "log": [list(x) for x in self.log_lines[since:]], "log_count": len(self.log_lines),
                "has_result": self.result is not None,
            }


def fmt_dur(sec: float) -> str:
    """12.3 s; 3 min 05 s; 1 h 02 min"""
    if round(sec, 1) < 60:
        return f"{sec:.1f} s"
    t = int(round(sec))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return f"{h} h {m:02d} min" if h else f"{m} min {s:02d} s"


def _cancelled(progress: Progress):
    with progress.lock:
        for it in progress.items.values():      # nothing is shown as still running
            prev = it.get("state")
            if prev in ("run", "wait"):
                it["state"] = "skip"
                it["msg"] = "cancelled" if prev == "run" else "not searched"
    progress.log("Cancelled by the user.", "warn")
    progress.finish(getattr(progress, "partial", None), "Cancelled")


def run_in_thread(progress: Progress, fn: Callable, *args):
    """run fn(progress, *args) in a background thread; its return value is the result"""
    def work():
        try:
            res = fn(progress, *args)
            progress.finish(res)
        except Cancelled:
            _cancelled(progress)
        except Exception as e:      # noqa: BLE001
            if progress.cancelled:          # the interrupted statement fails – that is the cancel, not an error
                _cancelled(progress)
                return
            # an error without a text (e.g. of a driver) still is an error: its kind and where it happened
            msg = str(e).strip()
            if not msg:
                import traceback
                tb = traceback.extract_tb(e.__traceback__)
                where = f" ({os.path.basename(tb[-1].filename)}:{tb[-1].lineno})" if tb else ""
                msg = f"{e.__class__.__name__}{where}"
            progress.log(msg, "error")
            progress.finish(getattr(progress, "partial", None), msg)
    t = threading.Thread(target=work, daemon=True, name=f"dbw-tool-{progress.title}")
    t.start()
    return t


# ============================================================================ connections
def open_copy(cfg: dict, params: dict, autocommit: bool = False):
    """a new connection with the settings of a saved connection (a tool works on its own connections)"""
    from .. import drivers
    d = drivers.create(cfg["driver"])
    d.autocommit = autocommit
    d.connect(dict(params))
    try:
        d.set_autocommit(autocommit)        # the tool commits itself (batches, transactions)
    except Exception:      # noqa: BLE001
        pass
    return d


def lock_timeout(d, seconds: int = 15):
    """a statement that waits for a lock (DROP of a table another connection uses …) fails after some seconds instead of
    waiting for ever (Firebird waits without limit by default; PostgreSQL / MySQL have their own settings)"""
    try:
        if d.dialect == "firebird" and getattr(d, "_new_api", False):
            from firebird.driver import Isolation, tpb
            d.commit()
            d.conn.default_tpb = tpb(Isolation.READ_COMMITTED_RECORD_VERSION, lock_timeout=seconds)
            main = getattr(d.conn, "main_transaction", None)
            if main is not None:
                main.default_tpb = d.conn.default_tpb
        elif d.dialect == "postgres":
            exec1(d, f"SET lock_timeout = '{int(seconds)}s'")
            d.commit()
        elif d.dialect == "mysql":
            exec1(d, f"SET SESSION lock_wait_timeout = {int(seconds)}")
    except Exception:      # noqa: BLE001
        _try(d.rollback, None)


def close_quietly(d):
    if d is None:
        return
    try:
        d.rollback()
    except Exception:      # noqa: BLE001
        pass
    try:
        d.close()
    except Exception:      # noqa: BLE001
        pass


def end_read(d):
    """end the read transaction (Firebird / PostgreSQL keep a snapshot open otherwise)"""
    try:
        if not d.autocommit:
            d.commit()
    except Exception:      # noqa: BLE001
        pass


# ============================================================================ names
def nkey(name: str, ignore_case: bool = True) -> str:
    return (name or "").strip().upper() if ignore_case else (name or "").strip()


SYSTEM_NAME_RE = re.compile(r"^(INTEG_\d+|RDB\$\w+|SYS_C\d+|sqlite_autoindex_\w+|\w+_ibfk_\d+|PK__\w+__[0-9A-F]+|FK__\w+__[0-9A-F]+|UQ__\w+|DF__\w+)$", re.I)


SIMPLE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def target_name(name: str, src, dst) -> str:
    """name of a table / column in the target database (case folded as the target stores unquoted names)"""
    if dst.identifier_case and SIMPLE_IDENT_RE.match(name or "") and (src.identifier_case or name == name.upper() or name == name.lower()):
        return dst.normalize_ident(name)
    return name


def system_name(name: Optional[str]) -> bool:
    """a constraint / index name the database made up itself (not worth comparing)"""
    return bool(name) and bool(SYSTEM_NAME_RE.match(name))


# ============================================================================ tables
@dataclass
class TableInfo:
    name: str
    schema: Optional[str] = None
    columns: list = field(default_factory=list)       # [Column]
    pk: list = field(default_factory=list)            # column names
    pk_name: Optional[str] = None
    fks: list = field(default_factory=list)           # [ForeignKey]
    indexes: list = field(default_factory=list)       # [Index] (without the primary key and FK indexes)
    uniques: list = field(default_factory=list)       # [{name, columns}]
    checks: list = field(default_factory=list)        # [{name, expr}]
    triggers: list = field(default_factory=list)      # names
    types: dict = field(default_factory=dict)         # column name (upper) → TypeInfo (domains resolved)

    def col(self, name: str) -> Optional[Column]:
        u = name.upper()
        return next((c for c in self.columns if c.name.upper() == u), None)


def _try(fn, default):
    try:
        return fn()
    except Exception:      # noqa: BLE001
        return default


def read_table(d, name: str, schema: Optional[str] = None, details: bool = True) -> TableInfo:
    t = TableInfo(name, schema)
    t.columns = d.get_columns(name, schema)
    t.pk = list(_try(lambda: d.get_primary_key(name, schema), [c.name for c in t.columns if c.pk]))
    t.fks = list(_try(lambda: d.get_foreign_keys(name, schema), []))
    for c in t.columns:
        t.types[c.name.upper()] = base_type(d, c.type, schema)
    if details:
        idx = list(_try(lambda: d.get_indexes(name, schema), []))
        t.pk_name = next((i.name for i in idx if i.primary), None) or _try(lambda: d.get_pk_name(name, schema), None)
        fk_names = {f.name.upper() for f in t.fks if f.name}
        fk_idx = {n.upper() for n in _try(lambda: d.fk_index_names(name, schema), set()) or set()}
        uq = list(_try(lambda: d.get_unique_constraints(name, schema), []))
        uq_names = {(u.get("name") or "").upper() for u in uq}
        t.uniques = uq
        t.indexes = [i for i in idx if not i.primary and (i.name or "").upper() not in fk_names | fk_idx | uq_names]
        if d.dialect == "mysql":
            # MySQL / MariaDB create an index for every foreign key by themselves (named after the key or column)
            fk_cols = {tuple(c.upper() for c in f.columns) for f in t.fks}
            t.indexes = [i for i in t.indexes if i.unique or tuple(c.upper() for c in i.columns) not in fk_cols]
        t.checks = list(_try(lambda: d.get_check_constraints(name, schema), []))
        t.triggers = [x.name if hasattr(x, "name") else str(x) for x in _try(lambda: d.get_table_triggers(name, schema), [])]
    end_read(d)
    return t


def read_tables(d, schema: Optional[str] = None):
    """(name, TableInfo or the exception) of all tables, without details – with the driver's catalog_bulk (a few
    queries for the whole database) when it has one, else table by table"""
    bulk = None
    if hasattr(d, "catalog_bulk"):
        try:
            bulk = d.catalog_bulk(schema)
        except Exception:      # noqa: BLE001
            _try(d.rollback, None)
            bulk = None
    if bulk is None:
        out = []
        for o in d.list_objects(M.TABLE, schema):
            try:
                out.append((o.name, read_table(d, o.name, schema, details=False)))
            except Exception as e:      # noqa: BLE001
                _try(d.rollback, None)
                out.append((o.name, e))
        return out
    types: dict = {}            # a domain is looked up once, not for every column
    out = []
    for name, (cols, pk, fks) in bulk.items():
        t = TableInfo(name, schema)
        t.columns, t.pk, t.fks = cols, list(pk or [c.name for c in cols if c.pk]), list(fks)
        for c in cols:
            if c.type not in types:
                types[c.type] = base_type(d, c.type, schema)
            t.types[c.name.upper()] = types[c.type]
        out.append((name, t))
    end_read(d)
    return out


def base_type(d, typ: str, schema=None) -> TypeInfo:
    """type info of a column type; a domain (Firebird / PostgreSQL) is resolved to its base type"""
    ti = type_info(typ)
    if ti.fam == "other" and hasattr(d, "domain_base_type"):
        base = _try(lambda: d.domain_base_type(typ, schema), None)
        if base:
            b = type_info(base)
            b.raw = typ
            return b
    return ti


def list_tables(d, schema: Optional[str] = None) -> list:
    objs = d.list_objects(M.TABLE, schema)
    end_read(d)
    return objs


def count_rows(d, table: str, schema=None, where: str = "") -> Optional[int]:
    try:
        n = d.scalar(d.count_sql(table, schema, where))
        return int(n or 0)
    except Exception:      # noqa: BLE001
        try:
            d.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
    finally:
        end_read(d)


# ============================================================================ order of filling
def load_order(names: list, parents_of: dict) -> dict:
    """order in which the tables can be filled.
    names: the tables (keys as given); parents_of: name → [(parent name, fk)] (only parents among names count).
    Returns {order: [...], level: {name: n}, cyclic: [(child, parent, fk)], groups: [[names in a cycle]]}.
    Foreign keys inside a cycle (also a table referencing itself) are 'cyclic': they cannot be satisfied by the order
    alone – the rows are written with these columns empty and the values are set afterwards (or the key is created
    after the data)."""
    names = list(names)
    present = set(names)
    edges = {n: [(p, fk) for p, fk in parents_of.get(n, []) if p in present] for n in names}
    # strongly connected components (Tarjan)
    index, low, on, stack, comps = {}, {}, set(), [], []
    counter = [0]

    def strong(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w, _fk in edges[v]:
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            comps.append(comp)
    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 10000))
    try:
        for n in names:
            if n not in index:
                strong(n)
    finally:
        sys.setrecursionlimit(old)
    comp_of = {n: i for i, c in enumerate(comps) for n in c}
    cyclic, groups = [], []
    for c in comps:
        cs = set(c)
        internal = [(n, p, fk) for n in c for p, fk in edges[n] if p in cs]
        if internal:
            cyclic += internal
            if len(c) > 1:
                groups.append(sorted(c, key=str.upper))
    # levels over the components (a component after all components it depends on)
    level: dict = {}

    def lvl(ci, seen=()):
        if ci in level:
            return level[ci]
        deps = {comp_of[p] for n in comps[ci] for p, _fk in edges[n] if comp_of[p] != ci}
        level[ci] = 0 if not deps else 1 + max(lvl(x, seen + (ci,)) for x in deps)
        return level[ci]
    for i in range(len(comps)):
        lvl(i)
    order = sorted(names, key=lambda n: (level[comp_of[n]], n.upper()))
    return {"order": order, "level": {n: level[comp_of[n]] for n in names}, "cyclic": cyclic, "groups": groups}


# ============================================================================ types between databases
def _clamp(v, hi):
    return min(v, hi) if v is not None else v


def map_type(ti: TypeInfo, src_dialect: str, dst, notes: Optional[list] = None, col: str = "") -> str:
    """type text for the destination driver dst"""
    dd = dst.dialect
    if src_dialect == dd and ti.raw:
        return ti.raw
    f = ti.fam
    note = (lambda s: notes.append(f"{col}: {s}") if notes is not None else None)
    if f == "int":
        size = ti.size or 4
        if dd == "oracle":
            return {1: "NUMBER(3)", 2: "NUMBER(5)", 3: "NUMBER(7)", 4: "NUMBER(10)"}.get(size, "NUMBER(19)" if size <= 8 else "NUMBER(38)")
        if dd == "sqlite":
            return "INTEGER"
        if size <= 2:
            return "SMALLINT"
        if size <= 4:
            return "INTEGER"
        if size <= 8:
            return "BIGINT"
        if dd == "firebird":
            note("128-bit integer stored as BIGINT")
            return "BIGINT"
        return "DECIMAL(38,0)"
    if f == "exact":
        p, s = ti.prec or 18, ti.scale or 0
        hi = {"firebird": 18, "mssql": 38, "oracle": 38, "mysql": 65, "access": 28}.get(dd)
        if hi and p > hi:
            note(f"precision {p} reduced to {hi}")
            p = hi
            s = min(s, p)
        if dd == "oracle":
            return f"NUMBER({p},{s})"
        if dd == "access":
            return f"DECIMAL({p},{s})"
        return f"NUMERIC({p},{s})" if dd in ("firebird", "postgres", "sqlite") else f"DECIMAL({p},{s})"
    if f == "float":
        return {"mysql": "DOUBLE", "mssql": "FLOAT", "oracle": "BINARY_DOUBLE", "sqlite": "REAL", "access": "DOUBLE"}.get(dd, "DOUBLE PRECISION")
    if f == "char":
        n = ti.length or 1
        fixed = ti.base in ("CHAR", "NCHAR", "CHARACTER", "NATIONAL CHARACTER", "BPCHAR")
        if dd == "oracle":
            return f"CHAR({n})" if fixed and n <= 2000 else (f"VARCHAR2({n})" if n <= 4000 else "CLOB")
        if dd == "mssql":
            return (f"NCHAR({n})" if fixed else f"NVARCHAR({n})") if n <= 4000 else "NVARCHAR(MAX)"
        if dd == "firebird":
            return (f"CHAR({n})" if fixed else f"VARCHAR({n})") if n <= 8191 else "BLOB SUB_TYPE TEXT"
        if dd == "mysql":
            return (f"CHAR({n})" if fixed and n <= 255 else f"VARCHAR({n})") if n <= 16000 else "LONGTEXT"
        if dd == "access":
            return f"VARCHAR({n})" if n <= 255 else "LONGTEXT"
        return f"CHAR({n})" if fixed else f"VARCHAR({n})"
    if f == "text":
        return {"postgres": "TEXT", "mysql": "LONGTEXT", "mssql": "NVARCHAR(MAX)", "firebird": "BLOB SUB_TYPE TEXT",
                "oracle": "CLOB", "sqlite": "TEXT", "access": "LONGTEXT"}.get(dd, "TEXT")
    if f == "date":
        return "DATETIME" if dd == "access" else "DATE"
    if f == "time":
        if dd == "oracle":
            note("TIME stored as VARCHAR2(12)")
            return "VARCHAR2(12)"
        return "DATETIME" if dd == "access" else "TIME"
    if f == "ts":
        return {"mysql": "DATETIME(6)", "mssql": "DATETIME2", "access": "DATETIME", "sqlite": "TIMESTAMP"}.get(dd, "TIMESTAMP")
    if f == "bool":
        return {"mssql": "BIT", "oracle": "NUMBER(1)", "access": "BIT", "mysql": "BOOLEAN"}.get(dd, "BOOLEAN")
    if f == "blob":
        return {"postgres": "BYTEA", "mysql": "LONGBLOB", "mssql": "VARBINARY(MAX)", "firebird": "BLOB SUB_TYPE BINARY",
                "oracle": "BLOB", "sqlite": "BLOB", "access": "LONGBINARY"}.get(dd, "BLOB")
    # other: a few well known ones, otherwise text
    b = ti.base
    if b == "UUID" or b == "UNIQUEIDENTIFIER":
        return {"postgres": "UUID", "mssql": "UNIQUEIDENTIFIER"}.get(dd, "CHAR(36)")
    if b in ("JSON", "JSONB"):
        return {"postgres": "JSONB", "mysql": "JSON"}.get(dd, map_type(type_info("TEXT"), "", dst))
    note(f"type {ti.raw or b} stored as text")
    return map_type(type_info("TEXT"), "", dst)


SIMPLE_DEFAULT_RE = re.compile(r"^\s*(-?\d+(\.\d+)?|'([^']|'')*'|NULL|CURRENT_DATE|CURRENT_TIMESTAMP|CURRENT_TIME|TRUE|FALSE)\s*$", re.I)


def portable_default(default: Optional[str], same_dialect: bool) -> Optional[str]:
    if not default:
        return None
    if same_dialect:
        return default
    return default.strip() if SIMPLE_DEFAULT_RE.match(default) else None


def target_column(c: Column, ti: TypeInfo, src_dialect: str, dst, notes: list) -> Column:
    """the column as it is created in the destination database"""
    same = src_dialect == dst.dialect
    n = c.copy()
    n.type = map_type(ti, src_dialect, dst, notes, c.name)
    n.default = portable_default(c.default, same)
    if not same:
        n.charset = n.collation = None
        if c.computed:
            notes.append(f"{c.name}: computed column created as an ordinary column with the copied values")
        n.computed = None
    elif c.computed:
        n.computed = c.computed
    n.name = dst.normalize_ident(c.name) if hasattr(dst, "normalize_ident") else c.name
    return n


# ============================================================================ values between databases
def _to_date(v):
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    if isinstance(v, str) and v.strip():
        s = v.strip()
        try:
            return _dt.date.fromisoformat(s[:10])
        except ValueError:
            return v
    return v


def _to_ts(v):
    if isinstance(v, _dt.datetime):
        return v.replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, _dt.date):
        return _dt.datetime(v.year, v.month, v.day)
    if isinstance(v, str) and v.strip():
        s = v.strip().replace("T", " ")
        try:
            return _dt.datetime.fromisoformat(s)
        except ValueError:
            try:
                return _dt.datetime.fromisoformat(s[:19])
            except ValueError:
                return v
    return v


def _to_time(v):
    if isinstance(v, _dt.datetime):
        return v.time()
    if isinstance(v, _dt.time):
        return v
    if isinstance(v, str) and v.strip():
        try:
            return _dt.time.fromisoformat(v.strip())
        except ValueError:
            return v
    return v


def _to_bool(v):
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("1", "t", "true", "y", "yes", "d", "da"):
            return True
        if s in ("0", "f", "false", "n", "no", "ne", ""):
            return False
    return v


def _to_num(kind, scale=None):
    def conv(v):
        if v is None:
            return None
        if isinstance(v, bool):
            return int(v)
        if kind == "exact" and isinstance(v, float):
            # a binary float (SQLite REAL, FLOAT columns) – by its shortest text and rounded to the scale, never cut
            try:
                d = Decimal(repr(v))
                return d.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP) if scale is not None else d
            except (InvalidOperation, ValueError):
                return v
        if isinstance(v, str):
            s = v.strip()
            if not s:
                return None
            try:
                d = Decimal(s.replace(",", ".")) if kind != "float" else float(s.replace(",", "."))
            except (InvalidOperation, ValueError):
                return v
            return int(d) if kind == "int" and d == int(d) else d
        if kind == "int" and isinstance(v, (float, Decimal)) and v == int(v):
            return int(v)
        return v
    return conv


def _to_text(v):
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).decode("utf-8", "replace")
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, _dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (_dt.date, _dt.time)):
        return v.isoformat()
    return str(v)


def _to_bytes(v):
    if v is None or isinstance(v, (bytes, bytearray)):
        return v
    if isinstance(v, memoryview):
        return bytes(v)
    if isinstance(v, str):
        return v.encode("utf-8")
    return v


def _bool_as_int(v):
    v = _to_bool(v)
    return None if v is None else (int(v) if isinstance(v, bool) else v)


def converter(src: TypeInfo, dst: TypeInfo, dst_dialect: str) -> Optional[Callable]:
    """function that turns a value read from the source column into what the destination column expects (None = as is)"""
    f = dst.fam
    if f in ("int", "exact", "float"):
        if src.fam == "int" and f in ("int", "exact"):
            return None
        return _to_num(f, dst.scale if f == "exact" else None)
    if f in ("char", "text"):
        return None if src.fam in ("char", "text") else _to_text
    if f == "date":
        return _to_date if dst_dialect != "oracle" else _to_ts
    if f == "ts":
        return _to_ts
    if f == "time":
        return _to_time
    if f == "bool":
        return _bool_as_int if dst_dialect in ("oracle", "sqlite") else _to_bool
    if f == "blob":
        return _to_bytes
    return None


def read_batches(d, sql: str, size: int = 1000, params=(), progress: Optional[Progress] = None):
    """rows of a SELECT in lists of at most size rows, on an own cursor"""
    cur = d.conn.cursor()
    try:
        if params:
            cur.execute(d._convert(sql, params), tuple(d.adapt_param(p) for p in params))
        else:
            cur.execute(sql)
        while True:
            if progress:
                progress.check()
            rows = cur.fetchmany(size)
            if not rows:
                break
            yield [tuple(r) for r in rows]
    finally:
        try:
            cur.close()
        except Exception:      # noqa: BLE001
            pass


def select_cols_sql(d, table: str, schema, cols: list, where: str = "", order: list = ()) -> str:
    s = f"SELECT {', '.join(d.quote(c) for c in cols)} FROM {d.qname(table, schema)}"
    if where and where.strip():
        s += f" WHERE {where}"
    if order:
        s += " ORDER BY " + ", ".join(d.quote(c) for c in order)
    return s


def executemany(d, sql: str, rows: list):
    cur = d.conn.cursor()
    try:
        conv = d._convert(sql, rows[0] if rows else ())
        data = [tuple(d.adapt_param(v) for v in r) for r in rows]
        cur.executemany(conv, data)
        return cur.rowcount
    finally:
        try:
            cur.close()
        except Exception:      # noqa: BLE001
            pass


def exec1(d, sql: str, params=()):
    cur = d.conn.cursor()
    try:
        if params:
            cur.execute(d._convert(sql, params), tuple(d.adapt_param(v) for v in params))
        else:
            cur.execute(sql)
        return cur.rowcount
    finally:
        try:
            cur.close()
        except Exception:      # noqa: BLE001
            pass


def key_where(d, cols: list) -> str:
    return " AND ".join(f"{d.quote(c)} = ?" for c in cols)


def fmt_value(v, limit: int = 80) -> str:
    """short text of a value for reports"""
    if v is None:
        return "NULL"
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    s = _to_text(v)
    return s if len(s) <= limit else s[:limit - 1] + "…"


def json_value(v):
    """a value for the user interface (JSON)"""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else str(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    return _to_text(v)


def literal(d, v, fam: str) -> str:
    """value as an SQL literal of the database of driver d (for scripts)"""
    if v is None:
        return "NULL"
    dia = d.dialect
    if isinstance(v, bool) or fam == "bool":
        b = _to_bool(v)
        if isinstance(b, bool):
            return ("TRUE" if b else "FALSE") if dia in ("postgres", "firebird", "mysql") else ("1" if b else "0")
    if isinstance(v, (bytes, bytearray, memoryview)):
        hx = bytes(v).hex()
        if dia == "postgres":
            return f"'\\x{hx}'::bytea"
        if dia == "mssql":
            return f"0x{hx}"
        if dia == "oracle":
            return f"HEXTORAW('{hx}')"
        return f"X'{hx}'"
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, _dt.datetime) or (fam == "ts" and isinstance(v, str)):
        s = v.isoformat(sep=" ") if isinstance(v, _dt.datetime) else v
        if dia == "firebird" and isinstance(v, _dt.datetime) and v.microsecond:
            s = v.strftime("%Y-%m-%d %H:%M:%S.") + f"{v.microsecond // 100:04d}"     # Firebird: 4 decimals
        return f"TIMESTAMP '{s}'" if dia in ("postgres", "firebird", "mysql", "oracle") else f"'{s}'"
    if isinstance(v, _dt.date) or (fam == "date" and isinstance(v, str)):
        s = v.isoformat() if isinstance(v, _dt.date) else v
        return f"DATE '{s}'" if dia in ("postgres", "firebird", "mysql", "oracle") else f"'{s}'"
    if isinstance(v, _dt.time):
        return f"TIME '{v.isoformat()}'" if dia in ("postgres", "firebird", "mysql") else f"'{v.isoformat()}'"
    s = str(v)
    if fam in ("int", "exact", "float") and re.fullmatch(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?", s.strip()):
        return s.strip()
    if dia == "mysql":
        s = s.replace("\\", "\\\\")          # MySQL reads a backslash in a string as an escape
    q = "'" + s.replace("'", "''") + "'"
    return ("N" + q) if dia == "mssql" else q
