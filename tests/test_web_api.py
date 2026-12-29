"""Tests of the web server API (no browser needed).  Run: python tests/test_web_api.py"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datakrator.core import config  # noqa: E402

TMP = tempfile.mkdtemp()
config.CONFIG_DIR = TMP
config.CONN_FILE = os.path.join(TMP, "connections.json")
config.SETTINGS_FILE = os.path.join(TMP, "settings.json")

from datakrator.web.server import App, ThreadingHTTPServer, make_handler  # noqa: E402


def check(c, msg):
    assert c, msg
    print("OK", msg)


def main():
    db = os.path.join(TMP, "t.db")
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY, ime TEXT, cena REAL, datum DATE);"
                    "CREATE VIEW v AS SELECT ime FROM t;")
    c.executemany("INSERT INTO t VALUES (?,?,?,?)", [(i, f"x{i}", i * 1.5, "2025-01-%02d" % (i % 28 + 1)) for i in range(1, 2501)])
    c.commit()
    c.close()

    app = App()
    info = app.api_save_connection({"cfg": {"name": "T", "driver": "sqlite", "params": {"database": db}}})
    cid = info["id"]
    check(any(x["id"] == cid for x in app.api_connections({})), "shranjena povezava")
    check(app.api_connect({"id": cid})["connected"], "povezava")
    folders = app.api_tree({"conn": cid, "node": {"kind": "conn"}})
    check([f["otype"] for f in folders][:2] == ["table", "view"], "drevo: mape")
    objs = app.api_tree({"conn": cid, "node": folders[0]})
    check(objs[0]["label"] == "t", "drevo: tabele")
    cols = app.api_tree({"conn": cid, "node": objs[0]})
    check([x["label"] for x in cols] == ["id", "ime", "cena", "datum"], "drevo: stolpci")

    r = app.api_open({"conn": cid, "obj": objs[0]["obj"], "limit": 1000})
    check(len(r["rows"]) == 1000 and r["more"] and r["rid"] and r["kinds"][2] == "number", "odpri tabelo (stran)")
    more = app.api_fetch({"conn": cid, "rid": r["rid"], "n": None})
    check(len(more["rows"]) == 1500 and not more["more"], "naloži vse")
    r = app.api_open({"conn": cid, "obj": objs[0]["obj"], "where": "cena > 3000"})
    check(len(r["rows"]) == 500, "strežniški WHERE")

    sql = "SELECT 1 AS a;\nSELECT ime, cena FROM t WHERE id < 4;\nUPDATE t SET ime = 'y' WHERE id = 1;"
    q = app.api_query({"conn": cid, "sql": sql, "mode": "all"})
    st = q["statements"]
    check(len(st) == 3 and st[1]["results"][0]["columns"] == ["ime", "cena"] and "1" in st[2]["results"][0]["message"],
          "skripta z več stavki")
    q = app.api_query({"conn": cid, "sql": sql, "mode": "current", "pos": sql.index("ime")})
    check(len(q["statements"]) == 1 and q["statements"][0]["start"] == sql.index("SELECT ime"), "stavek pod kazalcem")
    q = app.api_query({"conn": cid, "sql": "SELECT * FROM nic", "mode": "current", "pos": 0})
    check("error" in q["statements"][0], "napaka v poizvedbi")

    psql = "SELECT ime FROM t WHERE id = :id OR ime = :Ime; -- :ne\nSELECT ':niz', :id AS x"
    qp = app.api_query_params({"conn": cid, "sql": psql, "mode": "all"})
    check([n.lower() for n in qp["names"]] == ["id", "ime"], "parametri :ime v poizvedbi")
    tp = app.api_query_params({"conn": cid, "mode": "all", "sql":
        "SELECT * FROM t x WHERE x.id >= :a AND cena < :b AND :c <= x.datum AND ime LIKE :d AND id IN (:e, :f) LIMIT :g"})["types"]
    check({k: v["type"] for k, v in tp.items()} == {"A": "int", "B": "dec", "C": "date", "D": "text", "E": "int", "F": "int", "G": "int"}
          and tp["A"]["source"] == "t.id", f"tip parametra iz stolpca {tp}")
    q = app.api_query({"conn": cid, "sql": psql, "mode": "all", "params": {"id": 2, "Ime": "zzz"}})
    st = q["statements"]
    check(len(st[0]["results"][0]["rows"]) == 1 and st[1]["results"][0]["rows"][0] == [":niz", 2], "zagon s parametri")
    q = app.api_query({"conn": cid, "sql": "SELECT :manjka", "mode": "all", "params": {}})
    check("manjka" in q["statements"][0].get("error", ""), "manjkajoči parameter javi napako")
    try:
        app.api_routine_columns({"conn": cid, "obj": {"name": "x", "type": "procedure"}})
        check(False, "routine_columns na SQLite")
    except Exception as e:
        check("cannot be used as a table" in str(e), "routine_columns na SQLite vrne razumljivo napako")

    text = "SELECT x. FROM t x"
    comp = app.api_complete({"conn": cid, "text": text, "pos": text.index(".") + 1})
    check({"id", "ime"} <= {i["text"] for i in comp["items"]}, "dopolnjevanje po aliasu")

    src = app.api_source({"conn": cid, "obj": {"name": "v", "type": "view"}})
    check("CREATE VIEW" in src["source"] and src["editable"], "izvorna koda pogleda")
    app.api_apply({"conn": cid, "obj": {"name": "v", "type": "view"}, "source": "CREATE VIEW v AS SELECT ime, cena FROM t"})
    check(len(app.api_tree({"conn": cid, "node": {"kind": "object", "obj": {"name": "v", "type": "view"}}})) == 2, "uveljavi pogled")
    g = app.api_generate({"conn": cid, "obj": objs[0]["obj"], "kind": "INSERT"})
    check(g["sql"].startswith("INSERT INTO t"), "generiraj INSERT")
    app.api_drop({"conn": cid, "obj": {"name": "v", "type": "view"}})
    check(not app.api_tree({"conn": cid, "node": folders[1]}), "izbriši pogled")
    q = app.api_query({"conn": cid, "sql": "CREATE TABLE n (a INT)", "mode": "all"})
    check(q["ddl"], "DDL zaznan")

    # ---- editing with pending changes applied in one transaction
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE kupci (id INTEGER PRIMARY KEY, ime TEXT); INSERT INTO kupci VALUES (1,'Ana'),(2,'Bojan');"
                    "CREATE TABLE nar (id INTEGER PRIMARY KEY, kupec_id INTEGER REFERENCES kupci(id), znesek NUMERIC(10,2));"
                    "INSERT INTO nar VALUES (1,1,10.5),(2,1,20),(3,2,7);")
    c.commit(); c.close()
    s = app.sessions[cid]
    s.meta.clear()
    nar = {"name": "nar", "type": "table"}
    r = app.api_open({"conn": cid, "obj": nar})
    fkm = {m["name"]: m["fk"] for m in r["col_meta"]}
    check(fkm["kupec_id"]["table"] == "kupci" and fkm["kupec_id"]["column"] == "id" and r["pk"] == ["id"] and r["editable"],
          "metapodatki: tuji ključ, PK, urejanje")
    r = app.api_open({"conn": cid, "obj": nar, "match": {"kupec_id": 1}})
    check(len(r["rows"]) == 2, "filter master–detail (match)")
    changes = [{"op": "update", "orig": {"id": 1, "kupec_id": 1, "znesek": 10.5}, "values": {"znesek": "11,25"}},
               {"op": "insert", "values": {"id": 4, "kupec_id": 2, "znesek": 3}},
               {"op": "delete", "orig": {"id": 3, "kupec_id": 2, "znesek": 7}}]
    sq = app.api_edits_sql({"conn": cid, "obj": nar, "changes": changes})
    check(len(sq["statements"]) == 3 and sq["statements"][0].startswith("UPDATE"), "predogled SQL sprememb")
    app.api_apply_edits({"conn": cid, "obj": nar, "changes": changes})
    rows = sqlite3.connect(db).execute("SELECT * FROM nar ORDER BY id").fetchall()
    check(rows == [(1, 1, 11.25), (2, 1, 20), (4, 2, 3)], f"Commit sprememb {rows}")
    bad = [{"op": "update", "orig": {"id": 2}, "values": {"znesek": 1}}, {"op": "delete", "orig": {"id": 99}}]
    try:
        app.api_apply_edits({"conn": cid, "obj": nar, "changes": bad})
        ok = False
    except Exception as e:
        ok = "was not found" in str(e)
    rows2 = sqlite3.connect(db).execute("SELECT znesek FROM nar WHERE id = 2").fetchone()
    check(ok and rows2 == (20,), "neuspešen Commit se v celoti razveljavi")
    refs = app.api_referencing({"conn": cid, "obj": {"name": "kupci", "type": "table"}})["referencing"]
    check(refs and refs[0]["table"] == "nar" and refs[0]["columns"] == ["kupec_id"], "obratni tuji ključi (detail)")
    st = app.api_structure({"conn": cid, "obj": nar})
    check([c["name"] for c in st["columns"]] == ["id", "kupec_id", "znesek"] and st["fks"], "struktura tabele")
    sql = app.api_structure_sql({"conn": cid, "obj": nar, "changes": {
        "columns": [{"op": "add", "new": {"name": "opomba", "type": "TEXT", "nullable": True}}],
        "add_indexes": [{"name": "ix_nar_kupec", "columns": ["kupec_id"], "unique": False}], "rename": "narocila2"}})
    check(len(sql["statements"]) == 3 and "RENAME TO" in sql["statements"][-1], "ALTER skripta strukture")
    q = app.api_query({"conn": cid, "sql": ";\n".join(sql["statements"]), "mode": "all"})
    check(not any("error" in x for x in q["statements"]), "izvedba spremembe strukture")
    try:
        app.api_structure_sql({"conn": cid, "obj": {"name": "narocila2", "type": "table"}, "changes": {"drop_fks": ["x"]}})
        ok = False
    except Exception as e:
        ok = "SQLite" in str(e)
    check(ok, "nepodprta sprememba vrne razlago")
    st2 = app.api_structure({"conn": cid, "obj": {"name": "narocila2", "type": "table"}})
    check(st2["type_catalog"] and any(t["name"] == "INTEGER" for t in st2["type_catalog"]) and "script" in sql, "type catalog + script")
    try:
        app.api_structure_sql({"conn": cid, "obj": {"name": "narocila2", "type": "table"}, "changes": {"order": [{"name": n, "type": "TEXT"} for n in ["kupec_id", "id", "znesek", "opomba"]]}})
        ok = False
    except Exception as e:
        ok = "order" in str(e).lower() or "SQLite" in str(e)
    check(ok, "column reorder unsupported on SQLite is explained")
    trg = "CREATE TRIGGER trg_n AFTER INSERT ON narocila2 BEGIN SELECT 1; END"
    tq = app.api_structure_sql({"conn": cid, "obj": {"name": "narocila2", "type": "table"}, "changes": {"triggers": [{"source": trg}]}})
    q = app.api_query({"conn": cid, "sql": tq["script"], "mode": "all"})
    check(not any("error" in x for x in q["statements"]), "add trigger via structure")
    st3 = app.api_structure({"conn": cid, "obj": {"name": "narocila2", "type": "table"}})
    check([t["name"] for t in st3["triggers"]] == ["trg_n"], "trigger listed in structure")
    dq = app.api_structure_sql({"conn": cid, "obj": {"name": "narocila2", "type": "table"}, "changes": {
        "drop_triggers": [{"name": "trg_n", "type": "trigger"}], "drop_indexes": ["ix_nar_kupec"],
        "add_indexes": [{"name": "ix_nar_kupec", "columns": ["kupec_id", "znesek"], "unique": True}]}})
    q = app.api_query({"conn": cid, "sql": dq["script"], "mode": "all"})
    st4 = app.api_structure({"conn": cid, "obj": {"name": "narocila2", "type": "table"}})
    ix = [i for i in st4["indexes"] if i["name"] == "ix_nar_kupec"]
    check(not st4["triggers"] and ix and ix[0]["columns"] == ["kupec_id", "znesek"] and ix[0]["unique"], "modify index + drop trigger")
    ct = app.api_create_table_sql({"conn": cid, "name": "nova", "columns": [{"name": "id", "type": "INTEGER", "pk": True, "nullable": False}, {"name": "x", "type": "TEXT"}]})
    check(ct["statements"][0].startswith("CREATE TABLE nova"), "nova tabela – DDL")
    ct2 = app.api_create_table_sql({"conn": cid, "name": "nova2", "columns": [
        {"name": "id", "type": "INTEGER", "pk": True, "nullable": False}, {"name": "kupec_id", "type": "INTEGER"}, {"name": "opis", "type": "TEXT"}],
        "changes": {"add_fks": [{"name": "fk_nova2_kupec", "columns": ["kupec_id"], "ref_table": "kupci", "ref_columns": ["id"], "on_delete": "CASCADE"}],
                    "add_indexes": [{"name": "ix_nova2_opis", "columns": ["opis"], "unique": True}],
                    "triggers": [{"obj": None, "source": "CREATE TRIGGER trg_nova2 AFTER INSERT ON nova2 BEGIN SELECT 1; END"}]}})
    check("FOREIGN KEY" in ct2["statements"][0] and "ON DELETE CASCADE" in ct2["statements"][0] and len(ct2["statements"]) == 3, "new table with FK, index, trigger – DDL")
    q = app.api_query({"conn": cid, "sql": ct2["script"], "mode": "all"})
    check(not any("error" in x for x in q["statements"]), "new table with FK, index, trigger – executed")
    st5 = app.api_structure({"conn": cid, "obj": {"name": "nova2", "type": "table"}})
    check([f["ref_table"] for f in st5["fks"]] == ["kupci"] and [i["name"] for i in st5["indexes"]] == ["ix_nova2_opis"] and [t["name"] for t in st5["triggers"]] == ["trg_nova2"],
          "new table: FK, index and trigger exist")
    sysf = app.api_tree({"conn": cid, "node": {"kind": "conn"}, "system": True})
    check(sysf[-1]["otype"] == "system", "mapa sistemskih tabel")
    sysobj = app.api_tree({"conn": cid, "node": sysf[-1], "system": True})
    check("sqlite_master" in [x["label"] for x in sysobj], "sistemske tabele")
    r = app.api_open({"conn": cid, "obj": sysobj[0]["obj"]})
    check(r["rows"] and r["editable"] is False, "sistemska tabela: prikaz, brez urejanja")

    # ---- HTTP layer: token and host checks
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, False))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    def post(path, body, token=app.token, host=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-DBW-Token": token})
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, None

    check(post("info", {})[0] == 200, "HTTP API z žetonom")
    check(post("info", {}, token="x")[0] == 403, "HTTP API brez žetona zavrnjen")
    check(post("info", {}, host="evil.example")[0] == 403, "tuj Host zavrnjen (DNS rebinding)")
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as res:
        html = res.read().decode()
    check(app.token in html and "{{TOKEN}}" not in html, "index.html z žetonom")
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/static/js/grid.js") as res:
        check(res.headers["Content-Type"].startswith("text/javascript"), "statične datoteke")
    httpd.shutdown()

    app.api_disconnect({"id": cid})
    app.api_delete_connection({"id": cid})
    check(not app.api_connections({}), "izbris povezave")
    print("\nVSI API TESTI USPEŠNI")


if __name__ == "__main__":
    main()
