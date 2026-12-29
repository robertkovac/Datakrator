"""Schema compare: the structure of two databases (or schemas), object by object, with every difference.

snapshot() reads the objects (tables with columns, keys, foreign keys, indexes, unique and check constraints; views,
procedures, functions, triggers, sequences, domains … by their source). compare() pairs the objects by type and name
and lists the differences; script() writes the SQL that makes the target like the source (for the target database):
foreign keys dropped first and created last, new tables in the order of their foreign keys, code objects after the
tables. Changes a database cannot make with ALTER TABLE are marked in the script (the table's Structure editor
prepares the process for them).
"""
from __future__ import annotations

import re
import time
from typing import Optional

from . import dbtools as T
from . import model as M
from .migrate import type_info
from .model import Column, DbObject, Index

DEFAULT_OPTIONS = {
    "types": None,                 # object types to compare (None = all both databases know)
    "ignore_case": True,           # names compared without upper / lower case
    "ignore_column_order": True,
    "ignore_defaults": False,
    "ignore_constraint_names": True,   # names of keys / indexes / constraints do not count (only their columns)
    "ignore_collation": True,
    "ignore_whitespace": True,     # code objects: spaces, empty lines and letter case of keywords do not count
    "ignore_comments": False,      # code objects: comments do not count
    "include_drops": False,        # the script also drops what is only in the target
    "drop_columns": False,         # the script drops columns that are only in the target
}
CODE_ORDER = [M.DOMAIN, M.SEQUENCE, M.TYPE, M.VIEW, M.MVIEW, M.FUNCTION, M.PROCEDURE, M.PACKAGE, M.PACKAGE_BODY,
              M.TRIGGER, M.EVENT, M.SYNONYM, M.EXCEPTION]


def _opts(o):
    out = dict(DEFAULT_OPTIONS)
    out.update({k: v for k, v in (o or {}).items() if k in DEFAULT_OPTIONS})
    return out


def object_types(src, dst) -> list:
    """object types both databases have (indexes are compared with their tables)"""
    s = [t for t in src.object_types if t != M.INDEX]
    return [t for t in s if t in dst.object_types]


# ============================================================================ snapshot
def snapshot(progress: T.Progress, d, schema, types, side: str) -> dict:
    out: dict = {}
    for otype in types:
        progress.check()
        progress.set_phase(f"Reading {M.TYPE_LABELS.get(otype, otype).lower()} of the {side} database")
        try:
            objs = d.list_objects(otype, schema)
        except Exception as e:      # noqa: BLE001
            T._try(d.rollback, None)
            progress.log(f"{side}: {M.TYPE_LABELS.get(otype, otype)} could not be read: {e}", "warn")
            continue
        T.end_read(d)
        lst = {}
        for o in objs:
            progress.check()
            try:
                if otype == M.TABLE:
                    lst[o.name] = {"obj": o, "table": T.read_table(d, o.name, schema), "ddl": T._try(lambda: d.table_ddl(o.name, schema), "")}
                else:
                    src = T._try(lambda: d.object_source(o), "") or ""
                    lst[o.name] = {"obj": o, "source": src, "ddl": src}
            except Exception as e:      # noqa: BLE001
                T._try(d.rollback, None)
                progress.log(f"{side}: {otype} {o.name}: {e}", "warn")
            T.end_read(d)
        out[otype] = lst
        progress.add_done("snap_" + side, 1)
    return out


# ============================================================================ normalisation
_COMMENT_RE = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_STR_RE = re.compile(r"'(?:[^']|'')*'")


