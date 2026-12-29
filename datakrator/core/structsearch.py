"""Search in the structure: objects by their name – tables, views, columns, indexes, primary / foreign keys, unique and
check constraints, triggers, procedures, functions, sequences, domains … – with the table they belong to.
Patterns: contains / whole name / starts / ends, or wildcards * and ? (e.g. CUST*_ID).
"""
from __future__ import annotations

import fnmatch
import re
import time

from . import dbtools as T
from . import model as M

KINDS = ["table", "view", "column", "index", "primary key", "foreign key", "unique", "check", "trigger",
         "procedure", "function", "sequence", "domain", "other"]
DEFAULT_OPTIONS = {"text": "", "match": "contains", "case": False, "kinds": None, "types_in_columns": False}
OTHER_TYPES = [M.PROCEDURE, M.FUNCTION, M.SEQUENCE, M.DOMAIN, M.MVIEW, M.PACKAGE, M.EXCEPTION, M.TYPE, M.EVENT, M.SYNONYM]
KIND_OF = {M.PROCEDURE: "procedure", M.FUNCTION: "function", M.SEQUENCE: "sequence", M.DOMAIN: "domain", M.MVIEW: "view"}


def _opts(o):
    out = dict(DEFAULT_OPTIONS)
    out.update({k: v for k, v in (o or {}).items() if k in DEFAULT_OPTIONS})
    return out


def matcher(o):
    t = (o["text"] or "").strip()
    flags = 0 if o["case"] else re.I
    if o["match"] == "pattern" or any(ch in t for ch in "*?"):
        rx = re.compile(fnmatch.translate(t), flags)
        return lambda s: bool(s) and bool(rx.match(s))
    if o["match"] == "exact":
        return lambda s: bool(s) and (s == t if o["case"] else s.upper() == t.upper())
    if o["match"] == "starts":
        return lambda s: bool(s) and (s.startswith(t) if o["case"] else s.upper().startswith(t.upper()))
    if o["match"] == "ends":
        return lambda s: bool(s) and (s.endswith(t) if o["case"] else s.upper().endswith(t.upper()))
    return lambda s: bool(s) and (t in s if o["case"] else t.upper() in s.upper())


def search(progress: T.Progress, d, cfg: dict) -> dict:
    o = _opts(cfg.get("options"))
    if not (o["text"] or "").strip():
        raise ValueError("Enter the name to search for")
    kinds = set(o["kinds"] or KINDS)
    schema = cfg.get("schema") or None
    hit = matcher(o)
    t0 = time.time()
    hits: list = []
    progress.partial = {"hits": hits, "options": o}

    def add(kind, name, table=None, detail="", otype=None, obj_name=None, parent=None):
        hits.append({"kind": kind, "name": name, "table": table, "detail": detail, "otype": otype,
                     "object": obj_name or table or name, "parent": parent, "schema": schema})

    tables = T.list_tables(d, schema)
    views = T._try(lambda: d.list_objects(M.VIEW, schema), []) if M.VIEW in d.object_types else []
    T.end_read(d)
    need_tables = kinds & {"column", "index", "primary key", "foreign key", "unique", "check", "trigger"}
    progress.total = len(tables) + len(views) + 1
    progress.item("tables", name="Tables", total=len(tables), state="run")
    for t in tables:
        progress.check()
        progress.set_phase(f"Reading {t.name}")
        if "table" in kinds and hit(t.name):
            add("table", t.name, None, "", M.TABLE, t.name)
        if need_tables:
            try:
                ti = T.read_table(d, t.name, schema, details=bool(need_tables - {"column"}))
            except Exception as e:      # noqa: BLE001
                T._try(d.rollback, None)
                progress.log(f"{t.name}: {e}", "warn")
                progress.add_done("tables", 1)
                continue
            if "column" in kinds:
                for c in ti.columns:
                    if hit(c.name) or (o["types_in_columns"] and hit(c.type)):
                        add("column", c.name, t.name, c.type + ("" if c.nullable else " NOT NULL") + (" · PK" if c.pk else "")
                            + (f" · computed ({c.computed})" if c.computed else ""), M.TABLE, t.name)
            if "primary key" in kinds and ti.pk_name and hit(ti.pk_name):
                add("primary key", ti.pk_name, t.name, f"({', '.join(ti.pk)})", M.TABLE, t.name)
            if "foreign key" in kinds:
                for f in ti.fks:
                    if hit(f.name):
                        add("foreign key", f.name, t.name, f"({', '.join(f.columns)}) → {f.ref_table} ({', '.join(f.ref_columns)})", M.TABLE, t.name)
            if "index" in kinds:
                for i in ti.indexes:
                    if hit(i.name):
                        add("index", i.name, t.name, f"{'UNIQUE ' if i.unique else ''}({', '.join(i.columns)})", M.TABLE, t.name)
            if "unique" in kinds:
                for u in ti.uniques:
                    if hit(u.get("name")):
                        add("unique", u["name"], t.name, f"UNIQUE ({', '.join(u['columns'])})", M.TABLE, t.name)
            if "check" in kinds:
                for c in ti.checks:
                    if hit(c.get("name")):
                        add("check", c["name"], t.name, f"CHECK ({c.get('expr')})", M.TABLE, t.name)
            if "trigger" in kinds:
                for tr in ti.triggers:
                    if hit(tr):
                        add("trigger", tr, t.name, "", M.TRIGGER, tr, parent=t.name)
        progress.add_done("tables", 1)
    progress.item("tables", state="ok", done=len(tables))
    progress.item("views", name="Views", total=len(views), state="run")
    for v in views:
        progress.check()
        if "view" in kinds and hit(v.name):
            add("view", v.name, None, "", M.VIEW, v.name)
        if "column" in kinds:
            for c in T._try(lambda: d.get_columns(v.name, schema), []):
                if hit(c.name) or (o["types_in_columns"] and hit(c.type)):
                    add("column", c.name, v.name, c.type + " · view column", M.VIEW, v.name)
            T.end_read(d)
        progress.add_done("views", 1)
    progress.item("views", state="ok", done=len(views))
    progress.item("other", name="Procedures, functions, sequences, domains …", state="run")
    for otype in OTHER_TYPES + ([M.TRIGGER] if "trigger" in kinds else []):
        if otype not in d.object_types:
            continue
        kind = KIND_OF.get(otype, "trigger" if otype == M.TRIGGER else "other")
        if kind not in kinds:
            continue
        progress.check()
        for ob in T._try(lambda: d.list_objects(otype, schema), []):
            if not hit(ob.name):
                continue
            if otype == M.TRIGGER and any(h["kind"] == "trigger" and h["name"] == ob.name for h in hits):
                continue
            add(kind, ob.name, ob.parent if otype == M.TRIGGER else None,
                M.TYPE_LABELS.get(otype, otype) if kind == "other" else ("on " + ob.parent if ob.parent else ""), otype, ob.name, parent=ob.parent)
        T.end_read(d)
    progress.item("other", state="ok")
    progress.add_done("other", 1)
    counts: dict = {}
    for h in hits:
        counts[h["kind"]] = counts.get(h["kind"], 0) + 1
    return {"hits": hits, "counts": counts, "options": o, "seconds": round(time.time() - t0, 2),
            "searched": {"tables": len(tables), "views": len(views)}}
