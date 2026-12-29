"""Data compare: the rows of tables in two databases, matched by the key.

compare() reads the target rows (key → digest of the normalised values), then the source rows, and finds rows that
are only in the source, only in the target, or different (with the columns that differ). Keys of all differences are
kept for the synchronisation; samples (both sides' values) for the user interface.
sync() makes the target equal to the source: deletes (children first), inserts and updates (parents first) – applied
directly in batches or written as an SQL script.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import time
from decimal import Decimal, InvalidOperation

from . import dbtools as T

DEFAULT_OPTIONS = {
    "trim": True,            # trailing spaces of texts do not count
    "ignore_case": False,    # upper / lower case of texts does not count
    "empty_null": False,     # an empty text equals NULL
    "ignore_ms": False,      # fractions of seconds do not count
    "samples": 200,          # rows with differences kept per table and kind for the display
    "compare_blobs": True,   # binary columns are compared (by content)
}
NUM = ("int", "exact", "float")


def _opts(o):
    out = dict(DEFAULT_OPTIONS)
    out.update({k: v for k, v in (o or {}).items() if k in DEFAULT_OPTIONS})
    out["samples"] = max(10, min(int(out["samples"] or 200), 5000))
    return out


def cmp_family(a, b) -> str:
    """family in which two column types are compared"""
    if a.fam in NUM and b.fam in NUM:
        return "num"
    if a.fam == b.fam:
        return a.fam
    if {a.fam, b.fam} <= {"char", "text"}:
        return "text"
    if {a.fam, b.fam} <= {"date", "ts"}:
        return "ts"
    if "bool" in (a.fam, b.fam) and ({a.fam, b.fam} - {"bool"}) <= set(NUM):
        return "bool"
    return "text"


def normaliser(fam: str, o: dict):
    trim, ic, en, ims = o["trim"], o["ignore_case"], o["empty_null"], o["ignore_ms"]

    def text(v):
        if v is None:
            return None
        s = T._to_text(v)
        if trim:
            s = s.rstrip()
        if en and s == "":
            return None
        return s.lower() if ic else s

    def num(v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None if v is None or en or not isinstance(v, str) else v
        try:
            if isinstance(v, bool):
                return Decimal(int(v))
            d = Decimal(repr(v)) if isinstance(v, float) else Decimal(str(v).strip())
            d = d.normalize()
            return Decimal(0) if d == 0 else d
        except (InvalidOperation, ValueError):
            return text(v)

    def ts(v):
        v = T._to_ts(v)
        if isinstance(v, _dt.datetime):
            if ims:
                v = v.replace(microsecond=0)
            return v.isoformat(sep=" ")
        return text(v)

    def date(v):
        v = T._to_date(v)
        return v.isoformat() if isinstance(v, _dt.date) else text(v)

    def time_(v):
        v = T._to_time(v)
        if isinstance(v, _dt.time):
            return (v.replace(microsecond=0) if ims else v).isoformat()
        return text(v)

    def boolean(v):
        b = T._to_bool(v)
        return int(b) if isinstance(b, bool) else text(v)

    def blob(v):
        if v is None:
            return None
        b = T._to_bytes(v)
        return hashlib.md5(b).hexdigest() if isinstance(b, (bytes, bytearray)) else text(v)
    return {"num": num, "ts": ts, "date": date, "time": time_, "bool": boolean, "blob": blob}.get(fam, text)


def _digest(vals) -> bytes:
    return hashlib.blake2b(repr(vals).encode("utf-8", "replace"), digest_size=16).digest()


def plan(src, dst, cfg: dict) -> dict:
    """table pairs with their key and the columns compared (no data read)"""
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    existing = {T.nkey(x.name): x.name for x in T.list_tables(dst, ts)}
    out = []
    for spec in cfg.get("tables") or []:
        si = T.read_table(src, spec["source"], ss, details=False)
        tname = existing.get(T.nkey(spec.get("target") or spec["source"]))
        t = {"source": si.name, "target": tname, "where": (spec.get("where") or "").strip(),
             "target_where": (spec.get("target_where") or spec.get("where") or "").strip()}
        if not tname:
            t["skip"] = "not in the target database"
            out.append(t)
            continue
        ti = T.read_table(dst, tname, ts, details=False)
        pairs = []
        for c in si.columns:
            tc = ti.col(c.name)
            if tc is None:
                continue
            a, b = si.types[c.name.upper()], ti.types[tc.name.upper()]
            pairs.append({"source": c.name, "target": tc.name, "fam": cmp_family(a, b), "src_type": c.type, "dst_type": tc.type})
        only_s = [c.name for c in si.columns if ti.col(c.name) is None]
        only_t = [c.name for c in ti.columns if si.col(c.name) is None]
        want_key = spec.get("key") or ti.pk or si.pk
        key = [p for k in want_key for p in pairs if p["source"].upper() == k.upper() or p["target"].upper() == k.upper()]
        want_cols = {c.upper() for c in spec.get("columns") or []}
        t.update({"key": [p["source"] for p in key], "key_target": [p["target"] for p in key],
                  "columns": pairs, "compared": [p["source"] for p in pairs if (not want_cols or p["source"].upper() in want_cols)],
                  "only_source_cols": only_s, "only_target_cols": only_t, "src_pk": si.pk, "dst_pk": ti.pk,
                  "fks": [{"name": f.name, "ref_table": f.ref_table} for f in ti.fks]})
        if not key or len(key) != len(want_key):
            t["skip"] = "no key – choose the columns that identify a row"
        out.append(t)
    return {"tables": out}


def compare(progress: T.Progress, src, dst, cfg: dict) -> dict:
    o = _opts(cfg.get("options"))
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    p = plan(src, dst, cfg)
    for t in p["tables"]:
        progress.item(t["source"].upper(), name=t["source"], target=t.get("target"), state="skip" if t.get("skip") else "wait",
                      msg=t.get("skip") or "")
    results, private = [], {}
    t0 = time.time()
    progress.partial = {"tables": results, "options": o}
    for t in p["tables"]:
        if t.get("skip"):
            results.append({**t, "state": "skip"})
            continue
        progress.check()
        k = t["source"].upper()
        progress.item(k, state="run")
        progress.set_phase(f"Comparing {t['source']}")
        try:
            res, priv = _compare_table(progress, src, dst, t, ss, ts, o)
        except T.Cancelled:
            raise
        except Exception as e:      # noqa: BLE001
            for d in (src, dst):
                T._try(d.rollback, None)
            progress.item(k, state="error", msg=str(e))
            progress.log(f"{t['source']}: {e}", "error")
            results.append({**t, "state": "error", "message": str(e)})
            continue
        results.append(res)
        private[k] = priv
        diff = res["different"] + res["only_source"] + res["only_target"]
        progress.item(k, state="ok" if not diff else "warn", msg="identical" if not diff else
                      f"{res['different']} different, {res['only_source']} only in source, {res['only_target']} only in target")
    return {"tables": results, "options": o, "seconds": round(time.time() - t0, 2), "_private": private}


def _compare_table(progress, src, dst, t, ss, ts, o):
    k = t["source"].upper()
    cols = [c for c in t["columns"] if c["source"] in t["compared"] or c["source"] in t["key"]]
    if not o["compare_blobs"]:
        cols = [c for c in cols if c["fam"] != "blob" or c["source"] in t["key"]]
    key_idx = [next(i for i, c in enumerate(cols) if c["source"] == kc) for kc in t["key"]]
    val_idx = [i for i in range(len(cols)) if i not in key_idx]
    norms = [normaliser(c["fam"], o) for c in cols]
    total = (T.count_rows(src, t["source"], ss, t["where"]) or 0)
    total_t = (T.count_rows(dst, t["target"], ts, t["target_where"]) or 0)
    progress.item(k, total=total + total_t, done=0)
    progress.total += total + total_t

    def norm_row(row):
        return tuple(n(v) for n, v in zip(norms, row))
    # ---- target: key → (digest, normalised values only for the samples later)
    tgt: dict = {}
    sel_t = T.select_cols_sql(dst, t["target"], ts, [c["target"] for c in cols], t["target_where"])
    dup_t = 0
    for rows in T.read_batches(dst, sel_t, 2000, progress=progress):
        for row in rows:
            n = norm_row(row)
            kv = tuple(n[i] for i in key_idx)
            if kv in tgt:
                dup_t += 1
            tgt[kv] = _digest(tuple(n[i] for i in val_idx))
        progress.add_done(k, len(rows))
    T.end_read(dst)
    # ---- source
    sel_s = T.select_cols_sql(src, t["source"], ss, [c["source"] for c in cols], t["where"])
    only_s, diff, same = [], [], 0
    samples_s, samples_d = [], []          # (key, source row raw)
    seen: set = set()
    raw_key = {}
    for rows in T.read_batches(src, sel_s, 2000, progress=progress):
        for row in rows:
            n = norm_row(row)
            kv = tuple(n[i] for i in key_idx)
            seen.add(kv)
            dg = tgt.pop(kv, None)
            if dg is None:
                only_s.append(kv)
                raw_key[kv] = tuple(row[i] for i in key_idx)
                if len(samples_s) < o["samples"]:
                    samples_s.append((kv, row))
            elif dg != _digest(tuple(n[i] for i in val_idx)):
                diff.append(kv)
                raw_key[kv] = tuple(row[i] for i in key_idx)
                if len(samples_d) < o["samples"]:
                    samples_d.append((kv, row))
            else:
                same += 1
        progress.add_done(k, len(rows))
    T.end_read(src)
    only_t = list(tgt.keys())
    # ---- target values of the samples (by key)
    want = [kv for kv, _r in samples_d] + only_t[:o["samples"]]
    tvals = _fetch_by_key(dst, t["target"], ts, [c["target"] for c in cols], [cols[i]["target"] for i in key_idx], key_idx, want, norm_row, progress)
    for kv in only_t:
        if kv in tvals:
            raw_key[kv] = tuple(tvals[kv][i] for i in key_idx)
    rows_out = []
    for kv, row in samples_d:
        trow = tvals.get(kv)
        n_s = norm_row(row)
        n_t = norm_row(trow) if trow else None
        dcols = [i for i in val_idx if n_t is None or n_s[i] != n_t[i]]
        rows_out.append({"status": "different", "key": [T.json_value(row[i]) for i in key_idx],
                         "source": [T.json_value(v) for v in row], "target": [T.json_value(v) for v in trow] if trow else None,
                         "diff": dcols})
    for kv, row in samples_s:
        rows_out.append({"status": "only_source", "key": [T.json_value(row[i]) for i in key_idx],
                         "source": [T.json_value(v) for v in row], "target": None, "diff": []})
    for kv in only_t[:o["samples"]]:
        trow = tvals.get(kv)
        if trow is None:
            continue
        rows_out.append({"status": "only_target", "key": [T.json_value(trow[i]) for i in key_idx], "source": None,
                         "target": [T.json_value(v) for v in trow], "diff": []})
    res = {**t, "state": "ok", "source_rows": total, "target_rows": total_t, "same": same, "different": len(diff),
           "only_source": len(only_s), "only_target": len(only_t), "duplicates_target": dup_t,
           "cols": [c["source"] for c in cols], "cols_target": [c["target"] for c in cols], "fams": [c["fam"] for c in cols],
           "key_idx": key_idx, "rows": rows_out, "sampled": len(diff) > o["samples"] or len(only_s) > o["samples"] or len(only_t) > o["samples"]}
    priv = {"cols": cols, "key_idx": key_idx, "only_source": [raw_key[x] for x in only_s], "different": [raw_key[x] for x in diff],
            "only_target": [raw_key.get(x, x) for x in only_t]}
    return res, priv


def _fetch_by_key(d, table, schema, cols, key_cols, key_idx, keys_norm, norm_row, progress, raw_keys=None):
    """rows of table by key (normalised keys → raw row); keys are matched in Python after a ranged read"""
    out = {}
    if not keys_norm:
        return out
    want = set(keys_norm)
    # a key with one column: IN lists; otherwise OR of ANDs – 200 keys per statement
    lst = list(raw_keys if raw_keys is not None else keys_norm)
    for i in range(0, len(lst), 200):
        progress.check()
        part = lst[i:i + 200]
        if len(key_cols) == 1:
            where = f"{d.quote(key_cols[0])} IN ({', '.join('?' for _ in part)})"
            params = [kv[0] for kv in part]
        else:
            one = "(" + " AND ".join(f"{d.quote(c)} = ?" for c in key_cols) + ")"
            where = " OR ".join(one for _ in part)
            params = [v for kv in part for v in kv]
        sql = T.select_cols_sql(d, table, schema, cols, where)
        for rows in T.read_batches(d, sql, 1000, params=[_param(v) for v in params]):
            for row in rows:
                kv = tuple(norm_row(row)[j] for j in key_idx)
                if kv in want or raw_keys is not None:
                    out[kv] = row
    T.end_read(d)
    return out


def _param(v):
    """a normalised key value back as a parameter"""
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else v
    return v


def public(res: dict) -> dict:
    return {k: v for k, v in res.items() if not k.startswith("_")}


# ============================================================================ synchronisation
def sync(progress: T.Progress, src, dst, res: dict, cfg: dict) -> dict:
    """make the target equal to the source for the chosen tables and kinds.
    cfg: {tables: [names] (default all with differences), insert: bool, update: bool, delete: bool, script: bool}"""
    ss, ts = cfg.get("source_schema") or None, cfg.get("target_schema") or None
    private = res["_private"]
    want = {x.upper() for x in cfg.get("tables") or [t["source"] for t in res["tables"]]}
    tabs = [t for t in res["tables"] if t["source"].upper() in want and t.get("state") == "ok" and t["source"].upper() in private]
    do_ins, do_upd, do_del = cfg.get("insert", True), cfg.get("update", True), cfg.get("delete", False)
    script = bool(cfg.get("script"))
    # order by the foreign keys of the target
    names = [t["target"].upper() for t in tabs]
    parents = {}
    for t in tabs:
        parents[t["target"].upper()] = [(f["ref_table"].upper(), f) for f in t.get("fks") or []]
    lo = T.load_order(names, parents)
    by_t = {t["target"].upper(): t for t in tabs}
    order = [by_t[n] for n in lo["order"]]
    lines: list = []
    stats = {t["source"]: {"inserted": 0, "updated": 0, "deleted": 0} for t in tabs}
    for t in tabs:
        k = t["source"].upper()
        pr = private[k]
        n = (len(pr["only_source"]) if do_ins else 0) + (len(pr["different"]) if do_upd else 0) + (len(pr["only_target"]) if do_del else 0)
        progress.item(k, name=t["source"], target=t["target"], total=n, state="wait")
        progress.total += n
    if lo["cyclic"] and not script and dst.dialect not in ("sqlite", "mysql"):
        progress.log("Some tables reference each other (cycle) – rows may have to be synchronised in a second run", "warn")
    session_off = []
    if not script and dst.dialect == "sqlite":
        T.exec1(dst, "PRAGMA foreign_keys = OFF")
        session_off.append("PRAGMA foreign_keys = ON")
    elif not script and dst.dialect == "mysql":
        T.exec1(dst, "SET FOREIGN_KEY_CHECKS = 0")
        session_off.append("SET FOREIGN_KEY_CHECKS = 1")
    if script and dst.dialect == "mysql":
        lines.append("SET FOREIGN_KEY_CHECKS = 0;")
    try:
        # deletes: children first
        if do_del:
            for t in reversed(order):
                progress.check()
                k = t["source"].upper()
                pr = private[k]
                keys = pr["only_target"]
                if not keys:
                    continue
                progress.set_phase(f"Deleting rows from {t['target']}")
                kcols = [pr["cols"][i]["target"] for i in pr["key_idx"]]
                kf = [pr["cols"][i]["fam"] for i in pr["key_idx"]]
                sql = f"DELETE FROM {dst.qname(t['target'], ts)} WHERE {T.key_where(dst, kcols)}"
                if script:
                    lines.append(f"-- {t['target']}: {len(keys)} rows only in the target")
                    for kv in keys:
                        lines.append(f"DELETE FROM {dst.qname(t['target'], ts)} WHERE " +
                                     " AND ".join(f"{dst.quote(c)} = {T.literal(dst, _param(v), _litfam(f))}" for c, v, f in zip(kcols, kv, kf)) + ";")
                else:
                    for i in range(0, len(keys), 500):
                        part = [tuple(_param(v) for v in kv) for kv in keys[i:i + 500]]
                        T.executemany(dst, sql, part)
                        dst.commit()
                        progress.add_done(k, len(part))
                stats[t["source"]]["deleted"] = len(keys)
        # inserts and updates: parents first
        for t in order:
            progress.check()
            k = t["source"].upper()
            pr = private[k]
            cols = pr["cols"]
            key_idx = pr["key_idx"]
            val_idx = [i for i in range(len(cols)) if i not in key_idx]
            si = T.read_table(src, t["source"], ss, details=False)
            ti = T.read_table(dst, t["target"], ts, details=False)
            convs = [T.converter(si.types[c["source"].upper()], ti.types[c["target"].upper()], dst.dialect) for c in cols]
            tcols = [c["target"] for c in cols]
            norm = [normaliser(c["fam"], res["options"]) for c in cols]

            def fetch(keys):
                rows = _fetch_by_key(src, t["source"], ss, [c["source"] for c in cols], [cols[i]["source"] for i in key_idx], key_idx,
                                     [tuple(norm[j](v) for j, v in zip(key_idx, kv)) for kv in keys],
                                     lambda r: tuple(n(v) for n, v in zip(norm, r)), progress, raw_keys=[tuple(_param(v) for v in kv) for kv in keys])
                return [tuple(f(v) if f else v for f, v in zip(convs, r)) for r in rows.values()]
            jobs = []
            if do_ins and pr["only_source"]:
                jobs.append(("insert", pr["only_source"]))
            if do_upd and pr["different"] and val_idx:
                jobs.append(("update", pr["different"]))
            for kind, keys in jobs:
                progress.set_phase(f"{'Inserting' if kind == 'insert' else 'Updating'} rows of {t['target']}")
                if script:
                    lines.append(f"-- {t['target']}: {len(keys)} rows {'only in the source' if kind == 'insert' else 'different'}")
                for i in range(0, len(keys), 500):
                    progress.check()
                    rows = fetch(keys[i:i + 500])
                    if kind == "insert":
                        sql = f"INSERT INTO {dst.qname(t['target'], ts)} ({', '.join(dst.quote(c) for c in tcols)}) VALUES ({', '.join('?' for _ in tcols)})"
                        data = rows
                    else:
                        sql = (f"UPDATE {dst.qname(t['target'], ts)} SET {', '.join(f'{dst.quote(tcols[j])} = ?' for j in val_idx)} "
                               f"WHERE {T.key_where(dst, [tcols[j] for j in key_idx])}")
                        data = [tuple(r[j] for j in val_idx) + tuple(r[j] for j in key_idx) for r in rows]
                    if script:
                        for r in rows:
                            if kind == "insert":
                                lines.append(f"INSERT INTO {dst.qname(t['target'], ts)} ({', '.join(dst.quote(c) for c in tcols)}) VALUES ("
                                             + ", ".join(T.literal(dst, v, _litfam(cols[j]["fam"])) for j, v in enumerate(r)) + ");")
                            else:
                                lines.append(f"UPDATE {dst.qname(t['target'], ts)} SET "
                                             + ", ".join(f"{dst.quote(tcols[j])} = {T.literal(dst, r[j], _litfam(cols[j]['fam']))}" for j in val_idx)
                                             + " WHERE " + " AND ".join(f"{dst.quote(tcols[j])} = {T.literal(dst, r[j], _litfam(cols[j]['fam']))}" for j in key_idx) + ";")
                    elif data:
                        T.executemany(dst, sql, data)
                        dst.commit()
                    progress.add_done(k, len(rows))
                stats[t["source"]]["inserted" if kind == "insert" else "updated"] = len(keys)
            progress.item(k, state="ok")
    except Exception:
        if not script:
            T._try(dst.rollback, None)
        raise
    finally:
        for s in session_off:
            T._try(lambda: (T.exec1(dst, s), dst.commit()), None)
    if script and dst.dialect == "mysql":
        lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    return {"stats": stats, "script": "\n".join(lines) + ("\n" if lines else ""), "order": [t["target"] for t in order]}


def _litfam(fam):
    return {"num": "exact"}.get(fam, fam)
