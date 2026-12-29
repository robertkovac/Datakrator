"""Backup (dump) of a database into a file and its restore.

Formats
  * SQL (.sql, text): one script for the same database system – domains / sequences, tables (in the order of their
    foreign keys), the data as INSERT statements (with COMMIT every n rows), keys and indexes after the data, then
    views, procedures, functions, triggers. Lines "-- @dbw …" carry the description of the dump (tables, objects) and
    mark the sections, so that the restore knows what it does and can check that the file is complete.
  * ZIP (.zip): manifest.json (description of every table and object with the statements), schema.sql (the
    structure as a readable script) and data/NNNN.jsonl (the rows as JSON with their types). A ZIP dump can also be
    restored into another database system: the tables are created with the types of that system (code objects can
    not be translated and are listed in the report).

Restore: into an existing connection (or a new SQLite / Firebird database). Existing tables: stop, drop and create
again, or keep them and add / replace the rows. Errors stop the restore or are listed in the report; views,
procedures and triggers that depend on each other are tried again until nothing more succeeds.
"""
from __future__ import annotations

import base64
import datetime as _dt
import io
import json
import os
import re
import time
import uuid
import zipfile
from decimal import Decimal

from . import dbtools as T
from . import model as M
from .migrate import type_info
from .model import Column, DbObject, ForeignKey, Index
from .sqlsplit import split_sql

FORMAT = "dbw-dump"
VERSION = 1
PRE_TYPES = [M.DOMAIN, M.SEQUENCE, M.EXCEPTION, M.TYPE]
CODE_TYPES = [M.VIEW, M.MVIEW, M.FUNCTION, M.PROCEDURE, M.PACKAGE, M.PACKAGE_BODY, M.TRIGGER, M.EVENT, M.SYNONYM]
SECTIONS = ("pre", "tables", "data", "post", "code", "finish")
DEFAULT_OPTIONS = {
    "format": "sql",          # sql | zip
    "path": "",
    "structure": True,        # tables, keys, indexes, domains, sequences
    "data": True,
    "code": True,             # views, procedures, functions, triggers …
    "drops": False,           # SQL: DROP statements before the CREATE ones
    "commit_every": 1000,     # SQL: COMMIT after this many rows
    "snapshot": True,         # the data of all tables as at one moment
    "strip_definer": True,    # MySQL: no DEFINER=… in views / routines (restore by another user)
}
RESTORE_OPTIONS = {
    "structure": True, "data": True, "code": True,
    "existing": "stop",       # stop | drop (drop and create again) | append (keep the table, add rows) | replace (empty it first)
    "on_error": "continue",   # stop | continue (errors are listed in the report)
    "batch": 1000,
}


def _opts(o, defaults):
    out = dict(defaults)
    out.update({k: v for k, v in (o or {}).items() if k in defaults})
    return out


# ============================================================================ values in the ZIP format
def enc(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else {"f": str(v)}
    if isinstance(v, Decimal):
        return {"d": str(v)}
    if isinstance(v, _dt.datetime):
        return {"ts": v.isoformat()}
    if isinstance(v, _dt.date):
        return {"date": v.isoformat()}
    if isinstance(v, _dt.time):
        return {"t": v.isoformat()}
    if isinstance(v, _dt.timedelta):
        return {"td": v.total_seconds()}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"b": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, uuid.UUID):
        return str(v)
    return str(v)


def dec(v):
    if not isinstance(v, dict):
        return v
    if "d" in v:
        return Decimal(v["d"])
    if "ts" in v:
        return _dt.datetime.fromisoformat(v["ts"])
    if "date" in v:
        return _dt.date.fromisoformat(v["date"])
    if "t" in v:
        return _dt.time.fromisoformat(v["t"])
    if "b" in v:
        return base64.b64decode(v["b"])
    if "f" in v:
        return float(v["f"])
    if "td" in v:
        return _dt.timedelta(seconds=v["td"])
    return v


# ============================================================================ backup
def _col_json(c: Column, ti) -> dict:
    return {"name": c.name, "type": c.type, "nullable": c.nullable, "default": c.default, "pk": c.pk, "autoinc": c.autoinc,
            "computed": c.computed, "charset": c.charset, "collation": c.collation, "comment": c.comment,
            "fam": ti.fam, "base": ti.raw if ti.raw != c.type else None,
            "base_type": _base_text(ti)}


def _base_text(ti):
    """the type of a domain column, for the restore into another system"""
    if ti.fam == "char":
        return f"{ti.base}({ti.length})"
    if ti.fam == "exact":
        return f"{ti.base}({ti.prec},{ti.scale})"
    return ti.base


def _json_col(j: dict) -> Column:
    return Column(j["name"], j["type"], j.get("nullable", True), j.get("default"), j.get("pk", False), j.get("autoinc", False),
                  j.get("comment"), 0, j.get("computed"), j.get("charset"), j.get("collation"))


def _pg_internal_sequences(d, schema):
    """sequences of identity columns (created with their table)"""
    try:
        return {r[0] for r in d.query("SELECT c.relname FROM pg_class c JOIN pg_depend dp ON dp.objid = c.oid AND dp.deptype = 'i' "
                                      "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'S' AND n.nspname = ?",
                                      (schema or d.default_schema(),))}
    except Exception:      # noqa: BLE001
        T._try(d.rollback, None)
        return set()
    finally:
        T.end_read(d)


def _fb_check_triggers(d):
    try:
        return {r[0].strip() for r in d.query("SELECT RDB$TRIGGER_NAME FROM RDB$CHECK_CONSTRAINTS")}
    except Exception:      # noqa: BLE001
        return set()
    finally:
        T.end_read(d)


_DEFINER_RE = re.compile(r"\s+DEFINER\s*=\s*(`[^`]*`|'[^']*'|\S+)@(`[^`]*`|'[^']*'|\S+)", re.I)


def _named(name):
    return name and not T.system_name(name)


