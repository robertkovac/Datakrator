"""Search in database: a text (or number, date …) in every column of the chosen tables and in the source code of
views, procedures, functions, triggers … Results per table and column with the number of rows and sample rows,
and per object the lines that contain the text.
"""
from __future__ import annotations

import re
import time

from . import dbtools as T
from . import model as M
from .migrate import limit_rows

DEFAULT_OPTIONS = {
    "text": "",
    "match": "contains",       # contains | exact | starts | ends
    "case": False,             # match upper / lower case exactly
    "kinds": "text",           # text | all (numbers, dates … as text too)
    "objects": True,           # also the source code of views, procedures, triggers …
    "object_types": None,      # None = all code types of the database
    "samples": 20,             # sample rows per table
}
TEXT_FAMS = ("char", "text")


def _opts(o):
    out = dict(DEFAULT_OPTIONS)
    out.update({k: v for k, v in (o or {}).items() if k in DEFAULT_OPTIONS})
    out["samples"] = max(1, min(int(out["samples"] or 20), 500))
    return out


def _pattern(o) -> str:
    t = o["text"]
    esc = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return {"exact": esc, "starts": esc + "%", "ends": "%" + esc}.get(o["match"], "%" + esc + "%")


def search(progress: T.Progress, d, cfg: dict) -> dict:
    o = _opts(cfg.get("options"))
    if not (o["text"] or "").strip():
        raise ValueError("Enter the text to search for")
    schema = cfg.get("schema") or None
    tables = cfg.get("tables")
    if tables is None:
        tables = [x.name for x in T.list_tables(d, schema)]
    pat = _pattern(o)
    t0 = time.time()
    results, objects = [], []
    progress.partial = {"tables": results, "objects": objects, "options": o, "seconds": 0, "cancelled": True,
                        "summary": {"tables": 0, "rows": 0, "objects": 0, "searched": 0}}

    def keep_partial():            # what a cancel leaves is a complete (shorter) result
        f = [r for r in results if r.get("rows")]
        progress.partial.update(seconds=round(time.time() - t0, 2), summary={
            "tables": len(f), "rows": sum(r["rows"] for r in f), "objects": len(objects), "searched": len(results)})
    for name in tables:
        progress.item("t:" + name.upper(), name=name, kind="table", state="wait")
    progress.total = len(tables)
    rx = re.compile(re.escape(o["text"]), 0 if o["case"] else re.I)
    progress.log(f"Searching for “{o['text']}” ({o['match']}{', case sensitive' if o['case'] else ''}, "
                 f"{'all columns' if o['kinds'] == 'all' else 'text columns'}) in {len(tables)} table{'s' if len(tables) != 1 else ''}")
    for name in tables:
        progress.check()
        k = "t:" + name.upper()
        t1 = time.time()
        progress.item(k, state="run")
        progress.set_phase(f"Searching in {name}")
        try:
            r = _search_table(d, name, schema, o, pat, rx)
        except T.Cancelled:
            raise
        except Exception as e:      # noqa: BLE001
            T._try(d.rollback, None)
            if progress.cancelled:              # the statement was interrupted by the cancel
                raise T.Cancelled("Cancelled") from e
            progress.item(k, state="error", msg=str(e).strip().splitlines()[0][:200])
            progress.log(f"{name}: could not be searched – {str(e).strip().splitlines()[0][:200]}", "error")
            results.append({"table": name, "state": "error", "message": str(e)})
            progress.add_done(k, 1)
            continue
        results.append(r)
        n = r["rows"]
        cols = ", ".join(f"{c['column']} ({c['rows']})" for c in r.get("columns") or [])
        progress.log(f"{name}: " + (f"{n} row{'' if n == 1 else 's'} – {cols}" if n else
                                    (r.get("note") or "not found")) + f"  [{T.fmt_dur(time.time() - t1)}]")
        progress.item(k, state="ok" if n else "skip", msg=f"{n} row{'' if n == 1 else 's'}" if n else "not found", found=n)
        progress.add_done(k, 1)
        keep_partial()
    if o["objects"]:
        types = [t for t in (o["object_types"] or d.object_types) if t in M.CODE_TYPES and t in d.object_types]
        for otype in types:
            progress.check()
            progress.set_phase(f"Searching in {M.TYPE_LABELS.get(otype, otype).lower()}")
            try:
                objs = d.list_objects(otype, schema)
            except Exception:      # noqa: BLE001
                T._try(d.rollback, None)
                continue
            hits = 0
            for ob in objs:
                progress.check()
                src = T._try(lambda: d.object_source(ob), "") or ""
                lines = [(i + 1, ln) for i, ln in enumerate(src.splitlines()) if rx.search(ln)]
                if lines:
                    hits += 1
                    objects.append({"type": otype, "label": M.TYPE_LABELS.get(otype, otype), "name": ob.name, "schema": ob.schema,
                                    "parent": ob.parent, "count": len(lines),
                                    "lines": [{"line": n, "text": ln.strip()[:300]} for n, ln in lines[:50]]})
            T.end_read(d)
            progress.log(f"{M.TYPE_LABELS.get(otype, otype)}: {len(objs)} searched, {hits} contain the text")
            keep_partial()
    found = [r for r in results if r.get("rows")]
    progress.log(f"Done in {T.fmt_dur(time.time() - t0)}: {len(found)} table{'s' if len(found) != 1 else ''} with "
                 f"{sum(r['rows'] for r in found)} rows, {len(objects)} object{'s' if len(objects) != 1 else ''}")
    return {"tables": results, "objects": objects, "options": o, "seconds": round(time.time() - t0, 2),
            "summary": {"tables": len(found), "rows": sum(r["rows"] for r in found), "objects": len(objects),
                        "searched": len(tables)}}


