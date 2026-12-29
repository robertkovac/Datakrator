"""Data pump: copy the rows of tables from one database to another (also between different database systems).

plan()  – what will happen: target table (existing or created), column pairs with the types, key, number of rows, the
          order of filling (parents before the tables that reference them) and how foreign keys in a cycle are handled
run()   – does it on own connections, table after table, in batches (commit after each batch), with a report

Order of filling: tables are filled in the order of their foreign keys. A foreign key in a cycle (two tables that
reference each other, or a table that references itself) can not be satisfied by the order alone; such a key is
  * left to the database when it can switch the checks off for the session (SQLite, MySQL / MariaDB),
  * filled in two passes when its columns may be empty: the rows are written with them empty, the values are set
    afterwards with UPDATE by the key,
  * otherwise dropped before the load and created again after it.
Tables created by the pump get their foreign keys (and indexes) after the data, so they never block the load.
With "replace" the old rows are deleted in the opposite order (children first).
"""
from __future__ import annotations

import re
import time
from typing import Optional

from . import dbtools as T
from .model import Column, ForeignKey, Index

MODES = ("append", "replace", "merge", "missing")
DEFAULT_OPTIONS = {
    "mode": "append",            # append | replace (delete the rows first) | merge (update or insert) | missing (only new keys)
    "create_missing": True,      # create tables that are not in the target
    "create_fks": True,          # foreign keys of created tables (after the data)
    "create_indexes": True,      # indexes / unique constraints of created tables (after the data)
    "batch": 1000,               # rows per batch – committed after each batch
    "on_error": "stop",          # stop | skip (rows that fail are written one by one and the bad ones are logged)
    "max_errors": 100,           # per table, with on_error = skip
    "disable_triggers": False,   # deactivate the triggers of the target tables during the load
    "reset_sequences": True,     # identity columns / sequences of the target continue after the copied values
    "empty_as_null": False,      # empty texts are written as NULL
    "trim": False,               # trailing spaces of texts are removed
    "verify": True,              # compare the number of rows afterwards
}
SIMPLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
CHECKS_OFF = ("sqlite", "mysql")      # foreign key checks can be switched off for the session


target_name = T.target_name


def _opts(o: Optional[dict]) -> dict:
    out = dict(DEFAULT_OPTIONS)
    out.update({k: v for k, v in (o or {}).items() if k in DEFAULT_OPTIONS})
    out["batch"] = max(1, min(int(out.get("batch") or 1000), 100000))
    out["max_errors"] = max(0, int(out.get("max_errors") or 0))
    if out["mode"] not in MODES:
        out["mode"] = "append"
    return out


