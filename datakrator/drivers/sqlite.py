"""SQLite driver (built into Python, no extra packages needed)."""
from __future__ import annotations

import re
import sqlite3

from .base import Column, DbObject, Driver, ForeignKey, Index, M, ParamSpec


class SQLiteDriver(Driver):
    def cast_text(self, expr):
        return f"CAST({expr} AS TEXT)"

    key = "sqlite"
    display = "SQLite"
    dialect = "sqlite"
    native_autocommit = True
    object_types = [M.TABLE, M.VIEW, M.TRIGGER, M.INDEX]
    params = [ParamSpec("database", "Database file", "", "file",
                        file_filter="SQLite (*.db *.sqlite *.sqlite3 *.db3);;All files (*)")]
    type_catalog = [("INTEGER", ""), ("TEXT", ""), ("REAL", ""), ("NUMERIC", "PS"), ("DECIMAL", "PS"), ("BLOB", ""),
                    ("VARCHAR", "L"), ("CHAR", "L"), ("DATE", ""), ("DATETIME", ""), ("BOOLEAN", "")]
    data_types = ["INTEGER", "TEXT", "REAL", "NUMERIC", "BLOB", "VARCHAR(100)", "DATE", "DATETIME",
                  "BOOLEAN"]
    extra_keywords = ["AUTOINCREMENT", "PRAGMA", "VACUUM", "ATTACH", "DETACH", "GLOB", "REPLACE",
                      "CONFLICT", "ABORT", "IGNORE", "WITHOUT", "ROWID", "TEMP", "TEMPORARY"]


    def cancel(self):
        """interrupt the running statement (from another thread)"""
        try:
            self.conn.interrupt()
            return True
        except Exception:      # noqa: BLE001
            return False

    def connect(self, params: dict):
        self.module = sqlite3
        self.params_used = dict(params)
        path = params.get("database") or ":memory:"
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.server_version = "SQLite " + sqlite3.sqlite_version
        self.after_connect()

    def adapt_param(self, v):
        import datetime as dt
        from decimal import Decimal
        if isinstance(v, Decimal):
            return int(v) if v == v.to_integral_value() and abs(v) < 2 ** 63 else float(v)
        if isinstance(v, dt.datetime):
            return v.isoformat(sep=" ")
        if isinstance(v, (dt.date, dt.time)):
            return v.isoformat()
        return v

    def check_sql(self, sql):
        from ..core.sqlparams import replace_params
        body = sql.strip().rstrip(";")
        if re.match(r"^\s*(PRAGMA|ATTACH|DETACH|VACUUM|EXPLAIN|BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b", body, re.I):
            return None
        q, n = replace_params(body, lambda i, name: "?")
        try:
            self.conn.execute("EXPLAIN " + q, [None] * n).fetchall()
        except sqlite3.Error as e:
            return str(e)
        return None

    def set_autocommit(self, on: bool):
        self.autocommit = on
        if self.conn is not None:
            if on and self.conn.in_transaction:
                self.conn.commit()
            self.conn.isolation_level = None if on else "DEFERRED"

    def list_objects(self, otype, schema=None):
        t = {M.TABLE: "table", M.VIEW: "view", M.TRIGGER: "trigger", M.INDEX: "index"}.get(otype)
        if not t:
            return []
        rows = self.query("SELECT name, tbl_name FROM sqlite_master WHERE type = ? "
                          "AND name NOT LIKE 'sqlite_%' ORDER BY name", (t,))
        return [DbObject(r[0], otype, None, parent=r[1] if otype in (M.TRIGGER, M.INDEX) else None)
                for r in rows]

    def system_objects(self, schema=None):
        names = ["sqlite_master"] + [r[0] for r in self.query(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'sqlite_%' ORDER BY name")]
        return [DbObject(n, M.TABLE) for n in names]

    def drop_fk_sql(self, table, schema, name):
        raise NotImplementedError("SQLite cannot drop foreign keys with ALTER TABLE – the table has to be recreated.")

    def add_fk_sql(self, table, schema, fk):
        raise NotImplementedError("SQLite cannot add foreign keys with ALTER TABLE – the table has to be recreated.")

    def add_pk_sql(self, table, schema, cols):
        raise NotImplementedError("SQLite cannot change the primary key of an existing table.")

    drop_pk_sql = add_pk_sql

    def get_columns(self, table, schema=None):
        try:
            rows = self.query(f"PRAGMA table_xinfo({self.quote(table)})")
        except Exception:
            rows = [r + (0,) for r in self.query(f"PRAGMA table_info({self.quote(table)})")]
        sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = ?", (table,)) or ""
        auto = "AUTOINCREMENT" in sql.upper()
        cols = []
        for cid, name, typ, notnull, dflt, pk, hidden in rows:
            if hidden == 1:
                continue
            typ = typ or ""
            computed = None
            if hidden in (2, 3):
                computed = _generated_expr(sql, name)
                typ = re.sub(r"\s*GENERATED\s+ALWAYS\s*$", "", typ, flags=re.I).strip()
            cols.append(Column(name, typ, not notnull, dflt, bool(pk),
                               autoinc=bool(pk) and auto, position=len(cols) + 1, computed=computed))
        return cols

    def get_primary_key(self, table, schema=None):
        rows = self.query(f"PRAGMA table_info({self.quote(table)})")
        return [r[1] for r in sorted((r for r in rows if r[5]), key=lambda r: r[5])]

    def get_indexes(self, table, schema=None):
        out = []
        for _seq, name, unique, origin, *_ in self.query(f"PRAGMA index_list({self.quote(table)})"):
            cols = [r[2] for r in self.query(f"PRAGMA index_info({self.quote(name)})")]
            out.append(Index(name, cols, bool(unique), origin == "pk"))
        return out

    def get_foreign_keys(self, table, schema=None):
        fks: dict = {}
        for row in self.query(f"PRAGMA foreign_key_list({self.quote(table)})"):
            fid, _seq, ref, frm, to, on_upd, on_del = row[:7]
            fk = fks.setdefault(fid, ForeignKey(f"fk_{table}_{fid}", [], ref, [], None, on_del, on_upd))
            fk.columns.append(frm)
            fk.ref_columns.append(to)
        return list(fks.values())

    def get_ddl(self, obj):
        sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = ?", (obj.name,))
        if not sql:
            return f"-- {obj.name}: definition not found"
        out = sql.strip() + ";"
        if obj.type == M.TABLE:
            for r in self.query("SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index','trigger') "
                                "AND sql IS NOT NULL", (obj.name,)):
                out += "\n\n" + r[0].strip() + ";"
        return out

    def object_source(self, obj):
        sql = self.scalar("SELECT sql FROM sqlite_master WHERE name = ?", (obj.name,))
        return (sql or "").strip()

    def apply_source(self, obj, source):
        if not obj.name:
            return [source.strip().rstrip(";")]
        return [f"DROP {obj.type.upper()} IF EXISTS {self.quote(obj.name)}", source.strip().rstrip(";")]

    def alter_type_sql(self, table, schema, col):
        raise NotImplementedError("SQLite cannot change a column definition (ALTER COLUMN). "
                                  "Edit the DDL and recreate the table.")

    alter_null_sql = alter_type_sql
    alter_default_sql = alter_type_sql

    def add_column_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.qname(table)} ADD COLUMN {self.col_def(col)}"]

    def drop_index_sql(self, table, schema, name):
        return [f"DROP INDEX {self.quote(name)}"]

    def explain_sql(self, sql):
        return "EXPLAIN QUERY PLAN " + sql

    def new_object_template(self, otype, schema=None):
        if otype == M.TRIGGER:
            return ("CREATE TRIGGER NEW_TRIGGER\nAFTER INSERT ON <table>\nFOR EACH ROW\nBEGIN\n"
                    "  SELECT 1;\nEND")
        return super().new_object_template(otype, schema)

    context_defaults = {"date": ["CURRENT_DATE"], "time": ["CURRENT_TIME"], "timestamp": ["CURRENT_TIMESTAMP"], "any": ["NULL"]}

    def null_of(self, typ):
        return "NULL"

    def create_table_sql(self, name, schema, cols, fks=None, uniques=None, checks=None):
        pk = [c for c in cols if c.pk]
        if len(pk) == 1 and pk[0].autoinc:
            lines = []
            for c in cols:
                if c is pk[0]:
                    lines.append(f"{self.quote(c.name)} INTEGER PRIMARY KEY AUTOINCREMENT")
                else:
                    lines.append(self.col_def(c))
            lines += [self.unique_clause(u) for u in uniques or []]
            lines += [self.check_clause(c) for c in checks or []]
            lines += [self.fk_clause(fk, schema) for fk in fks or []]
            return [f"CREATE TABLE {self.qname(name)} (\n  " + ",\n  ".join(lines) + "\n)"]
        return super().create_table_sql(name, schema, cols, fks, uniques, checks)



def _generated_expr(create_sql: str, col: str):
    """expression of a generated column, taken from the CREATE TABLE text"""
    q = r'(?:"%s"|`%s`|\[%s\]|\b%s\b)' % ((re.escape(col),) * 4)
    m = re.search(q + r'[^,(]*?(?:\([^)]*\)[^,(]*?)?\bAS\s*\(', create_sql, re.I)
    if not m:
        return "?"
    i, depth = m.end() - 1, 0
    for j in range(i, len(create_sql)):
        depth += create_sql[j] == "("
        depth -= create_sql[j] == ")"
        if depth == 0:
            return create_sql[i:j + 1]
    return "?"
