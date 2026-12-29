"""Large SQLite results: the server neither holds the rows nor locks the file."""
import os
import sqlite3
import tempfile

from datakrator.web import server as S


def _db(n=45000):
    path = os.path.join(tempfile.mkdtemp(), "big.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, g INTEGER, s TEXT)")
    c.executemany("INSERT INTO t VALUES (?,?,?)", ((i, i % 7, f"r{i}") for i in range(1, n + 1)))
    c.commit()
    c.close()
    return path


def test_requery_cursor_pages_match_full_result():
    path = _db()
    conn = sqlite3.connect(path, isolation_level=None)
    from datakrator.core.model import ResultSet
    sql = "SELECT id, s FROM t WHERE g <> ? ORDER BY id DESC;  -- comment"
    rs = ResultSet(["id", "s"], [], statement=sql, params=(3,))
    rq = S.RequeryCursor.make(conn, rs, 100)
    assert rq is not None
    full = conn.execute(sql, (3,)).fetchall()[100:]
    got = rq.fetchmany(5000)
    got += rq.fetchmany(7)
    got += rq.fetchall()
    assert got == full


def test_requery_not_used_for_pragma():
    conn = sqlite3.connect(_db(10), isolation_level=None)
    from datakrator.core.model import ResultSet
    assert S.RequeryCursor.make(conn, ResultSet([], [], statement="PRAGMA table_info(t)"), 0) is None


def test_api_large_result_paged_and_file_not_locked():
    path = _db()
    app = S.App.__new__(S.App)
    app.token, app.sessions = "t", {}
    import threading
    app.glock, app._ws_lock = threading.Lock(), threading.Lock()
    app.sessions["x"] = S.WebSession({"id": "x", "name": "x", "driver": "sqlite", "params": {"database": path}})
    app.save = lambda: None
    app.api_connect({"id": "x"})
    r = app.api_query({"conn": "x", "sql": "select * from t where g <> :g order by id", "params": {"g": 3}})
    res = r["statements"][0]["results"][0]
    assert res["more"] and res["rid"]
    stored = app.sessions["x"].results[res["rid"]]
    assert stored.rows == [] and isinstance(stored.cursor, S.RequeryCursor)
    w = sqlite3.connect(path, timeout=0.5)
    w.execute("CREATE TABLE other(x)")
    w.commit()
    w.close()
    ids = [row[0] for row in res["rows"]]
    while True:
        f = app.api_fetch({"conn": "x", "rid": res["rid"], "n": 20000})
        ids += [row[0] for row in f["rows"]]
        if not f["more"]:
            break
    assert ids == [i for i in range(1, 45001) if i % 7 != 3]