# ============================================================================ plan
def plan(src, dst, cfg: dict, count: bool = True) -> dict:
    """the plan of a pump (no changes): tables, columns, order, handling of cycles, warnings"""
    o = _opts(cfg.get("options"))
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    existing = {T.nkey(x.name): x.name for x in T.list_tables(dst, ts)}
    tables, warnings, blocked = [], [], []
    infos: dict = {}
    for spec in cfg.get("tables") or []:
        sname = spec["source"]
        si = T.read_table(src, sname, ss, details=o["create_indexes"])
        tname_req = (spec.get("target") or "").strip()
        tname = existing.get(T.nkey(tname_req or sname)) or tname_req or target_name(sname, src, dst)
        exists = T.nkey(tname) in existing
        ti = T.read_table(dst, tname, ts, details=False) if exists else None
        notes: list = []
        cols = []
        tcols_by = {c.name.upper(): c for c in (ti.columns if ti else [])}
        cmap = {(m.get("source") or "").upper(): m.get("target") for m in spec.get("columns") or []} if spec.get("columns") else None
        for c in si.columns:
            st = si.types[c.name.upper()]
            want = cmap.get(c.name.upper(), "") if cmap is not None else None
            if cmap is not None and not want:
                cols.append({"source": c.name, "target": None, "src_type": c.type, "skip": "not selected"})
                continue
            if exists:
                tc = tcols_by.get((want or c.name).upper())
                if tc is None:
                    cols.append({"source": c.name, "target": None, "src_type": c.type, "skip": "no such column in the target"})
                    continue
                if tc.computed:
                    cols.append({"source": c.name, "target": tc.name, "src_type": c.type, "dst_type": tc.type, "skip": "computed in the target"})
                    continue
                if c.computed and src.dialect == dst.dialect and False:
                    pass
                dt = ti.types[tc.name.upper()]
                cols.append({"source": c.name, "target": tc.name, "src_type": c.type, "dst_type": tc.type,
                             "note": _type_note(st, dt), "autoinc": tc.autoinc, "nullable": tc.nullable})
            else:
                n_notes: list = []
                tc = T.target_column(c, st, src.dialect, dst, n_notes)
                if want:
                    tc.name = want
                else:
                    tc.name = target_name(c.name, src, dst)
                if tc.computed:
                    cols.append({"source": c.name, "target": tc.name, "src_type": c.type, "dst_type": tc.type,
                                 "skip": "computed (created as computed column)", "create": True, "coldef": tc})
                    continue
                cols.append({"source": c.name, "target": tc.name, "src_type": c.type, "dst_type": tc.type,
                             "note": "; ".join(x.split(": ", 1)[-1] for x in n_notes), "create": True, "coldef": tc,
                             "autoinc": tc.autoinc, "nullable": tc.nullable})
        used = [x for x in cols if not x.get("skip")]
        key_src = [k for k in si.pk]
        autonum = None
        extra_ix, extra_fk = [], []
        kspec = spec.get("key") or {}
        if exists:
            key = list(ti.pk)
        else:
            m = {x["source"].upper(): x["target"] for x in used}
            if kspec.get("mode") == "columns" and kspec.get("columns"):
                # the primary key of the new table: chosen columns of the source
                key_src = [k for k in kspec["columns"] if k.upper() in m]
                for x in cols:
                    if x.get("coldef") is not None and x["source"].upper() in {k.upper() for k in key_src}:
                        x["coldef"].nullable = False
                        x["nullable"] = False
                notes.append(f"primary key: {', '.join(m[k.upper()] for k in key_src)}")
            elif kspec.get("mode") == "none":
                key_src = []
            elif kspec.get("mode") == "new":
                # a new column numbered 1, 2, 3 … as the primary key
                nm = target_name((kspec.get("name") or "ID").strip() or "ID", src, dst)
                if nm.upper() in {x["target"].upper() for x in used if x.get("target")}:
                    blocked.append(f"{si.name}: the new key column {nm} has the name of a copied column")
                tc = T.target_column(Column(nm, "INTEGER", nullable=False), T.type_info("INTEGER"), "sqlite", dst, [])
                tc.nullable, tc.pk = False, True
                autonum = {"name": nm, "type": tc.type, "coldef": tc}
                notes.append(f"new column {nm} {tc.type} – numbered 1, 2, 3 … (primary key)")
                key_src = []
            key = [m[k.upper()] for k in key_src if k.upper() in m] + ([autonum["name"]] if autonum else [])
            # indexes and foreign keys asked for the new table (e.g. at the import of a file)
            for ix in spec.get("indexes") or []:
                cs = [m[c.upper()] for c in ix.get("columns") or [] if c.upper() in m]
                if cs:
                    extra_ix.append({"columns": cs, "unique": bool(ix.get("unique"))})
                    notes.append(f"{'unique index' if ix.get('unique') else 'index'} on {', '.join(cs)}")
            for fk in spec.get("fks") or []:
                cs = [m[c.upper()] for c in fk.get("columns") or [] if c.upper() in m]
                ref = (fk.get("ref_table") or "").strip()
                if not cs or not ref:
                    continue
                real = existing.get(T.nkey(ref))
                if not real:
                    blocked.append(f"{si.name}: the foreign key refers to {ref}, which is not in the target")
                    continue
                rti = T.read_table(dst, real, ts, details=False)
                rcols = fk.get("ref_columns") or rti.pk
                if len(rcols) != len(cs):
                    blocked.append(f"{si.name}: {real} has no primary key of {len(cs)} column(s) for the foreign key – choose its columns")
                    continue
                extra_fk.append({"columns": cs, "ref_table": real, "ref_columns": list(rcols)})
                notes.append(f"foreign key {', '.join(cs)} → {real}({', '.join(rcols)})")
        t = {"source": si.name, "target": tname, "exists": exists, "create": not exists and o["create_missing"],
             "columns": [{k: v for k, v in x.items() if k != "coldef"} for x in cols], "key": key,
             "autonum": {k: v for k, v in autonum.items() if k != "coldef"} if autonum else None,
             "extra_indexes": extra_ix, "extra_fks": extra_fk,
             "where": (spec.get("where") or "").strip(), "notes": notes, "rows": None, "target_rows": None}
        if not exists and not o["create_missing"]:
            t["skip"] = "not in the target (creating tables is switched off)"
            blocked.append(f"{si.name}: {t['skip']}")
        if not used:
            t["skip"] = "no columns to copy"
            blocked.append(f"{si.name}: no columns with the same name in {tname}")
        if o["mode"] in ("merge", "missing") and exists and not key:
            t["skip"] = f"no primary key in {tname} – needed for “{'update or insert' if o['mode'] == 'merge' else 'only new rows'}”"
            blocked.append(f"{si.name}: {t['skip']}")
        if exists and key and o["mode"] in ("merge", "missing"):
            missing_key = [k for k in key if k.upper() not in {x["target"].upper() for x in used}]
            if missing_key:
                t["skip"] = f"key column(s) {', '.join(missing_key)} of {tname} are not copied"
                blocked.append(f"{si.name}: {t['skip']}")
        if exists:
            req = [c.name for c in ti.columns if not c.nullable and not c.default and not c.autoinc and not c.computed
                   and c.name.upper() not in {x["target"].upper() for x in used}]
            if req:
                warnings.append(f"{tname}: NOT NULL column(s) {', '.join(req)} without a default are not filled – inserts will fail")
        if count:
            t["rows"] = T.count_rows(src, si.name, ss, t["where"])
            if exists:
                t["target_rows"] = T.count_rows(dst, tname, ts)
            if not exists and kspec.get("mode") == "columns" and key_src and t["rows"]:
                bad = _key_problems(src, si.name, ss, key_src, t["where"])
                if bad:
                    warnings.append(f"{tname}: the primary key {', '.join(key)} – {bad}; such rows will fail")
        infos[tname.upper()] = (si, ti, cols, autonum)
        tables.append(t)

    # ---- order: foreign keys of the target (existing tables) or of the source (created tables)
    by_target = {t["target"].upper(): t for t in tables if not t.get("skip")}
    src_to_tgt = {t["source"].upper(): t["target"].upper() for t in tables}
    parents_of: dict = {}
    enforced: set = set()
    for k, t in by_target.items():
        si, ti, _cols, _an = infos[k]
        lst = []
        if ti is not None:
            for fk in ti.fks:
                lst.append((fk.ref_table.upper(), fk))
                enforced.add((k, fk.name))
        else:
            for fk in si.fks:
                p = src_to_tgt.get(fk.ref_table.upper())
                if p:
                    lst.append((p, fk))
        parents_of[k] = lst
    lo = T.load_order(list(by_target), parents_of)
    cyclic = []
    for child, parent, fk in lo["cyclic"]:
        t = by_target[child]
        _si, ti, cols, _an = infos[child]
        if (child, fk.name) not in enforced:
            how = "created after the data"
        elif dst.dialect in CHECKS_OFF:
            how = "checks off during the load"
        else:
            tcols = {c.name.upper(): c for c in ti.columns}
            nullable = all(tcols.get(c.upper()) is not None and tcols[c.upper()].nullable for c in fk.columns)
            how = "two passes" if nullable and t["key"] else "dropped and created again"
        cyclic.append({"table": t["target"], "parent": by_target[parent]["target"], "fk": fk.name,
                       "columns": list(fk.columns), "how": how})
    # foreign keys from other target tables into replaced tables (the delete would fail)
    if o["mode"] == "replace":
        for k, t in by_target.items():
            if not t["exists"]:
                continue
            for r in T._try(lambda: dst.get_referencing(t["target"], ts), []) or []:
                if r["table"].upper() not in by_target:
                    warnings.append(f"{r['table']} (not copied) references {t['target']} – deleting its rows may fail")
            T.end_read(dst)
    for t in tables:
        if t.get("skip"):
            continue
        lst = [c for c in t["columns"] if c.get("note")]
        for c in lst:
            t["notes"].append(f"{c['source']}: {c['note']}")
    order = [by_target[k]["target"] for k in lo["order"]]
    levels = {by_target[k]["target"]: v for k, v in lo["level"].items()}
    for t in tables:
        t["level"] = levels.get(t["target"])
    groups = [[by_target[k]["target"] for k in g] for g in lo["groups"]]
    return {"tables": tables, "order": order, "levels": levels, "cyclic": cyclic, "groups": groups,
            "warnings": warnings, "blocked": blocked, "options": o, "source_dialect": src.dialect,
            "target_dialect": dst.dialect, "_infos": infos}


