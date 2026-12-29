"""Cross-database connection: one SQL query over tables of several connections (any database types).

The query runs in an in-memory SQLite database (the apsw package). Every connection of the group is a schema of it
(its alias – e.g. fb, pg) and every table used in a query is a SQLite *virtual table*: SQLite asks it for rows with
the conditions it can use (=, <, <=, >, >=, IS NULL, IS NOT NULL on its columns) and only the columns it needs; the
virtual table sends that to its database as SQL (in the database's own dialect) and passes the rows back. The joins,
the conditions over several databases, grouping and sorting are done by SQLite.

    SELECT a.NAZIV, SUM(p.kolicina) FROM fb.ARTIKLI a JOIN pg.prodaja p ON p.artikel_id = a.ID GROUP BY a.NAZIV

A table of another schema of the database: pg.sales.orders (written by the designer as pg."sales.orders").

A join by key reads the other table row by row (WHERE id = ?); when one table is read that way many times in one
query, it is read once whole (if it is not too big) and the rest is served from memory. Every statement sent to the
databases is logged (with the number of calls, rows and time) – shown with the result.

It reads, with two exceptions that write the result of a query into one of the databases:

    INSERT INTO fb.ARHIV (ID, NAZIV) SELECT … FROM pg.… JOIN my.…
    CREATE TABLE pg.ZBIRNIK AS SELECT …        (the types: those of the source columns, else guessed from the values)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from decimal import Decimal

from ..core.model import Column, DbObject, ForeignKey, ParamSpec, ResultSet
from .base import M, DriverNotInstalled
from .sqlite import SQLiteDriver

try:                                   # pragma: no cover - depends on the installation
    import apsw
except ImportError:                    # pragma: no cover
    apsw = None

LOOKUPS_BEFORE_LOAD = 40               # key lookups of one table in one statement before it is read whole
LOAD_LIMIT = 200_000                   # … if it has at most this many rows
TABLE_TTL = 60                         # seconds a virtual table (its columns) is kept before it is read again
EST_DEFAULT = 100_000
REMOTE_COST = 1000.0                   # the cost of one round trip to a database (in rows)

_OPS = {}
if apsw is not None:
    _OPS = {apsw.SQLITE_INDEX_CONSTRAINT_EQ: "=", apsw.SQLITE_INDEX_CONSTRAINT_GT: ">", apsw.SQLITE_INDEX_CONSTRAINT_GE: ">=",
            apsw.SQLITE_INDEX_CONSTRAINT_LT: "<", apsw.SQLITE_INDEX_CONSTRAINT_LE: "<=",
            apsw.SQLITE_INDEX_CONSTRAINT_ISNULL: "IS NULL", apsw.SQLITE_INDEX_CONSTRAINT_ISNOTNULL: "IS NOT NULL",
            apsw.SQLITE_INDEX_CONSTRAINT_NE: "<>", apsw.SQLITE_INDEX_CONSTRAINT_LIKE: "LIKE",
            apsw.SQLITE_INDEX_CONSTRAINT_LIMIT: "LIMIT", apsw.SQLITE_INDEX_CONSTRAINT_OFFSET: "OFFSET"}
IN_CHUNK = 500                         # values of an IN list per statement sent to a database
BATCH_MIN = 3                          # keys of one join before they are read together (IN) instead of one by one
BATCH_MAX = 200_000                    # … at most this many keys
BATCH_PASSES = 4                       # levels of joins whose keys are collected (A → B → C …)


# ------------------------------------------------------------------ values between the databases and SQLite
def to_sqlite(v, char=False):
    if v is None or isinstance(v, (int, float, str, bytes)):
        if char and isinstance(v, str):
            return v.rstrip(" ")             # CHAR(n) is padded with spaces in Firebird, Oracle …
        return v
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() and abs(v) < 2 ** 63 else float(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytearray, memoryview)):
        return bytes(v)
    return str(v)


def to_remote(v, typ: str):
    """a value from SQLite for a condition on a column of the type typ"""
    t = (typ or "").upper()
    if isinstance(v, str):
        try:
            if t.startswith("TIMESTAMP") or t.startswith("DATETIME"):
                return dt.datetime.fromisoformat(v.replace("T", " ") if len(v) > 10 else v)
            if t == "DATE" or t.startswith("DATE "):
                return dt.date.fromisoformat(v[:10])
            if t.startswith("TIME"):
                return dt.time.fromisoformat(v)
        except ValueError:
            return v
    return v


def _affinity(typ: str) -> str:
    t = (typ or "").upper()
    if re.search(r"INT|SERIAL", t):
        return "INTEGER"
    if re.search(r"DEC|NUM|MONEY", t):
        return "NUMERIC"
    if re.search(r"FLOA|DOUB|REAL", t):
        return "REAL"
    if re.search(r"BLOB|BYTEA|BINARY|IMAGE", t):
        return "BLOB"
    return "TEXT"


# ------------------------------------------------------------------ apsw → the sqlite3 API used by the drivers
class _Cursor:
    def __init__(self, conn):
        self._c = conn.cursor()
        self._conn = conn
        self._it = None
        self.description = None
        self.rowcount = -1
        self._first = None

    def execute(self, sql, params=()):
        self._it = self._c.execute(sql, tuple(params or ()))
        try:
            d = self._c.getdescription()
            self.description = [(n, t, None, None, None, None, None) for n, t in d]
        except apsw.ExecutionCompleteError:
            self.description = None
            self.rowcount = self._conn.changes()
        return self

    def fetchmany(self, n=500):
        out = []
        if self._it is None:
            return out
        for r in self._it:
            out.append(tuple(r))
            if len(out) >= n:
                break
        return out

    def fetchall(self):
        return [tuple(r) for r in self._it] if self._it is not None else []

    def fetchone(self):
        r = self.fetchmany(1)
        return r[0] if r else None

    def __iter__(self):
        return iter(self._it or ())

    def close(self):
        try:
            self._c.close(True)
        except Exception:      # noqa: BLE001
            pass


class _Conn:
    in_transaction = False
    isolation_level = None

    def __init__(self, conn):
        self.c = conn

    def cursor(self):
        return _Cursor(self.c)

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def commit(self):
        pass

    def rollback(self):
        pass

    def interrupt(self):
        self.c.interrupt()

    def close(self):
        self.c.close(True)


# ------------------------------------------------------------------ the virtual tables
class _Spec:
    """one table of a database as a virtual table"""

    def __init__(self, drv, alias, name, schema, real, columns, pk, est):
        self.drv, self.alias, self.name, self.schema, self.real = drv, alias, name, schema, real
        self.columns = columns            # [Column]
        self.pk = [c.lower() for c in pk]
        self.est = est
        self.created = time.time()
        self.char = [bool(re.match(r"\s*(N?CHAR|CHARACTER)(\s*\(|\s*$)", c.type or "", re.I)) for c in columns]
        # the rowid of a row must be the same in every read of the table (SQLite joins the results of the parts of an
        # OR by rowid): the integer primary key – without one, a hash of the whole row (all columns are read)
        self.rowid_col = None
        if len(self.pk) == 1:
            i = next((k for k, c in enumerate(columns) if c.name.lower() == self.pk[0]), None)
            if i is not None and re.search(r"INT|SERIAL", columns[i].type or "", re.I) and not re.search(r"POINT|INTERVAL", columns[i].type or "", re.I):
                self.rowid_col = i

    def create_sql(self):
        cols = ", ".join(f'"{c.name.replace(chr(34), chr(34) * 2)}" {_affinity(c.type)}' for c in self.columns)
        return f"CREATE TABLE x({cols})"


class _Module:
    def __init__(self, drv):
        self.drv = drv

    def Create(self, db, modulename, dbname, tablename, *args):
        spec = self.drv._specs[args[0].strip("'\"")]
        return spec.create_sql(), _Table(self.drv, spec)

    Connect = Create


class _Table:
    def __init__(self, drv, spec):
        self.drv = drv
        self.spec = spec

    def BestIndexObject(self, iio):
        cons = []
        argv = 0
        cols = self.spec.columns
        pkcols = set(self.spec.pk)
        eq = set()
        rng = False
        exact = True                     # every condition of the query is sent – and exactly (LIMIT may be sent too)
        limits = []
        for i in range(iio.nConstraint):
            col, op = iio.get_aConstraint_iColumn(i), iio.get_aConstraint_op(i)
            name = _OPS.get(op)
            if name in ("LIMIT", "OFFSET"):
                if iio.get_aConstraint_usable(i):
                    limits.append((i, name))
                continue
            if not iio.get_aConstraint_usable(i) or col < 0 or name is None:
                exact = False
                continue
            if name in ("IS NULL", "IS NOT NULL"):
                cons.append([col, name])
                continue
            if name == "LIKE" and _affinity(cols[col].type) != "TEXT":
                exact = False                # (LIKE on a number or a date: only SQLite)
                continue
            argv += 1
            iio.set_aConstraintUsage_argvIndex(i, argv)
            iio.set_aConstraintUsage_omit(i, False)       # SQLite checks the condition again (safe)
            if name == "=" and iio.get_aConstraintUsage_in(i):
                iio.set_aConstraintUsage_in(i, True)      # all the values of an IN list at once
                name = "IN"
            if name == "LIKE":
                exact = False                # (sent as a case-insensitive superset)
            cons.append([col, name])
            if name in ("=", "IN"):
                eq.add(cols[col].name.lower())
            else:
                rng = True
        used = sorted(c for c in (iio.colUsed or set()) if c < len(cols))
        if not used or 63 in (iio.colUsed or set()) or self.spec.rowid_col is None:
            used = list(range(len(cols)))
        elif self.spec.rowid_col not in used:
            used = sorted(used + [self.spec.rowid_col])
        # ORDER BY of numbers and dates: the database sorts (strings not – its collation differs from SQLite's)
        order = []
        if iio.nOrderBy:
            for k in range(iio.nOrderBy):
                c = iio.get_aOrderBy_iColumn(k)
                if c < 0 or not re.search(r"INT|DEC|NUM|FLOA|DOUB|REAL|MONEY|SERIAL|DATE|TIME", cols[c].type or "", re.I):
                    order = []
                    break
                order.append([c, bool(iio.get_aOrderBy_desc(k))])
            if order:
                iio.orderByConsumed = True
        lim = {}
        if exact and limits and (order or not iio.nOrderBy) and self.drv._can_limit(self.spec):
            for i, name in limits:
                argv += 1
                iio.set_aConstraintUsage_argvIndex(i, argv)
                iio.set_aConstraintUsage_omit(i, True)
                lim[name] = argv - 1
        est = float(self.spec.est or EST_DEFAULT)
        if pkcols and pkcols <= eq:
            rows = 1.0
        elif eq:
            rows = max(1.0, est / 50)
        elif rng:
            rows = max(1.0, est / 4)
        else:
            rows = est
        iio.estimatedRows = int(rows)
        iio.estimatedCost = REMOTE_COST + rows
        iio.idxStr = json.dumps({"c": cons, "u": used, "o": order, "l": lim})
        iio.idxNum = 1 if eq else 0
        return True

    def Open(self):
        return _VCursor(self.drv, self.spec)

    def Disconnect(self):
        pass

    Destroy = Disconnect


class _VCursor:
    def __init__(self, drv, spec):
        self.drv, self.spec = drv, spec
        self.rows, self.pos, self.used = [], 0, []

    def Filter(self, indexnum, indexname, constraintargs):
        plan = json.loads(indexname or '{"c": [], "u": []}')
        self.used = plan["u"]
        args = list(constraintargs)
        lim = plan.get("l") or {}
        limit = {k: args[v] for k, v in lim.items()}
        if lim:
            args = [a for i, a in enumerate(args) if i not in lim.values()]
        self.rows = self.drv._read(self.spec, plan["c"], args, self.used, plan.get("o") or [], limit)
        self.pos = 0

    def Eof(self):
        return self.pos >= len(self.rows)

    def Rowid(self):
        r = self.rows[self.pos]
        if self.spec.rowid_col is not None:
            v = r[self.used.index(self.spec.rowid_col)]
            if isinstance(v, int):
                return v
        return hash(r) & 0x7FFFFFFFFFFFFFFF

    def Column(self, n):
        if n == -1:
            return self.Rowid()
        try:
            return self.rows[self.pos][self.used.index(n)]
        except ValueError:
            return None

    def Next(self):
        self.pos += 1

    def Close(self):
        self.rows = []


# ------------------------------------------------------------------ the driver
class XdbDriver(SQLiteDriver):
    key = "xdb"
    display = "Cross-database"
    dialect = "sqlite"
    module_hint = "apsw"
    supports_schemas = True
    native_autocommit = True
    object_types = [M.TABLE, M.VIEW]
    params = [ParamSpec("members", "Databases", [], "members",
                        help="The connections of the query and their short names (aliases) – fb.ARTIKLI is the table "
                             "ARTIKLI of the connection with the alias fb")]

    def __init__(self):
        super().__init__()
        self.server = None
        self.members = {}                 # alias → {"conn": id, "name": …}
        self._specs = {}                  # key → _Spec
        self._made = {}                   # (alias, lower name) → key
        self._objects = {}                # alias → {lower name: (name, schema, real, type)}
        self._seq = 0
        self.log = []                     # the statements sent to the databases by the last statement
        self._cache = {}
        self._lookups = {}
        self._loaded = {}
        self._collect = False             # the first pass of a statement: the keys of the joins are only collected
        self._collected = {}
        self.batched = 0
        self._lock = threading.RLock()

    # ---- connection
    def bind_server(self, server):
        self.server = server

    def connect(self, params: dict):
        if apsw is None:
            raise DriverNotInstalled("The cross-database connection needs the Python package apsw (pip install apsw)")
        if self.server is None:
            raise RuntimeError("A cross-database connection is opened by Datakrator (its connections)")
        members = params.get("members") or []
        if isinstance(members, str):
            members = json.loads(members or "[]")
        if not members:
            raise RuntimeError("Add the connections of the query (Databases)")
        self.members = {}
        for m in members:
            alias = (m.get("alias") or "").strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
                raise RuntimeError(f"The alias '{alias}' must be a plain name (letters, digits, _)")
            if alias.lower() in ("main", "temp") or alias.lower() in (a.lower() for a in self.members):
                raise RuntimeError(f"The alias '{alias}' can not be used (twice or reserved)")
            s = self.server.sessions.get(m.get("conn"))
            if s is None:
                raise RuntimeError(f"The connection of '{alias}' does not exist any more")
            if s.cfg.get("driver") == "xdb":
                raise RuntimeError("A cross-database connection can not contain another one")
            if not s.connected:
                try:
                    self.server.api_connect({"id": s.cfg["id"]})
                except Exception as e:      # noqa: BLE001
                    raise RuntimeError(f"Connect to '{s.cfg.get('name')}' first ({alias}): {e}") from e
            self.members[alias] = {"conn": s.cfg["id"], "name": s.cfg.get("name") or alias}
        self.module = None
        db = apsw.Connection(":memory:")
        db.create_module("dbw", _Module(self), use_bestindex_object=True, read_only=True)
        for alias in self.members:
            db.execute(f"ATTACH ':memory:' AS \"{alias}\"")
        self.conn = _Conn(db)
        self.params_used = dict(params)
        self.server_version = "Cross-database: " + ", ".join(
            f"{a} = {m['name']} ({self._sess(a).driver.display})" for a, m in self.members.items())

    def set_autocommit(self, on: bool):
        self.autocommit = True

    def _sess(self, alias):
        m = self.members.get(alias) or next((v for k, v in self.members.items() if k.lower() == alias.lower()), None)
        if m is None:
            raise RuntimeError(f"Unknown database alias '{alias}'")
        s = self.server.sessions.get(m["conn"])
        if s is None or not s.connected:
            if s is not None:
                self.server.api_connect({"id": s.cfg["id"]})
            else:
                raise RuntimeError(f"The connection of '{alias}' is closed")
        return s

    def _alias(self, name):
        return next((a for a in self.members if a.lower() == (name or "").lower()), None)

    # ---- catalog: every alias is a schema
    def list_schemas(self, system=False):
        return list(self.members)

    def default_schema(self):
        return None

    def schema_label(self, alias):
        a = self._alias(alias)
        if not a:
            return alias
        s = self.server.sessions.get(self.members[a]["conn"])
        return f"{a} – {self.members[a]['name']}" + (f" ({s.driver.display})" if s is not None and s.connected else "")

    def _catalog(self, alias, refresh=False):
        a = self._alias(alias)
        if a is None:
            raise RuntimeError(f"Unknown database alias '{alias}'")
        if a in self._objects and not refresh:
            return self._objects[a]
        s = self._sess(a)
        d = s.driver
        out = {}
        with s.lock:
            default = d.default_schema() if d.supports_schemas else None
            schemas = [default]
            if d.supports_schemas:
                try:
                    schemas += [x for x in d.list_schemas(False) if x != default][:30]
                except Exception:      # noqa: BLE001
                    pass
            for sc in schemas:
                for otype in (M.TABLE, M.VIEW):
                    try:
                        objs = d.list_objects(otype, sc)
                    except Exception:      # noqa: BLE001
                        continue
                    for o in objs:
                        name = o.name if sc == default else f"{sc}.{o.name}"
                        out.setdefault(name.lower(), (name, sc, o.name, o.type))
        self._objects[a] = out
        return out

    def list_objects(self, otype, schema=None):
        if schema is None:
            return [o for a in self.members for o in self.list_objects(otype, a)]
        a = self._alias(schema)
        return [DbObject(name, typ, schema=a) for name, sc, real, typ in sorted(self._catalog(a).values(), key=lambda x: x[0].lower())
                if typ == otype]

    def system_objects(self, schema=None):
        return []

    def _resolve(self, table, schema):
        a = self._alias(schema)
        if a is None:
            raise RuntimeError(f"Unknown database alias '{schema}' (known: {', '.join(self.members)})")
        cat = self._catalog(a)
        hit = cat.get(table.lower())
        if hit is None:
            cat = self._catalog(a, refresh=True)
            hit = cat.get(table.lower())
        if hit is None:
            if "." in table:
                sc, _, real = table.partition(".")
                return a, table, sc, real
            raise RuntimeError(f"{a}: no table or view {table}")
        return a, hit[0], hit[1], hit[2]

    def _member(self, table, schema):
        a, name, sc, real = self._resolve(table, schema)
        return self._sess(a), a, name, sc, real

    def get_columns(self, table, schema=None):
        s, a, name, sc, real = self._member(table, schema)
        with s.lock:
            return s.driver.get_columns(real, sc)

    def get_primary_key(self, table, schema=None):
        s, a, name, sc, real = self._member(table, schema)
        with s.lock:
            return s.driver.get_primary_key(real, sc)

    def get_indexes(self, table, schema=None):
        s, a, name, sc, real = self._member(table, schema)
        with s.lock:
            try:
                return s.driver.get_indexes(real, sc)
            except Exception:      # noqa: BLE001
                return []

    def get_foreign_keys(self, table, schema=None):
        s, a, name, sc, real = self._member(table, schema)
        with s.lock:
            fks = s.driver.get_foreign_keys(real, sc)
            default = s.driver.default_schema() if s.driver.supports_schemas else None
        out = []
        for fk in fks:
            ref = fk.ref_table if not fk.ref_schema or fk.ref_schema == default else f"{fk.ref_schema}.{fk.ref_table}"
            out.append(ForeignKey(fk.name, list(fk.columns), ref, list(fk.ref_columns), a, fk.on_delete, fk.on_update))
        return out

    def get_unique_constraints(self, table, schema=None):
        return []

    def get_check_constraints(self, table, schema=None):
        return []

    def get_table_triggers(self, table, schema=None):
        return []

    def get_referencing(self, table, schema=None):
        return []

    def get_ddl(self, obj):
        s, a, name, sc, real = self._member(obj.name, obj.schema)
        with s.lock:
            try:
                ddl = s.driver.get_ddl(DbObject(real, obj.type, sc))
            except Exception as e:      # noqa: BLE001
                ddl = f"-- {e}"
        return f"-- {a}.{name}: the table {real} of the connection {self.members[a]['name']} ({s.driver.display})\n{ddl}"

    def object_source(self, obj):
        return self.get_ddl(obj)

    def row_estimate(self, table, schema=None):
        s, a, name, sc, real = self._member(table, schema)
        return self._estimate(s, real, sc)

    def _estimate(self, s, real, sc):
        """an estimate of the number of rows of a table, from the statistics of its database (no COUNT(*))"""
        d = s.driver
        own = getattr(d, "row_estimate", None)         # (files: the exact number of rows is known)
        if callable(own):
            try:
                n = own(real, sc)
                if n is not None:
                    return int(n)
            except Exception:      # noqa: BLE001
                pass
        try:
            with s.lock:
                if d.dialect == "postgres":
                    r = d.query("SELECT c.reltuples FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE c.relname = ? AND n.nspname = ?", (real, sc or "public"))
                    if r and r[0][0] is not None and r[0][0] >= 0:
                        return int(r[0][0])
                elif d.dialect == "mysql":
                    r = d.query("SELECT TABLE_ROWS FROM information_schema.TABLES WHERE TABLE_NAME = ? AND TABLE_SCHEMA = COALESCE(?, DATABASE())",
                                (real, sc))
                    if r and r[0][0] is not None:
                        return int(r[0][0])
                elif d.dialect == "firebird":
                    r = d.query("SELECT i.RDB$STATISTICS FROM RDB$RELATION_CONSTRAINTS rc JOIN RDB$INDICES i ON i.RDB$INDEX_NAME = rc.RDB$INDEX_NAME "
                                "WHERE rc.RDB$RELATION_NAME = ? AND rc.RDB$CONSTRAINT_TYPE = 'PRIMARY KEY'", (real,))
                    try:
                        d.commit()
                    except Exception:      # noqa: BLE001
                        pass
                    if r and r[0][0]:
                        return int(round(1 / float(r[0][0])))
                elif d.dialect == "sqlite":
                    return int(d.scalar(f"SELECT COUNT(*) FROM {d.quote(real)}"))
        except Exception:      # noqa: BLE001
            pass
        return None

    # ---- statements
    _TOKEN = re.compile(r"""('(?:[^']|'')*')|(--[^\n]*|/\*.*?\*/)|("(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])|([A-Za-z_][A-Za-z0-9_$]*)|(\s+)|(.)""", re.S)

    @staticmethod
    def _unq(tok):
        if tok[0] in '"`':
            return tok[1:-1].replace(tok[0] * 2, tok[0])
        if tok[0] == "[":
            return tok[1:-1]
        return tok

    def prepare(self, sql: str) -> str:
        """write three-part names (alias.schema.table) as alias."schema.table" and create the virtual tables the
        statement uses"""
        toks = [(m.lastindex, m.group(m.lastindex)) for m in self._TOKEN.finditer(sql)]
        out, refs, i = [], [], 0
        n = len(toks)

        def nxt(j):                      # the next token that is not white space
            while j < n and toks[j][0] == 5:
                j += 1
            return j
        while i < n:
            kind, tok = toks[i]
            if kind in (3, 4) and self._alias(self._unq(tok)):
                j = nxt(i + 1)
                if j < n and toks[j][1] == ".":
                    k = nxt(j + 1)
                    if k < n and toks[k][0] in (3, 4):
                        p2 = self._unq(toks[k][1])
                        l2 = nxt(k + 1)
                        if l2 < n and toks[l2][1] == ".":
                            m3 = nxt(l2 + 1)
                            if m3 < n and toks[m3][0] in (3, 4):
                                p3 = self._unq(toks[m3][1])
                                a = self._alias(self._unq(tok))
                                name = f"{p2}.{p3}"
                                refs.append((a, name))
                                out.append(f'"{a}"."{name.replace(chr(34), chr(34) * 2)}"')
                                i = m3 + 1
                                continue
                        refs.append((self._alias(self._unq(tok)), p2))
            out.append(tok)
            i += 1
        for a, name in refs:
            self._ensure(a, name)
        return "".join(out)

    def _ensure(self, alias, name):
        try:
            a, cname, sc, real = self._resolve(name, alias)
        except RuntimeError:
            return                        # (a column or an unknown name: SQLite says what is wrong)
        key = (a, cname.lower())
        old = self._made.get(key)
        if old and time.time() - self._specs[old].created < TABLE_TTL:
            return
        s = self._sess(a)
        with s.lock:
            cols = s.driver.get_columns(real, sc)
            try:
                pk = s.driver.get_primary_key(real, sc)
            except Exception:      # noqa: BLE001
                pk = []
        est = self._estimate(s, real, sc)
        self._seq += 1
        k = f"t{self._seq}"
        self._specs[k] = _Spec(self, a, cname, sc, real, cols, pk, est)
        q = '"' + cname.replace('"', '""') + '"'
        if old:
            self.conn.c.execute(f'DROP TABLE IF EXISTS "{a}".{q}')
            self._specs.pop(old, None)
        self.conn.c.execute(f'CREATE VIRTUAL TABLE "{a}".{q} USING dbw({k})')
        self._made[key] = k

    def _begin(self):
        self.log = []
        self._cache = {}
        self._lookups = {}
        self._loaded = {}
        self.batched = 0

    def _prefetch(self, q, params=()):
        """batched joins: the statement first runs with the key lookups of the joins only collected (each answered
        with no rows); then the keys of every table are read together – WHERE key IN (…), 500 at a time – and the
        real run takes them from memory. Repeated for the next level of joins (the keys of C are known only when
        the rows of B are)."""
        if len(self._specs) < 2:
            return
        for _ in range(BATCH_PASSES):
            self._collect, self._collected = True, {}
            cur = self.conn.c.cursor()
            try:
                for _row in cur.execute(q, tuple(params or ())):
                    pass
            except Exception:      # noqa: BLE001
                self._collected = {}
            finally:
                self._collect = False
                try:
                    cur.close(True)
                except Exception:      # noqa: BLE001
                    pass
            todo = [(k, v) for k, v in self._collected.items() if BATCH_MIN <= len(v["keys"]) <= BATCH_MAX]
            if not todo:
                return
            for (sid, cons_json, used), v in todo:
                spec, col = v["spec"], v["col"]
                keys = sorted((k for k in v["keys"] if (sid, cons_json, repr([k]), used, "[]", "{}") not in self._cache), key=repr)
                if not keys:
                    continue
                ucol = list(used).index(col)
                found = {}
                for n in range(0, len(keys), IN_CHUNK):
                    part = keys[n:n + IN_CHUNK]
                    for r in self._remote(spec, [[col, "IN"]], [part], list(used)):
                        found.setdefault(r[ucol], []).append(r)
                for k in keys:
                    self._cache[(sid, cons_json, repr([k]), used, "[]", "{}")] = found.get(k, [])
                self.batched += len(keys)

    def _read(self, spec, cons, args, used, order=(), limit=None):
        """the rows of a virtual table for the conditions SQLite gave (cached within one statement)"""
        cols = spec.columns
        args = [sorted(a, key=repr) if isinstance(a, (set, frozenset)) else a for a in args]
        ckey = (id(spec), json.dumps(cons), repr(args), tuple(used), json.dumps(order), json.dumps(limit or {}))
        if ckey in self._cache:
            return self._cache[ckey]
        if self._collect and len(cons) == 1 and cons[0][1] == "=" and not order and not limit and args and args[0] is not None:
            # the first key of a lookup is read at once (it may be a constant of the query, e.g. WHERE id = 5, whose
            # rows the next joins need); the next ones are collected
            key = (id(spec), json.dumps(cons), tuple(used))
            v = self._collected.setdefault(key, {"spec": spec, "col": cons[0][0], "keys": set()})
            first = not v["keys"]
            if len(v["keys"]) <= BATCH_MAX:
                v["keys"].add(args[0])
            if not first:
                return []
        eqs = [(c, a) for (c, op), a in zip([x for x in cons if x[1] not in ("IS NULL", "IS NOT NULL")], args) if op == "="]
        # many lookups by key: read the table once and serve the rest from memory
        if eqs and not order and not limit and not self._collect:
            self._lookups[id(spec)] = self._lookups.get(id(spec), 0) + 1
            if self._lookups[id(spec)] > LOOKUPS_BEFORE_LOAD and (spec.est is None or spec.est <= LOAD_LIMIT):
                whole = self._loaded.get(id(spec))
                if whole is None:
                    allcols = list(range(len(cols)))
                    rows = self._remote(spec, [], [], allcols, limit=LOAD_LIMIT + 1)
                    whole = self._loaded[id(spec)] = rows if len(rows) <= LOAD_LIMIT else False
                if whole:
                    idx = [c for c, _ in eqs]
                    want = [a for _, a in eqs]
                    hit = [r for r in whole if all(r[c] == w or (isinstance(r[c], str) and str(w) == r[c]) or
                                                   (isinstance(w, (int, float)) and isinstance(r[c], (int, float)) and r[c] == w)
                                                   for c, w in zip(idx, want))]
                    rows = [tuple(r[c] for c in used) for r in hit]
                    self._cache[ckey] = rows
                    self._note(spec, "(from memory)", 1, len(rows), 0.0)
                    return rows
        ins = [k for k, (c, op) in enumerate([x for x in cons if x[1] not in ("IS NULL", "IS NOT NULL")]) if op == "IN"]
        if ins and len(args[ins[0]]) > IN_CHUNK:
            # a long IN list: in parts of IN_CHUNK values
            k = ins[0]
            rows = []
            for n in range(0, len(args[k]), IN_CHUNK):
                part = list(args)
                part[k] = args[k][n:n + IN_CHUNK]
                rows += self._remote(spec, cons, part, used, order=order, top=limit)
        else:
            rows = self._remote(spec, cons, args, used, order=order, top=limit)
        if len(self._cache) < 5000:
            self._cache[ckey] = rows
        return rows

    def _can_limit(self, spec):
        try:
            return self._sess(spec.alias).driver.dialect in ("postgres", "mysql", "sqlite", "firebird", "oracle", "mssql")
        except Exception:      # noqa: BLE001
            return False

    def _remote(self, spec, cons, args, used, limit=None, order=(), top=None):
        s = self._sess(spec.alias)
        d = s.driver
        cols = spec.columns
        sel = ", ".join(d.quote(cols[i].name) for i in used) or "1"
        where, params, ai = [], [], 0
        for col, op in cons:
            c = cols[col]
            if op in ("IS NULL", "IS NOT NULL"):
                where.append(f"{d.quote(c.name)} {op}")
                continue
            v = args[ai]
            ai += 1
            if op == "IN":
                vals = [x for x in (v or []) if x is not None]
                if not vals:
                    where.append("1 = 0")
                    continue
                where.append(f"{d.quote(c.name)} IN ({', '.join('?' * len(vals))})")
                params += [to_remote(x, c.type) for x in vals]
                continue
            if v is None:
                where.append("1 = 0")
                continue
            if op == "LIKE":
                # SQLite's LIKE ignores the case (of ASCII letters): the database is asked for at least those rows
                if d.dialect == "postgres":
                    where.append(f"{d.quote(c.name)} ILIKE ?")
                else:
                    where.append(f"LOWER({d.quote(c.name)}) LIKE LOWER(?)")
                params.append(str(v))
                continue
            where.append(f"{d.quote(c.name)} {op} ?")
            params.append(to_remote(v, c.type))
        sql = f"SELECT {sel} FROM {d.qname(spec.real, spec.schema)}" + (" WHERE " + " AND ".join(where) if where else "")
        if order:
            # NULL is the smallest value in SQLite (first when ascending): the same in every database
            nulls = d.dialect in ("postgres", "oracle", "firebird")
            sql += " ORDER BY " + ", ".join(f"{d.quote(cols[c].name)}{' DESC' if desc else ''}"
                                            + ((" NULLS LAST" if desc else " NULLS FIRST") if nulls else "") for c, desc in order)
        if top:
            sql = self._limit_sql(d.dialect, sql, top.get("LIMIT"), top.get("OFFSET"), bool(order))
        t0 = time.perf_counter()
        with s.lock:
            if limit:
                cur = d.conn.cursor()
                try:
                    p = tuple(d.adapt_param(x) for x in params)
                    cur.execute(d._convert(sql, p), p) if p else cur.execute(sql)
                    raw = cur.fetchmany(limit)
                finally:
                    try:
                        cur.close()
                    except Exception:      # noqa: BLE001
                        pass
            else:
                raw = d.query(sql, params)
            if not getattr(d, "native_autocommit", True) and d.autocommit:
                try:
                    d.commit()
                except Exception:      # noqa: BLE001
                    pass
        char = [spec.char[i] for i in used]
        rows = [tuple(to_sqlite(v, ch) for v, ch in zip(r, char)) for r in raw]
        self._note(spec, sql, 1, len(rows), time.perf_counter() - t0)
        return rows

    @staticmethod
    def _limit_sql(dialect, sql, n, off, ordered):
        n = int(n) if n is not None and int(n) >= 0 else None
        off = int(off or 0)
        if n is None and not off:
            return sql
        if dialect in ("postgres", "mysql", "sqlite"):
            return sql + (f" LIMIT {n}" if n is not None else " LIMIT -1" if dialect == "sqlite" else " LIMIT 18446744073709551615" if dialect == "mysql" else "") + (f" OFFSET {off}" if off else "")
        if dialect in ("firebird", "oracle") or (dialect == "mssql" and ordered):
            return sql + f" OFFSET {off} ROWS" + (f" FETCH NEXT {n} ROWS ONLY" if n is not None else "")
        if dialect == "mssql" and n is not None and not off:
            return re.sub(r"^SELECT ", f"SELECT TOP {n + off} ", sql)
        return sql

    def _note(self, spec, sql, calls, rows, secs):
        for e in self.log:
            if e["alias"] == spec.alias and e["sql"] == sql:
                e["calls"] += calls
                e["rows"] += rows
                e["seconds"] += secs
                return
        if len(self.log) < 500:
            self.log.append({"alias": spec.alias, "table": spec.name, "sql": sql, "calls": calls, "rows": rows, "seconds": secs})

    def log_text(self) -> str:
        if not self.log:
            return ""
        lines = ["Read from the databases:" + (f" (the keys of the joins read together: {self.batched})" if self.batched else "")]
        for e in self.log:
            lines.append(f"  {e['alias']}: {e['calls']}× {e['rows']} row(s) {e['seconds']:.3f} s   {e['sql']}")
        return "\n".join(lines)

    def query(self, sql, params=()):
        with self._lock:
            self._begin()
            q = self.prepare(sql)
            if self.is_select(q):
                self._prefetch(q, tuple(self.adapt_param(p) for p in params) if params else ())
            return super().query(q, params)

    _ID = r'("(?:[^"]|"")+"|[A-Za-z_][\w$]*)'
    _INSERT = re.compile(r"^\s*INSERT\s+INTO\s+" + _ID + r"\s*\.\s*" + _ID + r"(?:\s*\.\s*" + _ID + r")?\s*(?:\(([^)]*)\))?\s*((?:SELECT|WITH|VALUES)\b.*)$", re.I | re.S)
    _CREATE = re.compile(r"^\s*CREATE\s+TABLE\s+" + _ID + r"\s*\.\s*" + _ID + r"(?:\s*\.\s*" + _ID + r")?\s+AS\s*\(?\s*((?:SELECT|WITH|VALUES)\b.*?)\)?\s*;?\s*$", re.I | re.S)

    def execute(self, sql, params=None, max_rows=500):
        body = re.sub(r"^(\s*(--[^\n]*\n|/\*.*?\*/))*\s*", "", sql, flags=re.S)
        m = self._INSERT.match(body) or self._CREATE.match(body)
        if m and self._alias(self._unq(m.group(1))):
            with self._lock:
                self._begin()
                return [self._write(m, m.re is self._CREATE, sql, params)]
        with self._lock:
            self._begin()
            q = self.prepare(sql)
            if not self.is_select(q) and not re.match(r"\s*(CREATE\s+(TEMP|TEMPORARY)\s+(TABLE|VIEW)|DROP\s|PRAGMA)", q, re.I):
                raise RuntimeError("A cross-database connection reads (SELECT, WITH …, temporary tables / views) – and writes "
                                   "a result into a table: INSERT INTO alias.TABLE SELECT … or CREATE TABLE alias.NAME AS SELECT …")
            if self.is_select(q):
                self._prefetch(q, tuple(self.adapt_param(p) for p in params) if params else ())
            res = super().execute(q, params, max_rows)
            for r in res:
                r.statement = sql
            text = self.log_text()
            if text:
                res.append(ResultSet([], [], message=text, statement=sql))
            return res

    # ---- the result of a query into a table of one of the databases
    def _write(self, m, create, sql, params):
        alias = self._alias(self._unq(m.group(1)))
        p2, p3 = self._unq(m.group(2)), (self._unq(m.group(3)) if m.group(3) else None)
        collist = None if create else m.group(4)
        select = m.group(4) if create else m.group(5)
        s = self._sess(alias)
        d = s.driver
        default = d.default_schema() if d.supports_schemas else None
        t0 = time.perf_counter()
        # the rows (all read before anything is written – the query may read the same table)
        q = self.prepare(select.strip().rstrip(";"))
        self._prefetch(q, tuple(self.adapt_param(x) for x in params) if params else ())
        cur = self.conn.c.cursor()
        cur.execute(q, tuple(self.adapt_param(x) for x in params) if params else ())
        try:
            desc = cur.description_full
        except Exception:      # noqa: BLE001
            desc = [(n, t, None, None, None) for n, t in cur.getdescription()]
        rows = [tuple(r) for r in cur]
        names = [x[0] for x in desc]
        if create:
            sc, real = (p2, p3) if p3 else (default, p2)
            cat = self._catalog(alias)
            if (real if sc == default else f"{sc}.{real}").lower() in cat:
                raise RuntimeError(f"{alias}: the table {real} exists – INSERT INTO {alias}.{real} SELECT … adds rows to it")
            cols = self._new_columns(d, desc, rows)
            with s.lock:
                for st in d.create_table_sql(real, sc, cols):
                    d.run(st)
                if not d.autocommit or getattr(d, "native_autocommit", True) is False:
                    try:
                        d.commit()
                    except Exception:      # noqa: BLE001
                        pass
            targets = [(c.name, c.type) for c in cols]
            self._objects.pop(alias, None)
            if getattr(s, "meta", None) is not None:
                try:
                    s.meta.clear()
                except Exception:      # noqa: BLE001
                    pass
        else:
            a, name, sc, real = self._resolve(f"{p2}.{p3}" if p3 else p2, alias)
            with s.lock:
                tcols = {c.name.lower(): c for c in d.get_columns(real, sc)}
            if collist:
                want = [self._unq(x.strip()) for x in collist.split(",") if x.strip()]
            else:
                want = [c.name for c in tcols.values() if not c.computed]
            miss = [w for w in want if w.lower() not in tcols]
            if miss:
                raise RuntimeError(f"{alias}.{name}: no column {', '.join(miss)}")
            targets = [(tcols[w.lower()].name, tcols[w.lower()].type) for w in want]
        if rows and len(rows[0]) != len(targets):
            raise RuntimeError(f"The query returns {len(rows[0])} column(s), the table gets {len(targets)}")
        ins = (f"INSERT INTO {d.qname(real, sc)} ({', '.join(d.quote(n) for n, _ in targets)}) "
               f"VALUES ({', '.join('?' * len(targets))})")
        n = 0
        with s.lock:
            wcur = d.conn.cursor()
            try:
                for k in range(0, len(rows), 500):
                    batch = [tuple(d.adapt_param(to_remote(v, typ)) for v, (_, typ) in zip(r, targets)) for r in rows[k:k + 500]]
                    wcur.executemany(d._convert(ins, batch[0]), batch)
                    n += len(batch)
                if d.autocommit:
                    d.commit()
            except Exception:
                if d.autocommit:
                    try:
                        d.rollback()
                    except Exception:      # noqa: BLE001
                        pass
                raise
            finally:
                try:
                    wcur.close()
                except Exception:      # noqa: BLE001
                    pass
        secs = time.perf_counter() - t0
        what = f"Created the table {alias}.{real} ({len(targets)} columns) and inserted" if create else "Inserted"
        msg = (f"{what} {n} row(s) into {alias}.{real if create else name} – {self.members[alias]['name']} "
               f"({d.display}){'' if d.autocommit else ' – not committed yet: Commit in that connection'} in {secs:.2f} s")
        text = self.log_text()
        return ResultSet([], [], rowcount=n, message=msg + ("\n" + text if text else ""), statement=sql)

    def _new_columns(self, d, desc, rows):
        """the columns of CREATE TABLE … AS: the type of the source column when the result column is one, else a
        type guessed from the values"""
        from ..core.dbtools import map_type
        from ..core.migrate import type_info
        cols, seen = [], set()
        for k, (name, decl, dbname, table, origin) in enumerate(desc):
            nm = name or f"COL{k + 1}"
            base, i = nm, 2
            while nm.lower() in seen:
                nm, i = f"{base}_{i}", i + 1
            seen.add(nm.lower())
            src = None
            if dbname and table and origin:
                key = self._made.get((self._alias(dbname) or dbname, table.lower()))
                spec = self._specs.get(key) if key else None
                if spec:
                    c = next((c for c in spec.columns if c.name.lower() == origin.lower()), None)
                    if c is not None:
                        src = (c.type, self._sess(spec.alias).driver.dialect)
            if src is None:
                src = (self._guess_type([r[k] for r in rows]), "generic")
            typ = map_type(type_info(src[0]), src[1], d)
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", nm):
                nm = d.normalize_ident(nm)            # (ID from Firebird → id in PostgreSQL)
            cols.append(Column(nm, typ, True))
        return cols

    @staticmethod
    def _guess_type(vals):
        vals = [v for v in vals if v is not None]
        if not vals:
            return "VARCHAR(50)"
        if all(isinstance(v, bool) or isinstance(v, int) for v in vals):
            return "BIGINT" if any(abs(v) > 2 ** 31 - 1 for v in vals) else "INTEGER"
        if all(isinstance(v, (int, float)) for v in vals):
            return "DOUBLE PRECISION"
        if all(isinstance(v, bytes) for v in vals):
            return "BLOB"
        txt = [str(v) for v in vals]
        if all(re.fullmatch(r"\d{4}-\d\d-\d\d", t) for t in txt):
            return "DATE"
        if all(re.fullmatch(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d(\.\d+)?)?", t) for t in txt):
            return "TIMESTAMP"
        n = max(len(t) for t in txt)
        return f"VARCHAR({max(10, (n + 9) // 10 * 10)})" if n <= 4000 else "TEXT"

    def check_sql(self, sql):
        try:
            with self._lock:
                q = self.prepare(sql.strip().rstrip(";"))
        except Exception as e:      # noqa: BLE001
            return str(e)
        if not self.is_select(q):
            return None
        from ..core.sqlparams import replace_params
        q, n = replace_params(q, lambda i, name: "?")
        try:
            cur = self.conn.c.cursor()
            cur.execute("EXPLAIN " + q, [None] * n).fetchall()
        except Exception as e:      # noqa: BLE001
            return str(e)
        return None

    def explain_sql(self, sql):
        return "EXPLAIN QUERY PLAN " + sql

    # nothing can be changed through this connection
    def update_row_sql(self, *a, **k):
        raise RuntimeError("A cross-database connection only reads")

    insert_row_sql = delete_row_sql = update_row_sql

    def get_routine_columns(self, name, schema=None):
        return {"selectable": False, "inputs": [], "outputs": []}
