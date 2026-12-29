"""Firebird GTT mirror: the contents of a global temporary table of another connection, built while it changes.

The rows of a GTT belong to the connection (ON COMMIT PRESERVE ROWS) or to the transaction (ON COMMIT DELETE ROWS)
that wrote them – no other connection can read them. The mirror follows the connection with a trace session (only
that connection: its statements with parameter values, its transactions, statistics per table) and repeats every
INSERT / UPDATE / DELETE / MERGE / UPDATE OR INSERT of the table in a connection of its own, in a transaction of its
own for every transaction of the followed connection (commit, rollback and commit retaining repeated). Firebird
evaluates the conditions, defaults and computed columns itself; the mirror's copy of the table behaves like the
original (also ON COMMIT DELETE ROWS).

Safety: a statement is not repeated when it would change something outside the mirror's own copy – generators
(GEN_ID, NEXT VALUE FOR, an identity column without a value), procedures and functions, EXECUTE BLOCK, or a trigger of
the table that writes to permanent tables, calls procedures, uses generators, posts events or runs dynamic SQL.
Every statement of the followed connection that changed the table is checked against the statistics the server sends:
a statement the mirror could not repeat, or one that changed a different number of rows, is reported – then the
picture may differ from the original.
"""
from __future__ import annotations

import collections
import datetime
import decimal
import re
import threading
import time

from . import dbtools as T
from . import fbtrace
from .values import display

# RDB$TRIGGER_TYPE: 1..6 single actions; multi-action types encode the actions in pairs of bits after the first one
_ACTIONS = {1: "insert", 2: "update", 3: "delete"}


def trigger_actions(ttype: int) -> tuple[str, set]:
    """(before|after|db, {insert, update, delete}) of a DML trigger type"""
    t = int(ttype or 0)
    if t >= 8192:
        return "db", set()
    when = "before" if t % 2 == 1 else "after"
    v = (t + 1) >> 1
    acts = set()
    for _ in range(3):
        a = v & 3
        if a:
            acts.add(_ACTIONS[a])
        v >>= 2
    return when, acts


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _name_re(name: str) -> str:
    """the table's name in SQL: plain (any case, if it is a plain upper-case name) or quoted"""
    quoted = re.escape(_q(name))
    if re.fullmatch(r"[A-Z][A-Z0-9_$]*", name):
        return rf"(?:{quoted}|(?<![\w$\"]){re.escape(name)}(?![\w$]))"
    return quoted


def list_gtts(d) -> list:
    rows = d.query(
        "SELECT TRIM(r.RDB$RELATION_NAME), r.RDB$RELATION_TYPE, "
        "(SELECT COUNT(*) FROM RDB$RELATION_FIELDS f WHERE f.RDB$RELATION_NAME = r.RDB$RELATION_NAME) "
        "FROM RDB$RELATIONS r WHERE r.RDB$RELATION_TYPE IN (4, 5) AND COALESCE(r.RDB$SYSTEM_FLAG, 0) = 0 "
        "ORDER BY r.RDB$RELATION_NAME")
    T._try(d.commit, None)
    return [{"name": r[0], "kind": "preserve" if r[1] == 4 else "delete", "columns": r[2]} for r in rows]


# ------------------------------------------------------------------ analysis of the table
_WRITE_RE = r"(?:INSERT\s+INTO|UPDATE\s+OR\s+INSERT\s+INTO|MERGE\s+INTO|UPDATE|DELETE\s+FROM)\s+(\"(?:[^\"]|\"\")+\"|[A-Za-z][\w$]*)"


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", " ", src or "", flags=re.S)
    src = re.sub(r"--[^\n]*", " ", src)
    return re.sub(r"'(?:[^']|'')*'", "''", src)


def _ident(tok: str) -> str:
    return tok[1:-1].replace('""', '"') if tok.startswith('"') else tok.upper()


