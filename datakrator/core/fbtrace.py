"""Firebird trace and audit.

* Live trace: a user trace session through the Services API (no restart, no files on the server): the server sends
  the events of the database – of all connections, or of one (connection_id) – while the session runs.
* System audit: the server itself writes a log file (firebird.conf: AuditTraceConfigFile → a trace configuration with
  log_filename). It is switched on in the server's configuration and takes effect after a restart of the server; the
  log is read here as it grows (only for a server on this computer).

The text the server writes is parsed into events (time, kind, connection, user, program, transaction, statement,
SQL, plan, parameters, rows, time and reads); the raw text of every event is kept.
"""
from __future__ import annotations

import collections
import os
import re
import shutil
import threading
import time

from . import dbtools as T
from . import fbk

# ============================================================================ configuration
EVENTS = {                       # option → parameters of the trace configuration (Firebird 3+)
    "connections": ["log_connections"],
    "transactions": ["log_transactions"],
    "prepare": ["log_statement_prepare"],
    "statements": ["log_statement_finish"],
    "statement_start": ["log_statement_start"],
    "procedures": ["log_procedure_finish"],
    "functions": ["log_function_finish"],
    "triggers": ["log_trigger_finish"],
    "errors": ["log_errors"],
    "warnings": ["log_warnings"],
    "sweep": ["log_sweep"],
    "context": ["log_context"],
}
DEFAULTS = {
    "connections": True, "transactions": False, "prepare": False, "statements": True, "statement_start": False,
    "procedures": True, "functions": False, "triggers": False, "errors": True, "warnings": False, "sweep": False,
    "context": False,
    "plan": True, "perf": False, "explain": False, "params": True,
    "connection_id": 0,          # 0 = all connections
    "include": "", "exclude": "",  # parts of the SQL text (or SIMILAR TO patterns with % _)
    "time_threshold": 0,         # ms: only statements that take at least this long
    "max_sql_length": 16384,
}


def _pattern(text: str) -> str:
    """the user's text → a SIMILAR TO pattern: a plain text means 'contains'"""
    t = (text or "").strip()
    if not t:
        return ""
    if any(c in t for c in "%_|[]()*+?{}"):
        return t
    return f"%{t}%"


def _db_pattern(database: str) -> str:
    """the database as the server knows it (its file name): %[\\/]name.fdb – SIMILAR TO; _ and % of the name escaped"""
    name = re.split(r"[\\/]", database.strip())[-1]
    name = re.sub(r"([%_\[\]|()*+?{}])", r"[\1]", name)
    if ":" in name:                      # an alias (no path)
        name = name.split(":")[-1]
    return f"%[\\\\/]{name}" if re.search(r"[\\/]", database) else name


def config(database: str, opts: dict, log_filename: str | None = None) -> str:
    """the text of a trace configuration for one database (Firebird 3+ syntax)"""
    o = dict(DEFAULTS)
    o.update({k: v for k, v in (opts or {}).items() if k in DEFAULTS})
    lines = ["enabled = true"]
    if log_filename:
        lines.append(f"log_filename = {log_filename}")
        lines.append("max_log_size = 50")
    for k, params in EVENTS.items():
        for p in params:
            lines.append(f"{p} = {'true' if o[k] else 'false'}")
    lines += [f"print_plan = {'true' if o['plan'] else 'false'}",
              f"explain_plan = {'true' if o['explain'] else 'false'}",
              f"print_perf = {'true' if o['perf'] else 'false'}",
              f"max_arg_count = {30 if o['params'] else 0}",
              "max_arg_length = 200",
              f"max_sql_length = {int(o['max_sql_length'] or 16384)}",
              f"time_threshold = {int(o['time_threshold'] or 0)}"]
    if int(o["connection_id"] or 0):
        lines.append(f"connection_id = {int(o['connection_id'])}")
    for key, p in (("include", "include_filter"), ("exclude", "exclude_filter")):
        pat = _pattern(o[key])
        if pat:
            lines.append(f'{p} = "{pat.replace(chr(34), "")}"')
    body = "\n".join("\t" + x for x in lines)
    return f"database = {_db_pattern(database)}\n{{\n{body}\n}}\n"


