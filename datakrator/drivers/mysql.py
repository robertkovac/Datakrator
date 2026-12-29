"""MySQL / MariaDB driver (PyMySQL or mysql-connector-python)."""
from __future__ import annotations

from .base import Column, DbObject, Driver, DriverNotInstalled, InfoSchemaMixin, M, ParamSpec, require, _group_fks, _group_indexes


class MySQLDriver(InfoSchemaMixin, Driver):
    def cast_text(self, expr):
        return f"CAST({expr} AS CHAR)"

    context_defaults = {"date": ["(CURRENT_DATE)"], "time": ["(CURRENT_TIME)"], "timestamp": ["CURRENT_TIMESTAMP", "NOW()"],
                        "text": ["(CURRENT_USER())", "(UUID())"], "any": ["NULL"]}


    def cancel(self):
        """KILL QUERY through a second connection (the running statement ends, the connection stays)"""
        try:
            tid = self.conn.thread_id() if callable(getattr(self.conn, "thread_id", None)) else self.conn.connection_id
            other = type(self)()
            other.connect(self.params_used)
            try:
                other.run(f"KILL QUERY {int(tid)}")
            finally:
                other.close()
            return True
        except Exception:      # noqa: BLE001
            return False

    def null_of(self, typ):
        return "NULL"

    key = "mysql"
    display = "MySQL / MariaDB"
    dialect = "mysql"
    supports_schemas = True
    quote_open = quote_close = "`"
    module_hint = "pip install pymysql"
    object_types = [M.TABLE, M.VIEW, M.PROCEDURE, M.FUNCTION, M.TRIGGER, M.EVENT, M.INDEX]
    params = [
        ParamSpec("host", "Server", "localhost"),
        ParamSpec("port", "Port", 3306, "int"),
        ParamSpec("database", "Default database (schema)", ""),
        ParamSpec("user", "User", "root"),
        ParamSpec("password", "Password", "", "password"),
        ParamSpec("charset", "Character set", "utf8mb4", "choice",
                  choices=["utf8mb4", "utf8mb3", "latin1", "latin2", "cp1250", "ascii"]),
    ]
    type_catalog = [("TINYINT", "P"), ("SMALLINT", "P"), ("MEDIUMINT", "P"), ("INT", "P"), ("BIGINT", "P"), ("DECIMAL", "PS"),
                    ("FLOAT", ""), ("DOUBLE", ""), ("BIT", "P"), ("BOOLEAN", ""), ("CHAR", "L"), ("VARCHAR", "L"),
                    ("BINARY", "L"), ("VARBINARY", "L"), ("TINYTEXT", ""), ("TEXT", ""), ("MEDIUMTEXT", ""), ("LONGTEXT", ""),
                    ("TINYBLOB", ""), ("BLOB", ""), ("MEDIUMBLOB", ""), ("LONGBLOB", ""), ("DATE", ""), ("TIME", "P"),
                    ("DATETIME", "P"), ("TIMESTAMP", "P"), ("YEAR", ""), ("JSON", ""), ("ENUM", "L"), ("SET", "L")]
    data_types = ["INT", "TINYINT", "SMALLINT", "BIGINT", "DECIMAL(15,2)", "FLOAT", "DOUBLE",
                  "CHAR(10)", "VARCHAR(255)", "TEXT", "MEDIUMTEXT", "LONGTEXT", "DATE", "TIME",
                  "DATETIME", "TIMESTAMP", "YEAR", "BOOLEAN", "BLOB", "LONGBLOB", "JSON", "ENUM('a','b')"]
    extra_keywords = ["AUTO_INCREMENT", "ENGINE", "CHARSET", "COLLATE", "SHOW", "DATABASES", "TABLES",
                      "DESCRIBE", "EXPLAIN", "DELIMITER", "UNSIGNED", "ZEROFILL", "REPLACE", "IGNORE",
                      "DUPLICATE", "STRAIGHT_JOIN", "SQL_CALC_FOUND_ROWS", "REGEXP", "RLIKE", "INTERVAL",
                      "CALL", "DETERMINISTIC", "READS SQL DATA", "MODIFIES SQL DATA", "DEFINER", "EVENT",
                      "SCHEDULE", "EVERY", "LOOP", "LEAVE", "ITERATE", "REPEAT", "UNTIL", "WHILE", "ELSEIF",
                      "HANDLER", "SIGNAL", "SQLSTATE", "USE"]
    functions = Driver.functions + ["NOW", "CONCAT", "CONCAT_WS", "IFNULL", "IF", "DATE_FORMAT",
                                    "STR_TO_DATE", "DATE_ADD", "DATE_SUB", "DATEDIFF", "GROUP_CONCAT",
                                    "LAST_INSERT_ID", "JSON_EXTRACT", "LENGTH", "CHAR_LENGTH", "REPLACE",
                                    "UUID", "FOUND_ROWS", "CURDATE", "CURTIME", "UNIX_TIMESTAMP"]

    def connect(self, params):
        self.params_used = dict(params)
        try:
            mod = require("pymysql")
            self.conn = mod.connect(host=params.get("host") or "localhost", port=int(params.get("port") or 3306),
                                    user=params.get("user"), password=params.get("password") or "",
                                    database=params.get("database") or None,
                                    charset=params.get("charset") or "utf8mb4")
        except DriverNotInstalled:
            mod = require("mysql.connector")
            self.conn = mod.connect(host=params.get("host") or "localhost", port=int(params.get("port") or 3306),
                                    user=params.get("user"), password=params.get("password") or "",
                                    database=params.get("database") or None,
                                    charset=params.get("charset") or "utf8mb4")
        self.module = mod
        self.server_version = "MySQL " + str(self.scalar("SELECT VERSION()"))
        self._schema = params.get("database") or self.scalar("SELECT DATABASE()")
        self.after_connect()

    def set_autocommit(self, on):
        self.autocommit = on
        if self.conn is not None:
            try:
                self.conn.autocommit(on)          # PyMySQL
            except TypeError:
                self.conn.autocommit = on         # mysql-connector

    def list_schemas(self, system=False):
        names = [r[0] for r in self.query("SHOW DATABASES")]
        if not system:
            names = [n for n in names if n.lower() not in ('information_schema','mysql','performance_schema','sys')]
        return names

    def get_referencing(self, table, schema=None):
        rows = self.query(
            "SELECT CONSTRAINT_NAME, TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, REFERENCED_COLUMN_NAME "
            "FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE WHERE REFERENCED_TABLE_SCHEMA = ? AND REFERENCED_TABLE_NAME = ? "
            "ORDER BY TABLE_NAME, CONSTRAINT_NAME, ORDINAL_POSITION", (schema or self._schema, table))
        return self._group_referencing(rows)

    def drop_fk_sql(self, table, schema, name):
        return [f"ALTER TABLE {self.qname(table, schema)} DROP FOREIGN KEY {self.quote(name)}"]

    def drop_pk_sql(self, table, schema):
        return [f"ALTER TABLE {self.qname(table, schema)} DROP PRIMARY KEY"] if self.get_pk_name(table, schema) else []

    def add_pk_sql(self, table, schema, cols):
        return [f"ALTER TABLE {self.qname(table, schema)} ADD PRIMARY KEY ({', '.join(self.quote(c) for c in cols)})"]

    def default_schema(self):
        return self._schema

    def set_current_schema(self, schema):
        cur = self.conn.cursor()
        try:
            cur.execute(f"USE {self.quote(schema)}")
        finally:
            cur.close()
        self._schema = schema

    def list_objects(self, otype, schema=None):
        schema = schema or self._schema
        if otype in (M.TABLE, M.VIEW):
            tt = "BASE TABLE" if otype == M.TABLE else "VIEW"
            rows = self.query("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = ? "
                              "AND TABLE_TYPE = ? ORDER BY TABLE_NAME", (schema, tt))
            return [DbObject(r[0], otype, schema) for r in rows]
        if otype in (M.PROCEDURE, M.FUNCTION):
            rows = self.query("SELECT ROUTINE_NAME FROM INFORMATION_SCHEMA.ROUTINES WHERE ROUTINE_SCHEMA = ? "
                              "AND ROUTINE_TYPE = ? ORDER BY ROUTINE_NAME", (schema, otype.upper()))
            return [DbObject(r[0], otype, schema) for r in rows]
        if otype == M.TRIGGER:
            rows = self.query("SELECT TRIGGER_NAME, EVENT_OBJECT_TABLE FROM INFORMATION_SCHEMA.TRIGGERS "
                              "WHERE TRIGGER_SCHEMA = ? ORDER BY TRIGGER_NAME", (schema,))
            return [DbObject(r[0], otype, schema, parent=r[1]) for r in rows]
        if otype == M.EVENT:
            rows = self.query("SELECT EVENT_NAME FROM INFORMATION_SCHEMA.EVENTS WHERE EVENT_SCHEMA = ? "
                              "ORDER BY EVENT_NAME", (schema,))
            return [DbObject(r[0], otype, schema) for r in rows]
        if otype == M.INDEX:
            rows = self.query("SELECT DISTINCT INDEX_NAME, TABLE_NAME FROM INFORMATION_SCHEMA.STATISTICS "
                              "WHERE TABLE_SCHEMA = ? ORDER BY TABLE_NAME, INDEX_NAME", (schema,))
            return [DbObject(r[0], otype, schema, parent=r[1]) for r in rows]
        return []

    def get_columns(self, table, schema=None):
        schema = schema or self._schema
        sel = ("SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_KEY, EXTRA, COLUMN_COMMENT, "
               "ORDINAL_POSITION, DATA_TYPE, {gen} FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? "
               "ORDER BY ORDINAL_POSITION")
        try:
            rows = self.query(sel.format(gen="GENERATION_EXPRESSION"), (schema, table))
        except Exception:      # MySQL < 5.7 / old MariaDB
            rows = self.query(sel.format(gen="NULL"), (schema, table))
        cols = []
        for name, ctype, nul, dflt, key, extra, comment, pos, dtype, gen in rows:
            if dflt is not None and str(dflt).strip().upper() == "NULL":
                dflt = None          # MariaDB reports "no default" as the text NULL
            if gen and "GENERATED" in (_s(extra) or "").upper():
                cols.append(Column(name, _s(ctype), nul == "YES", None, key == "PRI", False, _s(comment) or None, pos,
                                   computed=_s(gen)))
                continue
            if dflt is not None and not str(dflt).upper().startswith(("CURRENT_", "NULL")) \
                    and dtype not in ("int", "bigint", "smallint", "tinyint", "decimal", "float", "double") \
                    and not str(dflt).startswith("'"):
                dflt = "'" + str(dflt).replace("'", "''") + "'"
            cols.append(Column(name, _s(ctype), nul == "YES", None if dflt is None else str(dflt), key == "PRI",
                               "auto_increment" in (_s(extra) or ""), _s(comment) or None, pos))
        return cols

    def get_primary_key(self, table, schema=None):
        return self._is_pk(table, schema or self._schema)

    def get_foreign_keys(self, table, schema=None):
        rows = self.query(
            "SELECT k.CONSTRAINT_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_SCHEMA, k.REFERENCED_TABLE_NAME, "
            "k.REFERENCED_COLUMN_NAME, rc.DELETE_RULE, rc.UPDATE_RULE "
            "FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE k JOIN INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS rc "
            " ON rc.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA AND rc.CONSTRAINT_NAME = k.CONSTRAINT_NAME "
            " AND rc.TABLE_NAME = k.TABLE_NAME "
            "WHERE k.TABLE_SCHEMA = ? AND k.TABLE_NAME = ? AND k.REFERENCED_TABLE_NAME IS NOT NULL "
            "ORDER BY k.CONSTRAINT_NAME, k.ORDINAL_POSITION", (schema or self._schema, table))
        return _group_fks(rows)

    def get_indexes(self, table, schema=None):
        rows = self.query("SELECT INDEX_NAME, COLUMN_NAME, NON_UNIQUE = 0, INDEX_NAME = 'PRIMARY' "
                          "FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? "
                          "ORDER BY INDEX_NAME, SEQ_IN_INDEX", (schema or self._schema, table))
        return _group_indexes(rows)

    def get_ddl(self, obj):
        kw = {M.TABLE: ("TABLE", 1), M.VIEW: ("VIEW", 1), M.PROCEDURE: ("PROCEDURE", 2),
              M.FUNCTION: ("FUNCTION", 2), M.TRIGGER: ("TRIGGER", 2), M.EVENT: ("EVENT", 3)}.get(obj.type)
        if obj.type == M.INDEX:
            idx = next((i for i in self.get_indexes(obj.parent, obj.schema) if i.name == obj.name), None)
            return self.create_index_sql(obj.parent, obj.schema, idx)[0] + ";" if idx else ""
        if not kw:
            return super().get_ddl(obj)
        rows = self.query(f"SHOW CREATE {kw[0]} {self.qname(obj.name, obj.schema)}")
        return (_s(rows[0][kw[1]]) or "") if rows else ""

    def object_source(self, obj):
        return self.get_ddl(obj)

    def apply_source(self, obj, source):
        src = source.strip().rstrip(";")
        if obj.type == M.VIEW:
            import re
            src = re.sub(r"^\s*CREATE\s+(ALGORITHM\s*=\s*\w+\s+)?(DEFINER\s*=\s*\S+\s+)?(SQL\s+SECURITY\s+\w+\s+)?VIEW",
                         lambda m: "CREATE OR REPLACE " + (m.group(1) or "") + (m.group(3) or "") + "VIEW",
                         src, count=1, flags=re.I)
            return [src]
        kw = {M.PROCEDURE: "PROCEDURE", M.FUNCTION: "FUNCTION", M.TRIGGER: "TRIGGER", M.EVENT: "EVENT"}.get(obj.type)
        if kw and obj.name:
            return [f"DROP {kw} IF EXISTS {self.qname(obj.name, obj.schema)}", src]
        return [src]

    def drop_index_sql(self, table, schema, name):
        if name == "PRIMARY":
            return [f"ALTER TABLE {self.qname(table, schema)} DROP PRIMARY KEY"]
        return [f"DROP INDEX {self.quote(name)} ON {self.qname(table, schema)}"]

    def col_def(self, c):
        if c.computed:
            s = self.computed_def(c)
            if c.comment:
                s += " COMMENT '" + c.comment.replace("'", "''") + "'"
            return s
        s = f"{self.quote(c.name)} {c.type}"
        if not c.nullable:
            s += " NOT NULL"
        if c.autoinc:
            s += " AUTO_INCREMENT"
        if c.default not in (None, ""):
            s += f" DEFAULT {c.default}"
        if c.comment:
            s += " COMMENT '" + c.comment.replace("'", "''") + "'"
        return s

    def add_column_sql(self, table, schema, col):
        return [f"ALTER TABLE {self.qname(table, schema)} ADD COLUMN {self.col_def(col)}"]

    def alter_column_sql(self, table, schema, old, new):
        t = self.qname(table, schema)
        if new.name != old.name:
            return [f"ALTER TABLE {t} CHANGE COLUMN {self.quote(old.name)} {self.col_def(new)}"]
        return [f"ALTER TABLE {t} MODIFY COLUMN {self.col_def(new)}"]

    def reorder_columns_sql(self, table, schema, cols):
        out = []
        prev = None
        for c in cols:
            pos = f" AFTER {self.quote(prev)}" if prev else " FIRST"
            out.append(f"ALTER TABLE {self.qname(table, schema)} MODIFY COLUMN {self.col_def(c)}{pos}")
            prev = c.name
        return out

    def script_item(self, sql, code):
        if not code:
            return super().script_item(sql, code)
        return f"DELIMITER $$\n{sql.strip().rstrip(';')}$$\nDELIMITER ;"

    def rename_table_sql(self, table, schema, new):
        return [f"RENAME TABLE {self.qname(table, schema)} TO {self.qname(new, schema)}"]

    def explain_sql(self, sql):
        return "EXPLAIN " + sql

    def new_object_template(self, otype, schema=None):
        q = lambda n: self.qname(n, schema)  # noqa: E731
        t = {
            M.VIEW: f"CREATE VIEW {q('new_view')} AS\nSELECT 1 AS x",
            M.PROCEDURE: f"CREATE PROCEDURE {q('new_procedure')}(IN p_id INT)\nBEGIN\n  SELECT p_id;\nEND",
            M.FUNCTION: f"CREATE FUNCTION {q('new_function')}(a INT) RETURNS INT\nDETERMINISTIC\nBEGIN\n  RETURN a * 2;\nEND",
            M.TRIGGER: f"CREATE TRIGGER {q('new_trigger')}\nBEFORE INSERT ON {q('<table>')}\nFOR EACH ROW\nBEGIN\n  SET NEW.created = NOW();\nEND",
            M.EVENT: f"CREATE EVENT {q('new_event')}\nON SCHEDULE EVERY 1 DAY\nDO\n  DELETE FROM log WHERE created < NOW() - INTERVAL 30 DAY",
        }
        return t.get(otype, super().new_object_template(otype, schema))


def _s(v):
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "replace")
    return v
