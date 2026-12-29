"""Firebird procedure parameters from a simulated catalog: everything that can be set on a parameter is read and
written back into the DDL (NOT NULL, default, CHARACTER SET, COLLATE, domain, TYPE OF, TYPE OF COLUMN, description)."""
from datakrator.core.model import DbObject
from datakrator.drivers import firebird as fbm

ROWS = [
    ("MIN_ID", 0, 8, 0, 4, None, 0, 0, None, "RDB$1", 1, "= 0", 0, None, None, None, None, "Smallest id", None),
    ("MESTO", 0, 37, 0, 160, 40, None, None, None, "RDB$2", None, "DEFAULT 'Lj'", 0, None, None, "UTF8", "UNICODE_CI", None, 4),
    ("D", 0, 12, 0, 4, None, None, None, None, "D_DATUM", None, None, 1, None, None, None, None, None, None),
    ("E", 0, 12, 0, 4, None, None, None, None, "D_DATUM", None, None, 0, None, None, None, None, None, None),
    ("IME", 0, 37, 0, 80, 80, None, None, None, "RDB$3", None, None, 1, "KUPCI", "NAZIV", "WIN1250", "WIN1250", None, 51),
    ("ID", 1, 8, 0, 4, None, 0, 0, None, "RDB$4", 1, None, 0, None, None, None, None, "Key", None),
]


def driver():
    cls = [c for c in vars(fbm).values() if isinstance(c, type) and hasattr(c, "proc_params")][0]
    d = cls.__new__(cls)

    def rows(sql, params=()):
        if "RDB$DATABASE" in sql:
            return [("WIN1250",)]
        if "RDB$PROCEDURE_PARAMETERS" in sql:
            return ROWS
        if "RDB$PROCEDURE_SOURCE" in sql:
            return [("BEGIN SUSPEND; END",)]
        if "RDB$PROCEDURE_TYPE" in sql:
            return [(1,)]
        return []
    d._rows = d.query = rows
    d.scalar = lambda sql, params=(): (rows(sql, params) or [[None]])[0][0]
    return d


def test_proc_params():
    p = {x["name"]: x for x in driver().proc_params("P")}
    assert p["MIN_ID"]["not_null"] and p["MIN_ID"]["default"] == "0" and p["MIN_ID"]["comment"] == "Smallest id"
    assert (p["MESTO"]["charset"], p["MESTO"]["collation"], p["MESTO"]["default"]) == ("UTF8", "UNICODE_CI", "'Lj'")
    assert p["D"]["type"] == "TYPE OF D_DATUM" and p["E"]["type"] == "D_DATUM"
    assert p["IME"]["type"] == "TYPE OF COLUMN KUPCI.NAZIV" and p["IME"]["charset"] == ""     # database default charset
    assert p["ID"]["output"] and p["ID"]["default"] is None


def test_ddl_keeps_everything():
    ddl = driver().get_ddl(DbObject("P", "procedure"))
    assert ddl == ("CREATE OR ALTER PROCEDURE P (\n  MIN_ID INTEGER NOT NULL = 0,\n"
                   "  MESTO VARCHAR(40) CHARACTER SET UTF8 COLLATE UNICODE_CI = 'Lj',\n  D TYPE OF D_DATUM,\n  E D_DATUM,\n"
                   "  IME TYPE OF COLUMN KUPCI.NAZIV\n)\nRETURNS (\n  ID INTEGER NOT NULL\n)\nAS\nBEGIN SUSPEND; END")


def test_routine_columns_defaults_and_comment_sql():
    d = driver()
    r = d.get_routine_columns("P")
    assert [i["default"] for i in r["inputs"]] == ["0", "'Lj'", None, None, None]
    assert d.param_comment_sql("P", "MIN_ID", "it's") == "COMMENT ON PARAMETER P.MIN_ID IS 'it''s'"
    assert d.param_comment_sql("P", "MIN_ID", None).endswith("IS NULL")


def test_default_from_implicit_domain_old_firebird():
    """before Firebird 2.1 (ODS 11.0) the default of a parameter is kept in its implicit domain (RDB$FIELDS)"""
    d = driver()
    old = [("A", 0, 8, 0, 4, None, 0, 0, None, "RDB$9", "= 5"), ("B", 0, 12, 0, 4, None, None, None, None, "D_DATUM", None)]

    def rows(sql, params=()):
        if "RDB$NULL_FLAG" in sql:
            raise Exception("Column unknown RDB$NULL_FLAG")
        if "RDB$PROCEDURE_PARAMETERS" in sql:
            return old
        return [("WIN1250",)] if "RDB$DATABASE" in sql else []
    d._rows = d.query = rows
    p = {x["name"]: x for x in d.proc_params("P")}
    assert p["A"]["default"] == "5" and p["B"]["default"] is None and p["B"]["type"] == "D_DATUM"