# ============================================================================ parser
HEADER_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)\s+\((\d+):([0-9A-Fa-fx]+)\)\s+(.+?)\s*$")
ATT_RE = re.compile(r"^\t(.+?) \(ATT_(\d+), ([^:,]*)(?::([^,]*))?, ([^,]*), (.+?)\)\s*$")
PROC_RE = re.compile(r"^\t([^\t].*?):(\d+)\s*$")
TRA_RE = re.compile(r"^\t\t\(TRA_(\d+),\s*(.*?)\)\s*$")
PERF_RE = re.compile(r"^\s*(\d+) ms(?:,\s*(.*?))?\s*$")
RECS_RE = re.compile(r"^(\d+) records? fetched")
STMT_RE = re.compile(r"^Statement (\d+):")
PARAM_RE = re.compile(r"^(param\d+) = (.*)$")
ARG_RE = re.compile(r'^(param\d+) = (.+?), "(.*)"\s*$', re.S)
TABLES_RE = re.compile(r"^Table\s+Natural\s+Index")
ERR_RE = re.compile(r"^(\d{9}) : (.*)$")
OBJ_RE = re.compile(r"^(Procedure|Function|Trigger)\s+(.+?):?\s*$")
COUNT_RE = re.compile(r"(\d+) (read|write|fetch|mark)")