def _type_note(st, dt) -> str:
    if dt.fam in ("char",) and st.fam in ("char",) and st.length and dt.length and st.length > dt.length:
        return f"longer texts ({st.length} → {dt.length}) will fail"
    if dt.fam == "char" and st.fam == "text":
        return f"long texts may not fit ({dt.length})"
    if st.fam != dt.fam and not ({st.fam, dt.fam} <= {"int", "exact", "float"} or {st.fam, dt.fam} <= {"char", "text"}):
        return f"converted {st.fam} → {dt.fam}"
    if dt.fam == "int" and st.fam in ("exact", "float"):
        return "decimals are cut"
    return ""


def _orphans(dst, table, schema, x) -> int:
    """rows of the table whose foreign key values have no row in the referenced table"""
    on = " AND ".join(f"p.{dst.quote(rc)} = c.{dst.quote(cc)}" for cc, rc in zip(x["columns"], x["ref_columns"]))
    notnull = " AND ".join(f"c.{dst.quote(cc)} IS NOT NULL" for cc in x["columns"])
    try:
        return int(dst.scalar(f"SELECT COUNT(*) FROM {dst.qname(table, schema)} c WHERE {notnull} AND NOT EXISTS "
                              f"(SELECT 1 FROM {dst.qname(x['ref_table'], schema)} p WHERE {on})") or 0)
    except Exception:      # noqa: BLE001
        dst.rollback()
        return 0
    finally:
        T.end_read(dst)


def _key_problems(src, table, schema, cols, where=""):
    """empty or repeated values of the chosen key columns in the source ("" = none)"""
    q = ", ".join(src.quote(c) for c in cols)
    w = f" WHERE {where}" if where else ""
    try:
        nulls = src.scalar(f"SELECT COUNT(*) FROM {src.qname(table, schema)} WHERE ({w[7:] + ') AND (' if w else ''}"
                          + " OR ".join(f"{src.quote(c)} IS NULL" for c in cols) + ")")
        dup = src.scalar(f"SELECT COUNT(*) FROM (SELECT {q} FROM {src.qname(table, schema)}{w} GROUP BY {q} HAVING COUNT(*) > 1) x")
    except Exception:      # noqa: BLE001
        return ""
    finally:
        T.end_read(src)
    out = []
    if nulls:
        out.append(f"{nulls} row(s) without a value")
    if dup:
        out.append(f"{dup} value(s) repeated")
    return ", ".join(out)


def public_plan(p: dict) -> dict:
    return {k: v for k, v in p.items() if not k.startswith("_")}


