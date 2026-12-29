"""Firebird trace & audit: configuration text, parser, a live trace session and the system audit (local FB3).

The audit part changes firebird.conf and restarts the Firebird service (only where it is run as root and the service
exists); the original configuration is restored at the end."""
import os
import shutil
import subprocess
import time

import pytest

from datakrator.core import fbtrace as F

SAMPLE = """2026-12-23T22:33:51.2370 (469:0x7fa62d42aa40) ATTACH_DATABASE
\t/var/lib/firebird/data/dbw.fdb (ATT_3355, SYSDBA:NONE, UTF8, TCPv4:127.0.0.1/51414)
\t/usr/local/bin/python3.13:491

2026-12-23T22:33:51.2390 (469:0x7fa62d42aa40) EXECUTE_STATEMENT_FINISH
\t/var/lib/firebird/data/dbw.fdb (ATT_3355, ANA:WRITER, UTF8, TCPv4:127.0.0.1/51414)
\t/usr/local/bin/python3.13:491
\t\t(TRA_36986, READ_COMMITTED | REC_VERSION | WAIT | READ_WRITE)

Statement 22:
-------------------------------------------------------------------------------
SELECT *
  FROM T WHERE ID = ?
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
PLAN (T INDEX (PK_T))

param0 = integer, "10"

1 records fetched
     12 ms, 3 read(s), 133 fetch(es), 39 mark(s)

2026-12-23T22:33:51.2400 (469:0x7fa62d42aa40) ERROR AT JStatement::prepare
\t/var/lib/firebird/data/dbw.fdb (ATT_3355, SYSDBA:NONE, UTF8, TCPv4:127.0.0.1/51414)
\t/usr/local/bin/python3.13:491
335544569 : Dynamic SQL Error
335544580 : Table unknown
"""

from fbtarget import FB, CONF, available as _fb_avail, can_restart as _can_restart_t, restart as restart_firebird, connect as _fbconnect  # noqa: E402


def _fb_ok():
    return _fb_avail()


def test_parser():
    p = F.Parser()
    evs = []
    for line in SAMPLE.splitlines():
        evs += p.feed(line)
    evs += p.flush()
    assert [e["event"] for e in evs] == ["ATTACH_DATABASE", "EXECUTE_STATEMENT_FINISH", "ERROR AT JStatement::prepare"]
    a, s, e = evs
    assert a["att"] == 3355 and a["user"] == "SYSDBA" and a["role"] == "" and a["process"] == "/usr/local/bin/python3.13"
    assert a["remote"] == "TCPv4:127.0.0.1/51414" and a["process_pid"] == 491
    assert s["user"] == "ANA" and s["role"] == "WRITER" and s["tra"] == 36986 and s["stmt"] == 22
    assert s["sql"] == "SELECT *\n  FROM T WHERE ID = ?"
    assert s["plan"] == "PLAN (T INDEX (PK_T))" and s["params"] == ['param0 = integer, "10"']
    assert (s["records"], s["ms"], s["reads"], s["fetches"], s["marks"]) == (1, 12, 3, 133, 39)
    assert e["error"] == "Dynamic SQL Error; Table unknown"


def test_config():
    c = F.config("/data/my_db.fdb", {"connection_id": 7, "include": "INVOICE", "exclude": "RDB$", "time_threshold": 50,
                                     "transactions": True, "plan": False})
    assert c.startswith("database = %[\\\\/]my[_]db.fdb\n{")
    for line in ("connection_id = 7", 'include_filter = "%INVOICE%"', 'exclude_filter = "%RDB$%"', "time_threshold = 50",
                 "log_transactions = true", "print_plan = false", "log_statement_finish = true"):
        assert "\t" + line + "\n" in c, line
    assert "log_filename" not in c
    assert "log_filename = /var/log/x.log" in F.config("alias", {}, log_filename="/var/log/x.log")
    assert F.config("employee", {}).startswith("database = employee\n")
    assert F._pattern("A%B") == "A%B"