def analyze(d, table: str) -> dict:
    """the table's columns, its triggers (which ones would change something outside the mirror) and the objects of the
    database that write to the table (their changes can not be repeated – only reported)"""
    kind = d.query("SELECT RDB$RELATION_TYPE FROM RDB$RELATIONS WHERE RDB$RELATION_NAME = ?", (table,))
    if not kind or kind[0][0] not in (4, 5):
        raise RuntimeError(f"{table} is not a global temporary table")
    gtts = {r[0].strip() for r in d.query("SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$RELATION_TYPE IN (4, 5)")}
    cols = d.query(
        "SELECT TRIM(f.RDB$FIELD_NAME), f.RDB$IDENTITY_TYPE, fl.RDB$COMPUTED_BLR FROM RDB$RELATION_FIELDS f "
        "JOIN RDB$FIELDS fl ON fl.RDB$FIELD_NAME = f.RDB$FIELD_SOURCE WHERE f.RDB$RELATION_NAME = ? ORDER BY f.RDB$FIELD_POSITION", (table,))
    routines = {r[0].strip() for r in d.query("SELECT RDB$PROCEDURE_NAME FROM RDB$PROCEDURES WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0")}
    try:
        routines |= {r[0].strip() for r in d.query("SELECT RDB$FUNCTION_NAME FROM RDB$FUNCTIONS WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0")}
        routines |= {r[0].strip() for r in d.query("SELECT RDB$PACKAGE_NAME FROM RDB$PACKAGES WHERE COALESCE(RDB$SYSTEM_FLAG, 0) = 0")}
    except Exception:      # noqa: BLE001
        pass
    trig = d.query("SELECT TRIM(RDB$TRIGGER_NAME), RDB$TRIGGER_TYPE, RDB$TRIGGER_SOURCE, COALESCE(RDB$TRIGGER_INACTIVE, 0) "
                   "FROM RDB$TRIGGERS WHERE RDB$RELATION_NAME = ? ORDER BY RDB$TRIGGER_SEQUENCE", (table,))
    triggers, unsafe = [], {}
    for name, ttype, src, inactive in trig:
        when, acts = trigger_actions(ttype)
        reasons = []
        if not inactive:
            code = _strip_comments(str(src or ""))
            for m in re.finditer(_WRITE_RE, code, re.I):
                t = _ident(m.group(1))
                if t not in gtts and t not in ("NEW", "OLD"):
                    reasons.append(f"writes to {t}")
            if re.search(r"\bGEN_ID\s*\(|\bNEXT\s+VALUE\s+FOR\b", code, re.I):
                reasons.append("uses a generator")
            if re.search(r"\bEXECUTE\s+PROCEDURE\b", code, re.I):
                reasons.append("calls a procedure")
            if re.search(r"\bEXECUTE\s+STATEMENT\b", code, re.I):
                reasons.append("runs dynamic SQL")
            if re.search(r"\bPOST_EVENT\b", code, re.I):
                reasons.append("posts an event")
            if re.search(r"\bIN\s+AUTONOMOUS\s+TRANSACTION\b", code, re.I):
                reasons.append("has an autonomous transaction")
            for r in sorted(routines):
                if re.search(rf"(?<![\w$]){re.escape(r)}(?![\w$])", code, re.I) and f"calls {r}" not in reasons:
                    if re.search(rf"(?:FROM|JOIN|PROCEDURE|=|\(|,)\s*{re.escape(r)}\s*[(.]|{re.escape(r)}\s*\(", code, re.I):
                        reasons.append(f"calls {r}")
            reasons = list(dict.fromkeys(reasons))
            for a in acts if reasons else ():
                unsafe.setdefault(a, []).append(f"trigger {name} {', '.join(reasons)}")
        triggers.append({"name": name, "when": when, "actions": sorted(acts), "inactive": bool(inactive), "unsafe": reasons})
    identity = [c[0] for c in cols if c[1] is not None]
    # who else writes to the table: procedures, triggers of other tables, functions
    writers = []
    deps = d.query("SELECT DISTINCT TRIM(RDB$DEPENDENT_NAME), RDB$DEPENDENT_TYPE FROM RDB$DEPENDENCIES "
                   "WHERE RDB$DEPENDED_ON_NAME = ? AND RDB$DEPENDED_ON_TYPE = 0", (table,))
    trel = {r[0].strip(): (r[1] or "").strip() for r in d.query("SELECT RDB$TRIGGER_NAME, RDB$RELATION_NAME FROM RDB$TRIGGERS")}
    wre = re.compile(r"(?:INSERT\s+INTO|UPDATE\s+OR\s+INSERT\s+INTO|MERGE\s+INTO|UPDATE|DELETE\s+FROM)\s+" + _name_re(table), re.I)
    for name, dtype in deps:
        src = None
        if dtype == 5:
            r = d.query("SELECT RDB$PROCEDURE_SOURCE FROM RDB$PROCEDURES WHERE RDB$PROCEDURE_NAME = ?", (name,))
            src, what = (r[0][0] if r else None), "procedure"
        elif dtype == 2 and trel.get(name) != table:
            r = d.query("SELECT RDB$TRIGGER_SOURCE FROM RDB$TRIGGERS WHERE RDB$TRIGGER_NAME = ?", (name,))
            src, what = (r[0][0] if r else None), "trigger"
        elif dtype == 15:
            r = d.query("SELECT RDB$FUNCTION_SOURCE FROM RDB$FUNCTIONS WHERE RDB$FUNCTION_NAME = ?", (name,))
            src, what = (r[0][0] if r else None), "function"
        elif dtype == 18:
            src, what = None, "package"
        else:
            continue
        if src is None or wre.search(_strip_comments(str(src))):
            writers.append({"name": name, "type": what, "table": trel.get(name) if what == "trigger" else None})
    T._try(d.commit, None)
    return {"table": table, "kind": "preserve" if kind[0][0] == 4 else "delete", "columns": [c[0] for c in cols],
            "identity": identity, "triggers": triggers, "unsafe": unsafe, "writers": writers,
            "routines": sorted(routines)}