# ============================================================================ run
class _TableRun:
    def __init__(self, t, si, ti, cols):
        self.t, self.si, self.ti, self.cols = t, si, ti, cols
        self.used = [c for c in cols if not c.get("skip")]
        self.read = self.inserted = self.updated = self.skipped = self.errors = 0
        self.error_rows: list = []
        self.seconds = 0.0
        self.state = "wait"
        self.message = ""
        self.autonum = None                  # {"name", "type", "coldef"}: a new key column numbered 1, 2, 3 …
        self.extra_late: list = []           # foreign keys asked for a new table, created after the data
        self.deferred_cols: list = []        # target column names filled in a second pass
        self.second_pass: list = []          # (key values, deferred values)


def run(progress: T.Progress, src, dst, cfg: dict) -> dict:
    p = plan(src, dst, cfg)
    o = p["options"]
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    infos = p.pop("_infos")
    runs = {}
    pos = {n.upper(): i for i, n in enumerate(p["order"])}
    for t in sorted(p["tables"], key=lambda t: pos.get(t["target"].upper(), len(pos))):      # shown in the order of filling
        k = t["target"].upper()
        si, ti, cols, autonum = infos[k]
        r = _TableRun(t, si, ti, cols)
        r.autonum = autonum
        runs[k] = r
        progress.item(k, name=t["target"], source=t["source"], total=t["rows"], state="skip" if t.get("skip") else "wait",
                      msg=t.get("skip") or "")
    order = [x.upper() for x in p["order"]]
    progress.total = sum((runs[k].t["rows"] or 0) for k in order)
    progress.partial = {"plan": public_plan(p), "tables": []}
    restore: list = []            # statements run at the end whatever happens (triggers on, checks on …)
    late_fks: list = []           # (table, ForeignKey, schema) created after the data
    dropped: list = []            # existing foreign keys dropped for the load – always created again
    created: list = []
    t0 = time.time()
    try:
        _session_settings(dst, restore, progress)
        # ---- 1. tables that are not in the target
        for k in order:
            r = runs[k]
            if not r.t["create"]:
                continue
            progress.check()
            progress.set_phase(f"Creating table {r.t['target']}")
            _create_table(dst, r, ts, o, src, p, runs, late_fks, progress)
            created.append(k)
        # ---- 2. foreign keys in a cycle that are neither checked off nor filled in two passes
        for cy in p["cyclic"]:
            k = cy["table"].upper()
            r = runs[k]
            if cy["how"] == "dropped and created again":
                fk = next(f for f in r.ti.fks if f.name == cy["fk"])
                progress.log(f"{cy['table']}: foreign key {fk.name} dropped for the load (cycle) – created again afterwards", "warn")
                _ddl(dst, dst.drop_fk_sql(cy["table"], ts, fk.name))
                item = (cy["table"], fk, ts)
                late_fks.append(item)
                dropped.append(item)          # created again also when the load fails
            elif cy["how"] == "two passes":
                for c in cy["columns"]:
                    if c.upper() not in {x.upper() for x in r.deferred_cols}:
                        r.deferred_cols.append(c)
        # ---- 3. replace: delete the old rows, children first
        if o["mode"] == "replace":
            progress.set_phase("Deleting the rows of the target tables")
            # the values of keys in a cycle first (in every table), so that the rows can then go children first
            for cy in p["cyclic"]:
                r = runs[cy["table"].upper()]
                if cy["how"] == "two passes" and r.t["exists"] and not r.t.get("skip"):
                    sets = ", ".join(f"{dst.quote(c)} = NULL" for c in cy["columns"])
                    T.exec1(dst, f"UPDATE {dst.qname(r.t['target'], ts)} SET {sets}")
            for k in reversed(order):
                r = runs[k]
                if r.t.get("skip") or not r.t["exists"]:
                    continue
                progress.check()
                n = T.exec1(dst, f"DELETE FROM {dst.qname(r.t['target'], ts)}")
                dst.commit()
                progress.log(f"{r.t['target']}: {n if n is not None and n >= 0 else 'all'} rows deleted")
        # ---- 4. triggers
        if o["disable_triggers"]:
            for k in order:
                r = runs[k]
                if r.t.get("skip") or not r.t["exists"]:
                    continue
                _triggers(dst, r.t["target"], ts, False, restore, progress)
        # ---- 5. the data, in order
        for k in order:
            r = runs[k]
            if r.t.get("skip"):
                continue
            progress.check()
            progress.set_phase(f"Copying {r.t['source']} → {r.t['target']}")
            progress.item(k, state="run")
            _copy_table(progress, src, dst, r, ss, ts, o)
        # ---- 6. second pass of keys in a cycle
        for k in order:
            r = runs[k]
            if not r.second_pass:
                continue
            progress.check()
            progress.set_phase(f"Setting the values of {', '.join(r.deferred_cols)} in {r.t['target']}")
            sets = ", ".join(f"{dst.quote(c)} = ?" for c in r.deferred_cols)
            sql = f"UPDATE {dst.qname(r.t['target'], ts)} SET {sets} WHERE {T.key_where(dst, r.t['key'])}"
            for i in range(0, len(r.second_pass), o["batch"]):
                part = r.second_pass[i:i + o["batch"]]
                T.executemany(dst, sql, [tuple(vals) + tuple(key) for key, vals in part])
                dst.commit()
            progress.log(f"{r.t['target']}: {len(r.second_pass)} rows completed in the second pass ({', '.join(r.deferred_cols)})")
        # ---- 7. keys / indexes after the data
        for item in late_fks:
            table, fk, sch = item
            progress.check()
            progress.set_phase(f"Creating foreign key {fk.name or ''} on {table}")
            if item in dropped:
                dropped.remove(item)
            try:
                _ddl(dst, dst.add_fk_sql(table, sch, fk))
            except NotImplementedError:
                pass
            except Exception as e:      # noqa: BLE001
                dst.rollback()
                progress.log(f"{table}: foreign key {fk.name} could not be created: {e}", "error")
                runs[table.upper()].message = f"foreign key {fk.name}: {e}"
        if o["create_indexes"]:
            for k in created:
                r = runs[k]
                _create_indexes(dst, r, ts, progress)
        for k in created:                          # indexes and foreign keys asked for new tables
            r = runs[k]
            for n, x in enumerate(r.t.get("extra_indexes") or []):
                name = f"{'UX' if x['unique'] else 'IX'}_{r.t['target']}_{'_'.join(x['columns'])}"[:30 if dst.dialect in ("oracle", "firebird") else 60]
                try:
                    _ddl(dst, dst.create_index_sql(r.t["target"], ts, Index(name, list(x["columns"]), x["unique"])))
                    progress.log(f"{r.t['target']}: {'unique index' if x['unique'] else 'index'} {name} created")
                except Exception as e:      # noqa: BLE001
                    dst.rollback()
                    progress.log(f"{r.t['target']}: index on {', '.join(x['columns'])}: {e}", "error")
                    r.message = f"index on {', '.join(x['columns'])}: {e}"
            for x in (r.t.get("extra_fks") or []):
                bad = _orphans(dst, r.t["target"], ts, x)
                fk = next((f for f in r.extra_late if f.ref_table == x["ref_table"] and list(f.columns) == list(x["columns"])), None)
                if bad:
                    msg = (f"{bad} row(s) have values of {', '.join(x['columns'])} that are not in {x['ref_table']}"
                           + (" – the foreign key is not created" if fk else " – SQLite keeps the key but these rows break it"))
                    progress.log(f"{r.t['target']}: {msg}", "error")
                    r.message = msg
                    continue
                if fk is None:
                    continue
                try:
                    _ddl(dst, dst.add_fk_sql(r.t["target"], ts, fk))
                    progress.log(f"{r.t['target']}: foreign key {fk.name} → {x['ref_table']} created")
                except Exception as e:      # noqa: BLE001
                    dst.rollback()
                    progress.log(f"{r.t['target']}: foreign key → {x['ref_table']}: {e}", "error")
                    r.message = f"foreign key → {x['ref_table']}: {e}"
        # ---- 8. identity / sequences
        if o["reset_sequences"]:
            for k in order:
                r = runs[k]
                if not r.t.get("skip") and r.inserted:
                    _reset_identity(dst, r, ts, progress)
    finally:
        for table, fk, sch in dropped:            # the load stopped before the keys were created again
            try:
                T._try(dst.rollback, None)
                _ddl(dst, dst.add_fk_sql(table, sch, fk))
                progress.log(f"{table}: foreign key {fk.name} created again")
            except Exception as e:      # noqa: BLE001
                T._try(dst.rollback, None)
                progress.log(f"{table}: foreign key {fk.name} could not be created again: {e} – create it yourself", "error")
        for sql in reversed(restore):
            try:
                T.exec1(dst, sql)
                dst.commit()
            except Exception as e:      # noqa: BLE001
                progress.log(f"{sql}: {e}", "error")
                try:
                    dst.rollback()
                except Exception:      # noqa: BLE001
                    pass
        progress.partial = _report(p, runs, order, t0, None)
    # ---- 9. check
    if o["verify"]:
        progress.set_phase("Checking the number of rows")
        for k in order:
            r = runs[k]
            if r.t.get("skip") or r.state == "error":
                continue
            n = T.count_rows(dst, r.t["target"], ts)
            r.t["target_rows_after"] = n
            expect = None
            if o["mode"] in ("replace",) or (r.t["create"] and not r.t["exists"]):
                expect = r.read - r.errors
            if expect is not None and n is not None and n != expect:
                r.state = "warn"
                r.message = (r.message + "; " if r.message else "") + f"{n} rows in the target, {expect} expected"
                progress.item(k, state="warn", msg=r.message)
    if dst.dialect == "sqlite":
        bad = T._try(lambda: dst.query("PRAGMA foreign_key_check"), [])
        if bad:
            progress.log(f"{len(bad)} rows violate foreign keys (PRAGMA foreign_key_check)", "warn")
    return _report(p, runs, order, t0, None)