class Parser:
    """text of the trace / audit log → events (a dict per event). feed() a line at a time; finished events are
    returned when the next one starts (flush() at the end)."""

    def __init__(self):
        self.cur: list | None = None
        self.n = 0

    def feed(self, line: str) -> list:
        line = line.rstrip("\r\n")
        m = HEADER_RE.match(line)
        out = []
        if m:
            if self.cur:
                out.append(self._event(self.cur))
            self.cur = [line]
        elif self.cur is not None:
            self.cur.append(line)
        return out

    def flush(self) -> list:
        if not self.cur:
            return []
        ev = self._event(self.cur)
        self.cur = None
        return [ev]

    @staticmethod
    def _tables(body, i, header, ev) -> int:
        """the statistics per table (print_perf): Table / Natural / Index / Update / Insert / Delete / Backout / ..."""
        cols = [(m.group(0).lower(), m.end()) for m in re.finditer(r"\S+", header)][1:]
        first = re.search(r"\S+\s+(?=\S)", header).end() if cols else 0
        tables = {}
        if i < len(body) and body[i].strip().startswith("*"):
            i += 1
        while i < len(body) and body[i].strip():
            row = body[i]
            i += 1
            name = row[:max(first - 1, 1)].strip() or row.split()[0]
            vals = {}
            for m in re.finditer(r"\d+", row[len(name) + (row.index(name) if name in row else 0):]):
                end = m.end() + len(name) + (row.index(name) if name in row else 0)
                col = min(cols, key=lambda c: abs(c[1] - end))[0]
                vals[col] = int(m.group(0))
            tables[name] = vals
        ev["tables"] = tables
        return i

    def _event(self, lines: list) -> dict:
        self.n += 1
        m = HEADER_RE.match(lines[0])
        kind = m.group(4).strip()
        ev = {"n": self.n, "ts": m.group(1), "event": kind, "raw": "\n".join(x.rstrip() for x in lines).strip()}
        body = [x.rstrip() for x in lines[1:]]
        sql, plan, params, args, errors, in_sql, in_plan = [], [], [], [], [], False, False
        i = 0
        while i < len(body):
            x = body[i]
            i += 1
            s = x.strip()
            if not in_sql:
                a = ATT_RE.match(x)
                if a and "att" not in ev:
                    ev.update(db=a.group(1), att=int(a.group(2)), user=a.group(3),
                              role="" if (a.group(4) or "NONE") == "NONE" else a.group(4),
                              charset=a.group(5), remote=a.group(6))
                    continue
                t = TRA_RE.match(x)
                if t and "tra" not in ev:
                    ev.update(tra=int(t.group(1)), tra_info=t.group(2))
                    continue
                p = PROC_RE.match(x)
                if p and "att" in ev and "process" not in ev and not x.startswith("\t\t"):
                    ev.update(process=p.group(1), process_pid=int(p.group(2)))
                    continue
            if s.startswith("-" * 20):
                in_sql, in_plan = True, False
                continue
            if in_sql:
                if s.startswith("^" * 20):
                    in_sql = False
                    continue
                # without a plan there is no closing ^^^ line: the SQL ends where the parameters, the rows or the
                # statistics begin
                if PERF_RE.match(x) or PARAM_RE.match(x) or RECS_RE.match(x) or TABLES_RE.match(x):
                    in_sql = False
                else:
                    sql.append(x)
                    continue
            mm = STMT_RE.match(s)
            if mm:
                ev["stmt"] = int(mm.group(1))
                continue
            if TABLES_RE.match(s):
                i = self._tables(body, i, x, ev)
                continue
            if s.startswith("PLAN") or s.startswith("Select Expression") or (in_plan and s and not PARAM_RE.match(s)
                                                                               and not RECS_RE.match(s) and not PERF_RE.match(x)):
                plan.append(s)
                in_plan = True
                continue
            in_plan = False
            pm = PARAM_RE.match(x)
            if pm:
                # a value with line breaks continues on the next lines up to the closing quote
                # lines up to the next parameter / rows / statistics; the last one that ends with a quote closes it
                j = i
                while j < len(body) and not (PARAM_RE.match(body[j]) or RECS_RE.match(body[j]) or TABLES_RE.match(body[j].strip())):
                    j += 1
                k = j
                while k > i and not body[k - 1].strip():
                    k -= 1
                line = x
                if k > i and body[k - 1].endswith('"') and ARG_RE.match("\n".join([x] + body[i:k])):
                    line = "\n".join([x] + body[i:k])
                    i = k
                am = ARG_RE.match(line)
                if am:
                    args.append({"type": am.group(2), "value": am.group(3)})
                    params.append(f"{am.group(1)} = {am.group(2)}, \"{am.group(3)}\"")
                else:
                    params.append(line.strip())
                    args.append({"type": "", "value": None, "bad": True})
                continue
            rm = RECS_RE.match(s)
            if rm:
                ev["records"] = int(rm.group(1))
                continue
            pf = PERF_RE.match(x)
            if pf:
                ev["ms"] = int(pf.group(1))
                for num, what in COUNT_RE.findall(pf.group(2) or ""):
                    ev[{"fetch": "fetches"}.get(what, what + "s")] = int(num)
                continue
            em = ERR_RE.match(s)
            if em:
                errors.append(em.group(2))
                continue
            om = OBJ_RE.match(s)
            if om and "object" not in ev:
                ev["object"] = om.group(2)
                ev["object_kind"] = om.group(1).lower()
                continue
            if kind.startswith("EXECUTE_TRIGGER") and "object" not in ev and s and not s.startswith("("):
                ev["object"] = s
                ev["object_kind"] = "trigger"
        if args:
            ev["args"] = args
        while sql and not sql[-1].strip():
            sql.pop()
        if sql:
            ev["sql"] = "\n".join(sql).strip()
        if plan:
            ev["plan"] = "\n".join(plan)
        if params:
            ev["params"] = params
        if errors:
            ev["error"] = "; ".join(errors)
        if kind.startswith("ERROR") or kind.startswith("WARNING"):
            ev.setdefault("error", kind)
        return ev