def norm_code(src: str, o: dict, name: str = "") -> str:
    s = (src or "").replace("\r\n", "\n").strip().rstrip(";").rstrip("^").strip()
    if o["ignore_comments"]:
        s = _COMMENT_RE.sub(" ", s)
    if o["ignore_whitespace"]:
        parts = []
        last = 0
        for m in _STR_RE.finditer(s):          # strings keep their case and spaces
            parts.append(re.sub(r"\s+", " ", s[last:m.start()]).upper())
            parts.append(m.group(0))
            last = m.end()
        parts.append(re.sub(r"\s+", " ", s[last:]).upper())
        s = "".join(parts).strip()
        s = re.sub(r"\s*([(),;=])\s*", r"\1", s)
        s = re.sub(r"^CREATE\s+OR\s+(ALTER|REPLACE)\s+", "CREATE ", s)
    return s


def norm_type(t: str, d) -> str:
    ti = T.base_type(d, t) if d is not None else type_info(t)
    base = {"INT": "INTEGER", "INT4": "INTEGER", "INT2": "SMALLINT", "INT8": "BIGINT", "DEC": "DECIMAL", "BOOL": "BOOLEAN",
            "CHARACTER VARYING": "VARCHAR", "CHARACTER": "CHAR", "BPCHAR": "CHAR", "FLOAT8": "DOUBLE PRECISION",
            "TIMESTAMP WITHOUT TIME ZONE": "TIMESTAMP", "BLOB SUB_TYPE 0": "BLOB SUB_TYPE BINARY", "BLOB SUB_TYPE 1": "BLOB SUB_TYPE TEXT"}.get(ti.base, ti.base)
    if ti.fam == "char":
        return f"{base}({ti.length})"
    if ti.fam == "exact":
        return f"{base}({ti.prec},{ti.scale})"
    if ti.fam == "int" and re.match(r"^(TINY|SMALL|MEDIUM|BIG)?INT(EGER)?\(\d+\)", (t or "").upper()):
        return base               # MySQL display widths do not count
    return base


def type_text_equal(a: str, da, b: str, db, same_dialect: bool) -> bool:
    if same_dialect:
        return norm_type(a, da) == norm_type(b, db)
    x, y = T.base_type(da, a), T.base_type(db, b)
    if x.fam != y.fam:
        # MySQL keeps BOOLEAN as TINYINT(1)
        return {x.fam, y.fam} == {"int", "bool"} and (x.size == 1 or y.size == 1)
    if x.fam == "char":
        return x.length == y.length
    if x.fam == "exact":
        return (x.prec, x.scale) == (y.prec, y.scale)
    if x.fam == "int":
        return (x.size or 4) == (y.size or 4) or {x.size, y.size} <= {1, 2}
    return True


def norm_default(v: Optional[str]) -> str:
    if v is None:
        return ""
    s = v.strip()
    while s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    s = re.sub(r"::[\w ]+(\[\])?$", "", s)          # PostgreSQL casts
    if s.upper() == "NULL":
        return ""
    return s.upper() if not s.startswith("'") else s


# ============================================================================ compare
def compare(progress: T.Progress, src, dst, cfg: dict) -> dict:
    o = _opts(cfg.get("options"))
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    types = [t for t in (o["types"] or object_types(src, dst)) if t in src.object_types and t in dst.object_types and t != M.INDEX]
    progress.item("snap_source", name="Source database", total=len(types), state="run")
    progress.item("snap_target", name="Target database", total=len(types), state="wait")
    a = snapshot(progress, src, ss, types, "source")
    progress.item("snap_source", state="ok")
    progress.item("snap_target", state="run")
    b = snapshot(progress, dst, ts, types, "target")
    progress.item("snap_target", state="ok")
    progress.set_phase("Comparing")
    progress.item("compare", name="Comparing objects", state="run")
    same_dialect = src.dialect == dst.dialect
    key = (lambda n: T.nkey(n, o["ignore_case"]))
    objects = []
    for otype in types:
        sa, sb = a.get(otype, {}), b.get(otype, {})
        kb = {key(n): n for n in sb}
        seen = set()
        for n, x in sa.items():
            m = kb.get(key(n))
            if m is None:
                objects.append(_obj(otype, n, None, "only_source", [], x, None))
                continue
            seen.add(m)
            y = sb[m]
            if otype == M.TABLE:
                det = compare_tables(x["table"], y["table"], src, dst, o, same_dialect)
            else:
                det = []
                if norm_code(x["source"], o) != norm_code(y["source"], o):
                    det.append({"what": "source", "name": "", "kind": "changed", "source": "", "target": "",
                                "text": "the source code differs" + ("" if same_dialect else " (different database systems)")})
            objects.append(_obj(otype, n, m, "different" if det else "same", det, x, y))
        for m, y in sb.items():
            if m not in seen:
                objects.append(_obj(otype, None, m, "only_target", [], None, y))
    counts = {k: sum(1 for x in objects if x["status"] == k) for k in ("same", "different", "only_source", "only_target")}
    progress.item("compare", state="ok", msg=f"{counts['different']} different, {counts['only_source']} only in source, {counts['only_target']} only in target")
    res = {"objects": objects, "counts": counts, "types": types, "options": o, "same_dialect": same_dialect,
           "source_dialect": src.dialect, "target_dialect": dst.dialect}
    progress.set_phase("Writing the synchronisation script")
    res["script"], res["script_notes"] = script(res, a, b, src, dst, ss, ts, o)
    return res