def table_statements(d, t: T.TableInfo, schema, with_fks: bool) -> dict:
    """CREATE TABLE (key, unique and check constraints inline; foreign keys only when with_fks), and what follows the data"""
    lines = [d.col_def(c) for c in t.columns]
    if t.pk:
        nm = t.pk_name if _named(t.pk_name) else d._pk_name(t.name)
        lines.append(f"CONSTRAINT {d.quote(nm)} PRIMARY KEY ({', '.join(d.quote(c) for c in t.pk)})")
    for u in t.uniques:
        cl = f"UNIQUE ({', '.join(d.quote(c) for c in u['columns'])})"
        lines.append(f"CONSTRAINT {d.quote(u['name'])} {cl}" if _named(u.get("name")) else cl)
    for c in t.checks:
        cl = f"CHECK {d.paren_expr(c['expr'])}" if hasattr(d, "paren_expr") else f"CHECK ({c['expr']})"
        lines.append(f"CONSTRAINT {d.quote(c['name'])} {cl}" if _named(c.get("name")) else cl)
    fks = [fk_sql(d, t.name, schema, fk, inline=True) for fk in t.fks] if with_fks else []
    create = f"CREATE TABLE {d.qname(t.name, schema)} (\n  " + ",\n  ".join(lines + fks) + "\n)"
    post = [] if with_fks else [fk_sql(d, t.name, schema, fk) for fk in t.fks]
    for i in t.indexes:
        nm = i.name if _named(i.name) else f"IX_{t.name}_{'_'.join(i.columns)}"[:30]
        post += d.create_index_sql(t.name, schema, Index(nm, i.columns, i.unique))
    return {"create": create, "post": post}


