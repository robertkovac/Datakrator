"""Generic ODBC driver and Microsoft Access driver (both through pyodbc)."""
from __future__ import annotations

from .base import Column, DbObject, Driver, Index, M, ParamSpec, require


class OdbcDriver(Driver):
    key = "odbc"
    display = "Generic ODBC (DSN / connection string)"
    dialect = "generic"
    module_hint = "pip install pyodbc"
    object_types = [M.TABLE, M.VIEW, M.PROCEDURE]
    params = [
        ParamSpec("dsn", "DSN (or leave empty)", ""),
        ParamSpec("connstr", "or a full connection string", ""),
        ParamSpec("user", "User", ""),
        ParamSpec("password", "Password", "", "password"),
    ]

    def _connstr(self, params) -> str:
        if params.get("connstr"):
            cs = params["connstr"].rstrip(";") + ";"
        else:
            cs = f"DSN={params.get('dsn')};"
        if params.get("user"):
            cs += f"UID={params['user']};"
        if params.get("password"):
            cs += f"PWD={{{params['password'].replace('}', '}}')}}};"
        return cs

    def connect(self, params):
        self.params_used = dict(params)
        mod = require("pyodbc")
        self.module = mod
        self.conn = mod.connect(self._connstr(params), autocommit=True)
        try:
            self.server_version = f"{self.conn.getinfo(mod.SQL_DBMS_NAME)} {self.conn.getinfo(mod.SQL_DBMS_VER)}"
        except Exception:
            self.server_version = "ODBC"
        try:
            q = self.conn.getinfo(mod.SQL_IDENTIFIER_QUOTE_CHAR)
            if q and q.strip():
                self.quote_open = self.quote_close = q.strip()
        except Exception:
            pass
        self.after_connect()

    def set_autocommit(self, on):
        self.autocommit = on
        if self.conn is not None:
            self.conn.autocommit = on

    def _cursor_rows(self, fn_name, **kw):
        cur = self.conn.cursor()
        try:
            return [tuple(r) for r in getattr(cur, fn_name)(**kw).fetchall()]
        finally:
            cur.close()

    def list_objects(self, otype, schema=None):
        if otype in (M.TABLE, M.VIEW):
            tt = "TABLE" if otype == M.TABLE else "VIEW"
            rows = self._cursor_rows("tables", tableType=tt)
            return sorted((DbObject(r[2], otype) for r in rows), key=lambda o: o.name.lower())
        if otype == M.PROCEDURE:
            try:
                rows = self._cursor_rows("procedures")
            except Exception:
                return []
            return [DbObject(r[2].split(";")[0], otype) for r in rows]
        return []

    def system_objects(self, schema=None):
        try:
            rows = self._cursor_rows("tables", tableType="SYSTEM TABLE")
        except Exception:
            return []
        return sorted((DbObject(r[2], M.TABLE) for r in rows), key=lambda o: o.name.lower())

    def get_columns(self, table, schema=None):
        rows = self._cursor_rows("columns", table=table)
        pk = set(self.get_primary_key(table))
        out = []
        for r in rows:
            name, tname, size, dec, nullable = r[3], r[5], r[6], r[8], r[10]
            tu = (tname or "").upper()
            if tu in ("VARCHAR", "CHAR", "NVARCHAR", "NCHAR", "TEXT", "VARBINARY", "BINARY") and size:
                typ = f"{tname}({size})"
            elif tu in ("DECIMAL", "NUMERIC") and size:
                typ = f"{tname}({size},{dec or 0})"
            else:
                typ = tname
            dflt = r[12] if len(r) > 12 else None
            out.append(Column(name, typ, nullable != 0, dflt, name in pk, tu in ("COUNTER", "AUTOINCREMENT"),
                              position=r[16] if len(r) > 16 else 0))
        return out

    def get_primary_key(self, table, schema=None):
        try:
            rows = self._cursor_rows("primaryKeys", table=table)
            return [r[3] for r in sorted(rows, key=lambda r: r[4])]
        except Exception:
            idx = [i for i in self.get_indexes(table) if i.primary]
            return idx[0].columns if idx else []

    def get_indexes(self, table, schema=None):
        try:
            rows = self._cursor_rows("statistics", table=table)
        except Exception:
            return []
        out: dict = {}
        for r in rows:
            name = r[5]
            if not name:
                continue
            i = out.setdefault(name, Index(name, [], not r[3], name.upper() in ("PRIMARYKEY", "PRIMARY")))
            if r[8]:
                i.columns.append(r[8])
        return list(out.values())

    def get_ddl(self, obj):
        if obj.type == M.TABLE:
            return self.table_ddl(obj.name)
        return f"-- The definition of '{obj.name}' is not available through ODBC."