def _obj(otype, sname, tname, status, details, x, y):
    return {"type": otype, "label": M.TYPE_LABELS.get(otype, otype), "name": sname or tname, "source_name": sname, "target_name": tname,
            "status": status, "details": details,
            "source_ddl": (x or {}).get("ddl") or "", "target_ddl": (y or {}).get("ddl") or ""}


def _cols_text(cols):
    return ", ".join(cols)


def compare_tables(x: T.TableInfo, y: T.TableInfo, dx, dy, o, same_dialect) -> list:
    det = []
    key = (lambda n: T.nkey(n, o["ignore_case"]))
    yc = {key(c.name): c for c in y.columns}
    xc = {key(c.name): c for c in x.columns}
    for c in x.columns:
        t = yc.get(key(c.name))
        if t is None:
            det.append({"what": "column", "name": c.name, "kind": "only_source", "source": _coldesc(c), "target": ""})
            continue
        diffs = []
        if not type_text_equal(c.type, dx, t.type, dy, same_dialect):
            diffs.append(f"type {c.type} ↔ {t.type}")
        if bool(c.nullable) != bool(t.nullable):
            diffs.append("NULL ↔ NOT NULL" if c.nullable else "NOT NULL ↔ NULL")
        if not o["ignore_defaults"] and not c.computed and norm_default(c.default) != norm_default(t.default) and (same_dialect or (c.default and t.default) or True):
            if same_dialect or T.SIMPLE_DEFAULT_RE.match(c.default or "NULL") or not c.default:
                diffs.append(f"default {c.default or '—'} ↔ {t.default or '—'}")
        if bool(c.computed) != bool(t.computed) or (same_dialect and c.computed and norm_code(c.computed, o) != norm_code(t.computed, o)):
            diffs.append(f"computed {c.computed or '—'} ↔ {t.computed or '—'}")
        if bool(c.autoinc) != bool(t.autoinc):
            diffs.append("identity ↔ no identity" if c.autoinc else "no identity ↔ identity")
        if not o["ignore_collation"] and same_dialect and (c.collation or "") != (t.collation or ""):
            diffs.append(f"collation {c.collation or '—'} ↔ {t.collation or '—'}")
        if diffs:
            det.append({"what": "column", "name": c.name, "kind": "changed", "source": _coldesc(c), "target": _coldesc(t), "text": "; ".join(diffs)})
    for c in y.columns:
        if key(c.name) not in xc:
            det.append({"what": "column", "name": c.name, "kind": "only_target", "source": "", "target": _coldesc(c)})
    if not o["ignore_column_order"]:
        ox = [key(c.name) for c in x.columns if key(c.name) in yc]
        oy = [key(c.name) for c in y.columns if key(c.name) in xc]
        if ox != oy:
            det.append({"what": "order", "name": "", "kind": "changed", "source": ", ".join(c.name for c in x.columns),
                        "target": ", ".join(c.name for c in y.columns), "text": "the order of the columns differs"})
    # primary key
    if [key(c) for c in x.pk] != [key(c) for c in y.pk]:
        det.append({"what": "primary key", "name": "", "kind": "changed", "source": _cols_text(x.pk) or "—", "target": _cols_text(y.pk) or "—",
                    "text": "the primary key differs"})
    elif not o["ignore_constraint_names"] and x.pk_name and y.pk_name and key(x.pk_name) != key(y.pk_name) \
            and not (T.system_name(x.pk_name) or T.system_name(y.pk_name)):
        det.append({"what": "primary key", "name": x.pk_name, "kind": "changed", "source": x.pk_name, "target": y.pk_name, "text": "name of the key"})
    # foreign keys: by columns and referenced table
    def fk_sig(f):
        return (tuple(key(c) for c in f.columns), key(f.ref_table), tuple(key(c) for c in f.ref_columns))
    def fk_rules(f):
        return ((f.on_delete or "NO ACTION").upper().replace("RESTRICT", "NO ACTION"), (f.on_update or "NO ACTION").upper().replace("RESTRICT", "NO ACTION"))
    fy = {fk_sig(f): f for f in y.fks}
    fx = {fk_sig(f): f for f in x.fks}
    for s, f in fx.items():
        g = fy.get(s)
        desc = f"({', '.join(f.columns)}) → {f.ref_table} ({', '.join(f.ref_columns)})"
        if g is None:
            det.append({"what": "foreign key", "name": f.name, "kind": "only_source", "source": desc, "target": ""})
        elif fk_rules(f) != fk_rules(g):
            det.append({"what": "foreign key", "name": f.name, "kind": "changed", "source": desc + " " + "/".join(fk_rules(f)),
                        "target": desc + " " + "/".join(fk_rules(g)), "text": "ON DELETE / ON UPDATE"})
        elif not o["ignore_constraint_names"] and f.name and g.name and key(f.name) != key(g.name) and not (T.system_name(f.name) or T.system_name(g.name)):
            det.append({"what": "foreign key", "name": f.name, "kind": "changed", "source": f.name, "target": g.name, "text": "name of the foreign key"})
    for s, g in fy.items():
        if s not in fx:
            det.append({"what": "foreign key", "name": g.name, "kind": "only_target", "source": "",
                        "target": f"({', '.join(g.columns)}) → {g.ref_table} ({', '.join(g.ref_columns)})"})
    # indexes, unique and check constraints
    # a unique constraint and a unique index on the same columns do the same – compared as one kind
    def uniq(t):
        out = {tuple(key(c) for c in u["columns"]): dict(u, kind="constraint") for u in t.uniques}
        for i in t.indexes:
            if i.unique:
                out.setdefault(tuple(key(c) for c in i.columns), {"name": i.name, "columns": list(i.columns), "kind": "index"})
        return out
    _diff_sets(det, "index", {tuple(key(c) for c in i.columns): i for i in x.indexes if not i.unique},
               {tuple(key(c) for c in i.columns): i for i in y.indexes if not i.unique},
               lambda i: f"({', '.join(i.columns)})", lambda i: i.name, o, key)
    _diff_sets(det, "unique", uniq(x), uniq(y), lambda u: f"UNIQUE ({', '.join(u['columns'])})" + (" – index" if u["kind"] == "index" else ""),
               lambda u: u.get("name"), o, key)
    if same_dialect:
        _diff_sets(det, "check", {norm_code(c.get("expr") or "", o): c for c in x.checks}, {norm_code(c.get("expr") or "", o): c for c in y.checks},
                   lambda c: c.get("expr") or "", lambda c: c.get("name"), o, key)
    return det