# ============================================================================ live trace
class TraceJob:
    """a user trace session: started by the server, its output read in a thread and kept as events"""
    MAX = 20000

    def __init__(self, params: dict, database: str, opts: dict):
        self.params = params
        self.database = database
        self.opts = opts
        self.cfg = config(database, opts)
        self.events = collections.deque(maxlen=self.MAX)
        self.total = 0
        self.lock = threading.Lock()
        self.session_id = None
        self.error = None
        self.running = False
        self.stopped = False
        self.started = time.time()
        self.seen = time.time()            # the page asked for events (a closed page: the session is stopped)
        self.thread = None
        self.parser = Parser()
        self.last_line = 0.0

    def start(self):
        ready = threading.Event()

        def run():
            parser = self.parser
            try:
                with fbk._server(self.params) as srv:
                    self.session_id = srv.trace.start(config=self.cfg, name=f"Datakrator {time.strftime('%H:%M:%S')}")
                    self.running = True
                    ready.set()
                    while True:
                        line = srv.readline()
                        if line is None:
                            break
                        if not isinstance(line, str):
                            continue
                        with self.lock:
                            self.last_line = time.time()
                            for ev in parser.feed(line):
                                self._add(ev)
                    with self.lock:
                        for ev in parser.flush():
                            self._add(ev)
            except Exception as e:      # noqa: BLE001
                if not self.stopped:
                    self.error = fbk._err(e)
            finally:
                self.running = False
                ready.set()
        self.thread = threading.Thread(target=run, daemon=True, name="fbtrace")
        self.thread.start()
        ready.wait(15)
        if self.error:
            raise RuntimeError(self.error)
        if not self.running:
            raise RuntimeError("The trace session could not be started")
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _add(self, ev):          # (under self.lock)
        if ev["event"] in ("TRACE_INIT", "TRACE_FINI"):
            return
        self.total += 1
        ev["n"] = self.total
        self.events.append(ev)

    def read(self, since: int, limit: int = 2000) -> dict:
        self.seen = time.time()
        with self.lock:
            # an event is complete when the next one starts – or when the server has sent nothing for a moment
            if self.parser.cur and time.time() - self.last_line > 0.35:
                for ev in self.parser.flush():
                    self._add(ev)
            new = [e for e in self.events if e["n"] > since][:limit]
            total = self.total
            dropped = max(0, total - len(self.events))
        return {"events": new, "total": total, "dropped": dropped, "running": self.running, "error": self.error,
                "session_id": self.session_id, "seconds": round(time.time() - self.started, 1)}

    def stop(self):
        self.stopped = True
        if self.session_id is not None and self.running:
            try:
                with fbk._server(self.params) as srv:
                    srv.trace.stop(session_id=self.session_id)
            except Exception:      # noqa: BLE001
                pass
        if self.thread:
            self.thread.join(5)

    def _watchdog(self):
        # nobody looks at the events any more (the page was closed): the session on the server is stopped
        while self.running and not self.stopped:
            time.sleep(5)
            if time.time() - self.seen > 60:
                self.stop()


def attachments(d) -> list:
    """the connections of the database (MON$ATTACHMENTS) for the choice of one connection"""
    rows = d.query(
        "SELECT a.MON$ATTACHMENT_ID, TRIM(a.MON$USER), TRIM(a.MON$ROLE), TRIM(a.MON$REMOTE_ADDRESS), "
        "TRIM(a.MON$REMOTE_PROCESS), a.MON$REMOTE_PID, a.MON$TIMESTAMP, "
        "CASE WHEN a.MON$ATTACHMENT_ID = CURRENT_CONNECTION THEN 1 ELSE 0 END, "
        "(SELECT COUNT(*) FROM MON$STATEMENTS s WHERE s.MON$ATTACHMENT_ID = a.MON$ATTACHMENT_ID AND s.MON$STATE = 1) "
        "FROM MON$ATTACHMENTS a WHERE a.MON$SYSTEM_FLAG = 0 ORDER BY a.MON$ATTACHMENT_ID")
    T._try(d.commit, None)
    return [{"id": r[0], "user": r[1], "role": r[2] if r[2] and r[2] != "NONE" else "", "remote": r[3] or "local",
             "process": r[4] or "", "pid": r[5], "since": str(r[6])[:19] if r[6] else "", "own": bool(r[7]),
             "active": int(r[8] or 0)} for r in rows]


# ============================================================================ system audit
AUDIT_CONF = "dbw_audit.conf"
_LINE_RE = re.compile(r"^(\s*)(#?)\s*AuditTraceConfigFile\s*=\s*(.*?)\s*$", re.I | re.M)


def server_home(params) -> str:
    with fbk._server(params) as srv:
        return srv.info.home_directory


def _conf_path(home: str) -> str:
    return os.path.realpath(os.path.join(home, "firebird.conf"))


