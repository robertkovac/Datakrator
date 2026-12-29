"""Type analysis of the structure-change planner."""
from datakrator.core.migrate import type_info, type_change, rename_ident, mentions, body_start


def fam(t):
    i = type_info(t)
    return (i.fam, i.length, i.size, i.prec, i.scale)


def test_type_info():
    assert fam("VARCHAR(50)") == ("char", 50, None, None, 0)
    assert fam("VARCHAR(50) CHARACTER SET UTF8") == ("char", 50, None, None, 0)
    assert type_info("VARCHAR(50) CHARACTER SET UTF8").suffix == "CHARACTER SET UTF8"
    assert fam("character varying(20)") == ("char", 20, None, None, 0)
    assert fam("nvarchar(max)")[0] == "text"
    assert fam("TEXT")[0] == "text"
    assert fam("BLOB SUB_TYPE TEXT")[0] == "text"
    assert fam("INTEGER") == ("int", None, 4, None, 0)
    assert fam("bigint") == ("int", None, 8, None, 0)
    assert fam("NUMERIC(10,2)") == ("exact", None, None, 10, 2)
    assert fam("DOUBLE PRECISION")[0] == "float"
    assert fam("TIMESTAMP WITH TIME ZONE")[0] == "ts"
    assert fam("DATE")[0] == "date"
    assert fam("NUMBER(5)")[0] == "int"


def checks(a, b):
    return type_change(type_info(a), type_info(b))["checks"]


def test_type_change():
    assert checks("VARCHAR(50)", "VARCHAR(80)") == []
    assert checks("VARCHAR(50)", "VARCHAR(10)") == [("len", 10)]
    assert checks("INTEGER", "BIGINT") == []
    assert checks("BIGINT", "INTEGER") == [("range", 10)]
    assert checks("NUMERIC(10,2)", "NUMERIC(12,2)") == []
    assert checks("NUMERIC(10,2)", "NUMERIC(6,2)") == [("range", 4)]
    assert checks("VARCHAR(10)", "INTEGER") == [("convert", "int"), ("range", 10)]
    assert checks("INTEGER", "VARCHAR(5)") == [("len", 5)]
    assert type_change(type_info("NUMERIC(10,4)"), type_info("NUMERIC(10,2)"))["notes"]
    assert type_change(type_info("TIMESTAMP"), type_info("DATE"))["notes"]


def test_source_helpers():
    src = "CREATE VIEW V (ID, NAZIV) AS SELECT ID, NAZIV, 'NAZIV' AS X, NAZIV AS NAZIV FROM KUPCI -- NAZIV"
    out = rename_ident(src, "NAZIV", "IME", src.index(" AS ") + 3)
    assert out == "CREATE VIEW V (ID, NAZIV) AS SELECT ID, IME, 'NAZIV' AS X, IME AS NAZIV FROM KUPCI -- NAZIV"
    proc = "CREATE PROCEDURE P (NAZIV VARCHAR(10)) RETURNS (N INTEGER)\nAS\nBEGIN\n  SELECT NAZIV FROM T WHERE X = :NAZIV INTO :N;\nEND"
    assert rename_ident(proc, "NAZIV", "IME", body_start(proc)).endswith("SELECT IME FROM T WHERE X = :NAZIV INTO :N;\nEND")
    assert mentions("select a.naziv from t a", "NAZIV") and not mentions("select 'naziv' from t", "NAZIV")
