import pytest
"""DDL generation of the Firebird driver (no server needed): character set, collation, description,
UNIQUE / CHECK constraints, computed columns, expression check."""
from datakrator.core.model import Column
from datakrator.drivers.firebird import FirebirdDriver

d = FirebirdDriver()


def test_column_charset_collation_comment():
    old = Column("NAZIV", "VARCHAR(50)", True, None, charset="UTF8")
    new = Column("NAZIV", "VARCHAR(80)", False, "'x'", charset="WIN1250", comment="Naziv")
    assert d.alter_column_sql("KUPCI", None, old, new) == [
        "ALTER TABLE KUPCI ALTER COLUMN NAZIV TYPE VARCHAR(80) CHARACTER SET WIN1250",
        "ALTER TABLE KUPCI ALTER COLUMN NAZIV SET NOT NULL",
        "ALTER TABLE KUPCI ALTER COLUMN NAZIV SET DEFAULT 'x'",
        "COMMENT ON COLUMN KUPCI.NAZIV IS 'Naziv'"]


def test_only_collation_changes():
    old = Column("NAZIV", "VARCHAR(50)", True, None, charset="UTF8")
    new = Column("NAZIV", "VARCHAR(50)", True, None, charset="UTF8", collation="UNICODE_CI")
    # ALTER COLUMN … TYPE does not accept COLLATE – the structure editor replaces the column (core.migrate)
    with pytest.raises(NotImplementedError):
        d.alter_column_sql("KUPCI", None, old, new)


def test_comment_removed():
    old = Column("ID", "INTEGER", comment="x")
    assert d.alter_column_sql("T", None, old, Column("ID", "INTEGER")) == ["COMMENT ON COLUMN T.ID IS NULL"]


def test_no_charset_for_numbers():
    assert d.col_def(Column("N", "INTEGER", charset="UTF8")) == "N INTEGER"


def test_create_table_with_constraints():
    cols = [Column("ID", "INTEGER", False, pk=True), Column("NAZIV", "VARCHAR(80)", charset="UTF8", collation="UNICODE_CI", comment="Name")]
    st = d.create_table_sql("T", None, cols, None, [{"name": "UQ_T", "columns": ["NAZIV"]}], [{"name": "CK_T", "expr": "ID > 0"}])
    assert st[0] == ("CREATE TABLE T (\n  ID INTEGER NOT NULL,\n  NAZIV VARCHAR(80) CHARACTER SET UTF8 COLLATE UNICODE_CI,\n"
                     "  CONSTRAINT PK_T PRIMARY KEY (ID),\n  CONSTRAINT UQ_T UNIQUE (NAZIV),\n  CONSTRAINT CK_T CHECK (ID > 0)\n)")
    assert st[1] == "COMMENT ON COLUMN T.NAZIV IS 'Name'"


def test_change_constraints():
    st = d.structure_sql("T", None, {"drop_constraints": ["CK_T", "UQ_T"], "add_uniques": [{"name": "UQ_T", "columns": ["A", "B"]}],
                                     "add_checks": [{"name": "CK_T", "expr": "(A > 1)"}]})
    assert st == ["ALTER TABLE T DROP CONSTRAINT CK_T", "ALTER TABLE T DROP CONSTRAINT UQ_T",
                  "ALTER TABLE T ADD CONSTRAINT UQ_T UNIQUE (A, B)", "ALTER TABLE T ADD CONSTRAINT CK_T CHECK (A > 1)"]


def test_check_expression_sql():
    sql = d.check_expression_sql([Column("CENA", "NUMERIC(10,2)"), Column("KOL", "INTEGER")], "CENA * KOL")
    assert sql == ("SELECT (CENA * KOL) AS chk_ FROM (SELECT CAST(NULL AS NUMERIC(10,2)) AS CENA, CAST(NULL AS INTEGER) AS KOL "
                   "FROM RDB$DATABASE) x_ WHERE 1 = 0")


def test_context_defaults():
    assert "CURRENT_TIMESTAMP" in d.context_defaults["timestamp"] and "'TODAY'" in d.context_defaults["date"]
    assert "CURRENT_CONNECTION" in d.context_defaults["integer"]


def test_fk_lookup_casts_like_parameters():
    """Firebird types a LIKE parameter like the compared column – a CHAR(1) column caused 'string right truncation'"""
    import threading
    from datakrator.core.model import ResultSet
    import datakrator.web.server as S
    seen = {}

    class FakeFB(FirebirdDriver):
        def get_columns(self, t, s=None):
            return [Column("ID", "INTEGER", False, pk=True), Column("SPOL", "CHAR(1)"), Column("PRIIMEK", "VARCHAR(40)")]

        def execute(self, sql, params=None, max_rows=500):
            seen["sql"], seen["params"] = sql, params
            return [ResultSet(["ID", "PRIIMEK"], [])]

    class Sess:
        driver, lock = FakeFB(), threading.RLock()

    app = S.App.__new__(S.App)
    app.sess = lambda cid: Sess()
    app.api_fk_lookup({"conn": "x", "table": "T", "column": "ID", "q": "21006"})
    select_list = seen["sql"].split(" FROM ")[0]
    # every column is searched (also SPOL), every LIKE parameter is cast; the short flag column is not in the short list
    assert "SPOL" not in select_list and seen["sql"].count("LIKE CAST(? AS VARCHAR(255))") == 3
    app.api_fk_lookup({"conn": "x", "table": "T", "column": "ID", "q": "", "all": True})
    assert seen["sql"].startswith("SELECT ID, SPOL, PRIIMEK FROM T")