def _abs(home: str, p: str) -> str:
    p = p.strip().strip('"').strip("'")
    return p if os.path.isabs(p) else os.path.join(home, p)


def default_log(home: str) -> str:
    for d in ("/var/log/firebird",):
        if os.name != "nt" and os.path.isdir(d):
            return os.path.join(d, "dbw_audit.log")
    return os.path.join(home, "dbw_audit.log")


def audit_status(params) -> dict:
    """where the configuration is, whether the audit is switched on there, which log files it writes"""
    if not fbk.is_local(params):
        return {"local": False}
    home = server_home(params)
    conf = _conf_path(home)
    out = {"local": True, "home": home, "firebird_conf": conf, "enabled": False, "config_file": None,
           "logs": [], "config_text": "", "writable": os.access(conf, os.W_OK), "default_log": default_log(home)}
    try:
        text = open(conf, encoding="utf-8", errors="replace").read()
    except OSError as e:
        out["error"] = f"{conf}: {e.strerror}"
        return out
    active = [m for m in _LINE_RE.finditer(text) if not m.group(2) and m.group(3)]
    if active:
        cfile = _abs(home, active[-1].group(3))
        out.update(enabled=True, config_file=cfile, ours=os.path.basename(cfile) == AUDIT_CONF)
        try:
            ctext = open(cfile, encoding="utf-8", errors="replace").read()
            out["config_text"] = ctext
            for m in re.finditer(r"^\s*log_filename\s*=\s*(.+?)\s*$", ctext, re.M):
                p = _abs(home, m.group(1))
                info = {"path": p, "exists": os.path.exists(p)}
                if info["exists"]:
                    try:
                        st = os.stat(p)
                        info.update(size=st.st_size, modified=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                                    readable=os.access(p, os.R_OK))
                    except OSError:
                        pass
                out["logs"].append(info)
        except OSError as e:
            out["error"] = f"{cfile}: {e.strerror}"
    return out


def audit_enable(params, database: str, opts: dict, log_file: str | None = None) -> dict:
    """write dbw_audit.conf next to firebird.conf and point AuditTraceConfigFile to it (firebird.conf is copied to
    firebird.conf.dbw-backup first). The server reads it when it is started again."""
    st = audit_status(params)
    if not st.get("local"):
        raise RuntimeError("The audit can be switched on only for a Firebird server on this computer")
    home, conf = st["home"], st["firebird_conf"]
    log = (log_file or "").strip() or st["default_log"]
    cdir = os.path.dirname(conf)
    cfile = os.path.join(cdir, AUDIT_CONF)
    text = config(database, opts, log_filename=log)
    try:
        with open(cfile, "w", encoding="utf-8") as f:
            f.write("# Datakrator – system audit of the database (Firebird trace configuration)\n" + text)
        src = open(conf, encoding="utf-8", errors="replace").read()
        backup = conf + ".dbw-backup"
        if not os.path.exists(backup):
            shutil.copy2(conf, backup)
        new_line = f"AuditTraceConfigFile = {cfile}"
        lines = list(_LINE_RE.finditer(src))
        act = [m for m in lines if not m.group(2)]
        if act:
            m = act[-1]
            src = src[:m.start()] + m.group(1) + new_line + src[m.end():]
        elif lines:
            m = lines[-1]
            src = src[:m.end()] + "\n" + new_line + src[m.end():]
        else:
            src = src.rstrip("\n") + "\n\n" + new_line + "\n"
        with open(conf, "w", encoding="utf-8") as f:
            f.write(src)
    except PermissionError as e:
        raise RuntimeError(f"No permission to write {e.filename} – run the program as an administrator, or let the "
                           f"administrator add the configuration shown below") from e
    return {"config_file": cfile, "log": log, "firebird_conf": conf, "config_text": text, "restart": True}


def audit_disable(params) -> dict:
    st = audit_status(params)
    if not st.get("local"):
        raise RuntimeError("Only for a Firebird server on this computer")
    conf = st["firebird_conf"]
    try:
        src = open(conf, encoding="utf-8", errors="replace").read()
        src = _LINE_RE.sub(lambda m: m.group(0) if m.group(2) else f"{m.group(1)}#AuditTraceConfigFile = {m.group(3)}", src)
        with open(conf, "w", encoding="utf-8") as f:
            f.write(src)
    except PermissionError as e:
        raise RuntimeError(f"No permission to write {e.filename}") from e
    return {"restart": True, "firebird_conf": conf}