def _diff_sets(det, what, a: dict, b: dict, desc, name, o, key):
    for s, i in a.items():
        j = b.get(s)
        if j is None:
            det.append({"what": what, "name": name(i), "kind": "only_source", "source": desc(i), "target": ""})
        elif not o["ignore_constraint_names"] and name(i) and name(j) and key(name(i)) != key(name(j)) \
                and not (T.system_name(name(i)) or T.system_name(name(j))):
            det.append({"what": what, "name": name(i), "kind": "changed", "source": name(i), "target": name(j), "text": f"name of the {what}"})
    for s, j in b.items():
        if s not in a:
            det.append({"what": what, "name": name(j), "kind": "only_target", "source": "", "target": desc(j)})


def _coldesc(c: Column) -> str:
    s = c.type + ("" if c.nullable else " NOT NULL")
    if c.default:
        s += f" DEFAULT {c.default}"
    if c.computed:
        s += f" COMPUTED ({c.computed})"
    if c.autoinc:
        s += " IDENTITY"
    return s


# ============================================================================ script (target ← source)
def script(res, a, b, src, dst, ss, ts, o):
    same = res["same_dialect"]
    notes: list = []
    head, drops_fk, drops, create, alter, add_fk, code, tail = [], [], [], [], [], [], [], []
    key = (lambda n: T.nkey(n, o["ignore_case"]))
    tables_s, tables_t = a.get(M.TABLE, {}), b.get(M.TABLE, {})

    def note(s):
        notes.append(s)

    # names in the target: an existing table / column keeps its name, a new one is case folded for the target
    tgt_tables = {key(n): n for n in tables_t}

    def tmap(n):
        return tgt_tables.get(key(n)) or (n if same else T.target_name(n, src, dst))

    def cmap(table, col):
        t = tables_t.get(tgt_tables.get(key(table), ""))
        if t is not None:
            c = t["table"].col(col)
            if c is not None:
                return c.name
        return col if same else T.target_name(col, src, dst)

    def fk_for_target(table, fk):
        return M.ForeignKey(fk.name if same or not fk.name else T.target_name(fk.name, src, dst),
                            [cmap(table, c) for c in fk.columns], tmap(fk.ref_table),
                            [cmap(fk.ref_table, c) for c in fk.ref_columns], ts, fk.on_delete, fk.on_update)

    # tables only in the source – in the order of their foreign keys, keys added at the end
    new = [x for x in res["objects"] if x["type"] == M.TABLE and x["status"] == "only_source"]
    names = [x["source_name"] for x in new]
    parents = {n: [(fk.ref_table, fk) for fk in tables_s[n]["table"].fks] for n in names}
    canon = {key(n): n for n in names}
    parents = {n: [(canon.get(key(p), p), fk) for p, fk in lst] for n, lst in parents.items()}
    lo = T.load_order(names, parents)
    for n in lo["order"]:
        ti = tables_s[n]["table"]
        tn = tmap(n)
        notes_c: list = []
        cols = []
        for c in ti.columns:
            nc = T.target_column(c, ti.types[c.name.upper()], src.dialect, dst, notes_c)
            nc.name = cmap(n, c.name)
            nc.pk = any(key(p) == key(c.name) for p in ti.pk)
            cols.append(nc)
        inline = [fk_for_target(n, fk) for fk in ti.fks] if dst.dialect == "sqlite" else []
        create.append(f"-- table {tn}" + (f" ({'; '.join(notes_c)})" if notes_c else ""))
        create += [s + ";" for s in dst.create_table_sql(tn, ts, cols, inline)]
        for u in ti.uniques:
            nm = u.get("name") if u.get("name") and not T.system_name(u.get("name")) else f"UQ_{tn}_{'_'.join(u['columns'])}"[:30]
            try:
                create += [s + ";" for s in dst.add_constraint_sql(tn, ts, dst.unique_clause({"name": T.target_name(nm, src, dst) if not same else nm,
                                                                                               "columns": [cmap(n, c) for c in u["columns"]]}))]
            except NotImplementedError:
                pass
        for i in ti.indexes:
            nm = i.name if i.name and not T.system_name(i.name) else f"IX_{tn}_{'_'.join(i.columns)}"[:30]
            create += [s + ";" for s in dst.create_index_sql(tn, ts, Index(T.target_name(nm, src, dst) if not same else nm,
                                                                            [cmap(n, c) for c in i.columns], i.unique))]
        if dst.dialect != "sqlite":
            for fk in ti.fks:
                add_fk.append(_add_fk(dst, tn, ts, fk_for_target(n, fk)))
    # tables in both
    for x in res["objects"]:
        if x["type"] != M.TABLE or x["status"] != "different":
            continue
        tx, ty = tables_s[x["source_name"]]["table"], tables_t[x["target_name"]]["table"]
        tname = x["target_name"]
        yc = {key(c.name): c for c in ty.columns}
        colch = []                 # column changes of the table – planned together (the database may refuse some)
        for d in x["details"]:
            w, k = d["what"], d["kind"]
            if w == "column":
                if k == "only_source":
                    c = tx.col(d["name"])
                    nc = T.target_column(c, tx.types[c.name.upper()], src.dialect, dst, [])
                    nc.name = cmap(x["source_name"], c.name)
                    nc.pk = False
                    colch.append({"op": "add", "old": None, "new": nc})
                elif k == "only_target":
                    if o["drop_columns"]:
                        colch.append({"op": "drop", "old": yc[key(d["name"])], "new": None})
                    else:
                        alter.append(f"-- {tname}.{d['name']} is only in the target (dropping columns is switched off)")
                else:
                    c = tx.col(d["name"])
                    old = yc[key(d["name"])]
                    nc = T.target_column(c, tx.types[c.name.upper()], src.dialect, dst, [])
                    nc.name = old.name
                    nc.pk = old.pk
                    nc.comment = old.comment
                    nc.position = old.position
                    if not same:
                        if type_text_equal(c.type, src, old.type, dst, False):
                            nc.type = old.type
                        nc.charset, nc.collation = old.charset, old.collation
                    colch.append({"op": "alter", "old": old, "new": nc, "text": d.get("text", "")})
            elif w == "primary key":
                if ty.pk:
                    alter += _safe(dst.drop_pk_sql, (tname, ts), f"{tname}: drop primary key", notes)
                if tx.pk:
                    alter += _safe(dst.add_pk_sql, (tname, ts, [(yc.get(key(c)).name if yc.get(key(c)) else c) for c in tx.pk]), f"{tname}: primary key", notes)
            elif w == "foreign key":
                if k in ("only_target", "changed"):
                    g = _find_fk(ty, d, key, by_target=True)
                    if g is not None and (k == "changed" or o["include_drops"]):
                        drops_fk += _safe(dst.drop_fk_sql, (tname, ts, g.name), f"{tname}: drop foreign key {g.name}", notes)
                if k in ("only_source", "changed"):
                    f = _find_fk(tx, d, key, by_target=False)
                    if f is not None:
                        add_fk.append(_add_fk(dst, tname, ts, fk_for_target(x["source_name"], f)))
            elif w in ("index",):
                if k == "only_source":
                    i = next((i for i in tx.indexes if i.name == d["name"]), None)
                    if i is not None:
                        alter += [s + ";" for s in dst.create_index_sql(tname, ts, Index(i.name, [(yc.get(key(c)).name if yc.get(key(c)) else c) for c in i.columns], i.unique))]
                elif k == "only_target" and o["include_drops"]:
                    alter += _safe(dst.drop_index_sql, (tname, ts, d["name"]), f"{tname}: drop index", notes)
            elif w in ("unique", "check"):
                tgt_cols = lambda cols: [(yc.get(key(c)).name if yc.get(key(c)) else c) for c in cols]
                if k == "only_source":
                    if w == "unique":
                        item = next((u for u in tx.uniques if u.get("name") == d["name"]), None)
                        ix = next((i for i in tx.indexes if i.unique and i.name == d["name"]), None)
                        nm = d["name"] if d["name"] and not T.system_name(d["name"]) else f"UQ_{tname}_{'_'.join(item['columns'] if item else ix.columns)}"[:30]
                        if item is not None:
                            alter += _safe(dst.add_constraint_sql, (tname, ts, dst.unique_clause({"name": nm, "columns": tgt_cols(item["columns"])})),
                                           f"{tname}: unique constraint", notes)
                        elif ix is not None:
                            alter += [s + ";" for s in dst.create_index_sql(tname, ts, Index(nm, tgt_cols(ix.columns), True))]
                    else:
                        item = next((u for u in tx.checks if u.get("name") == d["name"]), None)
                        if item is not None:
                            nm = item.get("name") if item.get("name") and not T.system_name(item.get("name")) else f"CK_{tname}"[:30]
                            alter += _safe(dst.add_constraint_sql, (tname, ts, dst.check_clause(dict(item, name=nm))), f"{tname}: check constraint", notes)
                elif k == "only_target" and o["include_drops"] and d["name"]:
                    if w == "unique" and any(i.unique and i.name == d["name"] for i in ty.indexes):
                        alter += _safe(dst.drop_index_sql, (tname, ts, d["name"]), f"{tname}: drop unique index", notes)
                    else:
                        alter += _safe(dst.drop_constraint_sql, (tname, ts, d["name"]), f"{tname}: drop {w} constraint", notes)
            elif w == "order":
                alter.append(f"-- {tname}: {d['text']} (not changed by the script)")
        if colch:
            alter[:0] = []
            alter += _planned(dst, tname, ts, colch, notes)
    # code objects
    for otype in CODE_ORDER:
        for x in res["objects"]:
            if x["type"] != otype or x["status"] not in ("only_source", "different"):
                continue
            if not same:
                code.append(f"-- {otype} {x['name']}: the source can not be translated to {dst.display} automatically")
                note(f"{otype} {x['name']}: different database systems – not in the script")
                continue
            obj = DbObject(x["target_name"] or x["source_name"], otype, ts)
            srcode = x["source_ddl"]
            if not srcode.strip():
                continue
            code.append(f"-- {otype} {x['name']}" + (" (changed)" if x["status"] == "different" else " (new)"))
            try:
                stmts = dst.apply_source(obj, srcode) if x["status"] == "different" else [srcode.strip().rstrip(";").rstrip("^")]
            except Exception:      # noqa: BLE001
                stmts = [srcode.strip()]
            code += [_term(dst, s) for s in stmts]
    # drops of objects only in the target
    if o["include_drops"]:
        order = list(reversed(CODE_ORDER)) + [M.TABLE]
        for otype in order:
            for x in res["objects"]:
                if x["type"] == otype and x["status"] == "only_target":
                    obj = DbObject(x["target_name"], otype, ts)
                    if otype == M.TABLE:
                        for fk in tables_t[x["target_name"]]["table"].fks:
                            drops_fk += _safe(dst.drop_fk_sql, (x["target_name"], ts, fk.name), f"{x['target_name']}: drop foreign key", notes)
                    drops += [s + ";" for s in T._try(lambda: dst.drop_sql(obj), [f"DROP {otype.upper()} {dst.qname(obj.name, ts)}"])]
    parts = []
    def section(title, lines):
        if lines:
            parts.append(f"-- ==== {title}")
            parts.extend(lines)
            parts.append("")
    head.append(f"-- Synchronisation script: makes the target like the source ({src.display} → {dst.display})")
    head.append(f"-- {time.strftime('%Y-%m-%d %H:%M')}. Check it before running it; changes of tables with data may need the process of the structure editor.")
    section("foreign keys that change or go", drops_fk)
    section("objects only in the target", drops)
    section("new tables", create)
    section("changed tables", alter)
    section("foreign keys", add_fk)
    section("views, procedures, triggers …", code)
    body = "\n".join(parts)
    return ("\n".join(head) + "\n\n" + body) if body else "\n".join(head) + "\n-- the structures are the same – nothing to do\n", notes