def _report(p, runs, order, t0, error):
    out = []
    pos = {n.upper(): i for i, n in enumerate(order)}
    for t in sorted(p["tables"], key=lambda t: pos.get(t["target"].upper(), len(pos))):      # in the order of filling
        r = runs[t["target"].upper()]
        out.append({"source": t["source"], "target": t["target"], "created": bool(t["create"]), "state": r.state if not t.get("skip") else "skip",
                    "skip": t.get("skip"), "read": r.read, "inserted": r.inserted, "updated": r.updated, "skipped": r.skipped,
                    "errors": r.errors, "error_rows": r.error_rows, "seconds": round(r.seconds, 2), "message": r.message,
                    "target_rows_after": t.get("target_rows_after"), "level": t.get("level")})
    return {"plan": public_plan(p), "tables": out, "order": p["order"], "seconds": round(time.time() - t0, 2),
            "totals": {k: sum(x[k] for x in out) for k in ("read", "inserted", "updated", "skipped", "errors")}}


def _ddl(d, stmts):
    for s in stmts:
        T.exec1(d, s)
    d.commit()


def _session_settings(dst, restore, progress):
    if dst.dialect == "sqlite":
        T.exec1(dst, "PRAGMA foreign_keys = OFF")
        restore.append("PRAGMA foreign_keys = ON")
    elif dst.dialect == "mysql":
        T.exec1(dst, "SET FOREIGN_KEY_CHECKS = 0")
        restore.append("SET FOREIGN_KEY_CHECKS = 1")