# ------------------------------------------------------------------ parameters of the trace → Python values
def arg_value(a: dict):
    """(value, problem) of a parameter as the trace wrote it"""
    t, v = (a.get("type") or "").lower(), a.get("value")
    if a.get("bad"):
        return None, "a parameter value could not be read"
    if v == "<NULL>":
        return None, None
    if t.startswith("<type") or v == "<unknown>":
        # e.g. TIMESTAMP / TIME WITH TIME ZONE: the trace of Firebird 4 and 5 does not write their values
        return None, f"the value of a parameter of the type {t} is not in the trace"
    try:
        if t.startswith("blob"):
            return None, "the value of a BLOB parameter is not in the trace"
        if t.startswith("boolean"):
            return v.strip("<>").lower() == "true", None
        m = re.match(r"(smallint|integer|bigint|int128)\(\*,\s*-(\d+)\)", t)
        if m or t.startswith(("numeric", "decimal")):
            return decimal.Decimal(v), None
        if t.startswith(("smallint", "integer", "bigint", "int128")):
            return int(v), None
        if t.startswith("decfloat"):
            return decimal.Decimal(v), None
        if t.startswith(("double", "float")):
            return float(v), None
        if t.startswith("timestamp"):
            if "zone" in t:
                return v, None
            date, _, tm = v.replace(" ", "T").partition("T")
            return datetime.datetime.combine(datetime.date.fromisoformat(date), _time(tm)), None
        if t.startswith("date"):
            return datetime.date.fromisoformat(v), None
        if t.startswith("time"):
            return (v, None) if "zone" in t else (_time(v), None)
        if len(v) >= ARG_LEN:
            return v, "the value may be cut off in the trace"
        return v, None
    except (ValueError, decimal.InvalidOperation):
        return v, None


def _time(s: str) -> datetime.time:
    hh, mm, rest = (s.split(":") + ["0", "0"])[:3]
    sec, _, frac = rest.partition(".")
    return datetime.time(int(hh), int(mm), int(sec or 0), int((frac + "000000")[:6]))


ARG_LEN = 16000
SQL_LEN = 65000


def trace_config(database: str, connection_id: int) -> str:
    cfg = fbtrace.config(database, {
        "connection_id": connection_id, "connections": True, "transactions": True, "statements": True, "prepare": False,
        "procedures": True, "functions": False, "triggers": True, "errors": False, "plan": False, "perf": True,
        "params": True, "max_sql_length": SQL_LEN})
    return cfg.replace("max_arg_length = 200", f"max_arg_length = {ARG_LEN}").replace("max_arg_count = 30", "max_arg_count = 1000")