def _planned(dst, table, ts, colch, notes) -> list:
    """column changes of one table: plain ALTER statements where the database takes them, otherwise the whole
    process of the structure editor (core.migrate) – or a note when the data needs a decision first"""
    from .migrate import Planner, plan_script
    ch = {"columns": [{"op": c["op"], "old": c["old"], "new": c["new"]} for c in colch], "pk": None, "add_indexes": [],
          "drop_indexes": [], "add_fks": [], "drop_fks": [], "drop_constraints": [], "add_uniques": [], "add_checks": [],
          "rename": None, "order": None, "drop_triggers": [], "triggers": []}
    what = "; ".join(f"{(c['old'] or c['new']).name}: " + {"add": "new column", "drop": "dropped"}.get(c["op"], c.get("text") or "changed") for c in colch)
    try:
        plan = Planner(dst, table, ts, ch, {"online": False, "backup": False}).plan()
    except NotImplementedError as e:
        notes.append(f"{table}: {e}")
        return [f"-- {table} ({what}): {e}"]
    except Exception as e:      # noqa: BLE001
        T._try(dst.rollback, None)
        notes.append(f"{table}: the change could not be planned: {e}")
        return [f"-- {table} ({what}): could not be planned – {e}"]
    finally:
        T.end_read(dst)
    if plan["blocked"]:
        lines = [f"-- {table} ({what}): the data needs a decision first – open the table, Structure tab, and Apply the change:"]
        lines += [f"--   * {i['message']}" for i in plan["issues"] if i.get("level") == "error"]
        notes.append(f"{table}: needs a decision about the data ({'; '.join(i['message'] for i in plan['issues'] if i.get('level') == 'error')})")
        return lines
    if plan["mode"] == "direct":
        return [f"-- {table}: {what}"] + [s.rstrip(";") + ";" for st in plan["steps"] for s in st["sql"]]
    notes.append(f"{table}: the database can not make the change directly – the script contains the whole process ({len(plan['steps'])} steps)")
    return [f"-- {table} ({what}): the database can not do this with one ALTER – the whole process follows", plan_script(dst, plan).rstrip()]


