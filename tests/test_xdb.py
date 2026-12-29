"""Cross-database connection (drivers/xdb.py): one query over tables of Firebird, PostgreSQL, MariaDB and SQLite,
checked against the same query over copies of the tables in one SQLite database; conditions sent to the databases,
the table read once after many key lookups, CHAR values, dates, three-part names, read only, the catalog."""
import os
import sqlite3
import threading

import pytest

from datakrator import drivers
from datakrator.core import dbtools as T

apsw = pytest.importorskip("apsw")

SQLITE = "/tmp/dbwtest/xdb_a.db"
FB = {"host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}
PG = {"host": "localhost", "database": "dbw", "user": "postgres", "password": "postgres"}
MY = {"host": "localhost", "database": "dbw", "user": "dbw", "password": "dbw"}


def make_data():
    os.makedirs(os.path.dirname(SQLITE), exist_ok=True)
    if os.path.exists(SQLITE):
        os.remove(SQLITE)
    c = sqlite3.connect(SQLITE)
    c.executescript("create table kupci(id integer primary key, naziv text); insert into kupci values (1,'Ana'),(2,'Bor'),(3,'Cene');")
    c.commit()
    c.close()
    fb = T.open_copy({"driver": "firebird"}, FB)
    fb.run("RECREATE TABLE XA_ARTIKLI (ID INTEGER NOT NULL PRIMARY KEY, NAZIV VARCHAR(40), SKUPINA INTEGER, KODA CHAR(6), "
           "CENA NUMERIC(10,2), DAT DATE)")
    fb.commit()
    for i in range(1, 201):
        fb.run("INSERT INTO XA_ARTIKLI VALUES (?,?,?,?,?,?)", (i, f"Artikel {i}", i % 5, f"K{i}", i * 1.5, f"2026-01-{(i % 28) + 1:02d}"))
    fb.commit()
    T.close_quietly(fb)
    pg = T.open_copy({"driver": "postgres"}, PG)
    for q in ["DROP TABLE IF EXISTS xa_prodaja", "CREATE TABLE xa_prodaja (id serial primary key, artikel_id int, kupec_id int, kolicina int, datum date)",
              "CREATE SCHEMA IF NOT EXISTS sales", "DROP TABLE IF EXISTS sales.xa_cilj", "CREATE TABLE sales.xa_cilj (skupina int, cilj int)",
              "INSERT INTO sales.xa_cilj VALUES (0,10),(1,20),(2,30),(3,40),(4,50)"]:
        pg.run(q)
    for i in range(1, 1001):
        pg.run("INSERT INTO xa_prodaja (artikel_id, kupec_id, kolicina, datum) VALUES (?,?,?,?)",
               ((i * 7) % 200 + 1, i % 3 + 1, i % 10 + 1, f"2026-{(i % 12) + 1:02d}-01"))
    pg.run("ANALYZE xa_prodaja")
    pg.commit()
    T.close_quietly(pg)
    my = T.open_copy({"driver": "mysql"}, MY)
    my.run("DROP TABLE IF EXISTS xa_skupine")
    my.run("CREATE TABLE xa_skupine (id int primary key, ime varchar(30))")
    for i in range(5):
        my.run("INSERT INTO xa_skupine VALUES (?,?)", (i, f"Skupina {i}"))
    my.commit()
    T.close_quietly(my)


class _Sess:
    def __init__(self, cid, drv, params):
        self.cfg = {"id": cid, "name": cid, "driver": drv}
        self.params = params
        self.lock = threading.RLock()
        self.driver = None

    @property
    def connected(self):
        return self.driver is not None and self.driver.connected


class _Server:
    def __init__(self):
        self.sessions = {}

    def api_connect(self, body):
        s = self.sessions[body["id"]]
        d = drivers.create(s.cfg["driver"])
        d.connect(s.params)
        s.driver = d


@pytest.fixture(scope="module")
def xdb():
    try:
        make_data()
    except Exception as e:      # noqa: BLE001
        pytest.skip(f"test servers not reachable: {e}")
    srv = _Server()
    for cid, drv, params in [("fbc", "firebird", FB), ("pgc", "postgres", PG), ("myc", "mysql", MY), ("sqc", "sqlite", {"database": SQLITE})]:
        srv.sessions[cid] = _Sess(cid, drv, params)
    d = drivers.create("xdb")
    d.bind_server(srv)
    d.connect({"members": [{"alias": "fb", "conn": "fbc"}, {"alias": "pg", "conn": "pgc"}, {"alias": "my", "conn": "myc"}, {"alias": "sq", "conn": "sqc"}]})
    yield d
    d.close()
    for s in srv.sessions.values():
        if s.driver:
            s.driver.close()


@pytest.fixture(scope="module")
def truth(xdb):
    """the same tables copied into one SQLite database (attached under the aliases)"""
    db = sqlite3.connect(":memory:")
    for a in ("fb", "pg", "my", "sq"):
        db.execute(f"ATTACH ':memory:' AS {a}")
    copies = [("fb", "XA_ARTIKLI", "fbc", "XA_ARTIKLI"), ("pg", "xa_prodaja", "pgc", "xa_prodaja"), ("pg", '"sales.xa_cilj"', "pgc", "sales.xa_cilj"),
              ("my", "xa_skupine", "myc", "xa_skupine"), ("sq", "kupci", "sqc", "kupci")]
    from datakrator.drivers.xdb import to_sqlite
    for alias, name, cid, src in copies:
        d = xdb.server.sessions[cid].driver
        rows = d.query(f"SELECT * FROM {src}")
        cols = [c.name for c in d.get_columns(src.split(".")[-1], src.split(".")[0] if "." in src else (d.default_schema() if d.supports_schemas else None))]
        db.execute(f"CREATE TABLE {alias}.{name} ({', '.join(cols)})")
        db.executemany(f"INSERT INTO {alias}.{name} VALUES ({', '.join('?' * len(cols))})",
                       [tuple(to_sqlite(v, isinstance(v, str)) for v in r) for r in rows])
    return db


QUERIES = [
    """SELECT s.ime, k.naziv, SUM(p.kolicina) AS kol, c.cilj FROM fb.xa_artikli a JOIN pg.xa_prodaja p ON p.artikel_id = a.id
       JOIN my.xa_skupine s ON s.id = a.skupina JOIN sq.kupci k ON k.id = p.kupec_id JOIN pg.sales.xa_cilj c ON c.skupina = a.skupina
       WHERE a.skupina IN (1, 2) AND p.datum >= '2026-06-01' GROUP BY s.ime, k.naziv, c.cilj ORDER BY 1, 2""",
    "SELECT COUNT(*), SUM(a.CENA), MIN(p.datum) FROM fb.XA_ARTIKLI a JOIN pg.xa_prodaja p ON p.artikel_id = a.ID",
    "SELECT a.ID, a.KODA, a.DAT FROM fb.XA_ARTIKLI a WHERE a.KODA = 'K17' OR a.DAT = '2026-01-05' ORDER BY 1",
    "SELECT k.naziv, COUNT(p.id) FROM sq.kupci k LEFT JOIN pg.xa_prodaja p ON p.kupec_id = k.id AND p.kolicina > 8 GROUP BY 1 ORDER BY 1",
    "SELECT a.NAZIV FROM fb.XA_ARTIKLI a WHERE a.ID BETWEEN 10 AND 14 AND a.SKUPINA IS NOT NULL ORDER BY a.ID",
    # a table without a primary key, OR over two of its columns, the same row in both parts
    "SELECT c.skupina, c.cilj FROM pg.sales.xa_cilj c WHERE c.skupina = 2 OR c.cilj = 30 OR c.cilj = 50 ORDER BY 1",
    "SELECT a.ID FROM fb.XA_ARTIKLI a WHERE a.ID = 7 OR a.KODA = 'K7' OR a.KODA = 'K8' ORDER BY 1",
]


@pytest.mark.parametrize("q", QUERIES)
def test_same_as_one_database(xdb, truth, q):
    got = xdb.query(q)
    exp = truth.execute(q.replace("pg.sales.xa_cilj", 'pg."sales.xa_cilj"')).fetchall()
    assert [tuple(r) for r in got] == [tuple(r) for r in exp]


def test_conditions_go_to_the_databases(xdb):
    res = xdb.execute("SELECT a.NAZIV, p.kolicina FROM fb.XA_ARTIKLI a JOIN pg.xa_prodaja p ON p.artikel_id = a.ID "
                      "WHERE a.SKUPINA = 3 AND a.DAT >= '2026-01-20'")
    log = xdb.log
    fb = [e for e in log if e["alias"] == "fb"]
    assert any("WHERE" in e["sql"] and "SKUPINA = ?" in e["sql"] and "DAT >= ?" in e["sql"] for e in fb)
    first = next(e for e in fb if "WHERE" in e["sql"])
    assert "KODA" not in first["sql"] and "CENA" not in first["sql"]      # only the columns used
    assert res[-1].message.startswith("Read from the databases:")
    assert len(res[0].rows) > 0


def test_join_keys_read_together(xdb):
    """batched joins: the keys of the join are collected in a first pass and read with IN – not row by row"""
    got = xdb.query("SELECT COUNT(*), SUM(a.CENA) FROM pg.xa_prodaja p JOIN fb.XA_ARTIKLI a ON a.ID = p.artikel_id")
    assert got == [(1000, 150750.0)]
    fb = [e for e in xdb.log if e["alias"] == "fb"]
    # (the first key is read at once – it could be a constant of the query; the other 199 together)
    assert xdb.batched == 199
    assert sum(e["calls"] for e in fb) == 2 and sum(e["rows"] for e in fb) == 200 and any("ID IN (" in e["sql"] for e in fb), fb
    # three levels: the keys of the third table are known after the second one
    q = ("SELECT COUNT(*), SUM(s.id) FROM pg.xa_prodaja p JOIN fb.XA_ARTIKLI a ON a.ID = p.artikel_id "
         "JOIN my.xa_skupine s ON s.id = a.SKUPINA WHERE p.kupec_id = 2")
    got = xdb.query(q)
    assert got[0][0] > 0
    sent = [(e["alias"], e["sql"].split(" WHERE ")[-1][:20], e["calls"]) for e in xdb.log]
    assert sum(c for _, _, c in sent) <= 6, sent                        # (not one statement per row)
    assert any(a == "my" and "IN (" in w for a, w, _ in sent), sent
    assert "read together" in xdb.log_text()


def test_catalog_and_names(xdb):
    assert xdb.list_schemas() == ["fb", "pg", "my", "sq"]
    names = [o.name for o in xdb.list_objects("table", "pg")]
    assert "xa_prodaja" in names and "sales.xa_cilj" in names
    assert [c.name for c in xdb.get_columns("xa_artikli", "FB")][:2] == ["ID", "NAZIV"]
    assert xdb.row_estimate("xa_prodaja", "pg") == 1000
    assert xdb.prepare("select * from pg.sales.xa_cilj c") == 'select * from "pg"."sales.xa_cilj" c'
    assert xdb.query('SELECT COUNT(*) FROM pg."sales.xa_cilj"') == [(5,)]


def test_read_only_and_errors(xdb):
    with pytest.raises(RuntimeError, match="reads .SELECT"):
        xdb.execute("DELETE FROM fb.XA_ARTIKLI")
    with pytest.raises(Exception, match="no such table"):
        xdb.query("SELECT * FROM fb.NO_SUCH_TABLE")
    assert xdb.check_sql("SELECT ID FROM fb.XA_ARTIKLI") is None
    assert "no such column" in (xdb.check_sql("SELECT NOPE FROM fb.XA_ARTIKLI") or "")


def test_members_checked():
    srv = _Server()
    d = drivers.create("xdb")
    d.bind_server(srv)
    with pytest.raises(RuntimeError, match="Add the connections"):
        d.connect({"members": []})
    srv.sessions["s"] = _Sess("s", "sqlite", {"database": ":memory:"})
    with pytest.raises(RuntimeError, match="plain name"):
        d.connect({"members": [{"alias": "a-b", "conn": "s"}]})
    with pytest.raises(RuntimeError, match="twice or reserved"):
        d.connect({"members": [{"alias": "main", "conn": "s"}]})


PUSHED = [
    ("SELECT a.ID FROM fb.XA_ARTIKLI a WHERE a.ID IN (3, 5, 7, 400) ORDER BY 1", "fb", "ID IN (?, ?, ?, ?)", None),
    ("SELECT a.NAZIV FROM fb.XA_ARTIKLI a WHERE a.NAZIV LIKE 'artikel 1_' ORDER BY 1", "fb", "LOWER(NAZIV) LIKE LOWER(?)", None),
    ("SELECT p.id, p.kolicina FROM pg.xa_prodaja p WHERE p.kupec_id = 2 AND p.kolicina LIKE '1%' ORDER BY 1", "pg", "WHERE kupec_id = ?", None),
    ("SELECT s.ime FROM my.xa_skupine s WHERE s.ime LIKE 'SKUPINA 3%'", "my", "LOWER(ime) LIKE LOWER(?)", None),
    ("SELECT a.ID, a.CENA FROM fb.XA_ARTIKLI a ORDER BY a.CENA DESC LIMIT 5", "fb", "ORDER BY CENA DESC NULLS LAST OFFSET 0 ROWS FETCH NEXT 5 ROWS ONLY", 5),
    ("SELECT p.id FROM pg.xa_prodaja p ORDER BY p.id LIMIT 3 OFFSET 2", "pg", "ORDER BY id NULLS FIRST LIMIT 3 OFFSET 2", 3),
    ("SELECT s.id FROM my.xa_skupine s WHERE s.id <> 2 ORDER BY 1", "my", "id <> ?", None),
]


@pytest.mark.parametrize("q,alias,part,rows", PUSHED)
def test_pushed_to_the_database(xdb, truth, q, alias, part, rows):
    got = xdb.query(q)
    assert [tuple(r) for r in got] == [tuple(r) for r in truth.execute(q).fetchall()]
    sent = [e for e in xdb.log if e["alias"] == alias]
    assert any(part in e["sql"] for e in sent), [e["sql"] for e in sent]
    if rows is not None:
        assert sum(e["rows"] for e in sent) == rows          # only the rows of the LIMIT were read


def test_not_pushed_when_unsafe(xdb, truth):
    # strings are not sorted by the database (another collation), so LIMIT can not be sent either
    q = "SELECT a.NAZIV FROM fb.XA_ARTIKLI a ORDER BY a.NAZIV LIMIT 3"
    assert [tuple(r) for r in xdb.query(q)] == truth.execute(q).fetchall()
    sent = [e["sql"] for e in xdb.log if e["alias"] == "fb"]
    assert sent and not any("ORDER BY" in s or "FETCH" in s for s in sent)
    # LIKE is a superset (the case): LIMIT is not sent with it
    q = "SELECT a.ID FROM fb.XA_ARTIKLI a WHERE a.NAZIV LIKE 'ARTIKEL 1%' ORDER BY a.ID LIMIT 4"
    assert [tuple(r) for r in xdb.query(q)] == truth.execute(q).fetchall()
    assert not any("FETCH" in e["sql"] for e in xdb.log)


def test_long_in_list_in_parts(xdb):
    ids = ", ".join(str(i) for i in range(1, 1201))
    got = xdb.query(f"SELECT COUNT(*) FROM fb.XA_ARTIKLI a WHERE a.ID IN ({ids})")
    assert got == [(200,)]
    parts = [e for e in xdb.log if "IN (" in e["sql"]]
    assert sum(e["calls"] for e in parts) == 3 and sorted(e["sql"].count("?") for e in parts) == [200, 500]   # 500 + 500 + 200


def test_result_into_a_table(xdb):
    """CREATE TABLE alias.x AS SELECT … (types of the source columns / guessed) and INSERT INTO alias.x SELECT …"""
    pg = xdb.server.sessions["pgc"].driver
    my = xdb.server.sessions["myc"].driver
    pg.run("DROP TABLE IF EXISTS xa_zbir")
    pg.commit()
    my.run("DROP TABLE IF EXISTS xa_arhiv")
    my.run("CREATE TABLE xa_arhiv (id int primary key, naziv varchar(40), dat date, kol int)")
    my.commit()
    try:
        res = xdb.execute("CREATE TABLE pg.xa_zbir AS SELECT a.ID, a.NAZIV, a.CENA, a.DAT, s.ime, a.CENA * 2 AS dvojno, "
                          "'x' || a.ID AS oznaka FROM fb.XA_ARTIKLI a JOIN my.xa_skupine s ON s.id = a.SKUPINA WHERE a.ID <= 10")
        assert res[0].rowcount == 10 and "Created the table pg.xa_zbir" in res[0].message
        cols = {c.name.lower(): c.type.upper() for c in pg.get_columns("xa_zbir", "public")}
        assert cols["naziv"].startswith("VARCHAR(40)") or cols["naziv"].startswith("CHARACTER VARYING(40)"), cols
        assert cols["cena"].startswith("NUMERIC(10,2)") and cols["dat"] == "DATE" and cols["dvojno"].startswith("DOUBLE"), cols
        assert pg.query("SELECT COUNT(*), SUM(cena) FROM xa_zbir")[0][0] == 10
        assert [r[0] for r in xdb.query("SELECT COUNT(*) FROM pg.xa_zbir")] == [10]      # (the new table is known at once)
        with pytest.raises(RuntimeError, match="exists"):
            xdb.execute("CREATE TABLE pg.xa_zbir AS SELECT 1 AS a")
        res = xdb.execute("INSERT INTO my.xa_arhiv (id, naziv, dat, kol) SELECT a.ID, a.NAZIV, a.DAT, SUM(p.kolicina) "
                          "FROM fb.XA_ARTIKLI a JOIN pg.xa_prodaja p ON p.artikel_id = a.ID WHERE a.ID BETWEEN 1 AND 5 GROUP BY 1, 2, 3")
        assert res[0].rowcount == 5 and res[0].message.startswith("Inserted 5 row(s) into my.xa_arhiv")
        got = my.query("SELECT id, naziv, dat FROM xa_arhiv ORDER BY id")
        assert got[0][0] == 1 and got[0][1] == "Artikel 1" and str(got[0][2]) == "2026-01-02"
        with pytest.raises(Exception):
            xdb.execute("INSERT INTO my.xa_arhiv (id, naziv) SELECT a.ID, a.NAZIV FROM fb.XA_ARTIKLI a WHERE a.ID = 1")   # duplicate key
        assert my.query("SELECT COUNT(*) FROM xa_arhiv")[0][0] == 5          # nothing half-written
    finally:
        pg.run("DROP TABLE IF EXISTS xa_zbir")
        pg.commit()
        my.run("DROP TABLE IF EXISTS xa_arhiv")
        my.commit()
