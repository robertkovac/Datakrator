"""v1.13: completion clause / JOIN … ON foreign key conditions, files API with recent files, FK of query parameters."""
import os
import sqlite3
import tempfile

import pytest

from datakrator.core import config

TMP = tempfile.mkdtemp()
config.CONFIG_DIR = TMP
config.CONN_FILE = os.path.join(TMP, "connections.json")
config.SETTINGS_FILE = os.path.join(TMP, "settings.json")
config.RECENT_FILES_FILE = os.path.join(TMP, "recent_files.json")
config.PARAM_SETS_FILE = os.path.join(TMP, "param_sets.json")

from datakrator.web.server import App, ApiError  # noqa: E402


@pytest.fixture(scope="module")
def app():
    db = os.path.join(TMP, "f.db")
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE kupci (id INTEGER PRIMARY KEY, naziv TEXT);
        CREATE TABLE artikli (id INTEGER PRIMARY KEY, naziv TEXT);
        CREATE TABLE narocila (id INTEGER PRIMARY KEY, kupec_id INTEGER REFERENCES kupci(id),
                               artikel_id INTEGER REFERENCES artikli(id), datum DATE);
    """)
    c.close()
    a = App()
    a.cid = a.api_save_connection({"cfg": {"name": "F", "driver": "sqlite", "params": {"database": db}}})["id"]
    a.api_connect({"id": a.cid})
    return a


def comp(app, text):
    return app.api_complete({"conn": app.cid, "text": text, "pos": len(text)})


def test_clause(app):
    assert comp(app, "select ")["clause"] == "select"
    assert comp(app, "select * from kupci where ")["clause"] == "where"
    assert comp(app, "select * from kupci k join narocila n on ")["clause"] == "on"
    assert comp(app, "select * from kupci order by ")["clause"] == "order"


def test_join_conditions(app):
    r = comp(app, "select * from kupci k join narocila n on ")
    conds = [i["text"] for i in r["items"] if i["kind"] == "join_condition"]
    assert conds == ["n.kupec_id = k.id"]
    assert r["items"][0]["kind"] == "join_condition"
    r = comp(app, "select * from narocila n join kupci k on k.id = n.kupec_id join artikli on ")
    assert [i["text"] for i in r["items"] if i["kind"] == "join_condition"] == ["artikli.id = n.artikel_id"]
    r = comp(app, "select * from kupci k where ")
    assert not any(i["kind"] == "join_condition" for i in r["items"])


def test_param_fk(app):
    t = app.api_query_params({"conn": app.cid, "mode": "all", "sql": "select * from narocila where kupec_id = :k and datum > :d"})["types"]
    assert t["K"]["fk"] == {"table": "kupci", "schema": None, "column": "id"}
    assert t["D"]["type"] == "date" and "fk" not in t["D"]


def test_files(app):
    d = os.path.join(TMP, "sql")
    os.makedirs(d)
    p = os.path.join(d, "a.sql")
    r = app.api_files_write({"path": p, "text": "select 1;\nselect 2;"})
    assert r["saved"]
    assert app.api_files_write({"path": p, "text": "x"})["exists"]
    assert app.api_files_read({"path": p})["text"] == "select 1;\nselect 2;"
    open(os.path.join(d, "b.txt"), "w").write("x")
    open(os.path.join(d, "c.bin"), "w").write("x")
    os.makedirs(os.path.join(d, "sub"))
    ls = app.api_files_list({"path": d})
    assert ls["dirs"] == ["sub"] and [f["name"] for f in ls["files"]] == ["a.sql", "b.txt"]
    app.api_files_read({"path": os.path.join(d, "b.txt")})
    rec = app.api_files_recent({})["files"]
    assert [f["name"] for f in rec] == ["b.txt", "a.sql"] and all(f["exists"] for f in rec)
    assert [f["name"] for f in app.api_files_forget({"path": os.path.join(d, "b.txt")})["files"]] == ["a.sql"]
    with pytest.raises(ApiError):
        app.api_files_read({"path": os.path.join(d, "c.bin")})
    with pytest.raises(ApiError):
        app.api_files_write({"path": os.path.join(d, "x.py"), "text": "x"})
    assert app.api_files_list({})["path"] == d     # starts in the folder of the last file


def test_param_pk(app):
    t = app.api_query_params({"conn": app.cid, "mode": "all", "sql": "select * from kupci k where k.id = :id and naziv = :n"})["types"]
    assert t["ID"]["fk"] == {"table": "kupci", "schema": None, "column": "id", "pk": True}
    assert "fk" not in t["N"]
    # a foreign key column still offers the referenced table
    t = app.api_query_params({"conn": app.cid, "mode": "all", "sql": "select * from narocila where id = :a and kupec_id = :b"})["types"]
    assert t["A"]["fk"]["table"] == "narocila" and t["B"]["fk"]["table"] == "kupci"


def test_param_domain():
    from datakrator.core.model import Column, ForeignKey

    class FakeDriver:
        def get_columns(self, table, schema=None):
            if table.upper() != "DOK":
                return []
            return [Column("ID", "D_ID", pk=True), Column("DATUM", "D_DATUM"), Column("ZNESEK", "D_ZNESEK"),
                    Column("STRANKA", "D_ID"), Column("OPIS", "VARCHAR(40)")]

        def get_foreign_keys(self, table, schema=None):
            return [ForeignKey("FK1", ["STRANKA"], "STRANKE", ["ID"])]

        def list_domains(self, schema=None):
            return ["D_ID", "D_DATUM", "D_ZNESEK"]

        def domain_base_type(self, name, schema=None):
            return {"D_ID": "INTEGER", "D_DATUM": "DATE", "D_ZNESEK": "NUMERIC(15,2)"}.get(name.upper())

        def get_routine_columns(self, name, schema=None):
            return None

    t = App._param_types(FakeDriver(), ["select * from dok where id = :id and datum >= :od and znesek > :z and stranka = :s and opis = :o"])
    assert {k: v["type"] for k, v in t.items()} == {"ID": "int", "OD": "date", "Z": "dec", "S": "int", "O": "text"}
    assert t["OD"]["domain"] == "D_DATUM" and t["OD"]["sql_type"] == "DATE" and "domain" not in t["O"]
    assert t["ID"]["fk"]["pk"] and t["S"]["fk"]["table"] == "STRANKE"


def test_check_sql(app):
    def errs(sql):
        return app.api_query_params({"conn": app.cid, "mode": "all", "sql": sql})["errors"]
    assert errs("select * from kupci where id = :id") == []
    assert "syntax error" in errs("select * frm kupci where id = :id")[0]["error"]
    assert "no such column" in errs("select nic from kupci where id = :id")[0]["error"]
    assert "no such table" in errs("select * from nikjer where id = :id")[0]["error"]
    e = errs("select 1; select * from kupci wher id = :x")
    assert len(e) == 1 and e[0]["start"] == 10
    # statements after DDL are not checked (they may use what the DDL creates); nothing is created by the check
    assert errs("create table zz (a int); insert into zz values (:a)") == []
    assert "zz" not in [r[0] for r in app.sess(app.cid).driver.query("select name from sqlite_master")]
    # without parameters nothing is checked here (the query reports its own errors)
    assert app.api_query_params({"conn": app.cid, "mode": "all", "sql": "select * frm x"})["errors"] == []


def test_lookup_table(app):
    r = app.api_lookup_table({"conn": app.cid, "table": "KUPCI"})
    assert r["names"] == ["id", "naziv"] and r["truncated"] is False
    with pytest.raises(ApiError):
        app.api_lookup_table({"conn": app.cid, "table": "nikjer"})


def test_tree_names(app):
    folders = app.api_tree({"conn": app.cid, "node": {"kind": "conn"}})
    assert all("names" not in f and f.get("counted") for f in folders if f["kind"] == "folder")   # counted afterwards
    assert sorted(app.api_tree_names({"conn": app.cid, "otype": "table"})["names"]) == ["artikli", "kupci", "narocila"]
    with pytest.raises(ApiError):
        app.api_tree_names({"conn": app.cid, "otype": "nonsense"})


def test_scales(app):
    q = app.api_query({"conn": app.cid, "sql": "select 1 as a, 2.5 as b, 'x' as c", "mode": "all"})
    assert q["statements"][0]["results"][0]["scales"] == [0, -1, None]
    from datakrator.web.server import scale_from_type
    assert [scale_from_type(t) for t in ["INTEGER", "NUMERIC(15,2)", "DECIMAL(10)", "DOUBLE PRECISION", "VARCHAR(5)"]] == [0, 2, 0, -1, None]
