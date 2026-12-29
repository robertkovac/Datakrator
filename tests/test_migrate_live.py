"""Structure-change processes run end to end through the server API (as the browser runs them).
SQLite always; Firebird / PostgreSQL / MySQL only when a local test server is reachable (otherwise skipped):
  Firebird  localhost:/var/lib/firebird/data/dbw.fdb  SYSDBA / masterkey
  PostgreSQL localhost db dbw  postgres / postgres
  MySQL/MariaDB localhost db dbw  dbw / dbw
"""
import sqlite3
import threading

import pytest

from datakrator.web import server as S

CFG = {
    "fb": {"driver": "firebird", "params": {"host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}},
    "pg": {"driver": "postgres", "params": {"host": "localhost", "database": "dbw", "user": "postgres", "password": "postgres"}},
    "my": {"driver": "mysql", "params": {"host": "localhost", "database": "dbw", "user": "dbw", "password": "dbw"}},
}


def make_app(key, cfg):
    app = S.App.__new__(S.App)
    app.token, app.sessions = "t", {}
    app.glock, app._ws_lock = threading.Lock(), threading.Lock()
    app.save = lambda: None
    cfg = dict(cfg, id=key, name=key)
    app.sessions[key] = S.WebSession(cfg)
    app.api_connect({"id": key})
    return app


def cols(app, cid, table):
    r = app.api_structure({"conn": cid, "obj": {"name": table, "type": "table"}})
    return {c["name"].upper(): c for c in r["columns"]}


def alter(app, cid, table, col, **new):
    c = cols(app, cid, table)[col.upper()]
    return {"op": "alter", "old": c, "new": dict(c, **new)}


def plan(app, cid, table, changes, **opts):
    return app.api_structure_plan({"conn": cid, "obj": {"name": table, "type": "table"}, "changes": changes, "options": opts})


def run(app, cid, p):
    assert not p["blocked"], p["issues"]
    for st in p["steps"]:
        for _ in range(1000):
            r = app.api_migration_step({"conn": cid, "step": st})
            assert not r.get("error"), (st["title"], r)
            if not r.get("more"):
                break


def close(app):
    for s in app.sessions.values():
        try:
            s.close()
        except Exception:      # noqa: BLE001
            pass


# ------------------------------------------------------------------ SQLite (always)
SQ_SCHEMA = """
CREATE TABLE kupci (id INTEGER PRIMARY KEY AUTOINCREMENT, naziv VARCHAR(50) COLLATE NOCASE, sifra VARCHAR(20) UNIQUE,
  znesek NUMERIC(10,2) CHECK (znesek >= 0), dva NUMERIC GENERATED ALWAYS AS (znesek * 2) VIRTUAL);
CREATE INDEX ix_kupci_naziv ON kupci (naziv);
CREATE TABLE narocila (id INTEGER PRIMARY KEY, kupec_id INTEGER REFERENCES kupci (id));
CREATE VIEW v_kupci AS SELECT id, naziv FROM kupci;
CREATE TRIGGER t_kupci AFTER INSERT ON kupci BEGIN UPDATE kupci SET znesek = 0 WHERE id = NEW.id AND znesek IS NULL; END;
INSERT INTO kupci (naziv, sifra, znesek) VALUES ('Kratko', 'A1', 10), (NULL, 'B2', 20), ('Zelo dolgo ime kupca', 'C3', 30);
INSERT INTO narocila VALUES (1, 1), (2, 3);
"""


@pytest.fixture
def sq(tmp_path):
    db = str(tmp_path / "m.db")
    c = sqlite3.connect(db)
    c.executescript(SQ_SCHEMA)
    c.close()
    app = make_app("sq", {"driver": "sqlite", "params": {"database": db}})
    yield app, db
    close(app)


def q(db, sql):
    c = sqlite3.connect(db)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_sqlite_shorten_needs_decision_then_rebuilds(sq):
    app, db = sq
    ch = {"columns": [alter(app, "sq", "kupci", "naziv", type="VARCHAR(6)")]}
    p = plan(app, "sq", "kupci", ch)
    assert p["blocked"] and p["mode"] != "direct"
    issue = next(i for i in p["issues"] if i["level"] == "error")
    assert issue["count"] == 1 and "truncate" in [a[0] for a in issue["actions"]]
    p = plan(app, "sq", "kupci", ch, choices={issue["id"]: {"action": "truncate"}})
    assert "script" in p and "kupci__new" in p["script"]
    run(app, "sq", p)
    assert q(db, "SELECT id, naziv, dva FROM kupci ORDER BY id") == [(1, "Kratko", 20), (2, None, 40), (3, "Zelo d", 60)]
    ddl = q(db, "SELECT sql FROM sqlite_master WHERE name = 'kupci'")[0][0]
    assert "VARCHAR(6)" in ddl and "COLLATE NOCASE" in ddl and "UNIQUE" in ddl and "CHECK" in ddl and "GENERATED" in ddl
    objs = q(db, "SELECT type, name FROM sqlite_master WHERE type IN ('index', 'trigger', 'view') AND sql IS NOT NULL ORDER BY 2")
    assert objs == [("index", "ix_kupci_naziv"), ("trigger", "t_kupci"), ("view", "v_kupci")]
    assert q(db, "PRAGMA foreign_key_check") == [] and q(db, "PRAGMA integrity_check")[0][0] == "ok"


def test_sqlite_not_null_fill(sq):
    app, db = sq
    ch = {"columns": [alter(app, "sq", "kupci", "naziv", nullable=False)]}
    p = plan(app, "sq", "kupci", ch)
    issue = next(i for i in p["issues"] if i["level"] == "error")
    p = plan(app, "sq", "kupci", ch, choices={issue["id"]: {"action": "fill", "value": "(neznan)"}})
    run(app, "sq", p)
    assert q(db, "SELECT naziv FROM kupci WHERE id = 2") == [("(neznan)",)]
    assert "NOT NULL" in q(db, "SELECT sql FROM sqlite_master WHERE name = 'kupci'")[0][0]


def test_simple_change_stays_direct(sq):
    app, _ = sq
    p = plan(app, "sq", "kupci", {"columns": [alter(app, "sq", "kupci", "naziv", name="ime")]})
    assert p["mode"] == "direct" and not p["blocked"] and not p["issues"]


# ------------------------------------------------------------------ real servers (skipped when not running)
def server_app(key):
    try:
        return make_app(key, CFG[key])
    except Exception as e:      # noqa: BLE001
        pytest.skip(f"{key} test server not reachable: {e}")


def rows(app, cid, sql):
    d = app.sessions[cid].driver
    cur = d.conn.cursor()
    cur.execute(sql)
    r = [tuple(x.strip() if isinstance(x, str) else x for x in row) for row in cur.fetchall()]
    d.conn.commit()
    return r


@pytest.mark.parametrize("key", ["fb", "pg", "my"])
def test_server_shorten_with_view_and_fk_type(key):
    app = server_app(key)
    try:
        raw = app.sessions[key].driver.conn

        def run_sql(*sqls):
            for s in sqls:
                cur = raw.cursor()
                try:
                    cur.execute(s)
                    raw.commit()
                except Exception:      # noqa: BLE001
                    raw.rollback()
        run_sql("DROP VIEW mt_v", "DROP TABLE mt_child", "DROP TABLE mt_parent")
        run_sql("CREATE TABLE mt_parent (id INTEGER NOT NULL PRIMARY KEY, naziv VARCHAR(50))",
                "CREATE TABLE mt_child (id INTEGER NOT NULL PRIMARY KEY, parent_id INTEGER, "
                "CONSTRAINT fk_mt_child FOREIGN KEY (parent_id) REFERENCES mt_parent (id))",
                "CREATE VIEW mt_v AS SELECT id, naziv FROM mt_parent",
                "INSERT INTO mt_parent VALUES (1, 'Kratko')", "INSERT INTO mt_parent VALUES (2, 'Zelo dolgo ime')",
                "INSERT INTO mt_child VALUES (1, 2)")
        t = "MT_PARENT" if key == "fb" else "mt_parent"
        ch = {"columns": [alter(app, key, t, "naziv", type="VARCHAR(6)")]}
        p = plan(app, key, t, ch)
        assert p["blocked"]
        issue = next(i for i in p["issues"] if i["level"] == "error")
        run(app, key, plan(app, key, t, ch, choices={issue["id"]: {"action": "truncate"}}, backup=False))
        assert rows(app, key, "SELECT id, naziv FROM mt_v ORDER BY id") == [(1, "Kratko"), (2, "Zelo d")]
        # PK type with an FK partner
        ch = {"columns": [alter(app, key, t, "id", type="BIGINT")]}
        p = plan(app, key, t, ch, related=True)
        run(app, key, p)
        run_sql("INSERT INTO mt_parent VALUES (3000000000, 'x')", "INSERT INTO mt_child VALUES (2, 3000000000)")
        assert rows(app, key, "SELECT COUNT(*) FROM mt_child") == [(2,)]
        run_sql("DROP VIEW mt_v", "DROP TABLE mt_child", "DROP TABLE mt_parent")
    finally:
        close(app)


def test_firebird_collation_change_replaces_the_column():
    app = server_app("fb")
    try:
        raw = app.sessions["fb"].driver.conn

        def run_sql(*sqls):
            for s in sqls:
                try:
                    raw.cursor().execute(s)
                    raw.commit()
                except Exception:      # noqa: BLE001
                    raw.rollback()
        run_sql("DROP VIEW MT_VC", "DROP TABLE MT_COLL")
        run_sql("CREATE TABLE MT_COLL (ID INTEGER NOT NULL PRIMARY KEY, A VARCHAR(20) CHARACTER SET UTF8 COLLATE UNICODE_CI, "
                "S VARCHAR(10) CHARACTER SET UTF8 COLLATE UNICODE_CI)", "CREATE VIEW MT_VC AS SELECT ID, A FROM MT_COLL",
                "INSERT INTO MT_COLL VALUES (1, 'Abc', '12')", "INSERT INTO MT_COLL VALUES (2, 'abc', 'x')")
        coll = ("SELECT TRIM(rf.RDB$FIELD_NAME), f.RDB$CHARACTER_LENGTH, TRIM(co.RDB$COLLATION_NAME) FROM RDB$RELATION_FIELDS rf "
                "JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE LEFT JOIN RDB$COLLATIONS co "
                "ON co.RDB$CHARACTER_SET_ID = f.RDB$CHARACTER_SET_ID AND co.RDB$COLLATION_ID = COALESCE(rf.RDB$COLLATION_ID, f.RDB$COLLATION_ID) "
                "WHERE rf.RDB$RELATION_NAME = 'MT_COLL' AND rf.RDB$FIELD_NAME = 'A'")
        for new, expect in ((dict(type="VARCHAR(40)"), ("A", 40, "UNICODE_CI")),            # widening keeps the collation
                            (dict(collation="UNICODE"), ("A", 40, "UNICODE"))):             # collation only: column replaced
            p = plan(app, "fb", "MT_COLL", {"columns": [alter(app, "fb", "MT_COLL", "A", **new)]})
            sqls = [x for st in p["steps"] for x in st["sql"]]
            assert not any("ALTER COLUMN" in x and "TYPE" in x and "COLLATE" in x for x in sqls), sqls
            run(app, "fb", p)
            assert rows(app, "fb", coll) == [expect]
        assert rows(app, "fb", "SELECT COUNT(*) FROM MT_VC WHERE A = 'ABC'") == [(0,)]          # UNICODE is case sensitive
        # a text column with a collation becomes a number (values that are no number → NULL)
        ch = {"columns": [alter(app, "fb", "MT_COLL", "S", type="INTEGER")]}
        p = plan(app, "fb", "MT_COLL", ch)
        iid = next(i["id"] for i in p["issues"] if i["level"] == "error")
        run(app, "fb", plan(app, "fb", "MT_COLL", ch, choices={iid: {"action": "null"}}, backup=False))
        assert rows(app, "fb", "SELECT ID, S FROM MT_COLL ORDER BY ID") == [(1, 12), (2, None)]
        run_sql("DROP VIEW MT_VC", "DROP TABLE MT_COLL")
    finally:
        close(app)