def setup_text(database: str, opts: dict, log: str, conf_dir: str) -> str:
    """what an administrator adds by hand (when this program may not write the configuration)"""
    cfile = os.path.join(conf_dir, AUDIT_CONF)
    return (f"# 1. file {cfile}:\n" + config(database, opts, log_filename=log) +
            f"\n# 2. in firebird.conf:\nAuditTraceConfigFile = {cfile}\n\n# 3. restart the Firebird server\n")


class AuditTail:
    """the audit log as it grows: new lines from the last position (also after a rotation of the file)"""

    def __init__(self, path: str, start_at_end: bool = False, max_events: int = 20000):
        self.path = path
        self.parser = Parser()
        self.pos = 0
        self.ino = None
        self.events = collections.deque(maxlen=max_events)
        self.total = 0
        self.lock = threading.Lock()
        self.seen = time.time()
        self.partial = ""
        if start_at_end and os.path.exists(path):
            # the last part of the file (not everything that was ever logged)
            size = os.path.getsize(path)
            self.pos = max(0, size - 256 * 1024)
            self._skip_to_event = self.pos > 0
        else:
            self._skip_to_event = False

    def poll(self, limit_bytes: int = 4 * 1024 * 1024) -> None:
        if not os.path.exists(self.path):
            return
        st = os.stat(self.path)
        if self.ino is not None and (st.st_ino != self.ino or st.st_size < self.pos):
            self.pos = 0                       # a new file (rotation by max_log_size)
            self.partial = ""
        self.ino = st.st_ino
        if st.st_size <= self.pos:
            return
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(limit_bytes)
        self.pos += len(data)
        text = self.partial + data.decode("utf-8", errors="replace")
        lines = text.split("\n")
        self.partial = lines.pop()             # an unfinished last line waits for the rest
        for line in lines:
            if self._skip_to_event:
                if not HEADER_RE.match(line.rstrip("\r")):
                    continue
                self._skip_to_event = False
            for ev in self.parser.feed(line):
                self._add(ev)

    def _add(self, ev):
        if ev["event"] in ("TRACE_INIT", "TRACE_FINI"):
            return
        with self.lock:
            self.total += 1
            ev["n"] = self.total
            self.events.append(ev)

    def read(self, since: int, limit: int = 2000) -> dict:
        self.seen = time.time()
        try:
            self.poll()
        except PermissionError:
            return {"events": [], "total": self.total, "error": f"No permission to read {self.path} (the server's "
                    "log belongs to the user of the Firebird server)", "running": True}
        # an event is finished when the next one starts – one that has been quiet for a while is finished too
        if self.parser.cur and not self.partial:
            for ev in self.parser.flush():
                self._add(ev)
        with self.lock:
            new = [e for e in self.events if e["n"] > since][:limit]
            return {"events": new, "total": self.total, "dropped": max(0, self.total - len(self.events)),
                    "running": True, "error": None, "size": self.pos}


def parse_file(path: str, limit: int = 100_000, max_bytes: int = 512 * 1024 * 1024) -> dict:
    """the events of a saved trace or of an audit log (the text the server writes) – for viewing and comparing"""
    size = os.path.getsize(path)
    if size > max_bytes:
        raise RuntimeError(f"The file is too big ({size // (1024 * 1024)} MB; at most {max_bytes // (1024 * 1024)} MB)")
    p = Parser()
    events, total = [], 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            for ev in p.feed(line):
                if ev["event"] in ("TRACE_INIT", "TRACE_FINI"):
                    continue
                total += 1
                ev["n"] = total
                if len(events) < limit:
                    events.append(ev)
    for ev in p.flush():
        if ev["event"] not in ("TRACE_INIT", "TRACE_FINI"):
            total += 1
            ev["n"] = total
            if len(events) < limit:
                events.append(ev)
    return {"events": events, "total": total, "truncated": total > len(events), "size": size}