def _term(d, s: str) -> str:
    s = s.strip()
    if d.is_code(s) and d.dialect in ("firebird", "mysql"):
        return f"SET TERM ^ ;\n{s}^\nSET TERM ; ^" if d.dialect == "firebird" else f"DELIMITER $$\n{s}$$\nDELIMITER ;"
    return s if s.endswith(";") else s + ";"


def _safe(fn, args, what, notes):
    try:
        return [s + ";" for s in fn(*args)]
    except NotImplementedError as e:
        notes.append(f"{what}: {e}")
        return [f"-- {what}: {e}"]


def _find_fk(t: T.TableInfo, d, key, by_target):
    for f in t.fks:
        if f.name == d["name"]:
            return f
    return None


def _add_fk(dst, table, ts, fk) -> str:
    f = fk
    if T.system_name(f.name) or not f.name:
        nm = f"FK_{table}_{'_'.join(f.columns)}"[:30]
        f = M.ForeignKey(dst.normalize_ident(nm) if dst.identifier_case else nm, f.columns, f.ref_table, f.ref_columns, ts, f.on_delete, f.on_update)
    else:
        f = M.ForeignKey(f.name, f.columns, f.ref_table, f.ref_columns, ts, f.on_delete, f.on_update)
    try:
        return "\n".join(s + ";" for s in dst.add_fk_sql(table, ts, f))
    except NotImplementedError as e:
        return f"-- {table}: foreign key {f.name}: {e}"


def public(res: dict) -> dict:
    return res