# ------------------------------------------------------------------ the mirror
class Mirror:
    MAX_LOG = 5000

    def __init__(self, params: dict, table: str, connection_id: int, info: dict, driver=None, lock=None, alive=None):
        """driver / lock / alive: mirror into a connection that is shared – the connection of Datakrator's session,
        so that its SQL editor and everything else that uses it sees the mirrored rows (lock: the session's lock;
        alive(): False when the session has closed or replaced its connection)"""
        self.params = params
        self.table = table
        self.cid = connection_id
        self.info = info
        self.kind = info["kind"]
        self.shared = driver is not None
        self.alive = alive or (lambda: True)
        self.lock = lock or threading.RLock()
        self.log = collections.deque(maxlen=self.MAX_LOG)
        self.nlog = 0
        self.tras = {}                 # TRA id of the followed connection → {"tm", "state", "statements", "changes"}
        self.trace = None
        self.conn = driver             # the connection the mirror writes to (its own, or the session's)
        self.read_tm = None
        self.pos = 0                   # events of the trace already handled
        self.error = None
        self.closed = False            # the followed connection was closed
        self.differs = 0
        self.stopped = False
        self.seen = time.time()
        self.started = time.time()
        self.last_ts = None
        self.version = 0               # grows with every change of the mirror's rows
        self.dml = re.compile(r"^\s*(?:/\*.*?\*/\s*)*(INSERT\s+INTO|UPDATE\s+OR\s+INSERT\s+INTO|MERGE\s+INTO|UPDATE|DELETE\s+FROM)\s+"
                              + _name_re(table) + r"(?![\w$])(.*)$", re.I | re.S)
        self.routine_re = None
        if info.get("routines"):
            names = "|".join(re.escape(r) for r in info["routines"])
            self.routine_re = re.compile(rf"(?<![\w$\"])({names})\s*[(.]", re.I)
        self.writer_names = {w["name"] for w in info.get("writers", [])}
        self.writer_tables = {w["table"] for w in info.get("writers", []) if w.get("table")}

    # ---- start / stop
    def start(self, clear: bool = False):
        if self.shared:
            with self.lock:
                n = self._count()
                if n and clear:
                    self.clear(note=False)
                    self._note("info", f"Deleted {n} row(s) that Datakrator's connection had in {self.table}")
                elif n:
                    self._note("warn", f"Datakrator's connection already has {n} row(s) in {self.table} – they stay and "
                               "are mixed with the mirrored rows")
        else:
            self.conn = T.open_copy({"driver": "firebird"}, self.params)
        self.trace = fbtrace.TraceJob(self.params, self.params.get("database") or "", {})
        self.trace.cfg = trace_config(self.params.get("database") or "", self.cid)
        self.trace.start()
        st = self._stats_now()
        if st and (st.get("insert") or 0) > 0:
            self._note("warn", f"The connection wrote {st['insert']} row(s) to {self.table} before the mirror started – "
                       "these rows are not in the picture" + (" until its next transaction" if self.kind == "delete" else ""))
        self._note("info", f"Following connection #{self.cid} – the mirror shows the changes of {self.table} from now on"
                   + (f"; the committed rows can be used in Datakrator (SQL editor: SELECT * FROM {self.table})"
                      if self.shared and self.kind == "preserve" else ""))
        threading.Thread(target=self._loop, daemon=True, name="fbgtt").start()

    def _stats_now(self):
        """what the followed connection wrote to the table so far (MON$TABLE_STATS, Firebird 3+)"""
        try:
            d = T.open_copy({"driver": "firebird"}, self.params)
            try:
                r = d.query(
                    "SELECT r.MON$RECORD_INSERTS, r.MON$RECORD_UPDATES, r.MON$RECORD_DELETES FROM MON$TABLE_STATS t "
                    "JOIN MON$RECORD_STATS r ON r.MON$STAT_ID = t.MON$RECORD_STAT_ID "
                    "WHERE t.MON$STAT_GROUP = 1 AND TRIM(t.MON$TABLE_NAME) = ? AND t.MON$STAT_ID = "
                    "(SELECT a.MON$STAT_ID FROM MON$ATTACHMENTS a WHERE a.MON$ATTACHMENT_ID = ?)", (self.table, self.cid))
                T._try(d.commit, None)
                return {"insert": r[0][0], "update": r[0][1], "delete": r[0][2]} if r else {}
            finally:
                T.close_quietly(d)
        except Exception:      # noqa: BLE001
            return None

    def stop(self):
        self.stopped = True
        if self.trace:
            self.trace.stop()
        with self.lock:
            for t in self.tras.values():
                T._try(lambda tm=t.get("tm"): tm and tm.is_active() and tm.rollback(), None)
                t["tm"] = None
                if t["state"] == "active":
                    t["state"] = "not followed"
            T._try(lambda: self.read_tm and self.read_tm.is_active() and self.read_tm.rollback(), None)
            if self.shared:
                # the session's connection stays; the mirrored committed rows stay in it (they can still be queried)
                if not self.alive():
                    self.conn = None
            else:
                T.close_quietly(self.conn)
                self.conn = None

    def _count(self) -> int:
        cur = self.conn.conn.cursor()
        try:
            cur.execute(f"SELECT COUNT(*) FROM {_q(self.table)}")
            return int(cur.fetchone()[0])
        finally:
            T._try(cur.close, None)

    def clear(self, note: bool = True) -> int:
        """delete the committed rows of the table in the mirror's connection"""
        with self.lock:
            if self.conn is None:
                raise RuntimeError("The connection is closed")
            tm = self.conn.conn.transaction_manager()
            tm.begin()
            cur = tm.cursor()
            try:
                cur.execute(f"DELETE FROM {_q(self.table)}")
                n = cur.affected_rows
                tm.commit()
            except Exception:
                T._try(tm.rollback, None)
                raise
            finally:
                T._try(cur.close, None)
            self.version += 1
            if note:
                self._note("info", f"Deleted the {n} committed row(s) of {self.table} in the mirror")
            return n

    def query(self, view, sql: str, limit: int = 1000) -> dict:
        """a SELECT in the shown picture (the transaction of the mirror, or its committed rows)"""
        code = _strip_comments(sql).strip().rstrip(";")
        if not re.match(r"^(SELECT|WITH)\b", code, re.I) or ";" in code:
            raise RuntimeError("Only one SELECT (or WITH … SELECT) can run in the picture")
        with self.lock:
            if self.conn is None or not self.alive():
                raise RuntimeError("The connection is closed")
            used, tm = self._view(view)
            if tm is None:
                raise RuntimeError("No open transaction – there is no picture to query")
            cur = tm.cursor()
            try:
                cur.execute(sql.strip().rstrip(";"))
                cols = [c[0] for c in cur.description or []]
                data = cur.fetchmany(limit + 1)
            finally:
                T._try(cur.close, None)
        return {"view": used, "columns": cols, "more": len(data) > limit,
                "rows": [[None if v is None else display(v) for v in r] for r in data[:limit]]}

    # ---- the loop: events of the trace → the mirror
    def _loop(self):
        while not self.stopped:
            if not self.alive():
                self.error = "Datakrator's connection to the database was closed"
                break
            try:
                r = self.trace.read(self.pos, limit=500)
            except Exception as e:      # noqa: BLE001
                self.error = str(e)
                break
            for ev in r["events"]:
                self.pos = ev["n"]
                try:
                    self._event(ev)
                except Exception as e:      # noqa: BLE001
                    self._note("err", f"{ev.get('event')}: {e}")
            if not r["running"]:
                if r.get("error"):
                    self.error = r["error"]
                break
            if time.time() - self.seen > 60:      # nobody looks any more
                break
            if not r["events"]:
                time.sleep(0.3)
        if not self.stopped:
            self.stop()

    def _tra(self, tid, create=True):
        t = self.tras.get(tid)
        if t is None and create and tid:
            t = self.tras[tid] = {"id": tid, "state": "active", "statements": 0, "changes": 0, "tm": None,
                                  "since": time.strftime("%H:%M:%S")}
        return t

    def _tm(self, t):
        if t["tm"] is None:
            tm = self.conn.conn.transaction_manager()
            tm.begin()
            t["tm"] = tm
        return t["tm"]

    def _now(self) -> str:
        """the time of the server (as in the trace) – the newest event, moved on by the time that passed since"""
        if self.last_ts:
            try:
                base = datetime.datetime.fromisoformat(self.last_ts[0][:19])
                return (base + datetime.timedelta(seconds=time.time() - self.last_ts[1])).strftime("%Y-%m-%dT%H:%M:%S")
            except ValueError:
                pass
        return time.strftime("%Y-%m-%dT%H:%M:%S")

    def _event(self, ev):
        e = ev["event"]
        if ev.get("ts"):
            self.last_ts = (ev["ts"], time.time())
        with self.lock:
            if self.conn is None or not self.alive():
                return
            if e == "START_TRANSACTION":
                self._tra(ev.get("tra"))
            elif e in ("COMMIT_TRANSACTION", "COMMIT_RETAINING", "ROLLBACK_TRANSACTION", "ROLLBACK_RETAINING"):
                self._end(ev, e)
            elif e == "DETACH_DATABASE":
                self._detach()
            elif e.startswith("EXECUTE_STATEMENT_FINISH"):
                self._statement(ev)
            elif e.startswith("FAILED EXECUTE_STATEMENT") or e.startswith("UNAUTHORIZED"):
                pass
            elif e.startswith(("EXECUTE_PROCEDURE_FINISH", "EXECUTE_TRIGGER_FINISH", "EXECUTE_FUNCTION_FINISH")):
                name = (ev.get("object") or "").split("(")[0].split(" FOR ")[0].strip().strip('"')
                if name in self.writer_names:
                    self._note("warn", f"{ev.get('object_kind', 'object').capitalize()} {name} ran – it can change "
                               f"{self.table}; its changes are checked with the statistics of the statement", ev)

    def _end(self, ev, e):
        t = self._tra(ev.get("tra"), create=False)
        if t is None:
            return
        tm = t.get("tm")
        commit = e.startswith("COMMIT")
        retaining = e.endswith("RETAINING")
        if tm is not None:
            if commit:
                tm.commit(retaining=retaining)
            else:
                tm.rollback(retaining=retaining)
            if not retaining:
                t["tm"] = None
        if not retaining:
            t["state"] = "committed" if commit else "rolled back"
        if t["changes"]:
            self.version += 1
            self._note("tra", f"{'Commit' if commit else 'Rollback'}{' retaining' if retaining else ''} of transaction {t['id']}"
                       + (" – its rows are gone (ON COMMIT DELETE ROWS)" if self.kind == "delete" and commit else ""), ev)
        # only the last finished transactions are kept in the list
        done = [k for k, v in self.tras.items() if v["state"] != "active"]
        for k in done[:-20]:
            self.tras.pop(k, None)

    def _detach(self):
        for t in self.tras.values():
            if t.get("tm") is not None:
                T._try(t["tm"].rollback, None)
                t["tm"] = None
            if t["state"] == "active":
                t["state"] = "rolled back"
        self.closed = True
        self.version += 1
        self._note("info", f"Connection #{self.cid} was closed – its temporary rows are gone in the original"
                   + ("; the committed rows of the mirror stay in Datakrator until you delete them" if self.shared and self.kind == "preserve" else ""))
        self.stopped = True

    def _statement(self, ev):
        sql = ev.get("sql") or ""
        tables = ev.get("tables") or {}
        orig = tables.get(self.table) or {}
        changed = sum(orig.get(k, 0) for k in ("insert", "update", "delete"))
        m = self.dml.match(sql)
        t = self._tra(ev.get("tra"))
        if t is not None:
            t["statements"] += 1
        if not m:
            if changed:
                self._diff(ev, f"{self.table} was changed by a statement the mirror does not repeat "
                           f"({_counts(orig)}) – e.g. inside a procedure or a trigger of another table", changed, None)
            return
        verb = m.group(1).upper().split()[0]
        action = {"INSERT": "insert", "UPDATE": "update", "DELETE": "delete", "MERGE": "merge"}[verb]
        if "OR" in m.group(1).upper().split():
            action = "merge"
        reason = self._unsafe(sql, action, m)
        values, problems = [], []
        for a in ev.get("args") or []:
            v, p = arg_value(a)
            values.append(v)
            if p:
                problems.append(p)
        if not reason and problems:
            reason = problems[0]
        if not reason and len(sql) >= SQL_LEN - 10:
            reason = "the SQL text is cut off in the trace"
        entry = {"kind": "stmt", "tra": ev.get("tra"), "sql": sql, "params": ev.get("params") or [], "action": action,
                 "orig": changed if tables else None, "ts": ev.get("ts"), "_values": values, "_problems": problems}
        if reason:
            entry.update(status="skipped", text=reason, counted=bool(changed or not tables), runnable=len(sql) < SQL_LEN - 10)
            self._add(entry)
            if changed or not tables:
                self.differs += 1
            return
        tm = self._tm(t)
        cur = tm.cursor()
        try:
            cur.execute(sql, values)
            if cur.description:
                T._try(cur.fetchall, None)
            n = cur.affected_rows
        except Exception as e:      # noqa: BLE001
            entry.update(status="error", text=str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__, counted=True,
                         runnable=True)
            self.differs += 1
            self._add(entry)
            return
        finally:
            T._try(cur.close, None)
        entry["mirror"] = n
        t["changes"] += n
        self.version += 1
        if tables and n != changed:
            entry.update(status="differs", text=f"the original changed {changed} row(s), the mirror {n}")
            self.differs += 1
        else:
            entry["status"] = "ok"
        self._add(entry)

    def _unsafe(self, sql, action, m) -> str | None:
        code = _strip_comments(sql)
        if re.search(r"\bGEN_ID\s*\(|\bNEXT\s+VALUE\s+FOR\b", code, re.I):
            return "uses a generator – repeating it would change the generator"
        if self.routine_re:
            r = self.routine_re.search(code)
            if r:
                return f"calls {r.group(1)} – a procedure or function could change data"
        acts = {"insert": ["insert"], "update": ["update"], "delete": ["delete"], "merge": ["insert", "update", "delete"]}[action]
        for a in acts:
            if self.info["unsafe"].get(a):
                return self.info["unsafe"][a][0] + " – repeating it would change data outside the mirror"
        if action in ("insert", "merge") and self.info.get("identity"):
            ident = self.info["identity"]
            rest = _strip_comments(m.group(2))
            if m.group(1).upper().startswith("MERGE"):
                return f"the identity column {ident[0]} could take a value of its generator"
            cols = re.match(r"\s*\(([^)]*)\)", rest)
            if cols:
                names = {_ident(c.strip()) for c in cols.group(1).split(",")}
                missing = [c for c in ident if c not in names]
                if missing:
                    return f"the identity column {missing[0]} would take a value of its generator"
            elif re.match(r"\s*DEFAULT\s+VALUES", rest, re.I):
                return f"the identity column {ident[0]} would take a value of its generator"
        return None

    def _diff(self, ev, text, orig, mirror):
        self.differs += 1
        values, problems = [], []
        for a in ev.get("args") or []:
            v, p = arg_value(a)
            values.append(v)
            if p:
                problems.append(p)
        self._add({"kind": "stmt", "tra": ev.get("tra"), "sql": ev.get("sql") or ev.get("object") or "", "params": ev.get("params") or [],
                   "status": "missed", "text": text, "orig": orig, "mirror": mirror, "ts": ev.get("ts"), "counted": True,
                   "_values": values, "_problems": problems, "_runnable": bool(ev.get("sql")), "runnable": bool(ev.get("sql"))})

    # ---- a statement the mirror did not repeat (or that failed), run on request
    def run(self, n: int) -> dict:
        """run the statement of log entry n in the mirror anyway – in the mirror's transaction for its transaction
        (still open), or in a transaction of its own that is committed (its transaction was committed and the rows
        stay: ON COMMIT PRESERVE ROWS). Whatever the statement changes outside the mirror's copy is real."""
        with self.lock:
            if self.conn is None:
                raise RuntimeError("The mirror is stopped – start it again")
            e = next((x for x in self.log if x["n"] == n), None)
            if e is None or e.get("kind") != "stmt":
                raise RuntimeError("The statement is no longer in the log")
            if e.get("status") not in ("skipped", "error", "missed") or e.get("done"):
                raise RuntimeError("This statement was already run in the mirror")
            if e["status"] == "missed" and not e.get("_runnable"):
                raise RuntimeError("Only the name of the object is known – there is no statement to run")
            if len(e.get("sql") or "") >= SQL_LEN - 10:
                raise RuntimeError("The SQL text is cut off in the trace")
            t = self.tras.get(e.get("tra"))
            own = False
            if t is not None and t["state"] == "active":
                tm = self._tm(t)
            elif t is not None and t["state"] == "rolled back":
                raise RuntimeError(f"Transaction {t['id']} was rolled back – its changes are gone also in the original")
            elif self.kind == "delete":
                raise RuntimeError("The transaction has ended – the rows of an ON COMMIT DELETE ROWS table are gone")
            else:
                tm = self.conn.conn.transaction_manager()
                tm.begin()
                own = True
            cur = tm.cursor()
            try:
                cur.execute(e["sql"], e.get("_values") or [])
                if cur.description:
                    T._try(cur.fetchall, None)
                cnt = cur.affected_rows
                if own:
                    tm.commit()
            except Exception as ex:      # noqa: BLE001
                if own:
                    T._try(tm.rollback, None)
                msg = str(ex).strip().splitlines()[-1] if str(ex).strip() else type(ex).__name__
                self._add({"kind": "stmt", "tra": e.get("tra"), "sql": e["sql"], "params": e.get("params") or [],
                           "status": "error", "text": f"run on request: {msg}", "ts": self._now(),
                           "ref": n, "orig": e.get("orig")})
                raise RuntimeError(msg) from ex
            finally:
                T._try(cur.close, None)
            if cnt is not None and cnt < 0:          # (EXECUTE PROCEDURE: the server does not say)
                cnt = None
            if t is not None and not own:
                t["changes"] += cnt or 0
            e["done"] = True
            self.version += 1
            orig = e.get("orig")
            match = orig is None or cnt is None or orig == cnt
            if e.get("counted") and match:
                self.differs = max(0, self.differs - 1)
            text = "run on request" + (" – committed in a transaction of its own (its transaction was committed)" if own else "")
            if e.get("_problems"):
                text += f"; {e['_problems'][0]}"
            if not match:
                text += f" – the original changed {orig} row(s), the mirror {cnt}"
            elif cnt is None:
                text += " – the number of changed rows is not known (a procedure)"
            self._add({"kind": "stmt", "tra": e.get("tra"), "sql": e["sql"], "params": e.get("params") or [],
                       "status": "forced" if match else "differs", "text": text, "ts": self._now(),
                       "ref": n, "orig": orig, "mirror": cnt})
            return {"rows": cnt, "match": match, "own_transaction": own}

    def _note(self, level, text, ev=None):
        self._add({"kind": "note", "level": level, "text": text, "tra": (ev or {}).get("tra"), "ts": (ev or {}).get("ts") or self._now()})

    def _add(self, entry):
        with self.lock:
            self.nlog += 1
            entry["n"] = self.nlog
            self.log.append(entry)

    # ---- the state for the page
    def state(self, since: int, view: str | None, limit: int = 2000, have: tuple | None = None) -> dict:
        self.seen = time.time()
        with self.lock:
            log = [{k: v for k, v in e.items() if not k.startswith("_")} for e in self.log if e["n"] > since]
            tras = [{k: v for k, v in t.items() if k != "tm"} for t in self.tras.values()]
            rows, cols, view_used, more = [], [], None, False
            same = False
            if self.conn is not None and self.alive():
                view_used, tm = self._view(view)
                same = have is not None and have == (self.version, view_used)
                if tm is not None and not same:
                    cur = tm.cursor()
                    try:
                        cur.execute(f"SELECT FIRST {limit + 1} RDB$DB_KEY, t.* FROM {_q(self.table)} t")
                        cols = [c[0] for c in cur.description][1:]
                        data = cur.fetchall()
                        more = len(data) > limit
                        rows = [{"key": bytes(r[0]).hex() if r[0] is not None else "", "values": [None if v is None else display(v) for v in r[1:]]}
                                for r in data[:limit]]
                    finally:
                        T._try(cur.close, None)
        return {"log": log, "transactions": tras, "view": view_used, "columns": cols, "rows": rows, "more": more, "same": same,
                "running": not self.stopped and bool(self.trace and self.trace.running), "closed": self.closed,
                "error": self.error, "differs": self.differs, "version": self.version, "kind": self.kind, "shared": self.shared,
                "seconds": round(time.time() - self.started)}

    def _view(self, view):
        """the transaction whose picture is shown: an open transaction of the followed connection (with its changes
        that are not committed yet) or the committed rows (ON COMMIT PRESERVE ROWS)"""
        active = [t for t in self.tras.values() if t["state"] == "active" and t.get("tm") is not None]
        if view and view != "committed":
            t = self.tras.get(int(view)) if str(view).isdigit() else None
            if t is not None and t.get("tm") is not None:
                return str(t["id"]), t["tm"]
        if not view and self.kind == "preserve":
            busy = [t for t in active if t["changes"]]
            if busy:
                return str(busy[-1]["id"]), busy[-1]["tm"]
        if view != "committed" and self.kind == "delete" and active:
            return str(active[-1]["id"]), active[-1]["tm"]
        if self.kind == "delete" and not active:
            return "none", None
        if self.read_tm is None:
            from firebird.driver import tpb, Isolation, TraAccessMode
            self.read_tm = self.conn.conn.transaction_manager(
                default_tpb=tpb(Isolation.READ_COMMITTED_RECORD_VERSION, access_mode=TraAccessMode.READ))
        if not self.read_tm.is_active():
            self.read_tm.begin()
        else:
            self.read_tm.commit(retaining=True)          # the newest committed rows
        return "committed", self.read_tm


def _counts(st: dict) -> str:
    parts = [f"{st[k]} {w}" for k, w in (("insert", "inserted"), ("update", "updated"), ("delete", "deleted")) if st.get(k)]
    return ", ".join(parts) or "changed"