def _create_table(dst, r: _TableRun, ts, o, src, p, runs, late_fks, progress):
    cols = []
    for c in r.cols:
        if c.get("create") and c.get("coldef") is not None:
            cols.append(c["coldef"])
    if r.autonum:
        cols.insert(0, r.autonum["coldef"])
    key = set(x.upper() for x in r.t["key"])
    for c in cols:
        c.pk = c.name.upper() in key
        if c.pk:
            c.nullable = False
    if src.dialect != dst.dialect:
        from .backup import single_identity
        single_identity(cols)
    fks = []
    src_to_tgt = {t["source"].upper(): t for t in p["tables"]}
    cmap = {c["source"].upper(): c["target"] for c in r.used}
    if o["create_fks"]:
        for fk in r.si.fks:
            pt = src_to_tgt.get(fk.ref_table.upper())
            if not pt or pt.get("skip") or not all(c.upper() in cmap for c in fk.columns):
                continue
            pmap = {}
            prun = runs[pt["target"].upper()]
            pmap = {c["source"].upper(): c["target"] for c in prun.used}
            if not all(c.upper() in pmap for c in fk.ref_columns):
                continue
            generated = T.system_name(fk.name) or src.dialect == "sqlite"      # SQLite has no names of foreign keys
            nfk = ForeignKey(None if generated else fk.name, [cmap[c.upper()] for c in fk.columns], pt["target"],
                             [pmap[c.upper()] for c in fk.ref_columns], ts, fk.on_delete, fk.on_update)
            if nfk.name is None:
                nfk.name = f"FK_{r.t['target']}_{len(fks) + 1}"[:30]
            nfk.name = target_name(nfk.name, src, dst)
            fks.append(nfk)
    for n, x in enumerate(r.t.get("extra_fks") or []):
        nm = target_name(f"FK_{r.t['target']}_{x['ref_table']}_{n + 1}"[:30], src, dst)
        fk = ForeignKey(nm, list(x["columns"]), x["ref_table"], list(x["ref_columns"]), ts)
        if dst.dialect == "sqlite":
            fks.append(fk)
        else:
            r.extra_late.append(fk)                           # (after the data, when no row is without its pair)
    inline = fks if dst.dialect == "sqlite" else []          # SQLite can add foreign keys only with the table
    stmts = dst.create_table_sql(r.t["target"], ts, cols, inline)
    _ddl(dst, stmts)
    progress.log(f"{r.t['target']}: table created ({len(cols)} columns)")
    for fk in fks if dst.dialect != "sqlite" else []:
        late_fks.append((r.t["target"], fk, ts))
    r.ti = T.read_table(dst, r.t["target"], ts, details=False)


def _create_indexes(dst, r: _TableRun, ts, progress):
    cmap = {c["source"].upper(): c["target"] for c in r.used}
    for n, u in enumerate(r.si.uniques or []):
        if all(c.upper() in cmap for c in u.get("columns") or []):
            try:
                name = u.get("name") if u.get("name") and not T.system_name(u.get("name")) else f"UQ_{r.t['target']}_{n + 1}"[:30]
                cols = [cmap[c.upper()] for c in u["columns"]]
                if dst.dialect == "sqlite":          # no ALTER TABLE … ADD CONSTRAINT: a unique index does the same
                    _ddl(dst, dst.create_index_sql(r.t["target"], ts, Index(name, cols, True)))
                else:
                    _ddl(dst, dst.add_constraint_sql(r.t["target"], ts, dst.unique_clause({"name": name, "columns": cols})))
            except NotImplementedError:
                pass
            except Exception as e:      # noqa: BLE001
                dst.rollback()
                progress.log(f"{r.t['target']}: unique constraint {u.get('name')}: {e}", "warn")
    for i, ix in enumerate(r.si.indexes or []):
        if not all(c.upper() in cmap for c in ix.columns):
            continue
        name = ix.name if ix.name and not T.system_name(ix.name) else f"IX_{r.t['target']}_{i + 1}"
        try:
            _ddl(dst, dst.create_index_sql(r.t["target"], ts, Index(name[:30] if dst.dialect in ("oracle", "firebird") else name,
                                                                     [cmap[c.upper()] for c in ix.columns], ix.unique)))
        except Exception as e:      # noqa: BLE001
            dst.rollback()
            progress.log(f"{r.t['target']}: index {name}: {e}", "warn")