class AccessDriver(OdbcDriver):
    key = "access"
    display = "Microsoft Access (.mdb / .accdb)"
    dialect = "access"
    quote_open, quote_close = "[", "]"
    module_hint = "pip install pyodbc   (+ Microsoft Access Database Engine, Windows only)"
    params = [
        ParamSpec("database", "File", "", "file", file_filter="Access (*.accdb *.mdb);;All files (*)"),
        ParamSpec("password", "Database password (optional)", "", "password"),
        ParamSpec("system_db", "Workgroup file .mdw (optional)", "", "file", file_filter="Workgroup (*.mdw)"),
        ParamSpec("user", "User (with .mdw)", ""),
    ]
    type_catalog = [("COUNTER", ""), ("LONG", ""), ("INTEGER", ""), ("SHORT", ""), ("BYTE", ""), ("DOUBLE", ""), ("SINGLE", ""),
                    ("CURRENCY", ""), ("DECIMAL", "PS"), ("TEXT", "L"), ("MEMO", ""), ("DATETIME", ""), ("YESNO", ""),
                    ("OLEOBJECT", ""), ("GUID", "")]
    data_types = ["COUNTER", "LONG", "INTEGER", "SHORT", "BYTE", "DOUBLE", "SINGLE", "CURRENCY",
                  "DECIMAL(18,2)", "TEXT(255)", "MEMO", "DATETIME", "YESNO", "OLEOBJECT", "GUID"]
    extra_keywords = ["TOP", "IIF", "NZ", "FORMAT", "DATEADD", "DATEDIFF", "NOW", "DATE", "TRANSFORM",
                      "PIVOT", "PARAMETERS", "COUNTER", "AUTOINCREMENT", "YESNO", "MEMO", "DISTINCTROW"]

    def connect(self, params):
        self.params_used = dict(params)
        mod = require("pyodbc")
        self.module = mod
        drivers = [d for d in mod.drivers() if "Access Driver" in d]
        if not drivers:
            from .base import DriverNotInstalled
            raise DriverNotInstalled("The ODBC driver 'Microsoft Access Driver (*.mdb, *.accdb)' is not installed.\n"
                                     "Install 'Microsoft Access Database Engine 2016 Redistributable' "
                                     "(same bitness as Python).")
        cs = f"DRIVER={{{drivers[0]}}};DBQ={params.get('database')};"
        if params.get("system_db"):
            cs += f"SystemDB={params['system_db']};UID={params.get('user') or 'Admin'};"
        if params.get("password"):
            cs += f"PWD={params['password']};"
        self.conn = mod.connect(cs, autocommit=True)
        self.server_version = "MS Access"
        self.after_connect()

    def add_column_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.quote(table)} ADD COLUMN {self.col_def(col)}"]

    def alter_type_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(col.name)} {col.type}"]

    def alter_null_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(col.name)} {col.type}"
                f"{'' if col.nullable else ' NOT NULL'}"]

    def alter_default_sql(self, table, schema, col):
        d = col.default if col.default not in (None, "") else "NULL"
        return [f"ALTER TABLE {self.quote(table)} ALTER COLUMN {self.quote(col.name)} SET DEFAULT {d}"]

    def rename_column_sql(self, table, schema, old, new):
        raise NotImplementedError("Access SQL does not support renaming columns.")

    def rename_table_sql(self, table, schema, new):
        raise NotImplementedError("Access SQL does not support renaming tables.")

    def drop_index_sql(self, table, schema, name):
        return [f"DROP INDEX {self.quote(name)} ON {self.quote(table)}"]

    def get_ddl(self, obj):
        if obj.type == M.VIEW:
            return (f"-- Query '{obj.name}'.\n-- The Access ODBC driver does not return SQL definitions of queries.\n"
                    f"-- You can save a new version with:\nCREATE VIEW {self.quote(obj.name)} AS\nSELECT ...")
        return super().get_ddl(obj)

    def apply_source(self, obj, source):
        if obj.name and obj.type == M.VIEW:
            return [f"DROP VIEW {self.quote(obj.name)}", source.strip().rstrip(";")]
        return [source.strip().rstrip(";")]

    def new_object_template(self, otype, schema=None):
        if otype == M.VIEW:
            return "CREATE VIEW NewQuery AS\nSELECT * FROM <table>"
        if otype == M.PROCEDURE:
            return "CREATE PROCEDURE NewProcedure (pId LONG) AS\nSELECT * FROM <table> WHERE ID = pId"
        return super().new_object_template(otype, schema)
