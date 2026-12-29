from datakrator.core.sqlparams import bind_named, find_params, param_names
import pytest


def test_names_skip_strings_comments_casts():
    sql = "select ':a', \":b\", [x:c] from t -- :d\n/* :e */ where x = :id and y::int = :Id and z := 1 and w = :name_2"
    assert [n.lower() for n in param_names(sql)] == ["id", "name_2"]


def test_bind():
    sql, vals = bind_named("select * from t where a = :a and b = :B and c = :a", {"A": 1, "b": "x"})
    assert sql == "select * from t where a = ? and b = ? and c = ?"
    assert vals == [1, "x", 1]


def test_missing():
    with pytest.raises(KeyError):
        bind_named("select :x", {})


def test_positions():
    s = "x = :abc"
    (n, a, b), = find_params(s)
    assert s[a:b] == ":abc" and n == "abc"


def test_targets():
    from datakrator.core.sqlparams import param_targets, statement_tables, ui_type
    t = param_targets("select * from kupci k join narocila n on n.kupec_id = k.id where k.id >= :a and k.naziv not like :b "
                      "and n.datum between :c and :d and :e < n.kolicina and k.mesto in (:f, :g) and n.x = cast(:h as numeric(10,2)) rows :i")
    assert t["A"] == [("col", "k", "id")] and ("text",) in t["B"] and t["D"] == [("col", "n", "datum")]
    assert t["E"] == [("col", "n", "kolicina")] and t["G"] == [("col", "k", "mesto")]
    assert t["H"] == [("type", "numeric(10, 2)")] and t["I"] == [("type", "INTEGER")]
    assert statement_tables("select * from a x, P(:q) z join s.b as y on 1=1") == [("a", "x"), ("P", "z"), ("b", "y")]
    assert param_targets("insert into t (a, b) values (:x, :y)")["Y"] == [("insert", "t", "b")]
    assert param_targets("select * from P(:x, 1, :y) p")["Y"] == [("routine", "P", 2)]
    assert [ui_type(x) for x in ["INTEGER", "NUMERIC(10,2)", "NUMERIC(10)", "VARCHAR(9)", "DATE", "TIMESTAMP", "BOOLEAN"]] == \
        ["int", "dec", "int", "text", "date", "ts", "bool"]
