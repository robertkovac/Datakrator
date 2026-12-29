"""Planning of structure changes that a database cannot make directly.

Some changes are refused by the database (shorter VARCHAR on Firebird, a new type for a key column, a column used by
a view on PostgreSQL, NOT NULL while NULLs are present, …) or would lose data. The planner

  * checks the data (values too long, out of range, not convertible, NULLs) and reports them with sample rows,
  * finds the objects that depend on the changed columns (keys, foreign keys in both directions, indexes, CHECK
    constraints, computed columns, views, triggers, procedures),
  * builds a process in steps that makes the change while the database stays in use:
      - Firebird: the column is replaced – a new column, a trigger that keeps it in sync while others keep working,
        the data copied in batches and checked, then a short switch (dependent objects dropped, columns swapped,
        everything recreated, procedures restored),
      - PostgreSQL, MS SQL: one transaction with a lock timeout (dependent views / constraints dropped and
        recreated around ALTER … TYPE),
      - MySQL / MariaDB: foreign keys dropped and recreated around MODIFY (online DDL of the server),
      - SQLite: the table is rebuilt in one transaction (the documented 12-step procedure).

The plan is data: {"mode": "direct" | "migration", "blocked": bool, "issues": [...], "steps": [...], "choices": {...}}.
The steps are run one by one by the server (api migration_step) so that a long copy can be watched and a failed step
retried. Every dropped object is in the plan with its full source, and the plan is saved before it runs.
"""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Optional

from . import model as M
from .model import Column, ForeignKey, Index

# ============================================================================ types
INT_SIZES = {"TINYINT": 1, "SMALLINT": 2, "INT2": 2, "MEDIUMINT": 3, "INT": 4, "INTEGER": 4, "INT4": 4,
             "BIGINT": 8, "INT8": 8, "INT128": 16}
INT_DIGITS = {1: 3, 2: 5, 3: 7, 4: 10, 8: 19, 16: 38}
CHAR_TYPES = {"CHAR", "VARCHAR", "NCHAR", "NVARCHAR", "VARCHAR2", "NVARCHAR2", "CHARACTER", "CHARACTER VARYING",
              "NATIONAL CHARACTER", "NATIONAL CHARACTER VARYING", "BPCHAR", "STRING"}
TEXT_TYPES = {"TEXT", "CLOB", "NCLOB", "LONGTEXT", "MEDIUMTEXT", "TINYTEXT", "NTEXT", "LONG"}
EXACT_TYPES = {"NUMERIC", "DECIMAL", "DEC", "NUMBER", "MONEY", "SMALLMONEY"}
FLOAT_TYPES = {"FLOAT", "REAL", "DOUBLE", "DOUBLE PRECISION", "DECFLOAT", "FLOAT4", "FLOAT8", "BINARY_FLOAT", "BINARY_DOUBLE"}
TS_TYPES = {"TIMESTAMP", "DATETIME", "DATETIME2", "SMALLDATETIME", "DATETIMEOFFSET", "TIMESTAMPTZ",
            "TIMESTAMP WITH TIME ZONE", "TIMESTAMP WITHOUT TIME ZONE"}
BOOL_TYPES = {"BOOLEAN", "BOOL", "BIT"}
TYPE_PAREN_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*(?:\s+[A-Za-z][A-Za-z0-9_]*)*?)\s*\(\s*(\d+|MAX)\s*(?:,\s*(-?\d+)\s*)?\)\s*(.*)$", re.I | re.S)
MULTI_WORD = sorted(["DOUBLE PRECISION", "CHARACTER VARYING", "NATIONAL CHARACTER VARYING", "NATIONAL CHARACTER",
                     "TIMESTAMP WITH TIME ZONE", "TIMESTAMP WITHOUT TIME ZONE", "TIME WITH TIME ZONE",
                     "TIME WITHOUT TIME ZONE", "BLOB SUB_TYPE TEXT", "BLOB SUB_TYPE 1", "BLOB SUB_TYPE BINARY"], key=len, reverse=True)


def _split_type(raw: str):
    """(base name, length / precision, scale, rest) of a type text"""
    m = TYPE_PAREN_RE.match(raw)
    if m:
        return m.group(1), m.group(2), m.group(3), m.group(4) or ""
    up = re.sub(r"\s+", " ", raw.strip().upper())
    for name in MULTI_WORD:
        if up == name or up.startswith(name + " "):
            return name, None, None, raw.strip()[len(name):].strip()
    parts = raw.strip().split(None, 1)
    return (parts[0] if parts else ""), None, None, (parts[1] if len(parts) > 1 else "")


@dataclass
class TypeInfo:
    raw: str
    base: str                      # upper case name without length, e.g. VARCHAR
    fam: str                       # char | text | int | exact | float | date | time | ts | bool | blob | other
    length: Optional[int] = None   # characters (char types)
    size: Optional[int] = None     # bytes (integer types)
    prec: Optional[int] = None
    scale: int = 0
    suffix: str = ""               # e.g. CHARACTER SET UTF8

    @property
    def int_digits(self) -> Optional[int]:
        """digits before the decimal point the type can hold (None = practically unlimited)"""
        if self.fam == "int":
            return INT_DIGITS.get(self.size or 4)
        if self.fam == "exact" and self.prec:
            return self.prec - (self.scale or 0)
        return None


def type_info(t: str) -> TypeInfo:
    raw = (t or "").strip()
    name, a, b, suffix = _split_type(raw)
    if not name:
        return TypeInfo(raw, raw.upper(), "other")
    base = re.sub(r"\s+", " ", name.strip().upper())
    suffix = suffix.strip()
    # "VARCHAR(10) CHARACTER SET UTF8", "DOUBLE PRECISION", "TIMESTAMP WITH TIME ZONE", "BLOB SUB_TYPE TEXT"
    up_suffix = suffix.upper()
    if base == "BLOB" and re.search(r"SUB_TYPE\s+(TEXT|1)\b", up_suffix + " " + base):
        return TypeInfo(raw, base, "text", suffix=suffix)
    if re.match(r"^BLOB SUB_TYPE (TEXT|1)\b", base):
        return TypeInfo(raw, base, "text", suffix=suffix)
    unsigned = "UNSIGNED" in up_suffix
    if base in CHAR_TYPES:
        n = None if (a or "").upper() == "MAX" else (int(a) if a else (1 if base in ("CHAR", "NCHAR", "CHARACTER") else None))
        return TypeInfo(raw, base, "char" if n else "text", length=n, suffix=suffix)
    if base in TEXT_TYPES:
        return TypeInfo(raw, base, "text", length=255 if base == "TINYTEXT" else None, suffix=suffix)
    if base in INT_SIZES:
        size = INT_SIZES[base]
        return TypeInfo(raw, base, "int", size=size + (1 if unsigned and size < 8 else 0), suffix=suffix)
    if base in EXACT_TYPES:
        if base == "NUMBER" and not a:
            return TypeInfo(raw, base, "float", suffix=suffix)
        p = int(a) if a and a.upper() != "MAX" else (18 if base in ("NUMERIC", "DECIMAL", "DEC") else None)
        s = int(b) if b else 0
        if base == "NUMBER" and s == 0 and p and p <= 18:
            return TypeInfo(raw, base, "int", size=8 if p > 9 else 4, prec=p, suffix=suffix)
        return TypeInfo(raw, base, "exact", prec=p, scale=s, suffix=suffix)
    if base in FLOAT_TYPES:
        return TypeInfo(raw, base, "float", suffix=suffix)
    if base == "DATE":
        return TypeInfo(raw, base, "date", suffix=suffix)
    if base.startswith("TIME") and base not in TS_TYPES and "TIMESTAMP" not in base:
        return TypeInfo(raw, base, "time", suffix=suffix)
    if base in TS_TYPES or base.startswith("TIMESTAMP"):
        return TypeInfo(raw, base, "ts", suffix=suffix)
    if base in BOOL_TYPES:
        return TypeInfo(raw, base, "bool", suffix=suffix)
    if re.search(r"BLOB|BYTEA|BINARY|IMAGE|RAW", base):
        return TypeInfo(raw, base, "blob", suffix=suffix)
    return TypeInfo(raw, base, "other", suffix=suffix)


def same_type(a: str, b: str) -> bool:
    return re.sub(r"\s+", "", a or "").upper() == re.sub(r"\s+", "", b or "").upper()


def _num_family(t: TypeInfo) -> bool:
    return t.fam in ("int", "exact", "float")


def type_change(old: TypeInfo, new: TypeInfo) -> dict:
    """what a type change means for the data: {widen: bool (every value fits), checks: [...], notes: [...]}
    checks: ("len", n) longer texts, ("range", digits) too many digits before the point, ("convert", fam) text that is
    no number / date, ("unknown", "") no check possible"""
    checks, notes = [], []
    if old.fam == new.fam == "char":
        if (new.length or 0) < (old.length or 0):
            checks.append(("len", new.length))
    elif new.fam == "char":
        if old.fam == "text":
            checks.append(("len", new.length))
        elif old.fam in ("int", "exact", "float", "date", "time", "ts", "bool"):
            checks.append(("len", new.length))
        else:
            checks.append(("unknown", ""))
    elif new.fam == "text":
        if old.fam in ("blob", "other"):
            checks.append(("unknown", ""))
    elif _num_family(new):
        if _num_family(old):
            nd, od = new.int_digits, old.int_digits
            if nd is not None and (od is None or nd < od):
                checks.append(("range", nd))
            if new.fam == "int" and old.fam in ("exact", "float") and (old.scale or old.fam == "float"):
                notes.append("decimals are rounded away")
            elif new.fam == "exact" and ((old.fam == "exact" and (new.scale or 0) < (old.scale or 0)) or old.fam == "float"):
                notes.append(f"values are rounded to {new.scale or 0} decimal places")
        elif old.fam in ("char", "text"):
            checks.append(("convert", new.fam))
            if new.int_digits is not None:
                checks.append(("range", new.int_digits))
        elif old.fam == "bool" and new.fam == "int":
            pass
        else:
            checks.append(("unknown", ""))
    elif new.fam in ("date", "ts", "time"):
        if old.fam in ("char", "text"):
            checks.append(("convert", new.fam))
        elif old.fam == "ts" and new.fam == "date":
            notes.append("the time of day is lost")
        elif not (old.fam == "date" and new.fam == "ts") and old.fam != new.fam:
            checks.append(("unknown", ""))
    elif new.fam == "bool":
        if old.fam not in ("bool", "int"):
            checks.append(("convert", "bool") if old.fam in ("char", "text") else ("unknown", ""))
    elif old.fam != new.fam:
        checks.append(("unknown", ""))
    return {"widen": not checks and not notes, "checks": checks, "notes": notes}


# ============================================================================ dialect bits
LEN_FN = {"firebird": "CHAR_LENGTH", "postgres": "char_length", "mysql": "CHAR_LENGTH", "mssql": "LEN",
          "sqlite": "length", "oracle": "LENGTH"}


def text_of(d, expr: str) -> str:
    return d.cast_text(expr)


def substr_sql(d, expr: str, n: int) -> str:
    if d.dialect in ("mysql", "mssql"):
        return f"LEFT({expr}, {n})"
    if d.dialect in ("sqlite", "oracle"):
        return f"SUBSTR({expr}, 1, {n})"
    return f"SUBSTRING({expr} FROM 1 FOR {n})"


