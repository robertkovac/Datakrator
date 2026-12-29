"""Firebird DDL: COLLATE only where Firebird accepts it (no server needed)."""
import pytest

from datakrator import drivers
from datakrator.core.migrate import replace_column_ref
from datakrator.core.model import Column


@pytest.fixture
def fb():
    return drivers.create("firebird")


def test_alter_type_never_has_collate(fb):
    c = Column("NAZIV", "VARCHAR(40)", charset="UTF8", collation="UNICODE_CI")
    assert fb.alter_type_sql("KUPCI", None, c) == ["ALTER TABLE KUPCI ALTER COLUMN NAZIV TYPE VARCHAR(40) CHARACTER SET UTF8"]
    n = Column("N", "BIGINT", charset="UTF8", collation="UNICODE_CI")
    assert fb.alter_type_sql("KUPCI", None, n) == ["ALTER TABLE KUPCI ALTER COLUMN N TYPE BIGINT"]


def test_alter_column_type_keeps_collation_without_collate(fb):
    old = Column("NAZIV", "VARCHAR(20)", charset="UTF8", collation="UNICODE_CI")
    new = Column("NAZIV", "VARCHAR(40)", charset="UTF8", collation="UNICODE_CI")
    sql = fb.alter_column_sql("KUPCI", None, old, new)
    assert sql and all("COLLATE" not in s for s in sql)
    # a text column that becomes a number: no CHARACTER SET / COLLATE on the number
    sql = fb.alter_column_sql("KUPCI", None, old, Column("NAZIV", "INTEGER", charset="UTF8", collation="UNICODE_CI"))
    assert sql == ["ALTER TABLE KUPCI ALTER COLUMN NAZIV TYPE INTEGER"]


def test_collation_change_is_not_a_plain_alter(fb):
    old = Column("NAZIV", "VARCHAR(20)", charset="UTF8", collation="UNICODE_CI")
    with pytest.raises(NotImplementedError):
        fb.alter_column_sql("KUPCI", None, old, Column("NAZIV", "VARCHAR(20)", charset="UTF8", collation="UNICODE"))


def test_col_def_collate_only_on_text_and_domains(fb):
    assert fb.col_def(Column("A", "VARCHAR(5)", False, "'x'", charset="UTF8", collation="UNICODE_CI")) == \
        "A VARCHAR(5) CHARACTER SET UTF8 DEFAULT 'x' NOT NULL COLLATE UNICODE_CI"
    assert fb.col_def(Column("B", "INTEGER", collation="UNICODE_CI")) == "B INTEGER"
    assert fb.col_def(Column("C", "BLOB SUB_TYPE BINARY", collation="UNICODE_CI")) == "C BLOB SUB_TYPE BINARY"
    assert fb.col_def(Column("D", "BLOB SUB_TYPE TEXT", collation="UNICODE_CI")).endswith("COLLATE UNICODE_CI")
    assert fb.col_def(Column("E", "D_NAZIV", collation="UNICODE_CI")) == "E D_NAZIV COLLATE UNICODE_CI"


def test_replace_column_ref_whole_identifiers():
    assert replace_column_ref("TRIM(S) NOT SIMILAR TO '[S]+' OR X.S = 'S' OR S > 1", "S", "NEW.S") == \
        "TRIM(NEW.S) NOT SIMILAR TO '[S]+' OR X.S = 'S' OR NEW.S > 1"