@pytest.mark.skipif(not _fb_ok(), reason="no Firebird server")
def test_live_trace():
    from datakrator.core import dbtools as T
    job = F.TraceJob(FB, FB["database"], {"transactions": True})
    job.start()
    try:
        time.sleep(0.8)
        d = T.open_copy({"driver": "firebird"}, FB)
        try:
            own = int(d.conn.info.id)
            d.query("SELECT COUNT(*) FROM RDB$RELATIONS WHERE RDB$RELATION_ID > ?", (5,))
            try:
                d.query("SELECT * FROM NO_SUCH_TABLE_X")
            except Exception:      # noqa: BLE001
                pass
            d.commit()
        finally:
            T.close_quietly(d)
        evs = []
        for _ in range(30):
            time.sleep(0.3)
            evs = job.read(0)["events"]
            if any(e["event"] == "DETACH_DATABASE" and e.get("att") == own for e in evs):
                break
        mine = [e for e in evs if e.get("att") == own]
        kinds = [e["event"] for e in mine]
        assert "ATTACH_DATABASE" in kinds and "DETACH_DATABASE" in kinds and "START_TRANSACTION" in kinds
        st = [e for e in mine if e["event"] == "EXECUTE_STATEMENT_FINISH" and "RDB$RELATIONS" in (e.get("sql") or "")]
        assert st and st[0]["params"] == ['param0 = smallint, "5"'] and st[0]["records"] == 1 and "PLAN" in st[0]["plan"]
        assert any("NO_SUCH_TABLE_X" in (e.get("error") or "") for e in mine)
        # since: only newer events
        assert job.read(evs[-1]["n"])["events"] == []
    finally:
        job.stop()
    assert not job.running


@pytest.mark.skipif(not _fb_ok(), reason="no Firebird server")
def test_trace_one_connection():
    from datakrator.core import dbtools as T
    a = T.open_copy({"driver": "firebird"}, FB)
    b = T.open_copy({"driver": "firebird"}, FB)
    try:
        ida = int(a.conn.info.id)
        rows = F.attachments(b)
        assert any(r["id"] == ida for r in rows) and any(r["own"] for r in rows)
        job = F.TraceJob(FB, FB["database"], {"connection_id": ida})
        job.start()
        try:
            time.sleep(0.8)
            a.query("SELECT 'from A' FROM RDB$DATABASE")
            b.query("SELECT 'from B' FROM RDB$DATABASE")
            time.sleep(1.5)
            sql = [e.get("sql") or "" for e in job.read(0)["events"]]
            assert any("from A" in s for s in sql) and not any("from B" in s for s in sql)
        finally:
            job.stop()
    finally:
        T.close_quietly(a)
        T.close_quietly(b)


def _can_restart():
    return _can_restart_t()


@pytest.mark.skipif(not (_fb_ok() and _can_restart()), reason="needs a local Firebird service and root")
def test_audit_enable_tail_disable():
    from datakrator.core import dbtools as T
    st = F.audit_status(FB)
    conf = st["firebird_conf"]
    orig = open(conf, encoding="utf-8").read()
    made = []
    try:
        assert st["local"] and not st["enabled"]
        r = F.audit_enable(FB, FB["database"], {})
        made = [r["config_file"], conf + ".dbw-backup", r["log"]]
        assert r["restart"] and os.path.exists(r["config_file"])
        assert "AuditTraceConfigFile = " + r["config_file"] in open(conf).read()
        restart_firebird()
        st = F.audit_status(FB)
        assert st["enabled"] and st["ours"] and st["logs"][0]["path"] == r["log"]
        tail = F.AuditTail(r["log"], start_at_end=True)
        tail.read(0)
        d = T.open_copy({"driver": "firebird"}, FB)
        d.query("SELECT 'audit check' FROM RDB$DATABASE")
        d.commit()
        T.close_quietly(d)
        evs = []
        for _ in range(20):
            time.sleep(0.4)
            evs = tail.read(0)["events"]
            if any("audit check" in (e.get("sql") or "") for e in evs):
                break
        assert any("audit check" in (e.get("sql") or "") for e in evs), [(e["event"], (e.get("sql") or "")[:40]) for e in evs][-12:]
        F.audit_disable(FB)
        assert not F.audit_status(FB)["enabled"]
        assert "#AuditTraceConfigFile = " in open(conf).read()
    finally:
        open(conf, "w", encoding="utf-8").write(orig)
        for p in made:
            if p and os.path.exists(p):
                os.remove(p)
        restart_firebird()