def replace_column_ref(sql: str, col: str, expr: str) -> str:
    """replace the column reference col (as quoted for the database) by expr – whole identifiers only, not inside
    string literals or other words (column S must not touch SIMILAR, 'S' or X.S)"""
    word = re.escape(col)
    pat = re.compile(r"('(?:[^']|'')*')|(?<![\w$.\"`\]])" + word + r"(?![\w$\"`\[])")
    return pat.sub(lambda m: m.group(1) or expr, sql)


def not_number_sql(d, expr: str, integer: bool) -> Optional[str]:
    """condition: the text is no number (None = no reliable test in this database)"""
    pat = r"[-+]?[0-9]+" if integer else r"[-+]?([0-9]+([.][0-9]*)?|[.][0-9]+)"
    t = f"TRIM({expr})"
    if d.dialect == "postgres":
        return f"{t} !~ '^{pat}$'"
    if d.dialect == "mysql":
        return f"{t} NOT REGEXP '^{pat}$'"
    if d.dialect == "firebird":
        return f"{t} NOT SIMILAR TO '{pat}'"
    if d.dialect == "oracle":
        return f"NOT REGEXP_LIKE({t}, '^{pat}$')"
    if d.dialect == "mssql":
        return f"TRY_CAST({expr} AS {'BIGINT' if integer else 'FLOAT'}) IS NULL"
    return None


def not_date_sql(d, expr: str, fam: str) -> Optional[str]:
    pat = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    t = f"TRIM({expr})"
    if d.dialect == "mssql":
        return f"TRY_CAST({expr} AS {'DATE' if fam == 'date' else 'DATETIME2'}) IS NULL"
    if d.dialect == "postgres":
        return f"{t} !~ '^{pat}'"
    if d.dialect == "mysql":
        return f"{t} NOT REGEXP '^{pat}'"
    if d.dialect == "firebird":
        return f"{t} NOT SIMILAR TO '{pat}%'"
    return None


def cast_sql(d, expr: str, new_type: str, old: TypeInfo, new: TypeInfo) -> str:
    if d.dialect == "postgres" and new.fam == "bool" and old.fam in ("char", "text"):
        return f"CAST(TRIM({expr}) AS {new_type})"
    if old.fam in ("char", "text") and _num_family(new):
        return f"CAST(TRIM({expr}) AS {new_type})"
    return f"CAST({expr} AS {new_type})"


def limit_rows(d, sql_select_from: str, n: int) -> str:
    """SELECT … with at most n rows"""
    if d.dialect == "firebird":
        return re.sub(r"^\s*SELECT\s", f"SELECT FIRST {n} ", sql_select_from, flags=re.I)
    if d.dialect == "mssql":
        return re.sub(r"^\s*SELECT\s", f"SELECT TOP {n} ", sql_select_from, flags=re.I)
    if d.dialect == "oracle":
        return f"{sql_select_from} FETCH FIRST {n} ROWS ONLY"
    return f"{sql_select_from} LIMIT {n}"


def sql_literal(v, fam: str) -> str:
    if v is None:
        return "NULL"
    s = str(v)
    if fam in ("int", "exact", "float") and re.fullmatch(r"[-+]?\d+(\.\d+)?", s.strip()):
        return s.strip()
    return "'" + s.replace("'", "''") + "'"


# ============================================================================ source text helpers
_TOKEN_RE = re.compile(r"""('(?:[^']|'')*')|(--[^\n]*)|(/\*.*?\*/)|("(?:[^"]|"")*")|(`[^`]*`)|(\[[^\]]*\])|(:?[A-Za-z_][A-Za-z0-9_$#]*)""", re.S)


def mentions(source: str, name: str) -> bool:
    """does the source use the identifier name (outside strings and comments)?"""
    want = name.upper()
    for m in _TOKEN_RE.finditer(source or ""):
        if m.group(1) or m.group(2) or m.group(3):
            continue
        tok = m.group(4) or m.group(5) or m.group(6) or m.group(7) or ""
        if tok.startswith(":"):
            continue
        if tok[:1] in ('"', "`", "["):
            if tok[1:-1] == name or tok[1:-1].upper() == want:
                return True
        elif tok.upper() == want:
            return True
    return False


def rename_ident(source: str, old: str, new_quoted: str, start: int = 0) -> str:
    """replace the identifier old by new_quoted in source[start:] (not in strings, comments, :parameters or as the
    alias after AS – a view keeps the names of its own columns)"""
    out, last = [], 0
    want = old.upper()
    prev = ""
    for m in _TOKEN_RE.finditer(source or ""):
        if m.group(1) or m.group(2) or m.group(3):
            continue
        tok = m.group(4) or m.group(5) or m.group(6) or m.group(7) or ""
        was, prev = prev, tok.upper()
        if m.start() < start or tok.startswith(":") or was == "AS":
            continue
        hit = (tok[1:-1] == old) if tok[:1] in ('"', "`", "[") else (tok.upper() == want)
        if hit:
            out.append(source[last:m.start()])
            out.append(new_quoted)
            last = m.end()
    out.append(source[last:])
    return "".join(out)


def body_start(source: str) -> int:
    """position where the body of a procedure / function / trigger starts (after the header with the parameters)"""
    m = re.search(r"(?im)^\s*AS\s*$|\bAS\s*(?=(DECLARE|BEGIN)\b)|\bAS\s*\$", source or "")
    return m.start() if m else 0


# ============================================================================ plan model
@dataclass
class Step:
    id: str
    phase: str                     # check | prepare | copy | switch | restore | verify
    title: str
    sql: list = field(default_factory=list)
    kind: str = "sql"              # sql | repeat (run until no row changes) | expect_zero (a count that must be 0)
    why: str = ""
    tx: bool = False               # run the statements in one transaction
    verify: Optional[str] = None   # a count that must be 0 before the transaction is committed

    def asdict(self):
        return {"id": self.id, "phase": self.phase, "title": self.title, "sql": list(self.sql), "kind": self.kind,
                "why": self.why, "tx": self.tx, "verify": self.verify}


@dataclass
class Dep:
    """an object that depends on changed columns and is dropped and recreated (or replaced by a stub)"""
    kind: str                      # pk | unique | index | check | computed | fk_out | fk_in | view | trigger | procedure | function | default
    name: str
    table: str = ""
    drop: list = field(default_factory=list)
    create: list = field(default_factory=list)
    stub: list = field(default_factory=list)       # procedures: replaced by a stub instead of dropped
    level: int = 0                                 # views: 0 = on the table, 1 = on such a view, …
    columns: list = field(default_factory=list)
    source: str = ""

    @property
    def key(self):
        # a foreign key is the same object whether it is reached from the table or from the referenced table
        return ("fk" if self.kind in ("fk_in", "fk_out") else self.kind, self.table.upper(), self.name.upper())


KIND_LABEL = {"pk": "primary key", "unique": "unique constraint", "index": "index", "check": "CHECK constraint",
              "computed": "computed column", "fk_out": "foreign key", "fk_in": "foreign key", "view": "view",
              "trigger": "trigger", "procedure": "procedure", "function": "function", "default": "default"}
DROP_ORDER = ["procedure", "function", "view", "trigger", "computed", "check", "fk_in", "fk_out", "default", "index", "unique", "pk"]
CREATE_ORDER = ["pk", "unique", "index", "default", "check", "computed", "fk_out", "fk_in", "trigger", "view", "function", "procedure"]


@dataclass
class Job:
    """a column that gets a new type (also a column of another table whose foreign key must match)"""
    table: str
    schema: Optional[str]
    old: Column
    new_type: str
    told: TypeInfo
    tnew: TypeInfo
    partner_of: Optional[str] = None      # "KUPCI.ID" for a referencing column that follows the key
    fix: dict = field(default_factory=dict)   # issue id → chosen action
    tmp: str = ""
    recollate: bool = False               # Firebird: new character set / collation – the column is replaced

    @property
    def label(self):
        return f"{self.table}.{self.old.name}"


def T_rollback(d):
    try:
        d.rollback()
    except Exception:      # noqa: BLE001
        pass


class PlanError(Exception):
    pass


