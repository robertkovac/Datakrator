"""Tests for the database independent core.  Run:  python -m pytest tests  (or python tests/test_core.py)"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datakrator.core.dbf import DbfField, DbfTable, write_dbf  # noqa: E402
from datakrator.core.model import Column, DbObject, Index  # noqa: E402
from datakrator.core.sqlsplit import split_sql, statement_at  # noqa: E402
from datakrator import drivers  # noqa: E402
from datakrator.drivers.firebird import decode_trigger_type, fb_type  # noqa: E402
from datakrator.drivers.mssql import strip_parens  # noqa: E402


def texts(sql, d):
    return [s.text for s in split_sql(sql, d)]


def test_split_basic():
    assert texts("select 1; select ';' from x; -- c;\nselect 3", "generic") == \
        ["select 1", "select ';' from x", "select 3"]


def test_split_firebird_set_term():
    sql = """SET TERM ^ ;
CREATE PROCEDURE P AS
BEGIN
  INSERT INTO T VALUES (1);
END^
SET TERM ; ^
SELECT * FROM T;"""
    t = texts(sql, "firebird")
    assert len(t) == 2 and t[0].startswith("CREATE PROCEDURE") and t[0].endswith("END") and t[1] == "SELECT * FROM T"


def test_split_mysql_delimiter():
    sql = "DELIMITER //\nCREATE PROCEDURE p() BEGIN SELECT 1; SELECT 2; END//\nDELIMITER ;\nSELECT 3;"
    t = texts(sql, "mysql")
    assert t == ["CREATE PROCEDURE p() BEGIN SELECT 1; SELECT 2; END", "SELECT 3"]


def test_split_mssql_go():
    sql = "CREATE PROC p AS\nBEGIN\n SELECT 1; SELECT 2;\nEND\nGO\nSELECT 3\ngo\n"
    t = texts(sql, "mssql")
    assert len(t) == 2 and "SELECT 2;" in t[0] and t[1] == "SELECT 3"


def test_split_oracle_plsql():
    sql = "SELECT * FROM dual;\nCREATE OR REPLACE PROCEDURE p AS\nBEGIN\n  NULL;\nEND;\n/\nSELECT 2 FROM dual;"
    t = texts(sql, "oracle")
    assert t[0] == "SELECT * FROM dual" and t[1].endswith("END;") and t[2] == "SELECT 2 FROM dual"


def test_split_postgres_dollar():
    sql = "CREATE FUNCTION f() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql; SELECT f();"
    assert len(texts(sql, "postgres")) == 2


def test_split_sqlite_trigger():
    sql = "CREATE TRIGGER t AFTER INSERT ON a BEGIN UPDATE a SET x=1; DELETE FROM b; END; SELECT 1;"
    t = texts(sql, "sqlite")
    assert len(t) == 2 and t[0].endswith("END")


def test_statement_at():
    sql = "select 1;\nselect 2;\nselect 3"
    st = split_sql(sql, "generic")
    assert statement_at(st, sql.index("2")).text == "select 2"
    assert statement_at(st, len(sql)).text == "select 3"


def test_fb_helpers():
    assert decode_trigger_type(1) == "BEFORE INSERT"
    assert decode_trigger_type(4) == "AFTER UPDATE"
    assert decode_trigger_type(17) == "BEFORE INSERT OR UPDATE"
    assert decode_trigger_type(8192) == "ON CONNECT"
    assert fb_type(37, 0, 400, 100, None, 0) == "VARCHAR(100)"
    assert fb_type(16, 1, 8, None, 15, -2) == "NUMERIC(15,2)"
    assert fb_type(261, 1, 8, None, None, 0) == "BLOB SUB_TYPE TEXT"


def test_strip_parens():
    assert strip_parens("((0))") == "0"
    assert strip_parens("(getdate())") == "getdate()"
    assert strip_parens("(1)+(2)") == "(1)+(2)"


def test_sqlite_driver():
    d = drivers.create("sqlite")
    d.connect({"database": ":memory:"})
    cols = [Column("id", "INTEGER", False, pk=True, autoinc=True), Column("name", "VARCHAR(50)"),
            Column("price", "NUMERIC(10,2)", default="0")]
    for s in d.create_table_sql("items", None, cols):
        d.run(s)
    for s in d.create_index_sql("items", None, Index("ix_items_name", ["name"])):
        d.run(s)
    sql, p = d.insert_row_sql("items", None, {"name": "a", "price": 1.5})
    d.run(sql, p)
    sql, p = d.update_row_sql("items", None, ["id"], [1], {"name": "b"})
    d.run(sql, p)
    rs = d.execute("SELECT * FROM items")[0]
    assert rs.columns == ["id", "name", "price"] and rs.rows == [(1, "b", 1.5)]
    assert [o.name for o in d.list_objects("table")] == ["items"]
    assert d.get_primary_key("items") == ["id"]
    assert any(i.name == "ix_items_name" for i in d.get_indexes("items"))
    assert "CREATE TABLE" in d.get_ddl(DbObject("items", "table"))
    for s in d.add_column_sql("items", None, Column("qty", "INTEGER")):
        d.run(s)
    assert [c.name for c in d.get_columns("items")][-1] == "qty"
    # paging with fetch_more
    for i in range(1200):
        d.run("INSERT INTO items(name) VALUES (?)", (f"n{i}",))
    rs = d.execute("SELECT * FROM items", max_rows=500)[0]
    assert rs.more and len(rs.rows) == 500
    d.fetch_more(rs, None)
    assert len(rs.rows) == 1201 and not rs.more
    # view apply
    v = DbObject("v1", "view")
    for s in d.apply_source(v, "CREATE VIEW v1 AS SELECT id FROM items"):
        d.run(s)
    assert "v1" in [o.name for o in d.list_objects("view")]


def test_dbase_roundtrip():
    tmp = tempfile.mkdtemp()
    fields = [DbfField("ID", "N", 6, 0), DbfField("NAZIV", "C", 30), DbfField("CENA", "N", 10, 2),
              DbfField("DATUM", "D", 8), DbfField("AKTIVEN", "L", 1)]
    write_dbf(os.path.join(tmp, "ARTIKLI.DBF"), fields,
              [[1, "Čokolada", 2.5, "2024-01-31", True], [2, "Žemlja", 0.45, None, False]], "cp1250")
    t = DbfTable(os.path.join(tmp, "ARTIKLI.DBF"), "cp1250")
    assert t.records[0] == [1, "Čokolada", 2.5, "2024-01-31", True]

    d = drivers.create("dbase")
    d.connect({"folder": tmp, "encoding": "cp1250"})
    assert [o.name for o in d.list_objects("table")] == ["ARTIKLI"]
    d.execute("UPDATE ARTIKLI SET CENA = CENA * 2 WHERE ID = 1")
    d.execute("INSERT INTO ARTIKLI VALUES (3, 'Šumi', 1.2, '2025-05-05', 1)")
    d.execute("DELETE FROM ARTIKLI WHERE ID = 2")
    d.execute("CREATE TABLE KUPCI (ID INTEGER, IME VARCHAR(40))")
    d.execute("INSERT INTO KUPCI VALUES (1, 'Janez')")
    d.execute("ALTER TABLE KUPCI ADD COLUMN MESTO VARCHAR(20)")
    d.execute("UPDATE KUPCI SET MESTO = 'Ljubljana'")
    d.close()

    t = DbfTable(os.path.join(tmp, "ARTIKLI.DBF"), "cp1250")
    assert sorted(t.records) == [[1, "Čokolada", 5.0, "2024-01-31", True], [3, "Šumi", 1.2, "2025-05-05", True]]
    assert os.path.exists(os.path.join(tmp, "ARTIKLI.DBF.bak"))
    k = DbfTable(os.path.join(tmp, "KUPCI.dbf"), "cp1250")
    assert [f.name for f in k.fields] == ["ID", "IME", "MESTO"] and k.records == [[1, "Janez", "Ljubljana"]]

    d = drivers.create("dbase")
    d.connect({"folder": tmp, "encoding": "cp1250"})
    rs = d.execute("SELECT a.NAZIV, k.IME FROM ARTIKLI a CROSS JOIN KUPCI k ORDER BY a.ID")[0]
    assert rs.rows[0] == ("Čokolada", "Janez")
    d.execute("DROP TABLE KUPCI")
    assert not os.path.exists(os.path.join(tmp, "KUPCI.dbf"))


def test_sql_generation_all_dialects():
    old = Column("NAME", "VARCHAR(50)", True)
    new = Column("TITLE", "VARCHAR(100)", False, "'x'")
    for cls in drivers.DRIVERS:
        d = cls()
        try:
            stmts = d.alter_column_sql("T", "S" if d.supports_schemas else None, old, new)
        except NotImplementedError:
            continue
        assert stmts, cls
        assert d.create_table_sql("T", None, [Column("ID", "INTEGER", False, pk=True), new])
        assert d.drop_sql(DbObject("V", "view", "S"))
        assert d.new_object_template("procedure")
    assert drivers.create("mssql").quote("my col") == "[my col]"
    assert drivers.create("mysql").quote("select") == "`select`"
    assert drivers.create("postgres").quote("Name") == '"Name"'
    assert drivers.create("firebird").quote("name") == '"name"'
    assert drivers.create("firebird").quote("NAME") == '"NAME"'  # reserved word
    assert drivers.create("oracle").quote("EMP") == "EMP"


def test_param_conversion():
    class Mod:
        paramstyle = "pyformat"
    d = drivers.create("postgres")
    d.module = Mod
    assert d._convert("SELECT '%' WHERE a = ?", (1,)) == "SELECT '%%' WHERE a = %s"
    Mod.paramstyle = "named"
    assert d._convert("a = ? AND b = ?", (1, 2)) == "a = :1 AND b = :2"


if __name__ == "__main__":
    ok = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            ok += 1
            print("OK", name)
    print(f"{ok} testov uspešnih")
