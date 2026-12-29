"""Microsoft SQL Server driver (pyodbc + ODBC Driver 17/18, or pymssql)."""
from __future__ import annotations

import re

from .base import (Column, DbObject, Driver, DriverNotInstalled, ForeignKey, M, ParamSpec, ResultSet,
                   require, text_value, _group_indexes)

ODBC_PREFERENCE = ["ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server",
                   "ODBC Driver 13 for SQL Server", "SQL Server Native Client 11.0", "SQL Server"]


def strip_parens(s):
    if s is None:
        return None
    s = s.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        ok = True
        for i, ch in enumerate(s):
            depth += ch == "("
            depth -= ch == ")"
            if depth == 0 and i < len(s) - 1:
                ok = False
                break
        if not ok:
            break
        s = s[1:-1].strip()
    return s


class MSSQLDriver(Driver):
    selectable_types = ("function",)

    def get_routine_columns(self, name, schema=None):
        sc = schema or "dbo"
        oid = self.query("SELECT o.object_id, o.type FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id "
                         "WHERE s.name = ? AND o.name = ?", (sc, name))
        if not oid or oid[0][1].strip() not in ("IF", "TF", "FT"):       # only table-valued functions
            return None
        ins = [{"name": n.lstrip("@"), "type": t} for n, t in self.query(
            "SELECT name, TYPE_NAME(user_type_id) FROM sys.parameters WHERE object_id = ? AND parameter_id > 0 ORDER BY parameter_id", (oid[0][0],))]
        outs = [{"name": n, "type": t} for n, t in self.query(
            "SELECT name, TYPE_NAME(user_type_id) FROM sys.columns WHERE object_id = ? ORDER BY column_id", (oid[0][0],))]
        return {"inputs": ins, "outputs": outs, "selectable": True}

    def cast_text(self, expr):
        return f"CAST({expr} AS NVARCHAR(100))"

    context_defaults = {"date": ["CAST(GETDATE() AS date)", "GETDATE()"], "time": ["CAST(GETDATE() AS time)"],
                        "timestamp": ["GETDATE()", "SYSDATETIME()", "CURRENT_TIMESTAMP", "GETUTCDATE()"],
                        "text": ["SUSER_SNAME()", "USER_NAME()", "HOST_NAME()", "APP_NAME()"], "uuid": ["NEWID()", "NEWSEQUENTIALID()"], "any": ["NULL"]}

    key = "mssql"
    display = "Microsoft SQL Server"
    dialect = "mssql"
    supports_schemas = True
    quote_open, quote_close = "[", "]"
    multi_results = True
    module_hint = "pip install pyodbc   (+ Microsoft ODBC Driver 18 for SQL Server)  or: pip install pymssql"
    object_types = [M.TABLE, M.VIEW, M.PROCEDURE, M.FUNCTION, M.TRIGGER, M.SEQUENCE, M.SYNONYM, M.INDEX]
    params = [
        ParamSpec("host", "Server", "localhost"),
        ParamSpec("port", "Port", 1433, "int"),
        ParamSpec("instance", "Instance (e.g. SQLEXPRESS)", ""),
        ParamSpec("database", "Database", "master"),
        ParamSpec("auth", "Authentication", "SQL Server", "choice", choices=["SQL Server", "Windows"], strict=True),
        ParamSpec("user", "User", "sa"),
        ParamSpec("password", "Password", "", "password"),
        ParamSpec("odbc_driver", "ODBC driver", "(automatic)", "choice", choices=["(automatic)"] + ODBC_PREFERENCE,
                  help="(automatic) = the newest installed Microsoft ODBC driver"),
        ParamSpec("trust_cert", "Trust server certificate", True, "bool"),
    ]
    type_catalog = [("bit", ""), ("tinyint", ""), ("smallint", ""), ("int", ""), ("bigint", ""), ("decimal", "PS"),
                    ("numeric", "PS"), ("money", ""), ("smallmoney", ""), ("float", "P"), ("real", ""), ("char", "L"),
                    ("varchar", "L"), ("nchar", "L"), ("nvarchar", "L"), ("text", ""), ("ntext", ""), ("binary", "L"),
                    ("varbinary", "L"), ("image", ""), ("date", ""), ("time", "P"), ("datetime", ""), ("datetime2", "P"),
                    ("smalldatetime", ""), ("datetimeoffset", "P"), ("uniqueidentifier", ""), ("xml", ""), ("sql_variant", ""),
                    ("hierarchyid", ""), ("geography", ""), ("geometry", "")]
    data_types = ["int", "smallint", "tinyint", "bigint", "bit", "decimal(18,2)", "numeric(18,2)", "money",
                  "float", "real", "char(10)", "varchar(255)", "varchar(max)", "nchar(10)", "nvarchar(255)",
                  "nvarchar(max)", "text", "date", "time", "datetime", "datetime2", "datetimeoffset",
                  "uniqueidentifier", "varbinary(max)", "xml"]
    extra_keywords = ["GO", "IDENTITY", "NVARCHAR", "NOLOCK", "OUTPUT", "PRINT", "RAISERROR", "THROW",
                      "TRY", "CATCH", "WHILE", "BREAK", "CONTINUE", "EXEC", "EXECUTE", "SP_RENAME",
                      "SET NOCOUNT ON", "OFFSET", "FETCH NEXT", "ROWS ONLY", "APPLY", "CROSS APPLY",
                      "OUTER APPLY", "PIVOT", "UNPIVOT", "MERGE", "MATCHED", "CLUSTERED", "NONCLUSTERED",
                      "INCLUDE", "WITH (NOLOCK)", "TOP", "PERCENT", "@@IDENTITY", "@@ROWCOUNT", "@@ERROR"]
    functions = Driver.functions + ["GETDATE", "SYSDATETIME", "ISNULL", "CONVERT", "DATEADD", "DATEDIFF",
                                    "DATEPART", "FORMAT", "LEN", "CHARINDEX", "STUFF", "STRING_AGG",
                                    "SCOPE_IDENTITY", "NEWID", "ROW_NUMBER", "RANK", "IIF", "CONCAT",
                                    "OBJECT_ID", "OBJECT_NAME", "DB_NAME", "SUSER_SNAME", "TRY_CAST", "TRY_CONVERT"]

    def connect(self, params):
        self.params_used = dict(params)
        host = params.get("host") or "localhost"
        inst = (params.get("instance") or "").strip()
        port = params.get("port") or 1433
        try:
            mod = require("pyodbc")
            self.module = mod
            drv = params.get("odbc_driver") or "(automatic)"
            if drv.startswith("("):
                avail = mod.drivers()
                drv = next((d for d in ODBC_PREFERENCE if d in avail), None)
                if not drv:
                    raise DriverNotInstalled("No ODBC driver for SQL Server is installed.\n"
                                             "Install 'Microsoft ODBC Driver 18 for SQL Server'.")
            server = f"{host}\\{inst}" if inst else f"{host},{port}"
            cs = f"DRIVER={{{drv}}};SERVER={server};DATABASE={params.get('database') or 'master'};"
            if params.get("auth") == "Windows":
                cs += "Trusted_Connection=yes;"
            else:
                cs += f"UID={params.get('user') or ''};PWD={{{(params.get('password') or '').replace('}', '}}')}}};"
            if params.get("trust_cert", True):
                cs += "TrustServerCertificate=yes;"
            if "Native Client" in drv or drv.startswith("ODBC Driver"):
                cs += "MARS_Connection=yes;"  # allow several open result sets
            self.conn = mod.connect(cs, autocommit=True)
            self._pyodbc = True
        except DriverNotInstalled as e:
            try:
                mod = require("pymssql")
            except DriverNotInstalled:
                raise e
            self.module = mod
            server = f"{host}\\{inst}" if inst else host
            self.conn = mod.connect(server=server, port=str(port), user=params.get("user"),
                                    password=params.get("password"), database=params.get("database") or "master",
                                    autocommit=True)
            self._pyodbc = False
        self.server_version = "SQL Server " + str(self.scalar("SELECT CAST(SERVERPROPERTY('ProductVersion') AS varchar(50))"))
        self.after_connect()

    def check_sql(self, sql):
        from ..core.sqlparams import replace_params
        q, _ = replace_params(sql.strip().rstrip(";"), lambda i, name: "NULL")
        if re.match(r"^\s*(USE|SET|GO|BACKUP|RESTORE)\b", q, re.I):
            return None
        cur = self.conn.cursor()
        try:
            cur.execute("SET NOEXEC ON")
            try:
                cur.execute(q)
            except Exception as e:  # noqa: BLE001
                return str(e)
            finally:
                try:
                    cur.execute("SET NOEXEC OFF")
                except Exception:
                    pass
        except Exception:
            return None
        finally:
            try:
                cur.close()
            except Exception:
                pass
        return None

    def set_autocommit(self, on):
        self.autocommit = on
        if self.conn is not None:
            if getattr(self, "_pyodbc", True):
                self.conn.autocommit = on
            else:
                self.conn.autocommit(on)

    def list_schemas(self, system=False):
        if system:
            return [r[0] for r in self.query("SELECT s.name FROM sys.schemas s WHERE s.schema_id < 16384 ORDER BY s.name")]
        return [r[0] for r in self.query(
            "SELECT s.name FROM sys.schemas s WHERE s.schema_id < 16384 AND s.name NOT IN "
            "('sys','INFORMATION_SCHEMA','guest') ORDER BY s.name")]

    def system_objects(self, schema=None):
        rows = self.query("SELECT name, type FROM sys.all_objects WHERE is_ms_shipped = 1 AND type IN ('U','V','S') "
                          "AND SCHEMA_NAME(schema_id) = ? ORDER BY name", (schema or self.default_schema(),))
        return [DbObject(r[0], M.VIEW if r[1].strip() == "V" else M.TABLE, schema) for r in rows]

    def get_referencing(self, table, schema=None):
        rows = self.query(
            "SELECT fk.name, SCHEMA_NAME(t.schema_id), t.name, pc.name, rc.name "
            "FROM sys.foreign_keys fk JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
            "JOIN sys.tables t ON t.object_id = fk.parent_object_id "
            "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id AND pc.column_id = fkc.parent_column_id "
            "JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id AND rc.column_id = fkc.referenced_column_id "
            "WHERE fk.referenced_object_id = OBJECT_ID(?) ORDER BY t.name, fk.name, fkc.constraint_column_id",
            (self._oid_name(table, schema),))
        return self._group_referencing(rows)

    def default_schema(self):
        return self.scalar("SELECT SCHEMA_NAME()") or "dbo"

    def list_objects(self, otype, schema=None):
        schema = schema or self.default_schema()
        if otype == M.TRIGGER:
            rows = self.query(
                "SELECT t.name, OBJECT_NAME(t.parent_id) FROM sys.triggers t JOIN sys.objects o ON o.object_id = t.parent_id "
                "WHERE t.parent_class = 1 AND SCHEMA_NAME(o.schema_id) = ? ORDER BY t.name", (schema,))
            return [DbObject(r[0], otype, schema, parent=r[1]) for r in rows]
        if otype == M.INDEX:
            rows = self.query(
                "SELECT i.name, o.name FROM sys.indexes i JOIN sys.objects o ON o.object_id = i.object_id "
                "WHERE o.type = 'U' AND i.name IS NOT NULL AND SCHEMA_NAME(o.schema_id) = ? ORDER BY o.name, i.name",
                (schema,))
            return [DbObject(r[0], otype, schema, parent=r[1]) for r in rows]
        if otype == M.SEQUENCE:
            rows = self.query("SELECT name FROM sys.sequences WHERE SCHEMA_NAME(schema_id) = ? ORDER BY name", (schema,))
            return [DbObject(r[0], otype, schema) for r in rows]
        types = {M.TABLE: "('U')", M.VIEW: "('V')", M.PROCEDURE: "('P','PC')",
                 M.FUNCTION: "('FN','IF','TF','FS','FT')", M.SYNONYM: "('SN')"}.get(otype)
        if not types:
            return []
        rows = self.query(f"SELECT name FROM sys.objects WHERE type IN {types} AND is_ms_shipped = 0 "
                          "AND SCHEMA_NAME(schema_id) = ? ORDER BY name", (schema,))
        return [DbObject(r[0], otype, schema) for r in rows]

    def _oid_name(self, table, schema):
        return f"{self.quote(schema or self.default_schema())}.{self.quote(table)}"

    def domain_base_type(self, name, schema=None):
        r = self.query("SELECT bt.name, t.max_length, t.precision, t.scale FROM sys.types t "
                       "JOIN sys.types bt ON bt.user_type_id = t.system_type_id WHERE t.is_user_defined = 1 AND t.name = ?", (name,))
        if not r:
            return None
        b, ln, prec, sc = r[0]
        b = b.upper()
        if b in ("VARCHAR", "CHAR", "VARBINARY", "BINARY"):
            return f"{b}({'MAX' if ln == -1 else ln})"
        if b in ("NVARCHAR", "NCHAR"):
            return f"{b}({'MAX' if ln == -1 else ln // 2})"
        if b in ("DECIMAL", "NUMERIC"):
            return f"{b}({prec},{sc})"
        return b

    def list_domains(self, schema=None):
        try:
            return [r[0] for r in self.query("SELECT name FROM sys.types WHERE is_user_defined = 1 AND is_table_type = 0 ORDER BY name")]
        except Exception:
            return []

    def script_item(self, sql, code):
        return sql.strip().rstrip(";") + ("" if code else ";") + "\nGO"

    def get_columns(self, table, schema=None):
        rows = self.query(
            "SELECT c.name, TYPE_NAME(c.user_type_id), c.max_length, c.precision, c.scale, c.is_nullable, "
            "OBJECT_DEFINITION(c.default_object_id), c.is_identity, c.column_id, "
            "CAST(ic.seed_value AS bigint), CAST(ic.increment_value AS bigint), cc.definition, "
            "CAST(ep.value AS nvarchar(4000)) "
            "FROM sys.columns c "
            "LEFT JOIN sys.identity_columns ic ON ic.object_id = c.object_id AND ic.column_id = c.column_id "
            "LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id "
            "LEFT JOIN sys.extended_properties ep ON ep.major_id = c.object_id AND ep.minor_id = c.column_id "
            " AND ep.name = 'MS_Description' "
            "WHERE c.object_id = OBJECT_ID(?) ORDER BY c.column_id", (self._oid_name(table, schema),))
        pk = set(self.get_primary_key(table, schema))
        out = []
        for name, t, ml, prec, scale, nul, dflt, ident, cid, seed, inc, comp, comment in rows:
            tl = (t or "").lower()
            if tl in ("varchar", "char", "varbinary", "binary"):
                typ = f"{t}({'max' if ml == -1 else ml})"
            elif tl in ("nvarchar", "nchar"):
                typ = f"{t}({'max' if ml == -1 else ml // 2})"
            elif tl in ("decimal", "numeric"):
                typ = f"{t}({prec},{scale})"
            elif tl in ("datetime2", "time", "datetimeoffset") and scale != 7:
                typ = f"{t}({scale})"
            else:
                typ = t
            col = Column(name, typ, bool(nul), strip_parens(text_value(dflt)), name in pk, bool(ident), comment, cid,
                         computed=text_value(comp) or None)
            col.identity = (seed, inc) if ident else None
            out.append(col)
        return out

    def get_primary_key(self, table, schema=None):
        rows = self.query(
            "SELECT c.name FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id = i.object_id "
            "AND ic.index_id = i.index_id JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
            "WHERE i.is_primary_key = 1 AND i.object_id = OBJECT_ID(?) ORDER BY ic.key_ordinal",
            (self._oid_name(table, schema),))
        return [r[0] for r in rows]

    def get_indexes(self, table, schema=None):
        rows = self.query(
            "SELECT i.name, c.name, i.is_unique, i.is_primary_key FROM sys.indexes i "
            "JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id "
            "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
            "WHERE i.object_id = OBJECT_ID(?) AND i.name IS NOT NULL AND ic.is_included_column = 0 "
            "ORDER BY i.name, ic.key_ordinal", (self._oid_name(table, schema),))
        return _group_indexes(rows)

    def get_foreign_keys(self, table, schema=None):
        rows = self.query(
            "SELECT fk.name, pc.name, SCHEMA_NAME(rt.schema_id), rt.name, rc.name, "
            "fk.delete_referential_action_desc, fk.update_referential_action_desc "
            "FROM sys.foreign_keys fk JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
            "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id AND pc.column_id = fkc.parent_column_id "
            "JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id AND rc.column_id = fkc.referenced_column_id "
            "JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id "
            "WHERE fk.parent_object_id = OBJECT_ID(?) ORDER BY fk.name, fkc.constraint_column_id",
            (self._oid_name(table, schema),))
        fks: dict = {}
        for name, col, rs, rt, rcol, od, ou in rows:
            fk = fks.setdefault(name, ForeignKey(name, [], rt, [], rs, (od or "").replace("_", " "),
                                                 (ou or "").replace("_", " ")))
            fk.columns.append(col)
            fk.ref_columns.append(rcol)
        return list(fks.values())

    def get_ddl(self, obj):
        s = obj.schema or self.default_schema()
        if obj.type == M.TABLE:
            ddl = self.table_ddl(obj.name, s).replace(";\n", "\nGO\n")
            return ddl.rstrip().rstrip(";") + "\nGO"
        if obj.type in (M.VIEW, M.PROCEDURE, M.FUNCTION, M.TRIGGER):
            d = self.scalar("SELECT definition FROM sys.sql_modules WHERE object_id = OBJECT_ID(?)",
                            (self._oid_name(obj.name, s),))
            return (text_value(d) or "-- definition is encrypted or not available").strip()
        if obj.type == M.SEQUENCE:
            r = self.query("SELECT TYPE_NAME(user_type_id), CAST(start_value AS bigint), CAST(increment AS bigint), "
                           "CAST(current_value AS bigint), is_cycling FROM sys.sequences WHERE object_id = OBJECT_ID(?)",
                           (self._oid_name(obj.name, s),))
            if r:
                t, st, inc, cur, cyc = r[0]
                return (f"CREATE SEQUENCE {self.qname(obj.name, s)} AS {t}\n  START WITH {st}\n  INCREMENT BY {inc}"
                        f"{chr(10) + '  CYCLE' if cyc else ''};\n-- current value: {cur}")
        if obj.type == M.SYNONYM:
            b = self.scalar("SELECT base_object_name FROM sys.synonyms WHERE object_id = OBJECT_ID(?)",
                            (self._oid_name(obj.name, s),))
            return f"CREATE SYNONYM {self.qname(obj.name, s)} FOR {b};"
        if obj.type == M.INDEX:
            idx = next((i for i in self.get_indexes(obj.parent, s) if i.name == obj.name), None)
            return self.create_index_sql(obj.parent, s, idx)[0] + ";" if idx else ""
        return super().get_ddl(obj)

    def object_source(self, obj):
        return self.get_ddl(obj)

    def apply_source(self, obj, source):
        src = source.strip()
        if obj.name and obj.type in (M.VIEW, M.PROCEDURE, M.FUNCTION, M.TRIGGER):
            src = re.sub(r"\bCREATE\s+(?!OR\s+ALTER)(PROC|PROCEDURE|VIEW|FUNCTION|TRIGGER)\b",
                         lambda m: "ALTER " + m.group(1), src, count=1, flags=re.I)
        # strip a trailing GO
        src = re.sub(r"\n\s*GO\s*$", "", src, flags=re.I)
        return [src]

    # ------------------------------------------------------------------ DDL generation
    def computed_def(self, c):
        return f"{self.quote(c.name)} AS {self.paren_expr(c.computed)}"

    def col_def(self, c):
        if c.computed:
            return self.computed_def(c)
        s = f"{self.quote(c.name)} {c.type}"
        if c.autoinc:
            seed = getattr(c, "identity", None) or (1, 1)
            s += f" IDENTITY({seed[0]},{seed[1]})"
        if c.default not in (None, ""):
            s += f" DEFAULT {c.default}"
        s += " NULL" if c.nullable else " NOT NULL"
        return s

    def _drop_default(self, table, schema, col):
        t = self._oid_name(table, schema).replace("'", "''")
        return [("DECLARE @n sysname; SELECT @n = d.name FROM sys.default_constraints d "
                 "JOIN sys.columns c ON c.default_object_id = d.object_id "
                 f"WHERE d.parent_object_id = OBJECT_ID('{t}') AND c.name = '{col.replace(chr(39), chr(39) * 2)}'; "
                 f"IF @n IS NOT NULL EXEC('ALTER TABLE {t} DROP CONSTRAINT ' + QUOTENAME(@n))")]

    def drop_column_sql(self, table, schema, col):
        return self._drop_default(table, schema, col) + [
            f"ALTER TABLE {self.qname(table, schema)} DROP COLUMN {self.quote(col)}"]

    def rename_column_sql(self, table, schema, old, new):
        t = f"{schema or self.default_schema()}.{table}.{old}".replace("'", "''")
        return [f"EXEC sp_rename '{t}', '{new.replace(chr(39), chr(39) * 2)}', 'COLUMN'"]

    def alter_column_sql(self, table, schema, old, new):
        if self._computed_changed(old, new):
            return self.alter_computed_sql(table, schema, old, new)
        if new.computed:
            return self.rename_column_sql(table, schema, old.name, new.name) if new.name != old.name else []
        out = []
        if new.name != old.name:
            out += self.rename_column_sql(table, schema, old.name, new.name)
        if new.type.replace(" ", "").lower() != old.type.replace(" ", "").lower() or new.nullable != old.nullable:
            out.append(f"ALTER TABLE {self.qname(table, schema)} ALTER COLUMN {self.quote(new.name)} {new.type} "
                       f"{'NULL' if new.nullable else 'NOT NULL'}")
        if (new.default or "") != (old.default or ""):
            out += self._drop_default(table, schema, new.name)
            if new.default:
                out.append(f"ALTER TABLE {self.qname(table, schema)} ADD DEFAULT {new.default} FOR {self.quote(new.name)}")
        return out

    def rename_table_sql(self, table, schema, new):
        t = f"{schema or self.default_schema()}.{table}".replace("'", "''")
        return [f"EXEC sp_rename '{t}', '{new.replace(chr(39), chr(39) * 2)}'"]

    def drop_index_sql(self, table, schema, name):
        return [f"DROP INDEX {self.quote(name)} ON {self.qname(table, schema)}"]

    def explain(self, sql):
        cur = self.conn.cursor()
        rows = []
        try:
            cur.execute("SET SHOWPLAN_TEXT ON")
            cur.execute(sql)
            while True:
                if cur.description:
                    rows += [tuple(r) for r in cur.fetchall()]
                if not cur.nextset():
                    break
        finally:
            try:
                cur.execute("SET SHOWPLAN_TEXT OFF")
            finally:
                cur.close()
        return [ResultSet(["StmtText"], [(r[0],) for r in rows])]

    def new_object_template(self, otype, schema=None):
        q = lambda n: self.qname(n, schema or "dbo")  # noqa: E731
        t = {
            M.VIEW: f"CREATE VIEW {q('NewView')}\nAS\nSELECT 1 AS X",
            M.PROCEDURE: f"CREATE PROCEDURE {q('NewProcedure')}\n  @Id int\nAS\nBEGIN\n  SET NOCOUNT ON;\n  SELECT @Id AS Id;\nEND",
            M.FUNCTION: f"CREATE FUNCTION {q('NewFunction')}(@a int)\nRETURNS int\nAS\nBEGIN\n  RETURN @a * 2;\nEND",
            M.TRIGGER: (f"CREATE TRIGGER {q('NewTrigger')}\nON {q('<table>')}\nAFTER INSERT, UPDATE\nAS\nBEGIN\n"
                        "  SET NOCOUNT ON;\nEND"),
            M.SEQUENCE: f"CREATE SEQUENCE {q('NewSequence')} AS int START WITH 1 INCREMENT BY 1",
            M.SYNONYM: f"CREATE SYNONYM {q('NewSynonym')} FOR dbo.<object>",
        }
        return t.get(otype, super().new_object_template(otype, schema))
