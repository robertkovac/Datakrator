"""A new foreign key on an existing table: the existing values are compared with the referenced table. The user
chooses: check them in the script, delete the rows without a match, or set their columns to NULL (nullable columns
only). SQLite always; Firebird / PostgreSQL / MySQL when the local test server is reachable."""
import sqlite3

import pytest

from test_migrate_live import CFG, close, make_app, plan, run

FK = {"name": "FK_C_P", "columns": ["PID"], "ref_table": "P", "ref_columns": ["ID"]}


def setup_sql(dialect, nullable=True):
    n = "" if nullable else " NOT NULL"
    return ["CREATE TABLE P (ID INTEGER NOT NULL PRIMARY KEY, NAME VARCHAR(20))",
            f"CREATE TABLE C (ID INTEGER NOT NULL PRIMARY KEY, PID INTEGER{n}, NOTE VARCHAR(20))",
            "INSERT INTO P VALUES (1, 'a')", "INSERT INTO P VALUES (2, 'b')",
            "INSERT INTO C VALUES (1, 1, 'ok')", "INSERT INTO C VALUES (2, 7, 'orphan')",
            "INSERT INTO C VALUES (3, 2, 'ok')", "INSERT INTO C VALUES (4, 9, 'orphan')"]


def prepare(app, cid, nullable=True):
    d = app.sessions[cid].driver
    for t in ("C", "P"):
        try:
            d.run(f"DROP TABLE {t}")
            d.commit()
        except Exception:      # noqa: BLE001
            try:
                d.rollback()
            except Exception:  # noqa: BLE001
                pass
    for x in setup_sql(d.dialect, nullable):
        d.run(x)
    d.commit()
    return d


def rows(d):
    r = d.query("SELECT ID, PID FROM C ORDER BY ID")
    d.commit()
    return [tuple(x) for x in r]


def fk_names(app, cid):
    name = "c" if app.sessions[cid].driver.dialect == "postgres" else "C"
    r = app.api_structure({"conn": cid, "obj": {"name": name, "type": "table"}})
    return [f["name"].upper() for f in r["fks"]]


def check_dialect(app, cid):
    d = prepare(app, cid)
    low = d.dialect == "postgres"          # unquoted names are lower case there
    n = (lambda x: x.lower()) if low else (lambda x: x)
    fk = {"name": FK["name"], "columns": [n("PID")], "ref_table": n("P"), "ref_columns": [n("ID")]}
    ch = {"add_fks": [fk]}
    T = n("C")
    p = plan(app, cid, T, ch)
    it = next(i for i in p["issues"] if i["id"].startswith("fk:"))
    assert it["level"] == "error" and it["count"] == 2 and p["blocked"]
    assert [a[0] for a in it["actions"]] == ["delete", "null", "stop"]
    assert len(it["sample"]["rows"]) == 2
    # set to NULL
    p = plan(app, cid, T, ch, choices={it["id"]: {"action": "null"}})
    assert not p["blocked"] and "UPDATE" in p["script"] and p["steps"][0]["title"].upper().startswith("SET PID TO NULL")
    run(app, cid, p)
    assert rows(d) == [(1, 1), (2, None), (3, 2), (4, None)] and fk_names(app, cid)
    # delete
    d = prepare(app, cid)
    p = plan(app, cid, T, ch, choices={it["id"]: {"action": "delete"}})
    run(app, cid, p)
    assert rows(d) == [(1, 1), (3, 2)] and fk_names(app, cid)
    # no orphans: the question whether to check in the script (default: check = a count that must be 0)
    d = prepare(app, cid)
    d.run("DELETE FROM C WHERE ID IN (2, 4)")
    d.commit()
    p = plan(app, cid, T, ch)
    it = next(i for i in p["issues"] if i["id"].startswith("fk:"))
    assert it["level"] == "warning" and it["action"] == "check" and not p["blocked"]
    assert p["steps"][0]["kind"] == "expect_zero" and "NOT EXISTS" in p["steps"][0]["sql"][0]
    # an orphan inserted after the plan: the check stops the process before the key
    d.run("INSERT INTO C VALUES (5, 8, 'late')")
    d.commit()
    with pytest.raises(Exception, match="do not match"):
        app.api_migration_step({"conn": cid, "step": p["steps"][0]})
    # NOT NULL column: no NULL choice
    d = prepare(app, cid, nullable=False)
    p = plan(app, cid, T, ch)
    it = next(i for i in p["issues"] if i["id"].startswith("fk:"))
    assert [a[0] for a in it["actions"]] == ["delete", "stop"] and "NOT NULL" in it["message"]
    for t in ("C", "P"):
        d.run(f"DROP TABLE {t}")
        d.commit()


def test_sqlite(tmp_path):
    db = str(tmp_path / "f.db")
    sqlite3.connect(db).close()
    app = make_app("sq", {"driver": "sqlite", "params": {"database": db}})
    try:
        check_dialect(app, "sq")
    finally:
        close(app)


@pytest.mark.parametrize("key", ["fb", "pg", "my"])
def test_servers(key):
    try:
        app = make_app(key, CFG[key])
    except Exception as e:      # noqa: BLE001
        pytest.skip(f"{key} not reachable: {e}")
    try:
        check_dialect(app, key)
    finally:
        close(app)