# ============================================================================ planner
class Planner:
    BAK_SUFFIX = "_BAK"

    def __init__(self, d, table: str, schema: Optional[str], ch: dict, opts: Optional[dict] = None):
        self.d, self.table, self.schema, self.ch = d, table, schema, ch
        self.opts = opts or {}
        self.choices = self.opts.get("choices") or {}
        self.dialect = d.dialect
        self.issues: list = []
        self.steps: list = []
        self._n = 0
        self._cols_cache: dict = {}
        self._deps_cache: dict = {}
        self.when = _dt.datetime.now().strftime("%Y%m%d_%H%M")

    # ------------------------------------------------------------------ helpers
    def q(self, n):
        return self.d.quote(n)

    def qt(self, table=None, schema=None):
        return self.d.qname(table or self.table, schema if table else self.schema)

    def columns(self, table, schema=None) -> list:
        key = (table.upper(), schema)
        if key not in self._cols_cache:
            self._cols_cache[key] = self.d.get_columns(table, schema)
        return self._cols_cache[key]

    def col(self, table, name, schema=None) -> Optional[Column]:
        return next((c for c in self.columns(table, schema) if c.name.upper() == name.upper()), None)

    def scalar(self, sql):
        try:
            return self.d.scalar(sql)
        finally:
            self._end_read()

    def rows(self, sql, n=5):
        try:
            rs = self.d.execute(limit_rows(self.d, sql, n), max_rows=n)[0]
            return rs.columns, [list(r) for r in rs.rows]
        finally:
            self._end_read()

    def _end_read(self):
        # a read must not leave a transaction open (Firebird: the switch would wait for it)
        if not getattr(self.d, "autocommit", True):
            return
        try:
            self.d.commit()
        except Exception:      # noqa: BLE001
            pass

    def step(self, phase, title, sql, kind="sql", why="", tx=False):
        self._n += 1
        s = Step(f"s{self._n}", phase, title, [x for x in sql if x], kind, why, tx)
        if s.sql:
            self.steps.append(s)
        return s

    def issue(self, iid, level, column, message, *, count=None, sample=None, actions=None, default=None,
              value_needed=False, show_sql=None, value=None):
        """level: error (the change can not be made as it is) | warning | info"""
        ch = self.choices.get(iid) or {}
        action = ch.get("action") or default
        it = {"id": iid, "level": level, "column": column, "message": message, "count": count, "sample": sample,
              "actions": actions or [], "action": action, "value_needed": value_needed,
              "value": ch.get("value", value), "show_sql": show_sql}
        self.issues.append(it)
        return it

    def pk_cols(self, table=None, schema=None):
        try:
            return list(self.d.get_primary_key(table or self.table, schema if table else self.schema) or [])
        finally:
            self._end_read()

    def key_select(self, table, schema, cols_extra):
        pk = self.pk_cols(table, schema) or []
        cols = [self.q(c) for c in pk] + [x for x in cols_extra if x not in [self.q(c) for c in pk]]
        return ", ".join(cols)

    # ------------------------------------------------------------------ metadata of a table
    def meta(self, table, schema=None) -> dict:
        key = ("meta", table.upper(), schema)
        if key in self._deps_cache:
            return self._deps_cache[key]
        d = self.d

        def safe(fn, *a, default=None):
            try:
                return fn(*a)
            except Exception:      # noqa: BLE001
                try:
                    d.rollback()
                except Exception:  # noqa: BLE001
                    pass
                return default
        m = {
            "pk": safe(d.get_primary_key, table, schema, default=[]) or [],
            "pk_name": safe(d.get_pk_name, table, schema),
            "indexes": safe(d.get_indexes, table, schema, default=[]) or [],
            "uniques": (safe(d.get_unique_constraints, table, schema, default=[]) or []) if d.constraint_editor else [],
            "checks": (safe(d.get_check_constraints, table, schema, default=[]) or []) if d.constraint_editor else [],
            "fks_out": safe(d.get_foreign_keys, table, schema, default=[]) or [],
            "fks_in": safe(d.get_referencing, table, schema, default=[]) or [],
            "fk_ix": set(safe(d.fk_index_names, table, schema, default=set()) or set()),
        }
        m["constraint_ix"] = {n.upper() for n in m["fk_ix"]} | {u["name"].upper() for u in m["uniques"]}
        if self.dialect == "firebird":
            for (n,) in safe(d.query, "SELECT RDB$INDEX_NAME FROM RDB$RELATION_CONSTRAINTS WHERE RDB$RELATION_NAME = ? "
                                      "AND RDB$INDEX_NAME IS NOT NULL", (table,), default=[]) or []:
                m["constraint_ix"].add((n or "").strip().upper())
        self._end_read()
        self._deps_cache[key] = m
        return m

    def _src(self, obj) -> str:
        try:
            return (self.d.get_ddl(obj) or "").strip().rstrip(";").strip()
        except Exception:          # noqa: BLE001
            try:
                self.d.rollback()
            except Exception:      # noqa: BLE001
                pass
            return ""
        finally:
            self._end_read()

    # ------------------------------------------------------------------ dependent objects
    def deps_for(self, table, schema, names, kinds=None) -> list:
        """objects that use the columns names of table; kinds = the kinds wanted (None = all)"""
        names_u = {n.upper() for n in names}
        hit = lambda cols: bool({c.upper() for c in cols} & names_u)
        want = lambda k: kinds is None or k in kinds
        d, m = self.d, self.meta(table, schema)
        out: dict = {}

        def add(dep: Dep):
            out.setdefault(dep.key, dep)
        if want("pk") and m["pk"] and hit(m["pk"]):
            name = m["pk_name"] or d._pk_name(table)
            add(Dep("pk", name, table, drop=d.drop_pk_sql(table, schema),
                    create=[f"ALTER TABLE {d.qname(table, schema)} ADD CONSTRAINT {self.q(name)} PRIMARY KEY "
                            f"({', '.join(self.q(c) for c in m['pk'])})"], columns=list(m["pk"])))
        if want("unique"):
            for u in m["uniques"]:
                if hit(u["columns"]):
                    add(Dep("unique", u["name"], table, drop=d.drop_constraint_sql(table, schema, u["name"]),
                            create=d.add_constraint_sql(table, schema, d.unique_clause(u)), columns=list(u["columns"])))
        if want("index"):
            for i in m["indexes"]:
                if i.primary or i.name.upper() in m["constraint_ix"] or not hit(i.columns):
                    continue
                create = None
                if self.dialect in ("firebird", "postgres", "mysql", "sqlite"):
                    src = self._index_source(i, table, schema)
                    create = [src] if src else None
                add(Dep("index", i.name, table, drop=d.drop_index_sql(table, schema, i.name),
                        create=create or d.create_index_sql(table, schema, i), columns=list(i.columns)))
        if want("check"):
            for c in m["checks"]:
                if any(mentions(c.get("expr") or "", n) for n in names):
                    add(Dep("check", c["name"], table, drop=d.drop_constraint_sql(table, schema, c["name"]),
                            create=d.add_constraint_sql(table, schema, d.check_clause(c)), source=c.get("expr") or ""))
        if want("computed"):
            cols = self.columns(table, schema)
            for pos, c in enumerate(cols):
                if c.computed and c.name.upper() not in names_u and any(mentions(c.computed, n) for n in names):
                    create = d.add_column_sql(table, schema, c)
                    if self.dialect == "firebird":
                        create = create + [f"ALTER TABLE {d.qname(table, schema)} ALTER COLUMN {self.q(c.name)} POSITION {pos + 1}"]
                    add(Dep("computed", c.name, table, drop=d.drop_column_sql(table, schema, c.name), create=create,
                            source=c.computed, columns=[c.name]))
        if want("fk_out"):
            for fk in m["fks_out"]:
                if hit(fk.columns):
                    add(Dep("fk_out", fk.name, table, drop=d.drop_fk_sql(table, schema, fk.name),
                            create=d.add_fk_sql(table, schema, fk), columns=list(fk.columns)))
        if want("fk_in"):
            for r in m["fks_in"]:
                if not hit(r["ref_columns"]):
                    continue
                fk = self._fk_of(r["table"], r.get("schema"), r["name"]) or ForeignKey(
                    r["name"], r["columns"], table, r["ref_columns"], schema)
                add(Dep("fk_in", r["name"], r["table"], drop=d.drop_fk_sql(r["table"], r.get("schema"), r["name"]),
                        create=d.add_fk_sql(r["table"], r.get("schema"), fk), columns=list(r["columns"])))
        if any(want(k) for k in ("view", "trigger", "procedure", "function")):
            for dep in self.code_deps(table, schema, names):
                if want(dep.kind):
                    add(dep)
        return list(out.values())

    def _fk_of(self, table, schema, name):
        try:
            for fk in self.d.get_foreign_keys(table, schema):
                if fk.name.upper() == name.upper():
                    return fk
        except Exception:          # noqa: BLE001
            pass
        finally:
            self._end_read()
        return None

    def _index_source(self, i: Index, table, schema) -> Optional[str]:
        if self.dialect == "firebird":
            src = self._src(M.DbObject(i.name, M.INDEX, schema, parent=table))
            return src or None
        if self.dialect == "postgres":
            try:
                return self.d.scalar("SELECT pg_get_indexdef(i.indexrelid) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                                     "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relname = ? AND n.nspname = ?",
                                     (i.name, schema or self.d.default_schema()))
            except Exception:      # noqa: BLE001
                return None
            finally:
                self._end_read()
        if self.dialect == "sqlite":
            try:
                return self.d.scalar("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?", (i.name,))
            finally:
                self._end_read()
        return None

    def code_deps(self, table, schema, names) -> list:
        """views (also views on those views), triggers, procedures and functions that use the columns"""
        key = ("code", table.upper(), schema, tuple(sorted(n.upper() for n in names)))
        if key in self._deps_cache:
            return self._deps_cache[key]
        if self.dialect == "firebird":
            out = self._fb_code_deps(table, names)
        elif self.dialect == "postgres":
            out = self._pg_code_deps(table, schema, names)
        else:
            out = self._text_code_deps(table, schema, names)
        self._deps_cache[key] = out
        return out

    def _fb_code_deps(self, table, names) -> list:
        d = self.d
        out, seen = [], set()

        def obj_dep(name, dtype, level):
            name = (name or "").strip()
            if (name, dtype) in seen or name.upper().startswith(("CHECK_", "RDB$")):
                return
            seen.add((name, dtype))
            if dtype == 1:
                src = self._src(M.DbObject(name, M.VIEW))
                out.append(Dep("view", name, name, drop=[f"DROP VIEW {self.q(name)}"], create=[src], level=level, source=src))
                for n2, t2 in self._fb_rows("SELECT DISTINCT RDB$DEPENDENT_NAME, RDB$DEPENDENT_TYPE FROM RDB$DEPENDENCIES "
                                            "WHERE RDB$DEPENDED_ON_NAME = ? AND RDB$DEPENDED_ON_TYPE = 0", (name,)):
                    obj_dep(n2, t2, level + 1)
            elif dtype == 2:
                src = self._src(M.DbObject(name, M.TRIGGER))
                out.append(Dep("trigger", name, table, drop=[f"DROP TRIGGER {self.q(name)}"], create=[src], level=level, source=src))
            elif dtype in (5, 15):
                kind = "procedure" if dtype == 5 else "function"
                src = self._src(M.DbObject(name, M.PROCEDURE if dtype == 5 else M.FUNCTION))
                stub = self._fb_stub(src, kind)
                out.append(Dep(kind, name, "", stub=[stub] if stub else [], create=[src], level=level, source=src))
        rows = self._fb_rows("SELECT DISTINCT RDB$DEPENDENT_NAME, RDB$DEPENDENT_TYPE FROM RDB$DEPENDENCIES "
                             "WHERE RDB$DEPENDED_ON_NAME = ? AND RDB$DEPENDED_ON_TYPE = 0 AND RDB$FIELD_NAME IN ("
                             + ", ".join("?" for _ in names) + ")", (table, *[n for n in names]))
        for n, t in rows:
            obj_dep(n, t, 0)
        return out

    def _fb_rows(self, sql, params):
        try:
            return [(a, b) for a, b in self.d.query(sql, params)]
        finally:
            self._end_read()

    @staticmethod
    def _fb_stub(src: str, kind: str) -> Optional[str]:
        """the procedure / function with the same parameters and an empty body"""
        pos = body_start(src)
        if not pos:
            return None
        body = "AS\nBEGIN\n  EXIT;\nEND" if kind == "procedure" else "AS\nBEGIN\n  RETURN NULL;\nEND"
        return src[:pos].rstrip() + "\n" + body

    def _pg_code_deps(self, table, schema, names) -> list:
        d = self.d
        sch = schema or d.default_schema()
        out, seen = [], set()
        sql_cols = ("SELECT DISTINCT vn.nspname, v.relname, v.relkind FROM pg_depend dp JOIN pg_rewrite r ON r.oid = dp.objid "
                    "JOIN pg_class v ON v.oid = r.ev_class JOIN pg_namespace vn ON vn.oid = v.relnamespace "
                    "JOIN pg_class t ON t.oid = dp.refobjid JOIN pg_namespace tn ON tn.oid = t.relnamespace "
                    "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = dp.refobjsubid "
                    "WHERE tn.nspname = ? AND t.relname = ? AND v.oid <> t.oid AND dp.classid = 'pg_rewrite'::regclass "
                    "AND a.attname IN (" + ", ".join("?" for _ in names) + ")")
        sql_any = ("SELECT DISTINCT vn.nspname, v.relname, v.relkind FROM pg_depend dp JOIN pg_rewrite r ON r.oid = dp.objid "
                   "JOIN pg_class v ON v.oid = r.ev_class JOIN pg_namespace vn ON vn.oid = v.relnamespace "
                   "JOIN pg_class t ON t.oid = dp.refobjid JOIN pg_namespace tn ON tn.oid = t.relnamespace "
                   "WHERE tn.nspname = ? AND t.relname = ? AND v.oid <> t.oid AND dp.classid = 'pg_rewrite'::regclass")

        def walk(rows, level):
            for vs, vn, kind in rows:
                if (vs, vn) in seen:
                    continue
                seen.add((vs, vn))
                otype = M.MVIEW if kind == "m" else M.VIEW
                src = self._src(M.DbObject(vn, otype, vs))
                drop = f"DROP {'MATERIALIZED VIEW' if kind == 'm' else 'VIEW'} {d.qname(vn, vs)}"
                out.append(Dep("view", vn, vn, drop=[drop], create=[src], level=level, source=src))
                try:
                    more = d.query(sql_any, (vs, vn))
                finally:
                    self._end_read()
                walk(more, level + 1)
        try:
            first = d.query(sql_cols, (sch, table, *names))
        finally:
            self._end_read()
        walk(first, 0)
        return out

    def _text_code_deps(self, table, schema, names) -> list:
        """MySQL, MS SQL, Oracle, SQLite: views, triggers and routines whose source names the table and a column"""
        d = self.d
        out = []
        for otype, kind in ((M.VIEW, "view"), (M.TRIGGER, "trigger"), (M.PROCEDURE, "procedure"), (M.FUNCTION, "function")):
            if otype not in d.object_types:
                continue
            try:
                objs = d.list_objects(otype, schema)[:300]
            except Exception:      # noqa: BLE001
                continue
            finally:
                self._end_read()
            for o in objs:
                if kind == "trigger" and o.parent and o.parent.upper() != table.upper():
                    continue
                src = self._src(o)
                if not src or not mentions(src, table) or not any(mentions(src, n) for n in names):
                    continue
                drop = d.drop_sql(o)
                create = [self._recreate_source(src, kind)]
                out.append(Dep(kind, o.name, table if kind == "trigger" else o.name, drop=drop, create=create, source=src))
        return out

    def _recreate_source(self, src: str, kind: str) -> str:
        if kind == "view" and self.dialect == "mysql":
            return re.sub(r"^\s*CREATE\s+(?:ALGORITHM\s*=\s*\w+\s+)?(?:DEFINER\s*=\s*\S+\s+)?(?:SQL\s+SECURITY\s+\w+\s+)?VIEW",
                          "CREATE OR REPLACE VIEW", src, flags=re.I)
        return src

    # ------------------------------------------------------------------ data checks
    def resolve_type(self, t: str) -> TypeInfo:
        ti = type_info(t)
        if ti.fam == "other" and hasattr(self.d, "domain_base_type"):
            try:
                base = self.d.domain_base_type(t, self.schema)
            except Exception:      # noqa: BLE001
                base = None
            finally:
                self._end_read()
            if base:
                b = type_info(base)
                b.raw = t
                return b
        return ti

    def count_where(self, table, schema, cond) -> Optional[int]:
        try:
            return int(self.scalar(f"SELECT COUNT(*) FROM {self.d.qname(table, schema)} WHERE {cond}") or 0)
        except Exception:          # noqa: BLE001
            try:
                self.d.rollback()
            except Exception:      # noqa: BLE001
                pass
            return None

    def sample(self, table, schema, col, cond):
        sel = f"SELECT {self.key_select(table, schema, [self.q(col)])} FROM {self.d.qname(table, schema)} WHERE {cond}"
        try:
            cols, rows = self.rows(sel, 5)
            return {"columns": cols, "rows": [[None if v is None else str(v)[:80] for v in r] for r in rows]}, sel
        except Exception:          # noqa: BLE001
            try:
                self.d.rollback()
            except Exception:      # noqa: BLE001
                pass
            return None, sel

    def check_job(self, job: Job) -> None:
        """data checks of a type change; the chosen fixes go into job.fix"""
        d = self.d
        c = self.q(job.old.name)
        tc = type_change(job.told, job.tnew)
        lab = job.label
        new_nullable = job.old.nullable
        len_fn = LEN_FN.get(self.dialect, "CHAR_LENGTH")
        for kind, arg in tc["checks"]:
            iid = f"{lab}:{kind}"
            if kind == "len":
                expr = c if job.told.fam in ("char", "text") else text_of(d, c)
                cond = f"{c} IS NOT NULL AND {len_fn}({expr}) > {arg}"
                n = self.count_where(job.table, job.schema, cond)
                if n is None or n == 0:
                    if n is None:
                        self.issue(iid, "warning", lab, f"The lengths of the values could not be checked.")
                    continue
                smp, sel = self.sample(job.table, job.schema, job.old.name, cond)
                it = self.issue(iid, "error", lab, f"{n} value{'s are' if n != 1 else ' is'} longer than {arg} characters.",
                                count=n, sample=smp, show_sql=sel, default="stop",
                                actions=[["stop", "Stop – I will correct the data first"], ["truncate", f"Cut them to {arg} characters"]])
                job.fix["len"] = (it["action"], arg, cond)
            elif kind == "range":
                if job.told.fam in ("char", "text"):
                    cf = job.fix.get("convert")
                    if cf is None or cf[0] == "stop":
                        continue          # the texts that are no numbers are reported already (or can not be tested)
                    num = f"CAST(TRIM({c}) AS DOUBLE PRECISION)" if self.dialect != "mysql" else f"CAST(TRIM({c}) AS DOUBLE)"
                    if self.dialect == "mssql":
                        num = f"TRY_CAST({c} AS FLOAT)"
                    bad = cf[2]
                    cond = f"{c} IS NOT NULL" + (f" AND NOT {bad}" if bad else "") + f" AND ABS({num}) >= 1E{arg}"
                else:
                    cond = f"{c} IS NOT NULL AND ABS({c}) >= 1E{arg}"
                n = self.count_where(job.table, job.schema, cond)
                if not n:
                    continue
                smp, sel = self.sample(job.table, job.schema, job.old.name, cond)
                acts = [["stop", "Stop – I will correct the data first"]]
                if new_nullable:
                    acts.append(["null", "Set these values to NULL"])
                it = self.issue(iid, "error", lab, f"{n} value{'s are' if n != 1 else ' is'} too large for {job.new_type} "
                                f"(at most {arg} digit{'s' if arg != 1 else ''} before the decimal point).",
                                count=n, sample=smp, show_sql=sel, default="stop", actions=acts)
                job.fix["range"] = (it["action"], arg, cond)
            elif kind == "convert":
                integer = job.tnew.fam == "int"
                bad = (not_number_sql(d, c, integer) if arg in ("int", "exact", "float")
                       else not_date_sql(d, c, arg) if arg in ("date", "ts") else None)
                if bad is None:
                    self.issue(iid, "info", lab, f"Whether every value can be converted to {job.new_type} can not be checked "
                               f"in advance in this database; if a value can not be converted, the change stops.")
                    continue
                cond = f"{c} IS NOT NULL AND ({bad})"
                n = self.count_where(job.table, job.schema, cond)
                if n is None:
                    self.issue(iid, "warning", lab, "The values could not be checked for the conversion.")
                    continue
                if n == 0:
                    job.fix["convert"] = (None, None, None)
                    continue
                smp, sel = self.sample(job.table, job.schema, job.old.name, cond)
                acts = [["stop", "Stop – I will correct the data first"]]
                if new_nullable:
                    acts.append(["null", "Set these values to NULL"])
                it = self.issue(iid, "error", lab, f"{n} value{'s' if n != 1 else ''} can not be converted to {job.new_type}.",
                                count=n, sample=smp, show_sql=sel, default="stop", actions=acts)
                job.fix["convert"] = (it["action"], None, f"({bad})")
            elif kind == "unknown":
                self.issue(iid, "info", lab, f"{job.told.raw} → {job.new_type}: the conversion can not be checked in advance; "
                           f"if a value can not be converted, the change stops.")
        for note in tc["notes"]:
            self.issue(f"{lab}:note:{note}", "info", lab, f"{job.told.raw} → {job.new_type}: {note}.")

    def conv_expr(self, job: Job, src: Optional[str] = None) -> str:
        """expression that gives the new value of the column (with the chosen fixes)"""
        d = self.d
        c = src or self.q(job.old.name)
        e = c
        lf = job.fix.get("len")
        if lf and lf[0] == "truncate":
            e = substr_sql(d, e if job.told.fam in ("char", "text") else text_of(d, e), lf[1])
        e = cast_sql(d, e, job.new_type, job.told, job.tnew)
        bad_conds = []
        for k in ("convert", "range"):
            f = job.fix.get(k)
            if f and f[0] == "null":
                cond = replace_column_ref(f[2], self.q(job.old.name), c) if src else f[2]
                bad_conds.append(cond)
        if bad_conds:
            e = f"CASE WHEN {' OR '.join('(' + b + ')' for b in bad_conds)} THEN NULL ELSE {e} END"
        fill = job.fix.get("fill")
        if fill:
            e = f"COALESCE({e}, {fill})"
        return e

    def job_blocked(self, job) -> bool:
        return any(v and v[0] == "stop" for v in job.fix.values() if isinstance(v, tuple))

    # ------------------------------------------------------------------ the plan
    FB_DIRECT_FAMS = {("char", "char"), ("int", "int"), ("exact", "exact"), ("int", "exact")}

    def _fb_recollate(self, old, new) -> bool:
        """Firebird: a new character set or collation of a text column – ALTER COLUMN … TYPE does not accept COLLATE
        (and changes no collation), so the column is replaced like for a type change that is not possible in place"""
        if self.dialect != "firebird" or not getattr(self.d, "TEXT_TYPE_RE", None) or not self.d.TEXT_TYPE_RE.match(new.type or ""):
            return False
        return (old.collation or "") != (new.collation or "") or (old.charset or "") != (new.charset or "")

    def fb_direct_ok(self, job: Job) -> bool:
        """Firebird can change the type in place (only widening; not CHAR → number, not a smaller scale)"""
        o, n = job.told, job.tnew
        if getattr(job, "recollate", False):
            return False
        if (o.fam, n.fam) not in self.FB_DIRECT_FAMS or job.fix:
            return False
        if not type_change(o, n)["widen"]:
            return False
        if o.fam == "char":
            same_cs = (re.search(r"CHARACTER SET\s+(\w+)", o.suffix, re.I) or [None, None])[1] == \
                      (re.search(r"CHARACTER SET\s+(\w+)", n.suffix, re.I) or [None, None])[1]
            return (n.length or 0) >= (o.length or 0) and same_cs
        if n.fam == "exact":
            return (n.scale or 0) == (o.scale or 0) and (n.prec or 18) >= (o.prec or (INT_DIGITS.get(o.size or 4)))
        return (n.size or 4) >= (o.size or 4)

    def literal_for(self, value, ti: TypeInfo) -> str:
        v = str(value).strip()
        if re.fullmatch(r"'(?:[^']|'')*'", v) or re.fullmatch(r"[-+]?\d+(\.\d+)?", v) or \
                re.fullmatch(r"(?i)CURRENT_\w+|NULL|TRUE|FALSE|NOW\(\)|[A-Z_]+\(.*\)", v):
            return v
        return sql_literal(v, ti.fam)

    def plan(self) -> dict:
        d, ch = self.d, self.ch
        t, sch = self.table, self.schema
        online = self.opts.get("online", True)
        batch = max(100, int(self.opts.get("batch") or 10000))
        backup = self.opts.get("backup")
        cols_now = {c.name.upper(): c for c in self.columns(t, sch)}
        jobs: list = []
        rest_cols = []
        renames = []                     # (table, old, new)
        fills = []                       # (table, schema, column name, literal) – UPDATE … WHERE col IS NULL
        post = []                        # statements after the structure change (add NOT NULL columns)
        drops = []
        self.related = self.opts.get("related", True)

        # ---- columns
        for c in ch.get("columns") or []:
            op, old, new = c["op"], c.get("old"), c.get("new")
            if op == "alter" and old and new and not old.computed and not new.computed and \
                    (not same_type(old.type, new.type) or self._fb_recollate(old, new)):
                cur = cols_now.get(old.name.upper(), old)
                job = Job(t, sch, cur.copy(), new.type, self.resolve_type(cur.type), self.resolve_type(new.type))
                job.new_col = new
                job.recollate = self._fb_recollate(old, new)
                jobs.append(job)
                o2 = old.copy()
                o2.type = new.type
                if job.recollate:           # the new column is created with them – nothing left for ALTER
                    o2.charset, o2.collation = new.charset, new.collation
                rest_cols.append({"op": "alter", "old": o2, "new": new})
            elif op == "add" and new and not new.nullable and new.default in (None, "") and not new.computed and not new.autoinc:
                rows = self.count_where(t, sch, "1 = 1")
                if rows:
                    iid = f"{t}.{new.name}:add_not_null"
                    it = self.issue(iid, "error", f"{t}.{new.name}", f"The new column is NOT NULL without a default value, "
                                    f"but the table has {rows} row{'s' if rows != 1 else ''}.", count=rows, default="fill",
                                    actions=[["fill", "Fill the existing rows with:"], ["stop", "Stop"]], value_needed=True)
                    if it["action"] == "fill" and str(it["value"] or "").strip():
                        n2 = new.copy()
                        n2.nullable = True
                        rest_cols.append({"op": "add", "old": None, "new": n2})
                        self._add_final = getattr(self, "_add_final", {})
                        self._add_final[new.name.upper()] = new
                        fills.append((t, sch, new.name, self.literal_for(it["value"], self.resolve_type(new.type))))
                        if self.dialect != "sqlite":      # SQLite: the rebuilt table gets the column as NOT NULL
                            post += d.alter_column_sql(t, sch, n2, new)
                        continue
                    it["blocking"] = True
                rest_cols.append(c)
            else:
                rest_cols.append(c)
            if op == "alter" and old and new and old.name != new.name:
                renames.append((t, old.name, new.name))
            if op == "drop" and old:
                drops.append(old.name)
            # NOT NULL with NULLs present
            if op == "alter" and old and new and old.nullable and not new.nullable and not new.computed:
                n = self.count_where(t, sch, f"{self.q(old.name)} IS NULL")
                if n:
                    iid = f"{t}.{new.name}:nulls"
                    smp, sel = self.sample(t, sch, old.name, f"{self.q(old.name)} IS NULL")
                    it = self.issue(iid, "error", f"{t}.{new.name}", f"{n} row{'s have' if n != 1 else ' has'} no value (NULL), "
                                    f"the column can not become NOT NULL.", count=n, sample=smp, show_sql=sel,
                                    default="fill" if new.default else "stop", value=new.default or "", value_needed=True,
                                    actions=[["stop", "Stop – I will fill them first"], ["fill", "Fill the empty values with:"]])
                    if it["action"] == "fill" and str(it["value"] or "").strip():
                        lit = self.literal_for(it["value"], self.resolve_type(new.type))
                        job = next((j for j in jobs if j.old.name.upper() == old.name.upper() and j.table == t), None)
                        if job:
                            job.fix["fill"] = lit
                        else:
                            fills.append((t, sch, old.name, lit))
                    else:
                        it["blocking"] = True

        # ---- columns of other tables whose foreign keys must keep the same type
        for job in list(jobs):
            for r in self.meta(t, sch)["fks_in"]:
                for fc, rc in zip(r["columns"], r["ref_columns"]):
                    if rc.upper() != job.old.name.upper():
                        continue
                    pc = self.col(r["table"], fc, r.get("schema"))
                    if not pc or same_type(pc.type, job.new_type):
                        continue
                    must = self.dialect in ("firebird", "mysql")
                    iid = f"{r['table']}.{fc}:follow"
                    if must:
                        self.issue(iid, "info", f"{r['table']}.{fc}", f"Foreign key {r['name']} references {job.label}: "
                                   f"{self.d.display} needs the same type on both sides, so {r['table']}.{fc} also becomes {job.new_type}.")
                        follow = True
                    else:
                        it = self.issue(iid, "info", f"{r['table']}.{fc}", f"Foreign key {r['name']} references {job.label} "
                                        f"({pc.type}).", default="follow" if self.related else "keep",
                                        actions=[["follow", f"Change {r['table']}.{fc} to {job.new_type} too"], ["keep", "Keep its type"]])
                        follow = it["action"] == "follow"
                    if follow:
                        pj = Job(r["table"], r.get("schema"), pc.copy(), job.new_type, self.resolve_type(pc.type),
                                 self.resolve_type(job.new_type), partner_of=job.label)
                        pj.new_col = None
                        jobs.append(pj)
            if self.dialect in ("firebird", "mysql") and job.partner_of is None:
                for fk in self.meta(t, sch)["fks_out"]:
                    for fc, rc in zip(fk.columns, fk.ref_columns):
                        if fc.upper() != job.old.name.upper():
                            continue
                        rcol = self.col(fk.ref_table, rc, fk.ref_schema)
                        if rcol and not same_type(rcol.type, job.new_type):
                            it = self.issue(f"{job.label}:fk_out", "error", job.label,
                                            f"Foreign key {fk.name} references {fk.ref_table}.{rc} ({rcol.type}); in "
                                            f"{self.d.display} both sides need the same type. Change {fk.ref_table}.{rc} "
                                            f"instead – its foreign keys follow automatically.", default="stop",
                                            actions=[["stop", "Stop"]])
                            it["blocking"] = True

        for job in jobs:
            self.check_job(job)

        # ---- dropped columns: what depends on them
        drop_dependents = self.opts.get("drop_dependents", False)
        drop_deps = []
        if drops:
            for dep in self.deps_for(t, sch, drops):
                if dep.kind in ("index", "fk_out", "unique", "pk", "default"):
                    if dep.kind in ("pk", "unique") or len(dep.columns) > 1:
                        self.issue(f"drop:{dep.kind}:{dep.name}", "warning", None,
                                   f"The {KIND_LABEL[dep.kind]} {dep.name} ({', '.join(dep.columns)}) is dropped with the column.")
                    dep.create = []
                    drop_deps.append(dep)
                elif dep.kind == "check":
                    self.issue(f"drop:check:{dep.name}", "warning", None, f"CHECK constraint {dep.name} uses the column and is dropped.")
                    dep.create = []
                    drop_deps.append(dep)
                else:
                    can = dep.kind in ("view", "trigger", "computed", "fk_in")
                    it = self.issue(f"drop:{dep.kind}:{dep.name}", "error", None,
                                    f"The {KIND_LABEL[dep.kind]} {dep.name}{' of table ' + dep.table if dep.kind == 'fk_in' else ''} "
                                    f"uses the dropped column." + ("" if can else " Change it first."),
                                    default="drop" if drop_dependents and can else "stop",
                                    actions=[["stop", "Stop – I will change it first"]] + ([["drop", f"Drop the {KIND_LABEL[dep.kind]} too"]] if can else []))
                    if it["action"] == "drop" and can:
                        dep.create = []
                        dep.stub = []
                        if not dep.drop:
                            dep.drop = self.d.drop_sql(M.DbObject(dep.name, M.VIEW if dep.kind == "view" else M.TRIGGER))
                        drop_deps.append(dep)
                    else:
                        it["blocking"] = True

        fk_steps = self._fk_data_checks(cols_now)

        rest = dict(ch)
        rest["columns"] = rest_cols
        if rest.get("pk") is not None:
            # the same key with a renamed column is no key change (the rename keeps it)
            ren = {o.upper(): n for _tb, o, n in renames}
            now = [ren.get(c.upper(), c).upper() for c in self.pk_cols(t, sch)]
            if now and now == [c.upper() for c in rest["pk"]]:
                rest["pk"] = None
        blocked = any(i.get("blocking") or (i["level"] == "error" and i["action"] == "stop") for i in self.issues)

        if self.dialect == "sqlite":
            self._plan_sqlite(jobs, rest, fills, post, renames, drops, drop_deps, backup)
        else:
            self._plan_server(jobs, rest, fills, post, renames, drops, drop_deps, online, batch, backup)

        # the corrections / checks of existing values for new foreign keys come first (on the columns as they are now)
        pre = []
        for title, sql, kind, why in fk_steps:
            self._n += 1
            pre.append(Step(f"s{self._n}", "check" if kind == "expect_zero" else "prepare", title, sql, kind, why))
        self.steps = pre + self.steps
        mode = "migration" if (jobs or fills or drop_deps or post or self._needs_migration) else "direct"
        return {"mode": mode, "blocked": blocked, "issues": self.issues, "steps": [s.asdict() for s in self.steps],
                "dialect": self.dialect, "table": t, "online": online, "batch": batch,
                "backup": self._backup_name, "cleanup": self._cleanup,
                "notes": self._notes, "touched": self.touched(jobs, ch.get("columns") or [], drop_deps)}

    def _fk_data_checks(self, cols_now) -> list:
        """new foreign keys: do the existing values have a match in the referenced table? The user decides whether the
        script checks them, deletes the rows without a match or sets their columns to NULL (only nullable columns).
        Returns steps (title, sql, kind, why) that run before the structure change."""
        t, sch = self.table, self.schema
        new_name = {}                    # final name → name now (renames in the same change)
        final_nullable = {k: c.nullable for k, c in cols_now.items()}
        for c in self.ch.get("columns") or []:
            old, new = c.get("old"), c.get("new")
            if c["op"] == "alter" and old and new:
                new_name[new.name.upper()] = old.name
                final_nullable[new.name.upper()] = new.nullable
            elif c["op"] == "add" and new:
                final_nullable[new.name.upper()] = new.nullable
        old_fks = {f.name.upper(): f for f in (self.meta(t, sch).get("fks_out") or [])}
        steps = []
        for fk in self.ch.get("add_fks") or []:
            cols = list(fk.get("columns") or []) if isinstance(fk, dict) else list(fk.columns)
            ref_cols = list(fk.get("ref_columns") or []) if isinstance(fk, dict) else list(fk.ref_columns)
            ref_table = fk.get("ref_table") if isinstance(fk, dict) else fk.ref_table
            ref_schema = (fk.get("ref_schema") if isinstance(fk, dict) else fk.ref_schema) or sch
            name = (fk.get("name") if isinstance(fk, dict) else fk.name) or "new foreign key"
            if not cols or not ref_table or len(cols) != len(ref_cols):
                continue
            old = old_fks.get(name.upper())
            if old and [c.upper() for c in old.columns] == [c.upper() for c in cols] and old.ref_table.upper() == ref_table.upper() \
                    and [c.upper() for c in old.ref_columns] == [c.upper() for c in ref_cols]:
                continue                 # the same key recreated (e.g. new ON DELETE rule): the data is checked already
            now = [new_name.get(c.upper(), c) for c in cols]
            if any(c.upper() not in cols_now for c in now):
                continue                 # a column added in this change: it has no values yet
            qt = self.qt()
            rq = self.d.qname(ref_table, ref_schema)
            match = " AND ".join(f"R_.{self.q(rc)} = {qt}.{self.q(c)}" for c, rc in zip(now, ref_cols))
            cond = " AND ".join(f"{qt}.{self.q(c)} IS NOT NULL" for c in now) + f" AND NOT EXISTS (SELECT 1 FROM {rq} R_ WHERE {match})"
            n = self.count_where(t, sch, cond)
            nullable = all(final_nullable.get(c.upper(), True) for c in cols)
            label = f"{', '.join(cols)} → {ref_table}"
            iid = f"fk:{name}:data"
            null_act = [["null", f"Set {', '.join(cols)} to NULL in the rows without a match"]] if nullable else []
            if n:
                sel = f"SELECT {self.key_select(t, sch, [self.q(c) for c in now])} FROM {qt} WHERE {cond}"
                try:
                    cs, rs = self.rows(sel, 5)
                    smp = {"columns": cs, "rows": [[None if v is None else str(v)[:80] for v in r] for r in rs]}
                except Exception:      # noqa: BLE001
                    T_rollback(self.d)
                    smp = None
                it = self.issue(iid, "error", f"Foreign key {name}",
                                f"{n} row{'s' if n != 1 else ''} of {t} {'have' if n != 1 else 'has'} a value in {', '.join(cols)} that "
                                f"{ref_table} does not have ({label}) – the foreign key can not be added while they exist."
                                + ("" if nullable else " The columns are NOT NULL, so they can not be set to NULL."),
                                count=n, sample=smp, show_sql=sel, default="stop",
                                actions=[["delete", f"Delete these {n} row{'s' if n != 1 else ''}"]] + null_act +
                                        [["stop", "Stop – I will correct the data first"]])
                if it["action"] == "stop" or (it["action"] == "null" and not nullable):
                    it["blocking"] = True
                    continue
            else:
                it = self.issue(iid, "warning", f"Foreign key {name}",
                                f"Every existing value of {label} has a match now" + ("" if n is not None else " (could not be checked)") +
                                ". Should the script check the existing values once more before it adds the key (other users may "
                                "change data meanwhile)?", default="check",
                                actions=[["check", "Check: the process stops if a row has no match"],
                                         ["delete", "Delete the rows without a match"]] + null_act +
                                        [["none", "No check – the database itself refuses the key if a value has no match"]])
            act = it["action"]
            if act == "check":
                steps.append((f"Check the values of {label}", [f"SELECT COUNT(*) FROM {qt} WHERE {cond}"], "expect_zero",
                              f"Every value of {', '.join(cols)} must exist in {ref_table}."))
            elif act == "delete":
                steps.append((f"Delete the rows of {t} without a match in {ref_table}", [f"DELETE FROM {qt} WHERE {cond}"], "sql",
                              f"Rows whose {', '.join(cols)} does not exist in {ref_table}."))
            elif act == "null" and nullable:
                sets = ", ".join(f"{self.q(c)} = NULL" for c in now)
                steps.append((f"Set {', '.join(cols)} to NULL where {ref_table} has no match", [f"UPDATE {qt} SET {sets} WHERE {cond}"], "sql",
                              f"The rows stay; only the values without a match in {ref_table} are cleared."))
        return steps

    _used_deps: dict = {}

    def touched(self, jobs, cols, drop_deps) -> list:
        """other tables and views whose structure view changes with this change: tables linked by a foreign key
        (and columns that follow a key), views on the changed columns, objects dropped and recreated"""
        t, sch = self.table, self.schema
        out: dict = {}

        def add(name, typ, schema=None):
            if name and not (typ == "table" and name.upper() == t.upper() and (schema or None) == (sch or None)):
                out.setdefault((typ, name.upper(), schema or None), {"name": name, "type": typ, "schema": schema or None})
        try:
            m = self.meta(t, sch)
            for r in m["fks_in"]:
                add(r["table"], "table", r.get("schema"))
            for fk in m["fks_out"]:
                add(fk.ref_table, "table", getattr(fk, "ref_schema", None))
            for fk in self.ch.get("add_fks") or []:
                add(fk.ref_table, "table", fk.ref_schema)
            for j in jobs:
                add(j.table, "table", j.schema)
            for dep in list(self._used_deps.values()) + list(drop_deps):
                if dep.kind in ("fk_in", "fk_out") and dep.table:
                    add(dep.table, "table")
                elif dep.kind == "view":
                    add(dep.name, "view")
            names = [c["old"].name for c in cols if c["op"] in ("alter", "drop") and c.get("old")]
            if names:
                for dep in self.code_deps(t, sch, names):
                    if dep.kind == "view":
                        add(dep.name, "view")
        except Exception:      # noqa: BLE001 – only a hint for the user interface
            try:
                self.d.rollback()
            except Exception:  # noqa: BLE001
                pass
        return list(out.values())

    _needs_migration = False
    _backup_name = None
    _cleanup: list = []
    _notes: list = []

    # ------------------------------------------------------------------ server databases
    def _deps_needed(self, jobs, replace, renames) -> dict:
        deps: dict = {}

        def add(lst):
            for dep in lst:
                deps.setdefault(dep.key, dep)
        groups: dict = {}
        for j in jobs:
            groups.setdefault((j.table, j.schema), []).append(j)
        for (tb, sc), js in groups.items():
            names = [j.old.name for j in js]
            fam_change = any(j.told.fam != j.tnew.fam for j in js) or any(j.partner_of for j in jobs)
            if self.dialect == "firebird":
                rep = [j.old.name for j in js if j in replace]
                dirn = [j.old.name for j in js if j not in replace]
                if rep:
                    add(self.deps_for(tb, sc, rep))
                if dirn:
                    add(self.deps_for(tb, sc, dirn, {"pk", "unique", "fk_in", "fk_out"}))
            elif self.dialect == "postgres":
                add(self.deps_for(tb, sc, names, {"view", "computed"} | ({"fk_in", "fk_out"} if fam_change else set())))
            elif self.dialect == "mysql":
                add(self.deps_for(tb, sc, names, {"fk_in", "fk_out"}))
            elif self.dialect == "mssql":
                lst = self.deps_for(tb, sc, names, {"pk", "unique", "index", "check", "computed", "fk_in", "fk_out", "view"})
                add([x for x in lst if x.kind != "view" or re.search(r"SCHEMABINDING", x.source, re.I)])
                for j in js:
                    if j.old.default not in (None, "") and hasattr(self.d, "_drop_default"):
                        add([Dep("default", f"DF_{j.old.name}", tb, drop=self.d._drop_default(tb, sc, j.old.name),
                                 create=[f"ALTER TABLE {self.d.qname(tb, sc)} ADD DEFAULT {j.old.default} FOR {self.q(j.old.name)}"],
                                 columns=[j.old.name])])
            elif fam_change:
                add(self.deps_for(tb, sc, names, {"fk_in", "fk_out"}))
        kinds = {"firebird": {"view", "trigger", "procedure", "function", "computed", "check"},
                 "mysql": {"view", "trigger"}}.get(self.dialect)
        if renames and kinds:
            for tb, old, _new in renames:
                add(self.deps_for(tb, self.schema, [old], kinds))
        return deps

    def _renamed(self, dep: Dep, sql: str, renames) -> str:
        """the source of a dependent object with renamed columns"""
        for tb, old, new in renames:
            if dep.kind in ("view", "trigger", "procedure", "function"):
                if dep.kind == "view":
                    m = re.search(r"\bAS\b", sql, re.I)
                    start = m.end() if m else 0
                else:
                    start = body_start(sql)
                sql = rename_ident(sql, old, self.q(new), start)
            elif dep.table.upper() == tb.upper() or dep.kind == "fk_in":
                if dep.kind == "fk_in":
                    m = re.search(r"\bREFERENCES\b", sql, re.I)
                    if m:
                        sql = sql[:m.end()] + rename_ident(sql[m.end():], old, self.q(new))
                else:
                    sql = rename_ident(sql, old, self.q(new))
        return sql

    def _backup_step(self, jobs, drops, fills):
        lossy = drops or any(j.fix.get(k, (None,))[0] in ("truncate", "null") for j in jobs for k in ("len", "range", "convert"))
        want = self.opts.get("backup")
        if want is None:
            want = bool(lossy)
        if not want:
            return
        t, sch, d = self.table, self.schema, self.d
        pk = self.pk_cols(t, sch)
        names = list(dict.fromkeys(pk + [j.old.name for j in jobs if j.table == t] + list(drops) + [f[2] for f in fills if f[0] == t]))
        if not names:
            return
        cols = []
        for n in names:
            c = self.col(t, n, sch)
            if c:
                c2 = Column(c.name, c.type, True, None, charset=c.charset, collation=c.collation)
                cols.append(c2)
        maxlen = 31 if self.dialect == "firebird" else 60
        suffix = f"_BAK_{self.when}"
        name = (t[:maxlen - len(suffix)] + suffix).upper() if self.dialect == "firebird" else (t[:maxlen - len(suffix)] + suffix.lower())
        try:
            taken = {o.name.upper() for o in d.list_objects(M.TABLE, sch)}
        except Exception:          # noqa: BLE001
            taken = set()
        finally:
            self._end_read()
        if name.upper() in taken:
            base = name[:maxlen - 2]
            k = 2
            while f"{base}_{k}".upper() in taken:
                k += 1
            name = f"{base}_{k}"
        self._backup_name = name
        sel = ", ".join(self.q(c.name) for c in cols)
        if self.dialect == "firebird":
            made = d.create_table_sql(name, sch, cols)
            sql = (list(made) if isinstance(made, list) else [made]) + [f"INSERT INTO {d.qname(name, sch)} ({sel}) SELECT {sel} FROM {self.qt()}"]
        elif self.dialect == "mssql":
            sql = [f"SELECT {sel} INTO {d.qname(name, sch)} FROM {self.qt()}"]
        else:
            sql = [f"CREATE TABLE {d.qname(name, sch)} AS SELECT {sel} FROM {self.qt()}"]
        self.step("prepare", f"Backup of the affected columns into {name}", sql,
                  why="The current values (with the primary key) stay in this table – delete it when you no longer need it.")

    def _plan_server(self, jobs, rest, fills, post, renames, drops, drop_deps, online, batch, backup):
        d, t, sch = self.d, self.table, self.schema
        fb, pg = self.dialect == "firebird", self.dialect == "postgres"
        self._notes, self._cleanup = [], []
        replace = [j for j in jobs if fb and not self.fb_direct_ok(j)]
        direct = [j for j in jobs if j not in replace]
        deps = self._deps_needed(jobs, replace, renames)
        for dep in drop_deps:
            deps[dep.key] = dep
        self._used_deps = deps
        self._needs_migration = bool(deps)
        for dep in deps.values():
            if dep.kind == "function" and not dep.stub and fb:
                self.issue(f"dep:{dep.name}", "warning", None, f"Function {dep.name} could not be replaced temporarily.")
        # final column names (a column renamed together with a new type is swapped straight to the new name)
        rest_cols = list(rest.get("columns") or [])
        for j in replace:
            nc = getattr(j, "new_col", None)
            j.final = nc.name if nc is not None and j.table == t else j.old.name
            if j.final != j.old.name:
                for e in rest_cols:
                    if e["op"] == "alter" and e["old"].name == j.old.name:
                        e["old"] = e["old"].copy()
                        e["old"].name = j.final
        rest = dict(rest, columns=rest_cols)
        try:
            rest_sql = d.structure_sql(t, sch, rest) if self._has_changes(rest) else []
        except NotImplementedError as e:
            self.issue("rest", "error", None, str(e))
            for i in self.issues:
                if i["id"] == "rest":
                    i["blocking"] = True
            rest_sql = []

        self._backup_step(jobs, drops, fills)

        # ---- Firebird: the columns that can not be changed in place are replaced
        tmp_by_table: dict = {}
        for j in replace:
            names = {c.name.upper() for c in self.columns(j.table, j.schema)}
            base = j.old.name[:27]
            tmp = base + "_NEW" if base.upper() == base else base + "_new"
            k = 1
            while tmp.upper() in names:
                tmp = f"{base[:25]}_NEW{k}"
                k += 1
            j.tmp = tmp
            tmp_by_table.setdefault((j.table, j.schema), []).append(j)
        if replace:
            add_sql = []
            for j in replace:
                nc = getattr(j, "new_col", None)
                c = Column(j.tmp, j.new_type, True, None, charset=(nc.charset if nc is not None else j.old.charset),
                           collation=(nc.collation if nc is not None else j.old.collation))
                add_sql += d.add_column_sql(j.table, j.schema, c)
            self.step("prepare", "Add the new columns", add_sql,
                      why="The new column gets the new type; the old column stays in use until the switch.")
            if online:
                trig = []
                for (tb, sc), js in tmp_by_table.items():
                    name = f"{tb[:20]}_MIGR".upper()
                    body = "\n".join(f"  NEW.{self.q(j.tmp)} = {self.conv_expr(j, 'NEW.' + self.q(j.old.name))};" for j in js)
                    trig.append(f"CREATE TRIGGER {self.q(name)} FOR {d.qname(tb, sc)} ACTIVE BEFORE INSERT OR UPDATE POSITION 32767\n"
                                f"AS\nBEGIN\n{body}\nEND")
                    tmp_by_table[(tb, sc)] = (js, name)
                    self._cleanup.append(f"DROP TRIGGER {self.q(name)}")
                self.step("prepare", "Keep the new columns in sync while others work", trig,
                          why="Rows inserted or changed by other users during the copy get the new value at once.")
            else:
                for k in list(tmp_by_table):
                    tmp_by_table[k] = (tmp_by_table[k], None)
            self._cleanup += [f"ALTER TABLE {d.qname(j.table, j.schema)} DROP {self.q(j.tmp)}" for j in replace]
            for j in replace:
                conv = self.conv_expr(j)
                cond = f"{self.q(j.tmp)} IS NULL AND {conv} IS NOT NULL"
                if online:
                    self.step("copy", f"Copy {j.label} in batches of {batch} rows",
                              [f"UPDATE {d.qname(j.table, j.schema)} SET {self.q(j.tmp)} = {conv} WHERE {cond} ROWS {batch}"],
                              kind="repeat", why="Repeated until no row is left; every batch is committed, so the table is never locked for long.")
                else:
                    self.step("copy", f"Copy {j.label}", [f"UPDATE {d.qname(j.table, j.schema)} SET {self.q(j.tmp)} = {conv}"])
                self.step("verify", f"Check the copy of {j.label}",
                          [f"SELECT COUNT(*) FROM {d.qname(j.table, j.schema)} WHERE {self.q(j.tmp)} IS DISTINCT FROM {conv}"],
                          kind="expect_zero", why="Every row must have the converted value in the new column.")
            upd = self._update_triggers(tmp_by_table)
            if upd:
                self.issue("update_triggers", "warning", None, "The copy changes every row: these UPDATE triggers run for each "
                           f"row: {', '.join(upd)}. Check that they do not change other data.")

        # ---- data corrections before an ALTER in place (not needed where the conversion does it)
        fix_sql = []
        for j in direct:
            if pg:
                continue
            c = self.q(j.old.name)
            lf = j.fix.get("len")
            if lf and lf[0] == "truncate":
                fix_sql.append(f"UPDATE {d.qname(j.table, j.schema)} SET {c} = "
                               f"{substr_sql(d, c if j.told.fam in ('char', 'text') else text_of(d, c), lf[1])} WHERE {lf[2]}")
            for k in ("convert", "range"):
                f = j.fix.get(k)
                if f and f[0] == "null":
                    fix_sql.append(f"UPDATE {d.qname(j.table, j.schema)} SET {c} = NULL WHERE {f[2] if k == 'convert' else f[2]}")
            if j.fix.get("fill") and not pg:
                fix_sql.append(f"UPDATE {d.qname(j.table, j.schema)} SET {c} = {j.fix['fill']} WHERE {c} IS NULL")
        for tb, sc, name, lit in fills:
            fix_sql.append(f"UPDATE {d.qname(tb, sc)} SET {self.q(name)} = {lit} WHERE {self.q(name)} IS NULL")

        # ---- the switch
        drop_sql, create_sql = [], []
        ordered = sorted(deps.values(), key=lambda x: (DROP_ORDER.index(x.kind), -x.level))
        for dep in ordered:
            drop_sql += dep.stub if dep.stub else dep.drop
        alter_sql = []
        for j in direct:
            c2 = j.old.copy()
            c2.type = j.new_type
            if pg:
                alter_sql.append(f"ALTER TABLE {d.qname(j.table, j.schema)} ALTER COLUMN {self.q(j.old.name)} TYPE {j.new_type} "
                                 f"USING {self.conv_expr(j)}")
            elif fb:
                alter_sql += d.alter_type_sql(j.table, j.schema, c2)
            else:
                alter_sql += d.alter_column_sql(j.table, j.schema, j.old, c2)
        swap_sql = []
        for (tb, sc), val in tmp_by_table.items():
            js, trig = val
            if trig:
                swap_sql.append(f"DROP TRIGGER {self.q(trig)}")
        positions = []
        for j in replace:
            cols = [c.name.upper() for c in self.columns(j.table, j.schema)]
            pos = cols.index(j.old.name.upper()) + 1 if j.old.name.upper() in cols else None
            qt = d.qname(j.table, j.schema)
            swap_sql += [f"ALTER TABLE {qt} DROP {self.q(j.old.name)}",
                         f"ALTER TABLE {qt} ALTER COLUMN {self.q(j.tmp)} TO {self.q(j.final)}"]
            if not j.old.nullable:
                swap_sql.append(f"ALTER TABLE {qt} ALTER COLUMN {self.q(j.final)} SET NOT NULL")
            if j.old.default not in (None, ""):
                swap_sql.append(f"ALTER TABLE {qt} ALTER COLUMN {self.q(j.final)} SET DEFAULT {j.old.default}")
            if pos:
                positions.append((qt, j.final, pos))
        for qt, name, pos in sorted(positions, key=lambda x: x[2]):
            swap_sql.append(f"ALTER TABLE {qt} ALTER COLUMN {self.q(name)} POSITION {pos}")
        # renames done by the swap are no longer renames of the remaining changes
        all_renames = list(renames)
        for dep in sorted(deps.values(), key=lambda x: (CREATE_ORDER.index(x.kind), x.level)):
            for s in dep.create:
                if s:
                    s = self._renamed(dep, s, all_renames)
                    if fb:     # names Firebird gave itself (INTEG_n) are given anew
                        s = re.sub(r'\bCONSTRAINT\s+"?INTEG_\d+"?\s+', "", s, flags=re.I)
                    create_sql.append(s)

        if fb and (replace or deps):
            self._notes.append("Firebird keeps the old definition of a table in connections that were open during the switch – "
                               "programs that show errors afterwards (e.g. “string right truncation”) should reconnect.")
        if pg or self.dialect == "mssql":
            lock = "SET LOCAL lock_timeout = '10s'" if pg else "SET LOCK_TIMEOUT 10000"
            body = fix_sql + drop_sql + alter_sql + rest_sql + post + create_sql
            if body:
                self.step("switch", "Change the structure (one transaction)", [lock] + body, tx=True,
                          why="All or nothing: if a statement fails, nothing is changed. Other sessions wait at most "
                              "10 seconds for the table lock instead of the change blocking them for long.")
                self._notes.append("The table is locked while the column is rewritten – for a large table choose a quiet moment.")
        else:
            if fix_sql:
                self.step("copy", "Correct the data", fix_sql, why="Values that would not fit the new definition.")
            sw = drop_sql + swap_sql + alter_sql
            if sw:
                self.step("switch", "Switch: drop dependent objects, change the columns", sw,
                          why="Short step: the dependent objects are unavailable until the next step recreates them.")
            if rest_sql or post:
                self.step("switch", "Other structure changes", rest_sql + post)
            if create_sql:
                self.step("restore", "Recreate the dependent objects", create_sql,
                          why="Constraints, indexes, views, triggers and procedures exactly as before (with the new names).")
            if self.dialect == "mysql" and (drop_sql or alter_sql):
                self._notes.append("MySQL / MariaDB change the table online where the server can; DDL statements are not transactional – a failed step can be retried.")
        if not (jobs or fills or drop_deps or post or deps) and rest_sql:
            self.steps = []
            self.step("switch", "Structure change", rest_sql)

    def _has_changes(self, rest) -> bool:
        keys = ("pk", "add_indexes", "drop_indexes", "add_fks", "drop_fks", "drop_constraints", "add_uniques", "add_checks",
                "rename", "order", "drop_triggers", "triggers")
        if any(rest.get(k) for k in keys if k != "pk") or rest.get("pk") is not None:
            return True
        for c in rest.get("columns") or []:
            if c["op"] != "alter":
                return True
            o, n = c["old"], c["new"]
            if (o.name != n.name or not same_type(o.type, n.type) or o.nullable != n.nullable or (o.default or "") != (n.default or "")
                    or (o.computed or "") != (n.computed or "") or bool(o.autoinc) != bool(n.autoinc) or (o.comment or "") != (n.comment or "")
                    or (o.charset or "") != (n.charset or "") or (o.collation or "") != (n.collation or "")):
                return True
        return False

    def _update_triggers(self, tmp_by_table) -> list:
        out = []
        for (tb, sc), _v in tmp_by_table.items():
            try:
                trigs = self.d.get_table_triggers(tb, sc)
            except Exception:      # noqa: BLE001
                trigs = []
            finally:
                self._end_read()
            for tr in trigs:
                src = self._src(tr)
                head = src[:body_start(src) or 200]
                if re.search(r"\bUPDATE\b", head, re.I) and not tr.name.upper().endswith("_MIGR"):
                    out.append(tr.name)
        return out

    # ------------------------------------------------------------------ SQLite: rebuild the table
    def _sqlite_direct_ok(self, jobs, rest, fills, post, drops) -> bool:
        if jobs or fills or post or drops or rest.get("pk") is not None or rest.get("order"):
            return False
        if rest.get("add_fks") or rest.get("drop_fks") or rest.get("add_uniques") or rest.get("add_checks") or rest.get("drop_constraints"):
            return False
        for c in rest.get("columns") or []:
            if c["op"] == "add":
                n = c["new"]
                if n.pk or (not n.nullable and n.default in (None, "")) or n.computed:
                    return False
            elif c["op"] == "alter":
                o, n = c["old"], c["new"]
                if (not same_type(o.type, n.type) or o.nullable != n.nullable or (o.default or "") != (n.default or "")
                        or (o.computed or "") != (n.computed or "") or o.pk != n.pk):
                    return False
        return True

    @staticmethod
    def split_top(body: str) -> list:
        """split at commas outside brackets, strings and comments"""
        out, cur, depth, i = [], [], 0, 0
        while i < len(body):
            ch = body[i]
            if ch in "'\"`[":
                close = "]" if ch == "[" else ch
                j = body.find(close, i + 1)
                j = len(body) - 1 if j < 0 else j
                cur.append(body[i:j + 1])
                i = j + 1
                continue
            if body.startswith("--", i):
                j = body.find("\n", i)
                j = len(body) if j < 0 else j
                i = j
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            if ch == "," and depth == 0:
                out.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
            i += 1
        if "".join(cur).strip():
            out.append("".join(cur).strip())
        return out

    @staticmethod
    def _item_name(item: str) -> str:
        m = re.match(r'\s*("(?:[^"]|"")+"|`[^`]+`|\[[^\]]+\]|[^\s(]+)', item)
        n = m.group(1) if m else ""
        return n[1:-1] if n[:1] in ('"', "`", "[") else n

    @staticmethod
    def _col_clauses(item: str) -> str:
        """column constraints of a column definition that the model does not keep (CHECK, UNIQUE, COLLATE, REFERENCES)"""
        out = []
        for m in re.finditer(r"\bCHECK\s*\(", item, re.I):
            i, depth = m.end() - 1, 0
            for j in range(i, len(item)):
                depth += item[j] == "("
                depth -= item[j] == ")"
                if depth == 0:
                    out.append(item[m.start():j + 1])
                    break
        if re.search(r"\bUNIQUE\b", item, re.I):
            out.append("UNIQUE")
        m = re.search(r"\bCOLLATE\s+\w+", item, re.I)
        if m:
            out.append(m.group(0))
        m = re.search(r"\bREFERENCES\b.*$", item, re.I | re.S)
        if m:
            out.append(m.group(0).strip())
        return (" " + " ".join(out)) if out else ""

    def _plan_sqlite(self, jobs, rest, fills, post, renames, drops, drop_deps, backup):
        d, t = self.d, self.table
        self._notes, self._cleanup = [], []
        if self._sqlite_direct_ok(jobs, rest, fills, post, drops):
            try:
                sql = d.structure_sql(t, None, rest) if self._has_changes(rest) else []
            except NotImplementedError:
                sql = None
            if sql is not None:
                if sql:
                    self.step("switch", "Structure change", sql, tx=True)
                return
        self._needs_migration = True
        try:
            original = d.scalar("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (t,)) or ""
            fk_on = bool(d.scalar("PRAGMA foreign_keys"))
            idx_sql = [r for r in d.query("SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL", (t,))]
            trg_sql = [r for r in d.query("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?", (t,))]
        finally:
            self._end_read()
        a, b = original.find("("), original.rfind(")")
        if a < 0 or b < a:
            self.issue("sqlite", "error", None, "The definition of the table could not be read.")["blocking"] = True
            return
        tail = original[b + 1:].strip()
        items = self.split_top(original[a + 1:b])
        is_con = lambda it: re.match(r"\s*(CONSTRAINT|PRIMARY\s+KEY|UNIQUE|CHECK|FOREIGN\s+KEY)\b", it, re.I)
        col_items = [it for it in items if not is_con(it)]
        con_items = [it for it in items if is_con(it)]
        by_name = {self._item_name(it).upper(): it for it in col_items}
        order = [self._item_name(it) for it in col_items]
        # renamed columns are renamed first with RENAME COLUMN (SQLite then also changes the foreign keys of other
        # tables, views and triggers that use them) – the copy reads them by the new name
        my_renames = [(o, n) for tb, o, n in renames if tb == t]
        pre_name = {o.upper(): n for o, n in my_renames}
        src_of = {n.upper(): self.q(pre_name.get(n.upper(), n)) for n in order}   # final name → expression of the table before the copy
        jobs_by = {j.old.name.upper(): j for j in jobs if j.table == t}
        fills_by = {f[2].upper(): f[3] for f in fills if f[0] == t}
        add_final = getattr(self, "_add_final", {})
        pk_change = rest.get("pk") is not None
        for c in rest.get("columns") or []:
            op, old, new = c["op"], c.get("old"), c.get("new")
            if op == "drop":
                by_name.pop(old.name.upper(), None)
                src_of.pop(old.name.upper(), None)
                order = [n for n in order if n.upper() != old.name.upper()]
            elif op == "add":
                fin = add_final.get(new.name.upper(), new)
                by_name[new.name.upper()] = d.col_def(fin)
                order.append(new.name)
                if new.name.upper() in fills_by:
                    src_of[new.name.upper()] = fills_by[new.name.upper()]
            elif op == "alter":
                orig = by_name.pop(old.name.upper(), "")
                item = d.col_def(new)
                if not pk_change and re.search(r"\bPRIMARY\s+KEY\b", orig, re.I) and "PRIMARY KEY" not in item.upper():
                    item += " PRIMARY KEY" + (" AUTOINCREMENT" if re.search(r"\bAUTOINCREMENT\b", orig, re.I) else "")
                item += self._col_clauses(orig)
                by_name[new.name.upper()] = item
                expr = src_of.pop(old.name.upper(), self.q(old.name))
                j = jobs_by.get(old.name.upper())
                if j:
                    expr = self.conv_expr(j, self.q(pre_name[old.name.upper()]) if old.name.upper() in pre_name else None)
                elif old.name.upper() in fills_by:
                    expr = f"COALESCE({expr}, {fills_by[old.name.upper()]})"
                src_of[new.name.upper()] = expr
                order = [new.name if n.upper() == old.name.upper() else n for n in order]
        for _tb, old, new in renames:
            con_items = [rename_ident(it, old, self.q(new)) for it in con_items]
        dropped = {n.upper() for n in drops}
        keep = []
        drop_fk_cols = []
        for name in rest.get("drop_fks") or []:
            fk = next((f for f in self.meta(t)["fks_out"] if f.name.upper() == name.upper()), None)
            if fk:
                drop_fk_cols.append([c.upper() for c in fk.columns])
        for it in con_items:
            cname = re.match(r"\s*CONSTRAINT\s+(\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|\S+)", it, re.I)
            cname = cname.group(1).strip('"`[]') if cname else ""
            if cname and cname.upper() in {n.upper() for n in rest.get("drop_constraints") or []}:
                continue
            if pk_change and re.search(r"\bPRIMARY\s+KEY\b", it, re.I):
                continue
            m = re.search(r"\bFOREIGN\s+KEY\s*\(([^)]*)\)", it, re.I)
            if m and [self._item_name(x.strip()).upper() for x in m.group(1).split(",")] in drop_fk_cols:
                continue
            if any(mentions(it, n) for n in dropped):
                self.issue(f"sqlite:con:{it[:40]}", "warning", None, f"The constraint “{it[:80]}” uses a dropped column and is dropped.")
                continue
            keep.append(it)
        for c in by_name:
            if drop_fk_cols:
                for cols in drop_fk_cols:
                    if len(cols) == 1 and cols[0] == c:
                        by_name[c] = re.sub(r"\s*\bREFERENCES\b.*$", "", by_name[c], flags=re.I | re.S)
            if pk_change:
                by_name[c] = re.sub(r"\s*\bPRIMARY\s+KEY\b(\s+(ASC|DESC))?(\s+AUTOINCREMENT)?", "", by_name[c], flags=re.I)
        if rest.get("order"):
            want = [c.name for c in rest["order"]]
            order = [n for n in want if n.upper() in by_name] + [n for n in order if n not in want]
        cols_sql = [by_name[n.upper()] for n in order if n.upper() in by_name]
        if pk_change and rest["pk"]:
            keep.insert(0, f"PRIMARY KEY ({', '.join(self.q(c) for c in rest['pk'])})")
        keep += [d.unique_clause(u) for u in rest.get("add_uniques") or []]
        keep += [d.check_clause(c) for c in rest.get("add_checks") or []]
        keep += [d.fk_clause(fk) for fk in rest.get("add_fks") or []]
        computed = {c.name.upper() for c in self.columns(t) if c.computed}
        for c in rest.get("columns") or []:
            nc = c.get("new")
            if nc is not None:
                (computed.add if nc.computed else computed.discard)(nc.name.upper())
        for n in list(src_of):
            if n in computed:
                del src_of[n]                    # generated columns are computed by SQLite
        tmp = f"{t}__new"
        create = f"CREATE TABLE {self.q(tmp)} (\n  " + ",\n  ".join(cols_sql + keep) + "\n)" + (" " + tail if tail else "")
        targets = [n for n in order if n.upper() in src_of]
        copy = (f"INSERT INTO {self.q(tmp)} ({', '.join(self.q(n) for n in targets)}) "
                f"SELECT {', '.join(src_of[n.upper()] for n in targets)} FROM {self.q(t)}")
        drop_ix = {n.upper() for n in rest.get("drop_indexes") or []}
        recreate = []
        for name, sql in idx_sql:
            if name.upper() in drop_ix:
                continue
            if any(mentions(sql, n) for n in dropped):
                self.issue(f"sqlite:ix:{name}", "warning", None, f"Index {name} uses a dropped column and is dropped.")
                continue
            for _tb, old, new in renames:
                sql = rename_ident(sql, old, self.q(new), sql.upper().find(" ON "))
            recreate.append(sql)
        recreate += [s for i in rest.get("add_indexes") or [] for s in d.create_index_sql(t, None, i)]
        drop_tr = {o.name.upper() for o in rest.get("drop_triggers") or []}
        edited = {tr["obj"].name.upper() for tr in rest.get("triggers") or [] if tr["obj"] and tr["obj"].name}
        for name, sql in trg_sql:
            if name.upper() in drop_tr or name.upper() in edited:
                continue
            if any(mentions(sql, n) for n in dropped):
                it = self.issue(f"sqlite:tr:{name}", "error", None, f"Trigger {name} uses a dropped column – change it first.",
                                default="stop", actions=[["stop", "Stop"]])
                it["blocking"] = True
                continue
            for _tb, old, new in renames:
                sql = rename_ident(sql, old, self.q(new), body_start(sql))
            recreate.append(sql)
        for tr in rest.get("triggers") or []:
            recreate += [s for s in d.apply_source(M.DbObject(None, M.TRIGGER), tr["source"]) if not s.upper().startswith("DROP ")]
        jobs_l = [j for j in jobs if j.table == t]
        self._backup_step(jobs_l, drops, fills)
        if fk_on:
            self.step("prepare", "Switch off foreign key checks for the rebuild", ["PRAGMA foreign_keys = OFF"],
                      why="SQLite's procedure for changing a table: the old table is dropped and the new one takes its name.")
        dep_drops = [x for dep in sorted(drop_deps, key=lambda x: (DROP_ORDER.index(x.kind), -x.level)) for x in dep.drop]
        pre = [f"ALTER TABLE {self.q(t)} RENAME COLUMN {self.q(o)} TO {self.q(n)}" for o, n in my_renames]
        body = pre + ["PRAGMA legacy_alter_table = ON"] + dep_drops + [create, copy, f"DROP TABLE {self.q(t)}",
                f"ALTER TABLE {self.q(tmp)} RENAME TO {self.q(t)}"] + recreate + ["PRAGMA legacy_alter_table = OFF"]
        if rest.get("rename"):
            body.append(f"ALTER TABLE {self.q(t)} RENAME TO {self.q(rest['rename'])}")
        s = self.step("switch", "Rebuild the table (one transaction)", body, tx=True,
                      why="A new table with the new definition, the data copied and converted, the old table replaced; "
                          "indexes and triggers recreated. All or nothing.")
        if fk_on or self.meta(t)["fks_out"] or rest.get("add_fks"):
            name = (rest.get("rename") or t).replace("'", "''")
            s.verify = f"SELECT COUNT(*) FROM pragma_foreign_key_check('{name}')"
        if fk_on:
            self.step("restore", "Switch the foreign key checks on again", ["PRAGMA foreign_keys = ON"])
        self._notes.append("SQLite: while the table is rebuilt other connections can read but not write (one short transaction).")


def plan_script(d, plan) -> str:
    """the whole process of a plan as one script with comments (for the SQL editor / the saved copy)"""
    out = [f"-- Structure change of {plan['table']} – {len(plan['steps'])} step{'' if len(plan['steps']) == 1 else 's'}, prepared by Datakrator "
           f"{_dt.datetime.now():%Y-%m-%d %H:%M}"]
    for i, st in enumerate(plan["steps"], 1):
        out.append(f"\n-- ---- Step {i}: {st['title']}" + (f"\n-- {st['why']}" if st.get("why") else ""))
        if st["kind"] == "repeat":
            out.append("-- (repeat this statement until it changes no more rows)")
        if st["kind"] == "expect_zero":
            out.append("-- (the result must be 0)")
        stmts = list(st["sql"])
        if st.get("tx") and d.dialect != "firebird":
            stmts = (["BEGIN TRANSACTION"] if d.dialect in ("mssql", "sqlite") else ["BEGIN"]) + stmts
            if st.get("verify"):
                stmts.append(st["verify"] + " /* must be 0 */")
            stmts.append("COMMIT")
        out.append(d.make_script(stmts))
    if plan.get("cleanup"):
        out.append("\n-- ---- If the process is stopped before the switch, this removes what it added:\n-- " +
                   "\n-- ".join(x + ";" for x in plan["cleanup"]))
    return "\n".join(out) + "\n"