def native_table(d, t: T.TableInfo, schema):
    """the database's own definition where it is exact and can be run in any order: SQLite (sqlite_master, with its
    indexes) and MySQL (SHOW CREATE TABLE – foreign keys to tables created later work while the checks are off)"""
    try:
        if d.dialect == "sqlite":
            sql = d.scalar("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (t.name,))
            idx = [r[0] for r in d.query("SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL", (t.name,))]
            return {"create": sql.strip().rstrip(";"), "post": [x.strip().rstrip(";") for x in idx]} if sql else None
        if d.dialect == "mysql":
            r = d.query(f"SHOW CREATE TABLE {d.qname(t.name, schema)}")
            sql = r[0][1] if r else None
            if isinstance(sql, bytes):
                sql = sql.decode("utf-8")
            return {"create": sql.strip(), "post": []} if sql else None
    except Exception:      # noqa: BLE001
        T._try(d.rollback, None)
    finally:
        T.end_read(d)
    return None


def fk_sql(d, table, schema, fk: ForeignKey, inline=False) -> str:
    s = (f"FOREIGN KEY ({', '.join(d.quote(c) for c in fk.columns)}) REFERENCES {d.qname(fk.ref_table, fk.ref_schema or schema)} "
         f"({', '.join(d.quote(c) for c in fk.ref_columns)})")
    if fk.on_delete and fk.on_delete.upper() not in ("NO ACTION", "RESTRICT", ""):
        s += f" ON DELETE {fk.on_delete}"
    if fk.on_update and fk.on_update.upper() not in ("NO ACTION", "RESTRICT", ""):
        s += f" ON UPDATE {fk.on_update}"
    if _named(fk.name) and not (d.dialect == "sqlite" and re.match(r"^fk_\w+_\d+$", fk.name)):
        s = f"CONSTRAINT {d.quote(fk.name)} {s}"
    return s if inline else f"ALTER TABLE {d.qname(table, schema)} ADD {s}"


def begin_snapshot(d):
    """the following reads see the data as at one moment (one transaction)"""
    try:
        if d.dialect == "postgres":
            T.exec1(d, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        elif d.dialect == "mysql":
            T.exec1(d, "START TRANSACTION WITH CONSISTENT SNAPSHOT")
        elif d.dialect == "sqlite":
            T.exec1(d, "BEGIN")
        elif d.dialect == "mssql":
            T.exec1(d, "SET TRANSACTION ISOLATION LEVEL SNAPSHOT")
    except Exception:      # noqa: BLE001
        T._try(d.rollback, None)


def backup(progress: T.Progress, d, cfg: dict, source_name: str = "") -> dict:
    o = _opts(cfg.get("options"), DEFAULT_OPTIONS)
    path = (o["path"] or "").strip()
    if not path:
        raise ValueError("Choose the file")
    fmt = "zip" if o["format"] == "zip" else "sql"
    schema = cfg.get("schema") or None
    t0 = time.time()
    # ---- what is in the database
    progress.log(f"Backup of {source_name or d.display} ({d.display}) into {path}")
    progress.log("Format: " + ("ZIP archive" if fmt == "zip" else "SQL script") + " · contents: " +
                 ", ".join(k for k in ("structure", "data", "code") if o[k]))
    progress.set_phase("Reading the structure")
    all_tables = [x.name for x in T.list_tables(d, schema)]
    want = cfg.get("tables")
    names = [n for n in all_tables if want is None or n in want]
    progress.item("structure", name="Structure", state="run", total=len(names))
    infos = {}
    for n in names:
        progress.check()
        infos[n] = T.read_table(d, n, schema)
        progress.add_done("structure", 0)
        progress.item("structure", done=len(infos))
    lo = T.load_order(names, {n: [(f.ref_table, f) for f in infos[n].fks if f.ref_table in infos] for n in names})
    order = lo["order"]
    objects = []
    if o["structure"] or o["code"]:
        skip_seq = _pg_internal_sequences(d, schema) if d.dialect == "postgres" else set()
        skip_trg = _fb_check_triggers(d) if d.dialect == "firebird" else set()
        types = [t for t in (PRE_TYPES if o["structure"] else []) + (CODE_TYPES if o["code"] else []) if t in d.object_types]
        progress.item("objects", name="Domains, sequences, views, procedures, triggers …", state="run")
        for otype in types:
            progress.check()
            try:
                lst = d.list_objects(otype, schema)
            except Exception:      # noqa: BLE001
                T._try(d.rollback, None)
                continue
            T.end_read(d)
            for ob in lst:
                if (otype == M.SEQUENCE and ob.name in skip_seq) or (otype == M.TRIGGER and ob.name in skip_trg):
                    continue
                if otype == M.TRIGGER and want is not None and ob.parent and ob.parent not in infos:
                    continue
                src = T._try(lambda: d.object_source(ob), "") or ""
                T.end_read(d)
                if not src.strip() or src.lstrip().startswith("--") and "CREATE" not in src.upper():
                    progress.log(f"{otype} {ob.name}: no source – not in the dump", "warn")
                    continue
                if d.dialect == "mysql" and o["strip_definer"]:
                    src = _DEFINER_RE.sub("", src, count=1)
                stmts = _object_statements(d, ob, src)
                objects.append({"type": otype, "name": ob.name, "parent": ob.parent, "statements": stmts,
                                "section": "pre" if otype in PRE_TYPES else "code"})
        progress.item("objects", state="ok", msg=f"{len(objects)} objects")
        progress.log(f"{len(objects)} views, procedures, triggers, sequences, domains …")
    # ---- statements of the structure
    inline = d.dialect == "sqlite"
    tables = []
    for n in order:
        t = infos[n]
        st = native_table(d, t, schema) or table_statements(d, t, schema, inline)
        tables.append({"name": n, "columns": [_col_json(c, t.types[c.name.upper()]) for c in t.columns], "pk": t.pk,
                       "pk_name": t.pk_name if _named(t.pk_name) else None,
                       "fks": [{"name": f.name if _named(f.name) else None, "columns": f.columns, "ref_table": f.ref_table,
                                "ref_columns": f.ref_columns, "on_delete": f.on_delete, "on_update": f.on_update} for f in t.fks],
                       "indexes": [{"name": i.name if _named(i.name) else None, "columns": i.columns, "unique": i.unique} for i in t.indexes],
                       "uniques": [{"name": u.get("name") if _named(u.get("name")) else None, "columns": u["columns"]} for u in t.uniques],
                       "checks": [{"name": c.get("name") if _named(c.get("name")) else None, "expr": c.get("expr")} for c in t.checks],
                       "create": st["create"], "post": st["post"], "rows": None,
                       "data_file": None, "identity": [c.name for c in t.columns if c.autoinc]})
    finish = _finish_statements(d, infos, schema) if o["data"] else []
    for t in tables:
        progress.item("t:" + t["name"], name=t["name"], total=None, state="wait")
    # ---- rows (estimate for the progress, before the snapshot)
    if o["data"]:
        for t in tables:
            n = T.count_rows(d, t["name"], schema)
            progress.item("t:" + t["name"], total=n)
            progress.total += n or 0
    progress.item("structure", state="ok", msg=f"{len(tables)} tables")
    progress.log(f"Structure read: {len(tables)} tables" + (f", about {progress.total} rows" if o["data"] else ""))
    meta = {"format": FORMAT, "version": VERSION, "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "source": {"name": source_name, "driver": d.key, "dialect": d.dialect, "server": d.server_version, "schema": schema},
            "options": {k: o[k] for k in ("structure", "data", "code")},
            "tables": [{k: v for k, v in t.items()} for t in tables],
            "objects": objects, "finish": finish, "order": order, "cyclic": [[c, p] for c, p, _f in lo["cyclic"]]}
    tmp = path + ".part"
    try:
        if fmt == "sql":
            _write_sql(progress, d, schema, meta, o, tmp)
        else:
            _write_zip(progress, d, schema, meta, o, tmp)
        os.replace(tmp, path)
    except BaseException:
        T._try(lambda: os.remove(tmp), None)
        raise
    finally:
        T.end_read(d)
    size = os.path.getsize(path)
    rows = {t["name"]: t["rows"] for t in meta["tables"]}
    progress.log(f"Done: {sum(v or 0 for v in rows.values())} rows, {size / 1048576:.2f} MB written in {T.fmt_dur(time.time() - t0)}")
    return {"path": path, "format": fmt, "size": size, "seconds": round(time.time() - t0, 2), "tables": len(tables),
            "rows": sum(v or 0 for v in rows.values()), "per_table": rows, "objects": len(objects),
            "object_kinds": _kinds(objects), "dialect": d.dialect}


def _kinds(objects):
    out: dict = {}
    for ob in objects:
        out[ob["type"]] = out.get(ob["type"], 0) + 1
    return out


def _object_statements(d, ob, src) -> list:
    """the statements of an object's source (several in one: e.g. Firebird sequence + its value)"""
    s = src.strip()
    if d.dialect == "postgres" and ob.type == M.SEQUENCE:
        s = re.sub(r"\n--[^\n]*$", "", s).strip()
    if ob.type in (M.SEQUENCE, M.DOMAIN, M.EXCEPTION, M.TYPE) and not d.is_code(s):
        parts = [x.text.strip() for x in split_sql(s, d.dialect) if x.text.strip()]
        return parts or [s.rstrip(";")]
    return [s.rstrip().rstrip(";").rstrip("^").rstrip() if d.dialect != "postgres" or ob.type not in (M.FUNCTION, M.PROCEDURE) else s.rstrip()]


def _finish_statements(d, infos, schema) -> list:
    """identity columns / sequences continue after the restored rows"""
    out = []
    for n, t in infos.items():
        for c in t.columns:
            if d.dialect == "postgres" and (c.autoinc or (c.default or "").lower().startswith("nextval(")):
                q = d.qname(n, schema)
                out.append(f"SELECT setval(pg_get_serial_sequence('{q.replace(chr(39), chr(39) * 2)}', '{c.name}'), "
                           f"COALESCE((SELECT MAX({d.quote(c.name)}) FROM {q}), 0) + 1, false)")
            elif d.dialect == "firebird" and c.autoinc:
                mx = T._try(lambda: d.scalar(f"SELECT MAX({d.quote(c.name)}) FROM {d.qname(n, schema)}"), None)
                T.end_read(d)
                if mx is not None:
                    out.append(f"ALTER TABLE {d.qname(n, schema)} ALTER COLUMN {d.quote(c.name)} RESTART WITH {int(mx)}")
    if d.dialect == "postgres":
        try:
            for name, last in d.query("SELECT sequencename, last_value FROM pg_sequences WHERE schemaname = ?", (schema or d.default_schema(),)):
                if last is not None:
                    out.append(f"SELECT setval('{d.qname(name, schema).replace(chr(39), chr(39) * 2)}', {int(last)}, true)")
        except Exception:      # noqa: BLE001
            T._try(d.rollback, None)
        T.end_read(d)
    return out


def _term(d, s: str) -> str:
    s = s.strip()
    if d.is_code(s) and d.dialect == "firebird":
        return f"SET TERM ^ ;\n{s}^\nSET TERM ; ^"
    if d.is_code(s) and d.dialect == "mysql":
        return f"DELIMITER $$\n{s}$$\nDELIMITER ;"
    return s if s.endswith(";") else s + ";"


def _schema_script(d, meta, part) -> list:
    """lines of the structure script: pre (domains …), tables, post (keys, indexes), code, finish"""
    out = []
    if part == "pre":
        for ob in meta["objects"]:
            if ob["section"] == "pre":
                out.append(f"-- {ob['type']} {ob['name']}")
                out += [_term(d, s) for s in ob["statements"]]
    elif part == "tables":
        for t in meta["tables"]:
            out.append(f"-- table {t['name']}")
            out.append(_term(d, t["create"]))
    elif part == "post":
        for t in meta["tables"]:
            out += [_term(d, s) for s in t["post"]]
    elif part == "code":
        for ob in meta["objects"]:
            if ob["section"] == "code":
                out.append(f"-- {ob['type']} {ob['name']}")
                out += [_term(d, s) for s in ob["statements"]]
    elif part == "finish":
        out += [_term(d, s) for s in meta["finish"]]
    return out


def _drops(d, meta, schema) -> list:
    out = []
    for ob in reversed(meta["objects"]):
        out.append(_term(d, T._try(lambda: d.drop_sql(DbObject(ob["name"], ob["type"], schema, parent=ob.get("parent")))[0], f"DROP {ob['type'].upper()} {d.quote(ob['name'])}")))
    for t in reversed(meta["tables"]):
        for fk in t["fks"]:
            if fk["name"]:
                out.append(_term(d, f"ALTER TABLE {d.qname(t['name'], schema)} DROP CONSTRAINT {d.quote(fk['name'])}"))
    for t in reversed(meta["tables"]):
        out.append(_term(d, f"DROP TABLE {d.qname(t['name'], schema)}"))
    return out


def _rows(progress, d, t, schema, computed=False):
    cols = [c["name"] for c in t["columns"] if computed or not c["computed"]]
    sql = T.select_cols_sql(d, t["name"], schema, cols)
    for rows in T.read_batches(d, sql, 1000, progress=progress):
        yield cols, rows


def _write_sql(progress, d, schema, meta, o, path):
    head = {k: v for k, v in meta.items() if k not in ("tables", "objects", "finish")}
    head["tables"] = [{"name": t["name"], "columns": [c["name"] for c in t["columns"]], "rows": None} for t in meta["tables"]]
    head["objects"] = [{"type": ob["type"], "name": ob["name"], "parent": ob.get("parent"), "section": ob["section"]} for ob in meta["objects"]]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        w = f.write
        w(f"-- Datakrator dump of {meta['source']['name'] or 'a database'} ({d.display}, {d.server_version})\n")
        w(f"-- created {meta['created']}. Restore: Tools ▸ Restore, or run it in the SQL editor of an empty {d.display} database.\n")
        w("-- @dbw dump " + json.dumps(head, ensure_ascii=False) + "\n\n")
        if d.dialect == "mysql":
            w("SET FOREIGN_KEY_CHECKS = 0;\n")
        if o["drops"]:
            w("-- @dbw section drops\n" + "\n".join(_drops(d, meta, schema)) + "\n\n")
        if o["structure"]:
            w("-- @dbw section pre\n" + "\n".join(_schema_script(d, meta, "pre")) + "\n\n")
            w("-- @dbw section tables\n" + "\n".join(_schema_script(d, meta, "tables")) + "\n\n")
        if o["data"]:
            w("-- @dbw section data\n")
            if o["snapshot"]:
                begin_snapshot(d)
            every = max(1, int(o["commit_every"] or 1000))
            for t in meta["tables"]:
                progress.check()
                k = "t:" + t["name"]
                progress.item(k, state="run")
                progress.set_phase(f"Writing the rows of {t['name']}")
                n = 0
                fams = {c["name"]: ("exact" if c["fam"] in ("int", "exact", "float") else c["fam"]) for c in t["columns"]}
                ident = d.dialect == "mssql" and t["identity"]
                w(f"-- @dbw table {json.dumps(t['name'], ensure_ascii=False)}\n")
                if ident:
                    w(f"SET IDENTITY_INSERT {d.qname(t['name'], schema)} ON;\n")
                for cols, rows in _rows(progress, d, t, schema):
                    head_sql = f"INSERT INTO {d.qname(t['name'], schema)} ({', '.join(d.quote(c) for c in cols)}) VALUES ("
                    buf = io.StringIO()
                    for r in rows:
                        buf.write(head_sql + ", ".join(T.literal(d, v, fams[c]) for c, v in zip(cols, r)) + ");\n")
                        n += 1
                        if n % every == 0:
                            buf.write("COMMIT;\n")
                    w(buf.getvalue())
                    progress.add_done(k, len(rows))
                if ident:
                    w(f"SET IDENTITY_INSERT {d.qname(t['name'], schema)} OFF;\n")
                if n % every:
                    w("COMMIT;\n")
                t["rows"] = n
                progress.item(k, state="ok", done=n, msg=f"{n} rows")
                progress.log(f"{t['name']}: {n} rows")
            T.end_read(d)
            w("\n")
        if o["structure"]:
            w("-- @dbw section post\n" + "\n".join(_schema_script(d, meta, "post")) + "\n\n")
        if o["code"]:
            w("-- @dbw section code\n" + "\n".join(_schema_script(d, meta, "code")) + "\n\n")
        if o["data"] and meta["finish"]:
            w("-- @dbw section finish\n" + "\n".join(_schema_script(d, meta, "finish")) + "\n\n")
        if d.dialect == "mysql":
            w("SET FOREIGN_KEY_CHECKS = 1;\n")
        w("-- @dbw end " + json.dumps({"rows": {t["name"]: t["rows"] for t in meta["tables"]}}, ensure_ascii=False) + "\n")


def _write_zip(progress, d, schema, meta, o, path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
        if o["data"]:
            if o["snapshot"]:
                begin_snapshot(d)
            for i, t in enumerate(meta["tables"], 1):
                progress.check()
                k = "t:" + t["name"]
                progress.item(k, state="run")
                progress.set_phase(f"Writing the rows of {t['name']}")
                name = f"data/{i:04d}.jsonl"
                n = 0
                with z.open(name, "w", force_zip64=True) as f:
                    for cols, rows in _rows(progress, d, t, schema, computed=True):     # computed too: for another system
                        f.write("".join(json.dumps([enc(v) for v in r], ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows).encode("utf-8"))
                        n += len(rows)
                        progress.add_done(k, len(rows))
                t["rows"] = n
                t["data_file"] = name
                t["data_columns"] = [c["name"] for c in t["columns"]]
                progress.item(k, state="ok", done=n, msg=f"{n} rows")
                progress.log(f"{t['name']}: {n} rows")
            T.end_read(d)
        script = [f"-- Structure of {meta['source']['name']} ({d.display}) – Datakrator dump {meta['created']}"]
        for part in ("pre", "tables", "post", "code", "finish"):
            lines = _schema_script(d, meta, part) if (part != "finish" or o["data"]) else []
            if lines:
                script += ["", f"-- @dbw section {part}"] + lines
        z.writestr("schema.sql", "\n".join(script) + "\n")
        z.writestr("manifest.json", json.dumps(meta, ensure_ascii=False, indent=1, default=str))


# ============================================================================ reading a dump
def read_info(path: str) -> dict:
    """what a dump file contains (for the restore wizard)"""
    if not os.path.isfile(path):
        raise ValueError("The file does not exist")
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if "manifest.json" not in z.namelist():
                raise ValueError("This ZIP file is not a Datakrator dump (no manifest.json)")
            meta = json.loads(z.read("manifest.json").decode("utf-8"))
        meta["file_format"] = "zip"
        meta["complete"] = True
    else:
        meta = _sql_head(path)
        meta["file_format"] = "sql"
    meta["size"] = os.path.getsize(path)
    meta["path"] = path
    return meta


def _sql_head(path):
    head = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for _ in range(20):
            line = f.readline()
            if not line:
                break
            if line.startswith("-- @dbw dump "):
                head = json.loads(line[len("-- @dbw dump "):])
                break
    if head is None:
        return {"format": "sql", "foreign": True, "tables": [], "objects": [], "source": {}, "complete": True}
    # the end marker (the file is complete) – read the last few kB
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 65536))
        tail = f.read().decode("utf-8", "replace")
    m = re.search(r"-- @dbw end (\{.*\})\s*$", tail)
    head["complete"] = bool(m)
    if m:
        rows = json.loads(m.group(1)).get("rows") or {}
        for t in head["tables"]:
            t["rows"] = rows.get(t["name"])
    return head


def _sql_sections(path, dialect) -> dict:
    """the statements of a SQL dump by section (a file without sections = everything in "script")"""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    parts = re.split(r"^-- @dbw section (\w+)\s*$", text, flags=re.M)
    out = {"script": parts[0]}
    for i in range(1, len(parts), 2):
        out[parts[i]] = parts[i + 1]
    res = {}
    for k, v in out.items():
        stmts = []
        for st in split_sql(v, dialect):
            s = st.text.strip()
            body = "\n".join(x for x in s.splitlines() if not x.strip().startswith("--")).strip()
            if not body:
                continue
            u = body.upper().rstrip(";").strip()
            if u in ("COMMIT", "SET FOREIGN_KEY_CHECKS = 0", "SET FOREIGN_KEY_CHECKS = 1") or u.startswith("SET TERM"):
                stmts.append(("commit" if u == "COMMIT" else "skip", body))
                continue
            stmts.append(("sql", body))
        res[k] = stmts
    return res


# ============================================================================ restore
def restore(progress: T.Progress, dst, cfg: dict) -> dict:
    o = _opts(cfg.get("options"), RESTORE_OPTIONS)
    path = cfg["path"]
    schema = cfg.get("schema") or None
    info = read_info(path)
    if info.get("foreign"):
        raise ValueError("The file is not a Datakrator dump – open it in the SQL editor to run it")
    if not info.get("complete"):
        raise ValueError("The dump is not complete (the end of the file is missing) – it was probably interrupted")
    same = info["source"].get("dialect") == dst.dialect
    if info["file_format"] == "sql" and not same:
        raise ValueError(f"A SQL dump of {info['source'].get('dialect')} can be restored only into the same database system – "
                         f"use a ZIP dump to restore into {dst.display}")
    t0 = time.time()
    rep = {"phases": [], "tables": [], "errors": [], "skipped": [], "path": path, "same_system": same}
    state = {"errors": 0}

    def err(what, sql, e):
        msg = str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__
        state["errors"] += 1
        if len(rep["errors"]) < 200:
            rep["errors"].append({"what": what, "sql": (sql or "")[:400], "error": msg})
        progress.log(f"{what}: {msg}", "error")
        T._try(dst.rollback, None)
        if o["on_error"] == "stop":
            raise RuntimeError(f"{what}: {msg}")

    def run(what, sql):
        try:
            T.exec1(dst, sql)
            dst.commit()
            return True
        except Exception as e:      # noqa: BLE001
            err(what, sql, e)
            return False

    existing = {T.nkey(x.name): x.name for x in T.list_tables(dst, schema)}
    tables = info["tables"]
    clash = [t["name"] for t in tables if T.nkey(t["name"]) in existing]
    if clash and o["structure"] and o["existing"] == "stop":
        raise ValueError(f"These tables are already in the target: {', '.join(clash[:12])}{' …' if len(clash) > 12 else ''} – "
                         "choose what happens with existing tables in the options")
    for t in tables:
        progress.item("t:" + t["name"], name=t["name"], total=t.get("rows"), state="wait")
    progress.total = sum(t.get("rows") or 0 for t in tables) if o["data"] else 0
    sections = _sql_sections(path, info["source"]["dialect"]) if info["file_format"] == "sql" else None
    if dst.dialect == "firebird" and clash and o["structure"] and o["existing"] == "drop":
        others = fb_other_attachments(dst, cfg.get("own_attachments") or [])
        if others:
            raise ValueError("Firebird can drop a table only when no other connection uses the database – it would wait for them. "
                             f"Open connections: {'; '.join(others[:8])}. Close them (or restore into an empty database) and try again.")
    restore_off = []
    T.lock_timeout(dst, 15)
    try:
        if dst.dialect == "sqlite":
            T.exec1(dst, "PRAGMA foreign_keys = OFF")
            restore_off.append("PRAGMA foreign_keys = ON")
        elif dst.dialect == "mysql":
            T.exec1(dst, "SET FOREIGN_KEY_CHECKS = 0")
            restore_off.append("SET FOREIGN_KEY_CHECKS = 1")
        # ---- existing objects
        if clash and o["structure"] and o["existing"] == "drop":
            progress.set_phase("Dropping the existing tables")
            _drop_existing(dst, info, schema, existing, run, progress)
            existing = {T.nkey(x.name): x.name for x in T.list_tables(dst, schema)}
        keep = {T.nkey(n) for n in clash} if o["existing"] in ("append", "replace") else set()
        if o["existing"] == "replace" and o["data"]:
            progress.set_phase("Deleting the rows of the existing tables")
            for t in reversed(tables):
                if T.nkey(t["name"]) in keep:
                    run(f"{t['name']}: delete the rows", f"DELETE FROM {dst.qname(existing[T.nkey(t['name'])], schema)}")
        # ---- structure
        if o["structure"]:
            progress.set_phase("Creating domains and sequences")
            if same:
                for kind, sql in (sections.get("pre", []) if sections else [(None, s) for ob in info["objects"] if ob["section"] == "pre" for s in ob["statements"]]):
                    if kind in (None, "sql"):
                        run("domain / sequence", sql)
            progress.set_phase("Creating the tables")
            if same:
                if sections:
                    creates = [s for k, s in sections.get("tables", []) if k == "sql"]
                else:
                    creates = [t["create"] for t in tables]
                for sql in creates:
                    m = re.match(r"CREATE\s+TABLE\s+(\S+)", sql, re.I)
                    name = m.group(1).strip('"`[]') if m else "table"
                    if T.nkey(name.split(".")[-1].strip('"`[]')) in keep:
                        continue
                    run(f"table {name}", _clean(sql))
            else:
                for t in tables:
                    if T.nkey(t["name"]) in keep:
                        continue
                    for sql in _cross_create(info, t, dst, schema):
                        run(f"table {t['name']}", sql)
            rep["phases"].append({"name": "structure", "ok": True})
        # ---- data
        if o["data"]:
            if info["file_format"] == "sql":
                _data_sql(progress, dst, sections.get("data", []), tables, o, err)
            else:
                _data_zip(progress, dst, path, tables, schema, o, err, existing)
        # ---- keys, indexes
        if o["structure"]:
            progress.set_phase("Creating keys and indexes")
            if same:
                post = [s for k, s in sections.get("post", []) if k == "sql"] if sections else [s for t in tables for s in t["post"]]
                for sql in post:
                    run("key / index", _clean(sql))
            else:
                for t in tables:
                    if T.nkey(t["name"]) in keep:
                        continue
                    for what, sql in _cross_post(info, t, dst, schema):
                        run(f"{t['name']}: {what}", sql)
        # ---- code (dependencies: tried again until nothing more succeeds)
        if o["code"]:
            progress.set_phase("Creating views, procedures and triggers")
            if same:
                code = [s for k, s in sections.get("code", []) if k == "sql"] if sections else \
                    [s for ob in info["objects"] if ob["section"] == "code" for s in ob["statements"]]
                _code(progress, dst, code, err, run, rep)
            else:
                rep["skipped"] += [f"{ob['type']} {ob['name']}" for ob in info["objects"] if ob["section"] == "code"]
                if rep["skipped"]:
                    progress.log(f"{len(rep['skipped'])} views / procedures / triggers are not created: their code is written for "
                                 f"{info['source'].get('dialect')}", "warn")
        # ---- identity / sequences
        if o["data"]:
            progress.set_phase("Setting identity columns and sequences")
            if same:
                fin = [s for k, s in sections.get("finish", []) if k == "sql"] if sections else info.get("finish", [])
                for sql in fin:
                    run("sequence", sql)
            else:
                for t in tables:
                    _reset_identity(dst, existing.get(T.nkey(t["name"]), t["name"]) if T.nkey(t["name"]) in keep else _tname(t["name"], info, dst), schema, progress)
    finally:
        for s in restore_off:
            T._try(lambda: (T.exec1(dst, s), dst.commit()), None)
    if dst.dialect == "sqlite":
        bad = T._try(lambda: dst.query("PRAGMA foreign_key_check"), [])
        if bad:
            progress.log(f"{len(bad)} rows violate foreign keys", "warn")
    for t in tables:
        it = progress.items.get("t:" + t["name"], {})
        rep["tables"].append({"name": t["name"], "rows": it.get("done", 0), "expected": t.get("rows"), "state": it.get("state")})
    rep["errors_total"] = state["errors"]
    rep["seconds"] = round(time.time() - t0, 2)
    return rep


def _clean(sql):
    return sql.strip().rstrip(";").strip()


def _tname(name, info, dst):
    if info["source"].get("dialect") == dst.dialect:
        return name

    class _S:
        identifier_case = "upper" if info["source"].get("dialect") in ("firebird", "oracle") else ("lower" if info["source"].get("dialect") == "postgres" else None)
    return T.target_name(name, _S, dst)


def fb_other_attachments(d, own: list) -> list:
    """other connections to a Firebird database (user, address, program)"""
    try:
        rows = d.query("SELECT a.MON$ATTACHMENT_ID, TRIM(a.MON$USER), TRIM(a.MON$REMOTE_ADDRESS), TRIM(a.MON$REMOTE_PROCESS) "
                       "FROM MON$ATTACHMENTS a WHERE a.MON$ATTACHMENT_ID <> CURRENT_CONNECTION AND COALESCE(a.MON$SYSTEM_FLAG, 0) = 0")
    except Exception:      # noqa: BLE001
        T._try(d.rollback, None)
        return []
    finally:
        T.end_read(d)
    own = {int(x) for x in own if x is not None}
    return [f"{u or '?'} from {addr or 'local'} ({os.path.basename(proc or '') or 'program'})" for aid, u, addr, proc in rows if int(aid) not in own]


def _drop_objects(dst, objects, schema, run):
    """drop the objects of the dump that exist in the target (by the target's own name)"""
    cache: dict = {}
    for ob in objects:
        if ob["type"] not in cache:
            try:
                cache[ob["type"]] = {T.nkey(x.name): x for x in dst.list_objects(ob["type"], schema)}
            except Exception:      # noqa: BLE001
                T._try(dst.rollback, None)
                cache[ob["type"]] = {}
            T.end_read(dst)
        x = cache[ob["type"]].get(T.nkey(ob["name"]))
        if x is not None:
            for s in T._try(lambda: dst.drop_sql(x), []):
                run(f"drop {ob['type']} {x.name}", s)


def _drop_existing(dst, info, schema, existing, run, progress):
    # code objects of the dump that exist (views on the tables …), then foreign keys into the tables, the tables,
    # and at last the domains / sequences
    _drop_objects(dst, [ob for ob in reversed(info["objects"]) if ob["section"] == "code"], schema, run)
    targets = [existing[T.nkey(t["name"])] for t in info["tables"] if T.nkey(t["name"]) in existing]
    for n in targets:
        for fk in T._try(lambda: dst.get_foreign_keys(n, schema), []):
            T._try(lambda: [run(f"drop foreign key {fk.name}", s) for s in dst.drop_fk_sql(n, schema, fk.name)], None)
        for r in T._try(lambda: dst.get_referencing(n, schema), []):
            T._try(lambda: [run(f"drop foreign key {r['name']}", s) for s in dst.drop_fk_sql(r["table"], r.get("schema") or schema, r["name"])], None)
        T.end_read(dst)
    for n in reversed(targets):
        run(f"drop table {n}", f"DROP TABLE {dst.qname(n, schema)}")
    _drop_objects(dst, [ob for ob in reversed(info["objects"]) if ob["section"] == "pre"], schema, run)


def _data_sql(progress, dst, stmts, tables, o, err):
    current = None
    n = 0
    names = {t["name"] for t in tables}
    pending = 0
    for kind, sql in stmts:
        progress.check()
        if kind == "commit":
            T._try(dst.commit, None)
            pending = 0
            continue
        if kind == "skip":
            continue
        m = re.match(r"INSERT\s+INTO\s+((?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+)(?:\.(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+))?)", sql, re.I)
        if m:
            name = m.group(1).split(".")[-1].strip('"`[]')
            name = next((x for x in names if x == name or x.upper() == name.upper()), name)
            if name != current:
                if current:
                    progress.item("t:" + current, state="ok", done=n)
                current, n = name, 0
                progress.item("t:" + current, state="run")
                progress.set_phase(f"Restoring the rows of {current}")
        try:
            T.exec1(dst, sql.rstrip(";"))
            pending += 1
            if m:
                n += 1
                progress.add_done("t:" + current, 1)
            if pending >= o["batch"]:
                dst.commit()
                pending = 0
        except Exception as e:      # noqa: BLE001
            err(f"row of {current}" if m else "statement", sql, e)
            pending = 0
    T._try(dst.commit, None)
    if current:
        progress.item("t:" + current, state="ok", done=n)


def _data_zip(progress, dst, path, tables, schema, o, err, existing):
    with zipfile.ZipFile(path) as z:
        for t in tables:
            if not t.get("data_file"):
                continue
            progress.check()
            k = "t:" + t["name"]
            progress.item(k, state="run")
            progress.set_phase(f"Restoring the rows of {t['name']}")
            target = existing.get(T.nkey(t["name"])) or next((x.name for x in T.list_tables(dst, schema) if T.nkey(x.name) == T.nkey(t["name"])), None)
            if target is None:
                err(f"rows of {t['name']}", "", RuntimeError("the table is not in the target"))
                progress.item(k, state="error")
                continue
            ti = T.read_table(dst, target, schema, details=False)
            cols = t["data_columns"]
            tcols, convs, idx = [], [], []
            for i, c in enumerate(cols):
                tc = ti.col(c)
                if tc is None or tc.computed:
                    continue
                src_c = next(x for x in t["columns"] if x["name"] == c)
                st = type_info(src_c.get("base_type") or src_c["type"])
                st.fam = src_c["fam"]
                tcols.append(tc.name)
                convs.append(T.converter(st, ti.types[tc.name.upper()], dst.dialect))
                idx.append(i)
            sql = f"INSERT INTO {dst.qname(target, schema)} ({', '.join(dst.quote(c) for c in tcols)}) VALUES ({', '.join('?' for _ in tcols)})"
            ident = dst.dialect == "mssql" and any(c.autoinc for c in ti.columns if c.name in tcols)
            if ident:
                T._try(lambda: T.exec1(dst, f"SET IDENTITY_INSERT {dst.qname(target, schema)} ON"), None)
            done = 0
            batch = []

            def flush():
                nonlocal done
                if not batch:
                    return
                try:
                    T.executemany(dst, sql, batch)
                    dst.commit()
                    done += len(batch)
                except Exception as e:      # noqa: BLE001
                    T._try(dst.rollback, None)
                    if o["on_error"] == "stop":
                        err(f"rows of {t['name']}", sql, e)
                    for row in batch:       # one by one: only the bad rows are lost
                        try:
                            T.exec1(dst, sql, row)
                            dst.commit()
                            done += 1
                        except Exception as e2:      # noqa: BLE001
                            err(f"row of {t['name']}", sql + "  -- " + ", ".join(T.fmt_value(v, 30) for v in row), e2)
                progress.add_done(k, len(batch))
                batch.clear()
            with z.open(t["data_file"]) as f:
                for line in io.TextIOWrapper(f, encoding="utf-8"):
                    if not line.strip():
                        continue
                    vals = [dec(v) for v in json.loads(line)]
                    row = []
                    for i, conv in zip(idx, convs):
                        v = vals[i]
                        row.append(conv(v) if conv and v is not None else v)
                    batch.append(tuple(row))
                    if len(batch) >= o["batch"]:
                        progress.check()
                        flush()
                flush()
            if ident:
                T._try(lambda: (T.exec1(dst, f"SET IDENTITY_INSERT {dst.qname(target, schema)} OFF"), dst.commit()), None)
            progress.item(k, state="ok" if done == (t.get("rows") or 0) else "warn", done=done,
                          msg="" if done == (t.get("rows") or 0) else f"{done} of {t.get('rows')} rows")


def _cross_create(info, t, dst, schema) -> list:
    """CREATE TABLE in another database system: the types mapped like the data pump does"""
    sd = info["source"]["dialect"]

    class _S:
        dialect = sd
        identifier_case = "upper" if sd in ("firebird", "oracle") else ("lower" if sd == "postgres" else None)
    notes: list = []
    cols = []
    for j in t["columns"]:
        c = _json_col(j)
        ti = type_info(j.get("base_type") or j["type"])
        ti.fam = j["fam"]
        nc = T.target_column(c, ti, sd, dst, notes)
        nc.name = T.target_name(c.name, _S, dst)
        nc.pk = c.name in t["pk"]
        cols.append(nc)
    single_identity(cols)
    name = T.target_name(t["name"], _S, dst)
    fks = []
    if dst.dialect == "sqlite":
        for f in t["fks"]:
            fks.append(ForeignKey(f["name"] or f"FK_{name}_{len(fks) + 1}", [T.target_name(c, _S, dst) for c in f["columns"]],
                                  T.target_name(f["ref_table"], _S, dst), [T.target_name(c, _S, dst) for c in f["ref_columns"]],
                                  schema, f.get("on_delete"), f.get("on_update")))
    return dst.create_table_sql(name, schema, cols, fks)


def single_identity(cols):
    """another system: at most one identity column, and only when it is the primary key (MySQL, SQL Server)"""
    pk = [c for c in cols if c.pk]
    for c in cols:
        if c.autoinc and not (len(pk) == 1 and pk[0] is c):
            c.autoinc = False


def _cross_post(info, t, dst, schema) -> list:
    sd = info["source"]["dialect"]

    class _S:
        identifier_case = "upper" if sd in ("firebird", "oracle") else ("lower" if sd == "postgres" else None)
    tn = lambda n: T.target_name(n, _S, dst)      # noqa: E731
    name = tn(t["name"])
    out = []
    for i, u in enumerate(t["uniques"]):
        nm = tn(u["name"] or f"UQ_{t['name']}_{i + 1}")[:30]
        if dst.dialect == "sqlite":          # no ALTER TABLE … ADD CONSTRAINT: a unique index does the same
            out += [("unique", s) for s in dst.create_index_sql(name, schema, Index(nm, [tn(c) for c in u["columns"]], True))]
            continue
        out += [("unique", s) for s in T._try(lambda: dst.add_constraint_sql(name, schema, dst.unique_clause({"name": nm, "columns": [tn(c) for c in u["columns"]]})), [])]
    for i, ix in enumerate(t["indexes"]):
        nm = tn(ix["name"] or f"IX_{t['name']}_{i + 1}")[:30]
        out += [("index", s) for s in dst.create_index_sql(name, schema, Index(nm, [tn(c) for c in ix["columns"]], ix["unique"]))]
    if dst.dialect != "sqlite":
        for i, f in enumerate(t["fks"]):
            fk = ForeignKey(tn(f["name"] or f"FK_{t['name']}_{i + 1}")[:30], [tn(c) for c in f["columns"]], tn(f["ref_table"]),
                            [tn(c) for c in f["ref_columns"]], schema, f.get("on_delete"), f.get("on_update"))
            out += [("foreign key", s) for s in T._try(lambda: dst.add_fk_sql(name, schema, fk), [])]
    return out


def _code(progress, dst, code, err, run, rep):
    pending = list(code)
    for _pass in range(6):
        failed = []
        for sql in pending:
            progress.check()
            try:
                T.exec1(dst, _clean(sql))
                dst.commit()
            except Exception as e:      # noqa: BLE001
                T._try(dst.rollback, None)
                failed.append((sql, e))
        if not failed or len(failed) == len(pending):
            break
        pending = [s for s, _e in failed]
    else:
        failed = []
    for sql, e in failed:
        err("view / procedure / trigger", sql, e)
    rep["code"] = {"total": len(code), "failed": len(failed)}


def _reset_identity(dst, table, schema, progress):
    try:
        ti = T.read_table(dst, table, schema, details=False)
    except Exception:      # noqa: BLE001
        T._try(dst.rollback, None)
        return
    q = dst.qname(table, schema)
    for c in ti.columns:
        try:
            if dst.dialect == "postgres" and (c.autoinc or (c.default or "").lower().startswith("nextval(")):
                seq = dst.scalar("SELECT pg_get_serial_sequence(?, ?)", (q, c.name))
                if seq:
                    dst.query(f"SELECT setval(?, COALESCE((SELECT MAX({dst.quote(c.name)}) FROM {q}), 0) + 1, false)", (seq,))
                    dst.commit()
            elif dst.dialect == "firebird" and c.autoinc:
                mx = dst.scalar(f"SELECT MAX({dst.quote(c.name)}) FROM {q}")
                dst.commit()
                if mx is not None:
                    T.exec1(dst, f"ALTER TABLE {q} ALTER COLUMN {dst.quote(c.name)} RESTART WITH {int(mx)}")
                    dst.commit()
        except Exception as e:      # noqa: BLE001
            T._try(dst.rollback, None)
            progress.log(f"{table}.{c.name}: identity / sequence not set: {e}", "warn")


# ============================================================================ new database
def create_database(kind: str, params: dict) -> dict:
    """a new empty SQLite file or Firebird database; returns the connection parameters"""
    if kind == "sqlite":
        p = params["database"]
        if os.path.exists(p):
            raise ValueError("The file exists already")
        import sqlite3
        sqlite3.connect(p).close()
        return {"database": p}
    if kind == "firebird":
        from firebird.driver import create_database as cdb, driver_config
        host = (params.get("host") or "").strip()
        port = str(params.get("port") or "").strip()
        name = f"dbw-new-{host}-{params['database']}"
        # page size and the default character set of the new database: through a database configuration of the driver
        cfg = driver_config.get_database(name) or driver_config.register_database(name)
        cfg.database.value = None
        cfg.server.value = None
        from ..drivers.firebird import server_address
        cfg.dsn.value = (f"{server_address(host, port)}:" if host else "") + params["database"]
        cfg.page_size.value = int(params.get("page_size") or 8192)
        cfg.db_charset.value = params.get("charset") or "UTF8"
        con = cdb(name, user=params.get("user") or "SYSDBA", password=params.get("password") or "",
                  charset=params.get("charset") or "UTF8")
        con.close()
        return {k: params.get(k) for k in ("host", "database", "user", "password", "charset")}
    raise ValueError("A new database can be created here only for SQLite and Firebird")