def _triggers(dst, table, ts, on: bool, restore, progress):
    d = dst.dialect
    q = dst.qname(table, ts)
    try:
        if d == "firebird":
            names = [x.name if hasattr(x, "name") else str(x) for x in dst.get_table_triggers(table, ts)]
            act = [n for n in names if (T._try(lambda: dst.scalar("SELECT COALESCE(RDB$TRIGGER_INACTIVE, 0) FROM RDB$TRIGGERS WHERE RDB$TRIGGER_NAME = ?", (n,)), 1) or 0) == 0]
            dst.commit()
            for n in act:
                T.exec1(dst, f"ALTER TRIGGER {dst.quote(n)} INACTIVE")
                restore.append(f"ALTER TRIGGER {dst.quote(n)} ACTIVE")
            dst.commit()
            if act:
                progress.log(f"{table}: triggers deactivated: {', '.join(act)}")
        elif d == "postgres":
            T.exec1(dst, f"ALTER TABLE {q} DISABLE TRIGGER USER")
            restore.append(f"ALTER TABLE {q} ENABLE TRIGGER USER")
            dst.commit()
        elif d == "mssql":
            T.exec1(dst, f"DISABLE TRIGGER ALL ON {q}")
            restore.append(f"ENABLE TRIGGER ALL ON {q}")
            dst.commit()
        elif d == "oracle":
            T.exec1(dst, f"ALTER TABLE {q} DISABLE ALL TRIGGERS")
            restore.append(f"ALTER TABLE {q} ENABLE ALL TRIGGERS")
        else:
            progress.log(f"{table}: triggers can not be switched off in {dst.display} – they run during the load", "warn")
    except Exception as e:      # noqa: BLE001
        dst.rollback()
        progress.log(f"{table}: triggers could not be deactivated: {e}", "warn")


def _copy_table(progress: T.Progress, src, dst, r: _TableRun, ss, ts, o):
    t0 = time.time()
    k = r.t["target"].upper()
    used = r.used
    src_cols = [c["source"] for c in used]
    tgt_cols = [c["target"] for c in used]
    auto = r.autonum["name"] if r.autonum and not r.t["exists"] else None      # (the numbered key of a new table)
    seq = [0]
    convs = []
    for c in used:
        st = r.si.types[c["source"].upper()]
        dt = r.ti.types.get(c["target"].upper()) if r.ti else None
        f = T.converter(st, dt, dst.dialect) if dt is not None else None
        text = dt is not None and dt.fam in ("char", "text")
        convs.append((f, text))
    deferred = [i for i, c in enumerate(tgt_cols) if c.upper() in {x.upper() for x in r.deferred_cols}]
    key_idx = [next(i for i, c in enumerate(tgt_cols) if c.upper() == kc.upper()) for kc in r.t["key"]] \
        if r.t["key"] and all(kc.upper() in {c.upper() for c in tgt_cols} for kc in r.t["key"]) else []
    if deferred and not key_idx:
        raise RuntimeError(f"{r.t['target']}: the second pass needs the key columns")
    mode = o["mode"]
    existing: set = set()
    if mode in ("merge", "missing") and r.t["exists"]:
        kq = T.select_cols_sql(dst, r.t["target"], ts, r.t["key"])
        for rows in T.read_batches(dst, kq, 5000, progress=progress):
            for row in rows:
                existing.add(tuple(_norm_key(v) for v in row))
        T.end_read(dst)
    ins_cols = ([auto] if auto else []) + tgt_cols
    ins_sql = f"INSERT INTO {dst.qname(r.t['target'], ts)} ({', '.join(dst.quote(c) for c in ins_cols)}) VALUES ({', '.join('?' for _ in ins_cols)})"
    non_key = [i for i in range(len(tgt_cols)) if i not in key_idx]
    upd_sql = None
    if mode == "merge" and non_key:
        upd_sql = (f"UPDATE {dst.qname(r.t['target'], ts)} SET {', '.join(f'{dst.quote(tgt_cols[i])} = ?' for i in non_key)} "
                   f"WHERE {T.key_where(dst, [tgt_cols[i] for i in key_idx])}")
    identity_on = None
    if dst.dialect == "mssql" and any(c.get("autoinc") for c in used):
        identity_on = f"SET IDENTITY_INSERT {dst.qname(r.t['target'], ts)} ON"
        T.exec1(dst, identity_on)
    sel = T.select_cols_sql(src, r.si.name, ss, src_cols, r.t["where"])
    try:
        for rows in T.read_batches(src, sel, o["batch"], progress=progress):
            progress.check()
            ins, upd = [], []
            for row in rows:
                vals = []
                for v, (f, text) in zip(row, convs):
                    if f is not None:
                        v = f(v)
                    if text and isinstance(v, str):
                        if o["trim"]:
                            v = v.rstrip()
                        if o["empty_as_null"] and v == "":
                            v = None
                    vals.append(v)
                if deferred:
                    dv = [vals[i] for i in deferred]
                    if any(x is not None for x in dv):
                        r.second_pass.append(([vals[i] for i in key_idx], dv))
                        for i in deferred:
                            vals[i] = None
                if existing is not None and mode in ("merge", "missing") and key_idx:
                    kv = tuple(_norm_key(vals[i]) for i in key_idx)
                    if kv in existing:
                        if mode == "missing" or upd_sql is None:
                            r.skipped += 1
                        else:
                            upd.append(tuple(vals[i] for i in non_key) + tuple(vals[i] for i in key_idx))
                        continue
                    existing.add(kv)
                if auto:
                    seq[0] += 1
                    ins.append((seq[0], *vals))
                else:
                    ins.append(tuple(vals))
            r.read += len(rows)
            _write(dst, r, ins_sql, ins, "inserted", o, progress)
            if upd:
                _write(dst, r, upd_sql, upd, "updated", o, progress)
            progress.add_done(k, len(rows))
            if o["on_error"] == "skip" and o["max_errors"] and r.errors > o["max_errors"]:
                raise _TooMany(f"more than {o['max_errors']} rows failed")
        T.end_read(src)
        r.state = "warn" if r.errors else "ok"
        r.message = f"{r.errors} rows failed" if r.errors else ""
    except _TooMany as e:
        r.state = "error"
        r.message = str(e)
        progress.log(f"{r.t['target']}: stopped – {e}", "error")
        T.end_read(src)
    except T.Cancelled:
        r.state = "error"
        r.message = "cancelled"
        raise
    except Exception as e:      # noqa: BLE001
        r.state = "error"
        r.message = str(e)
        progress.item(k, state="error", msg=str(e))
        try:
            dst.rollback()
        except Exception:      # noqa: BLE001
            pass
        raise
    finally:
        if identity_on:
            T._try(lambda: (T.exec1(dst, identity_on.replace(" ON", " OFF")), dst.commit()), None)
        r.seconds = time.time() - t0
        progress.item(k, state=r.state, msg=r.message, inserted=r.inserted, updated=r.updated, skipped=r.skipped, errors=r.errors)
        if r.state in ("ok", "warn"):
            progress.log(f"{r.t['target']}: {r.read} read, {r.inserted} inserted"
                         + (f", {r.updated} updated" if r.updated else "") + (f", {r.skipped} skipped" if r.skipped else "")
                         + (f", {r.errors} failed" if r.errors else "") + f" ({T.fmt_dur(r.seconds)})", "warn" if r.errors else "info")