def _search_table(d, name, schema, o, pat, rx):
    ti = T.read_table(d, name, schema, details=False)
    cols = []
    for c in ti.columns:
        f = ti.types[c.name.upper()]
        if f.fam == "blob":
            continue
        if f.fam in TEXT_FAMS:
            cols.append((c.name, d.quote(c.name)))
        elif o["kinds"] == "all":
            cols.append((c.name, d.cast_text(d.quote(c.name))))
    if not cols:
        return {"table": name, "state": "ok", "rows": 0, "columns": [], "key": ti.pk, "samples": [], "note": "no searchable columns"}
    esc = " ESCAPE '\\'" if d.dialect not in ("mysql",) else ""
    # Firebird describes the parameter like the column (a pattern longer than a CHAR(4) column overflows): cast it
    ph = f"CAST(? AS VARCHAR({max(len(pat), 1)}))" if d.dialect == "firebird" else "?"
    if o["case"]:
        conds = [f"{e} LIKE {ph}{esc}" for _n, e in cols]
        val = pat
    else:
        conds = [f"UPPER({e}) LIKE {ph}{esc}" for _n, e in cols]
        val = pat.upper()
    where = " OR ".join(conds)
    sums = ", ".join(f"SUM(CASE WHEN {c} THEN 1 ELSE 0 END)" for c in conds)
    params = [val] * len(conds)
    row = d.query(f"SELECT COUNT(*), {sums} FROM {d.qname(name, schema)} WHERE {where}", params * 2)
    T.end_read(d)
    total = int(row[0][0] or 0) if row else 0
    per_col = [{"column": n, "rows": int(v or 0)} for (n, _e), v in zip(cols, row[0][1:])] if row else []
    samples = []
    if total:
        show = list(dict.fromkeys(ti.pk + [n for (n, _e), pc in zip(cols, per_col) if pc["rows"]]))
        sql = limit_rows(d, f"SELECT {', '.join(d.quote(c) for c in show)} FROM {d.qname(name, schema)} WHERE {where}", o["samples"])
        for r in d.query(sql, params):
            vals = [T.json_value(v) for v in r]
            hit = [i for i, v in enumerate(r) if show[i] not in ti.pk and v is not None and rx.search(T._to_text(v) or "")]
            samples.append({"values": vals, "hit": hit})
        T.end_read(d)
        sample_cols = show
    else:
        sample_cols = []
    first = next((c["column"] for c in per_col if c["rows"]), None)
    open_sql = None
    if total:
        open_sql = f"SELECT * FROM {d.qname(name, schema)}\nWHERE " + "\n   OR ".join(
            (f"{e} LIKE {_lit(pat)}{esc}" if o["case"] else f"UPPER({e}) LIKE {_lit(pat.upper())}{esc}")
            for (n, e), pc in zip(cols, per_col) if pc["rows"])
    return {"table": name, "state": "ok", "rows": total, "columns": [c for c in per_col if c["rows"]], "key": ti.pk,
            "sample_columns": sample_cols, "samples": samples, "first_column": first, "sql": open_sql}


def _lit(s):
    return "'" + s.replace("'", "''") + "'"
