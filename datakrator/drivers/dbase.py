"""dBase / FoxPro (DBF) driver.

A folder of .dbf files is treated as a database.  Tables are loaded into an in-memory
SQLite engine so full SQL (joins, GROUP BY, sub-queries ...) works.  Every change made by
INSERT / UPDATE / DELETE / CREATE TABLE / ALTER TABLE / DROP TABLE is written back to the
DBF files immediately.  Before a file is overwritten for the first time a .bak copy is made.
"""
from __future__ import annotations

import os
import shutil
import sqlite3

from ..core.dbf import DbfTable, field_from_sql_type, write_dbf
from .base import M, ParamSpec
from .sqlite import SQLiteDriver

ENCODINGS = ["cp1250", "cp1252", "cp852", "cp437", "cp850", "utf-8", "iso8859_2", "cp1251"]


class DBaseDriver(SQLiteDriver):
    key = "dbase"
    display = "dBase / FoxPro (DBF)"
    object_types = [M.TABLE, M.VIEW]
    params = [
        ParamSpec("folder", "Folder with DBF files", "", "dir"),
        ParamSpec("encoding", "Code page", "cp1250", "choice", choices=ENCODINGS,
                  help="Code page of the text in the DBF files (cp1250 = Windows Central European, cp852 = DOS Latin 2)"),
    ]
    type_catalog = [("CHAR", "L"), ("NUMERIC", "PS"), ("FLOAT", ""), ("DATE", ""), ("BOOLEAN", "")]
    data_types = ["CHAR(50)", "NUMERIC(10)", "NUMERIC(12,2)", "FLOAT", "DATE", "BOOLEAN"]

    def connect(self, params: dict):
        self.module = sqlite3
        self.params_used = dict(params)
        self.folder = params.get("folder") or ""
        if not os.path.isdir(self.folder):
            raise FileNotFoundError(f"Folder does not exist: {self.folder}")
        self.encoding = params.get("encoding") or "cp1250"
        self.conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.tables: dict = {}
        self._backed_up: set = set()
        self.conn.execute("CREATE TEMP TABLE _dirty (name TEXT)")
        self.load_errors = []
        for fn in sorted(os.listdir(self.folder)):
            if fn.lower().endswith(".dbf"):
                try:
                    self._load(os.path.join(self.folder, fn))
                except Exception as e:  # keep going, report later
                    self.load_errors.append(f"{fn}: {e}")
        self.server_version = f"dBase folder ({len(self.tables)} tables)"
        self.autocommit = True

    def system_objects(self, schema=None):
        return []

    def set_autocommit(self, on: bool):
        self.autocommit = True  # changes are always written straight to the DBF files

    # ---------------------------------------------------------------- loading
    def _load(self, path: str):
        t = DbfTable(path, self.encoding)
        name = t.name
        if name in self.tables:
            return
        cols = ", ".join(f"{self.quote(f.name)} {f.sqlite_type}" for f in t.fields)
        self.conn.execute(f"CREATE TABLE {self.quote(name)} ({cols})")
        if t.records:
            ph = ", ".join("?" for _ in t.fields)
            self.conn.executemany(f"INSERT INTO {self.quote(name)} VALUES ({ph})", t.records)
        ok, reason = t.writable()
        self.tables[name] = {"path": path, "fields": t.fields, "writable": ok, "reason": reason,
                             "lang": t.lang}
        self._install_triggers(name)

    def _install_triggers(self, name: str):
        info = self.tables[name]
        q = self.quote(name)
        for ev in ("INSERT", "UPDATE", "DELETE"):
            tn = self.quote(f"_dbf_{ev.lower()}_{name}")
            if info["writable"]:
                body = f"INSERT INTO _dirty VALUES ('{name}');"
                when = "AFTER"
            else:
                msg = f"{name}: {info['reason']}".replace("'", "''")
                body = f"SELECT RAISE(ABORT, '{msg}');"
                when = "BEFORE"
            self.conn.execute(f"DROP TRIGGER IF EXISTS temp.{tn}")
            self.conn.execute(f"CREATE TEMP TRIGGER {tn} {when} {ev} ON main.{q} BEGIN {body} END")

    # ---------------------------------------------------------------- catalog
    def get_columns(self, table, schema=None):
        cols = super().get_columns(table, schema)
        info = self.tables.get(table)
        if info:
            by = {f.name: f for f in info["fields"]}
            for c in cols:
                f = by.get(c.name)
                if f:
                    c.type = f.sql_type.replace("VARCHAR", "CHAR")
        return cols

    def get_ddl(self, obj):
        ddl = super().get_ddl(obj)
        info = self.tables.get(obj.name)
        if info:
            ddl = (f"-- File: {info['path']}\n"
                   f"-- Writable: {'yes' if info['writable'] else 'no - ' + info['reason']}\n") + ddl
        return ddl

    # ---------------------------------------------------------------- execution with write back
    def _schema_snapshot(self) -> dict:
        return dict(self.conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall())

    def execute(self, sql, params=None, max_rows=500):
        before = self._schema_snapshot()
        try:
            res = super().execute(sql, params, max_rows)
        finally:
            self._sync(before)
        return res

    def run(self, sql, params=()):
        before = self._schema_snapshot()
        try:
            return super().run(sql, params)
        finally:
            self._sync(before)

    def _sync(self, before: dict):
        after = self._schema_snapshot()
        dirty = {r[0] for r in self.conn.execute("SELECT DISTINCT name FROM _dirty").fetchall()}
        self.conn.execute("DELETE FROM _dirty")
        created = [n for n in after if n not in before]
        dropped = [n for n in before if n not in after]
        changed = [n for n in after if n in before and after[n] != before[n]]

        for name in dropped:
            info = self.tables.pop(name, None)
            if info and os.path.exists(info["path"]):
                bak = info["path"] + ".deleted"
                if os.path.exists(bak):
                    os.remove(bak)
                os.replace(info["path"], bak)
        for name in created:
            path = os.path.join(self.folder, name.upper() + ".dbf")
            fields = [field_from_sql_type(c[1], c[2])
                      for c in self.conn.execute(f"PRAGMA table_info({self.quote(name)})")]
            self.tables[name] = {"path": path, "fields": fields, "writable": True, "reason": "", "lang": 0}
            self._install_triggers(name)
            dirty.add(name)
        for name in changed:
            info = self.tables.get(name)
            if info is None:
                continue
            if not info["writable"]:
                continue
            old = {f.name: f for f in info["fields"]}
            info["fields"] = [old.get(c[1].upper()) or field_from_sql_type(c[1], c[2])
                              for c in self.conn.execute(f"PRAGMA table_info({self.quote(name)})")]
            self._install_triggers(name)
            dirty.add(name)
        for name in dirty:
            if name in self.tables:
                self._write(name)

    def _write(self, name: str):
        info = self.tables[name]
        if not info["writable"]:
            return
        path = info["path"]
        if os.path.exists(path) and path not in self._backed_up:
            shutil.copy2(path, path + ".bak")
        self._backed_up.add(path)
        rows = self.conn.execute(f"SELECT * FROM {self.quote(name)}").fetchall()
        write_dbf(path, info["fields"], rows, self.encoding, info.get("lang", 0))

    def new_object_template(self, otype, schema=None):
        if otype == M.VIEW:
            return "-- In dBase mode views exist only until you disconnect\nCREATE VIEW NEW_VIEW AS\nSELECT 1 AS X"
        return super().new_object_template(otype, schema)