class _TooMany(Exception):
    pass


def _norm_key(v):
    if isinstance(v, str):
        return v.rstrip()
    if isinstance(v, bool):
        return int(v)
    try:
        from decimal import Decimal
        if isinstance(v, (float, Decimal)) and v == int(v):
            return int(v)
    except (OverflowError, ValueError):
        pass
    return v


def _write(dst, r: _TableRun, sql, rows, counter, o, progress):
    if not rows:
        return
    try:
        T.executemany(dst, sql, rows)
        dst.commit()
        setattr(r, counter, getattr(r, counter) + len(rows))
        return
    except Exception as e:      # noqa: BLE001
        try:
            dst.rollback()
        except Exception:      # noqa: BLE001
            pass
        if o["on_error"] != "skip":
            raise RuntimeError(f"{r.t['target']}: {e}") from e
    for row in rows:              # one by one: find the rows that fail
        try:
            T.exec1(dst, sql, row)
            dst.commit()
            setattr(r, counter, getattr(r, counter) + 1)
        except Exception as e:      # noqa: BLE001
            try:
                dst.rollback()
            except Exception:      # noqa: BLE001
                pass
            r.errors += 1
            if len(r.error_rows) < 20:
                r.error_rows.append({"values": [T.fmt_value(v, 40) for v in row], "error": str(e).strip().splitlines()[-1][:300]})
            if r.errors <= 5:
                progress.log(f"{r.t['target']}: row failed – {str(e).strip().splitlines()[-1][:200]}", "warn")


def _reset_identity(dst, r: _TableRun, ts, progress):
    d = dst.dialect
    q = dst.qname(r.t["target"], ts)
    for c in r.ti.columns if r.ti else []:
        try:
            if d == "postgres" and (c.autoinc or (c.default or "").lower().startswith("nextval(")):
                seq = dst.scalar("SELECT pg_get_serial_sequence(?, ?)", (q, c.name))
                if seq:
                    dst.query(f"SELECT setval(?, COALESCE((SELECT MAX({dst.quote(c.name)}) FROM {q}), 0) + 1, false)", (seq,))
                    dst.commit()
            elif d == "firebird" and c.autoinc:
                mx = dst.scalar(f"SELECT MAX({dst.quote(c.name)}) FROM {q}")
                dst.commit()
                if mx is not None:
                    T.exec1(dst, f"ALTER TABLE {q} ALTER COLUMN {dst.quote(c.name)} RESTART WITH {int(mx)}")
                    dst.commit()
            elif d == "mssql" and c.autoinc:
                T.exec1(dst, f"DBCC CHECKIDENT ('{q}', RESEED)")
                dst.commit()
        except Exception as e:      # noqa: BLE001
            try:
                dst.rollback()
            except Exception:      # noqa: BLE001
                pass
            progress.log(f"{r.t['target']}.{c.name}: the identity / sequence could not be set: {e}", "warn")
