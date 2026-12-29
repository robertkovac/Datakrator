"""Tools menu: data pump, data compare (+ synchronisation), schema compare (+ script), search in database.
SQLite always; Firebird / PostgreSQL / MariaDB when a local test server is reachable (otherwise skipped):
  Firebird  localhost:/var/lib/firebird/data/dbw.fdb and dbw2.fdb  SYSDBA / masterkey
  PostgreSQL localhost dbw and dbw2  postgres / postgres
  MySQL/MariaDB localhost dbw and dbw2  dbw / dbw
"""
import datetime as dt
import sqlite3
from decimal import Decimal

import pytest

from datakrator.core import datacmp, datapump, dbsearch, dbtools as T, schemacmp

SERVERS = {
    "fb": ({"driver": "firebird"}, {"host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}),
    "fb2": ({"driver": "firebird"}, {"host": "localhost", "database": "/var/lib/firebird/data/dbw2.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}),
    "pg": ({"driver": "postgres"}, {"host": "localhost", "database": "dbw", "user": "postgres", "password": "postgres"}),
    "pg2": ({"driver": "postgres"}, {"host": "localhost", "database": "dbw2", "user": "postgres", "password": "postgres"}),
    "my": ({"driver": "mysql"}, {"host": "localhost", "database": "dbw", "user": "dbw", "password": "dbw"}),
    "my2": ({"driver": "mysql"}, {"host": "localhost", "database": "dbw2", "user": "dbw", "password": "dbw"}),
}
TABLES = ["TT_ITEMS", "TT_ORDERS", "TT_EMP", "TT_DEPT"]


def server(k):
    try:
        return T.open_copy(*SERVERS[k])
    except Exception as e:      # noqa: BLE001
        pytest.skip(f"{k} test server not reachable: {e}")


def sqlite_db(path):
    return T.open_copy({"driver": "sqlite"}, {"database": str(path)})


def run_sql(d, *sqls, quiet=True):
    for s in sqls:
        try:
            T.exec1(d, s)
            d.commit()
        except Exception:      # noqa: BLE001
            d.rollback()
            if not quiet:
                raise


def drop_all(d):
    if d.dialect == "firebird":
        for t in TABLES:
            for (fk,) in T._try(lambda: d.query("SELECT TRIM(RDB$CONSTRAINT_NAME) FROM RDB$RELATION_CONSTRAINTS "
                                                "WHERE RDB$CONSTRAINT_TYPE = 'FOREIGN KEY' AND RDB$RELATION_NAME = ?", (t,)), []):
                run_sql(d, f'ALTER TABLE "{t}" DROP CONSTRAINT "{fk}"')
    if d.dialect == "mysql":
        run_sql(d, "SET FOREIGN_KEY_CHECKS = 0")
    for t in TABLES:
        for n in (t, t.lower()):
            run_sql(d, f'DROP TABLE {d.quote(n)}' + (" CASCADE" if d.dialect == "postgres" else ""))
    if d.dialect == "mysql":
        run_sql(d, "SET FOREIGN_KEY_CHECKS = 1")


def make_source(d):
    """departments ↔ employees reference each other, employees reference themselves (boss), orders → employees,
    items → orders (composite key)"""
    drop_all(d)
    typ = {"firebird": ("BOOLEAN", "BLOB SUB_TYPE BINARY", "BLOB SUB_TYPE TEXT"), "postgres": ("BOOLEAN", "BYTEA", "TEXT"),
           "mysql": ("BOOLEAN", "LONGBLOB", "LONGTEXT"), "sqlite": ("BOOLEAN", "BLOB", "TEXT")}[d.dialect]
    inline = d.dialect == "sqlite"
    run_sql(d,
            "CREATE TABLE TT_DEPT (ID INTEGER NOT NULL PRIMARY KEY, NAME VARCHAR(40) NOT NULL, MANAGER_ID INTEGER" + (" REFERENCES TT_EMP(ID)" if inline else "") + ")",
            f"CREATE TABLE TT_EMP (ID INTEGER NOT NULL PRIMARY KEY, NAME VARCHAR(60) NOT NULL, DEPT_ID INTEGER NOT NULL REFERENCES TT_DEPT(ID), "
            f"BOSS_ID INTEGER REFERENCES TT_EMP(ID), SALARY NUMERIC(10,2), HIRED DATE, ACTIVE {typ[0]}, PHOTO {typ[1]}, NOTES {typ[2]})",
            "CREATE TABLE TT_ORDERS (ID INTEGER NOT NULL PRIMARY KEY, EMP_ID INTEGER NOT NULL REFERENCES TT_EMP(ID), TOTAL NUMERIC(12,2), CODE VARCHAR(10) UNIQUE)",
            "CREATE TABLE TT_ITEMS (ORDER_ID INTEGER NOT NULL REFERENCES TT_ORDERS(ID), LINE INTEGER NOT NULL, QTY INTEGER, PRIMARY KEY (ORDER_ID, LINE))",
            quiet=False)
    if not inline:
        run_sql(d, "ALTER TABLE TT_DEPT ADD CONSTRAINT FK_TT_DEPT_MANAGER FOREIGN KEY (MANAGER_ID) REFERENCES TT_EMP(ID)", quiet=False)
    if d.dialect == "mysql":
        run_sql(d, "SET FOREIGN_KEY_CHECKS = 0")
    if d.dialect == "sqlite":
        run_sql(d, "PRAGMA foreign_keys = OFF")
    T.executemany(d, "INSERT INTO TT_DEPT (ID, NAME, MANAGER_ID) VALUES (?, ?, ?)", [(1, "Uprava", None), (2, "Razvoj", None), (3, "Prodaja", None)])
    d.commit()
    T.executemany(d, "INSERT INTO TT_EMP (ID, NAME, DEPT_ID, BOSS_ID, SALARY, HIRED, ACTIVE, PHOTO, NOTES) VALUES (?,?,?,?,?,?,?,?,?)",
                  [(i, f"Zaposleni {i} Čšž", 1 + i % 3, None if i == 1 else 1 + (i * 7) % (i - 1), Decimal(f"{1000 + i}.{i % 100:02d}"),
                    dt.date(2020, 1, 1) + dt.timedelta(days=i), i % 2 == 0, bytes([i % 256, 1, 2]) if i % 5 == 0 else None,
                    ("Opomba " * (i % 4)) or None) for i in range(1, 301)])
    d.commit()
    run_sql(d, "UPDATE TT_DEPT SET MANAGER_ID = 1 WHERE ID = 1", "UPDATE TT_DEPT SET MANAGER_ID = 3 WHERE ID = 2", quiet=False)
    T.executemany(d, "INSERT INTO TT_ORDERS (ID, EMP_ID, TOTAL, CODE) VALUES (?, ?, ?, ?)", [(i, 1 + i % 300, Decimal(i) / 4, f"O{i}") for i in range(1, 201)])
    d.commit()
    T.executemany(d, "INSERT INTO TT_ITEMS (ORDER_ID, LINE, QTY) VALUES (?, ?, ?)", [(1 + i // 3, i % 3, i) for i in range(0, 600)])
    d.commit()
    if d.dialect == "mysql":
        run_sql(d, "SET FOREIGN_KEY_CHECKS = 1")


def names(src):
    return [n.lower() if src.dialect == "postgres" else n for n in ["TT_DEPT", "TT_EMP", "TT_ORDERS", "TT_ITEMS"]]


def counts(d, tables):
    out = {}
    for t in tables:
        real = next(x.name for x in T.list_tables(d) if x.name.upper() == t.upper())
        out[t.upper()] = d.scalar(f"SELECT COUNT(*) FROM {d.qname(real, None)}")
    d.commit()
    return out


EXPECT = {"TT_DEPT": 3, "TT_EMP": 300, "TT_ORDERS": 200, "TT_ITEMS": 600}


def pump_cycle(src, dst):
    """create → replace (cycles in existing tables) → merge → only new rows; then compare and synchronise"""
    drop_all(dst)
    tabs = [{"source": n} for n in names(src)]
    for mode in ("append", "replace", "merge", "missing"):
        cfg = {"tables": tabs, "options": {"mode": mode, "batch": 70}}
        p = datapump.plan(src, dst, cfg)
        order = [x.upper() for x in p["order"]]
        assert order.index("TT_ORDERS") > order.index("TT_EMP") and order.index("TT_ITEMS") > order.index("TT_ORDERS"), order
        if mode == "replace":
            hows = {(c["table"].upper(), c["parent"].upper()): c["how"] for c in p["cyclic"]}
            assert ("TT_EMP", "TT_EMP") in hows and ("TT_DEPT", "TT_EMP") in hows
        rep = datapump.run(T.Progress("t"), src, dst, cfg)
        assert rep["totals"]["errors"] == 0, rep
        assert all(x["state"] == "ok" for x in rep["tables"]), rep["tables"]
        assert counts(dst, EXPECT) == EXPECT, mode
        if mode == "merge":
            assert rep["totals"]["updated"] == sum(EXPECT.values())
        if mode == "missing":
            assert rep["totals"]["skipped"] == sum(EXPECT.values())
    # identical after the copy
    cfg = {"tables": tabs}
    res = datacmp.compare(T.Progress("c"), src, dst, cfg)
    assert [(t["source"].upper(), t["different"], t["only_source"], t["only_target"]) for t in res["tables"]] == \
        [(n, 0, 0, 0) for n in ["TT_DEPT", "TT_EMP", "TT_ORDERS", "TT_ITEMS"]], res["tables"]
    # differences in the target → found → synchronised
    emp = next(x.name for x in T.list_tables(dst) if x.name.upper() == "TT_EMP")
    items = next(x.name for x in T.list_tables(dst) if x.name.upper() == "TT_ITEMS")
    c = {x.name.upper(): dst.quote(x.name) for x in dst.get_columns(emp)}
    ci = {x.name.upper(): dst.quote(x.name) for x in dst.get_columns(items)}
    run_sql(dst, f"UPDATE {dst.quote(emp)} SET {c['NAME']} = 'spremenjeno', {c['SALARY']} = 1 WHERE {c['ID']} IN (5, 6)",
            f"DELETE FROM {dst.quote(items)} WHERE {ci['ORDER_ID']} = 3",
            f"INSERT INTO {dst.quote(items)} ({ci['ORDER_ID']}, {ci['LINE']}, {ci['QTY']}) VALUES (1, 9, 99)", quiet=False)
    res = datacmp.compare(T.Progress("c"), src, dst, cfg)
    by = {t["source"].upper(): t for t in res["tables"]}
    assert (by["TT_EMP"]["different"], by["TT_ITEMS"]["only_source"], by["TT_ITEMS"]["only_target"]) == (2, 3, 1)
    row = next(r for r in by["TT_EMP"]["rows"] if r["status"] == "different")
    assert {by["TT_EMP"]["cols"][i].upper() for i in row["diff"]} == {"NAME", "SALARY"}
    script = datacmp.sync(T.Progress("s"), src, dst, res, {"insert": True, "update": True, "delete": True, "script": True})["script"]
    assert script.count("UPDATE") == 2 and script.count("INSERT") == 3 and script.count("DELETE") == 1
    datacmp.sync(T.Progress("s"), src, dst, res, {"insert": True, "update": True, "delete": True})
    res = datacmp.compare(T.Progress("c"), src, dst, cfg)
    assert all(t["different"] == t["only_source"] == t["only_target"] == 0 for t in res["tables"])


# ------------------------------------------------------------------ SQLite (always)
def test_load_order_and_cycles():
    lo = T.load_order(["A", "B", "C", "D"], {"B": [("A", "fk1")], "C": [("B", "fk2"), ("C", "self")], "D": [("C", "x")], "A": [("D", "cyc")]})
    assert set(lo["order"]) == {"A", "B", "C", "D"}
    assert lo["groups"] and set(lo["groups"][0]) == {"A", "B", "C", "D"}
    lo = T.load_order(["ITEMS", "ORDERS", "EMP", "DEPT"], {"ITEMS": [("ORDERS", 1)], "ORDERS": [("EMP", 2)], "EMP": [("DEPT", 3), ("EMP", 4)]})
    assert lo["order"] == ["DEPT", "EMP", "ORDERS", "ITEMS"] and [(c, p) for c, p, _f in lo["cyclic"]] == [("EMP", "EMP")]


def test_sqlite_to_sqlite(tmp_path):
    src, dst = sqlite_db(tmp_path / "a.db"), sqlite_db(tmp_path / "b.db")
    try:
        make_source(src)
        pump_cycle(src, dst)
        assert dst.query("PRAGMA foreign_key_check") == []
        # the binary and the decimal values arrived unchanged
        assert dst.query("SELECT PHOTO, SALARY FROM TT_EMP WHERE ID = 5") == src.query("SELECT PHOTO, SALARY FROM TT_EMP WHERE ID = 5")
    finally:
        T.close_quietly(src)
        T.close_quietly(dst)


def test_schema_compare_sqlite(tmp_path):
    src, dst = sqlite_db(tmp_path / "a.db"), sqlite_db(tmp_path / "b.db")
    try:
        make_source(src)
        datapump.run(T.Progress("t"), src, dst, {"tables": [{"source": n} for n in names(src)]})
        run_sql(dst, "ALTER TABLE TT_EMP ADD EXTRA INTEGER", "CREATE TABLE TT_ONLY (ID INTEGER)", quiet=False)
        run_sql(src, "CREATE VIEW TT_V AS SELECT ID, NAME FROM TT_EMP", quiet=False)
        res = schemacmp.compare(T.Progress("s"), src, dst, {"options": {"include_drops": True, "drop_columns": True}})
        st = {(o["type"], o["name"].upper()): o for o in res["objects"]}
        assert st[("table", "TT_EMP")]["status"] == "different"
        assert [(d["what"], d["name"], d["kind"]) for d in st[("table", "TT_EMP")]["details"]] == [("column", "EXTRA", "only_target")]
        assert st[("table", "TT_ONLY")]["status"] == "only_target" and st[("view", "TT_V")]["status"] == "only_source"
        assert all(st[("table", n)]["status"] == "same" for n in ("TT_DEPT", "TT_ORDERS", "TT_ITEMS"))
        dst.commit()
        dst.conn.executescript(res["script"])
        res = schemacmp.compare(T.Progress("s"), src, dst, {})
        assert res["counts"]["different"] == res["counts"]["only_source"] == res["counts"]["only_target"] == 0, \
            [(o["name"], o["status"], o["details"]) for o in res["objects"] if o["status"] != "same"]
    finally:
        T.close_quietly(src)
        T.close_quietly(dst)


def test_search_sqlite(tmp_path):
    d = sqlite_db(tmp_path / "a.db")
    try:
        make_source(d)
        run_sql(d, "CREATE VIEW TT_V AS SELECT ID, NAME FROM TT_EMP WHERE NAME LIKE 'Zaposleni%'", quiet=False)
        r = dbsearch.search(T.Progress("s"), d, {"options": {"text": "zaposleni 12"}})
        t = next(x for x in r["tables"] if x["table"] == "TT_EMP")
        assert t["rows"] == 1 + 10 + 0 and t["columns"] == [{"column": "NAME", "rows": 11}]
        r = dbsearch.search(T.Progress("s"), d, {"options": {"text": "O17", "match": "exact", "kinds": "all"}})
        assert [(x["table"], x["rows"]) for x in r["tables"] if x["rows"]] == [("TT_ORDERS", 1)]
        r = dbsearch.search(T.Progress("s"), d, {"options": {"text": "zaposleni%", "objects": True}})
        assert r["summary"]["rows"] == 0 and [o["name"] for o in r["objects"]] == ["TT_V"]
    finally:
        T.close_quietly(d)


# ------------------------------------------------------------------ real servers
@pytest.mark.parametrize("pair", ["fb>pg2", "pg>my2", "my>fb2", "fb>fb2"])
def test_servers(pair):
    s, t = pair.split(">")
    src = server(s)
    dst = server(t)
    try:
        make_source(src)
        pump_cycle(src, dst)
        res = schemacmp.compare(T.Progress("s"), src, dst, {"options": {"types": ["table"]}})
        bad = [(o["name"], o["details"]) for o in res["objects"] if o["name"].upper() in EXPECT and o["status"] != "same"]
        # created by the pump: the same structure (types of the target system)
        assert not bad, bad
    finally:
        for d in (src, dst):
            T._try(lambda: drop_all(d), None)
            T.close_quietly(d)
