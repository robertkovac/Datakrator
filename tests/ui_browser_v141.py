# Browser UI test v1.42 – cross-database connection: the connection dialog (Cross-database, databases with aliases),
# the navigator (a schema per alias), a query over Firebird + PostgreSQL + MariaDB + SQLite in the SQL editor (the
# statements sent to the databases in Messages), the design view of such a query (the alias of the database on every
# table, what each database filters, row estimates), a design made by hand (tables of two databases, a join drawn
# between them, a suggested join accepted with a click, a warning for a join of different kinds of types) and its SQL,
# the rows of a query into a new table of another database (Into table…), conditions/ORDER BY/LIMIT sent to a database.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home), the local Firebird 3, PostgreSQL and MariaDB servers.
import json
import os
import re
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_xdb import make_data, SQLITE  # noqa: E402

errors = []
A = ".tab-page.active"
M = ".conn-dlg-m"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


make_data()
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    made = []
    for name, drv, params in [("V141 Firebird", "firebird", {"host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}),
                              ("V141 Postgres", "postgres", {"host": "localhost", "database": "dbw", "user": "postgres", "password": "postgres"}),
                              ("V141 MariaDB", "mysql", {"host": "localhost", "database": "dbw", "user": "dbw", "password": "dbw"}),
                              ("V141 SQLite", "sqlite", {"database": SQLITE})]:
        made.append(api("connections/save", {"cfg": {"name": name, "driver": drv, "save_password": True, "params": params}})["id"])
    try:
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree")
        page.wait_for_timeout(500)
        # ---- 1. the connection dialog: Cross-database with four databases
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+N")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type:has(b:text-is('Cross-database'))")
        page.wait_for_selector(f"{M} .xdb-members")
        ok(page.locator(f"{M} .xdb-row").count() == 2, "1. two empty rows for the databases")
        page.click(f"{M} .xdb-foot button")
        page.click(f"{M} .xdb-foot button")
        rows = page.locator(f"{M} .xdb-row")
        for i, name in enumerate(["V141 Firebird", "V141 Postgres", "V141 MariaDB", "V141 SQLite"]):
            sel = rows.nth(i).locator("select")
            sel.select_option(label=[o for o in sel.locator("option").all_inner_texts() if o.startswith(name)][0])
        aliases = [rows.nth(i).locator("input").input_value() for i in range(4)]
        ok(aliases == ["fb", "pg", "my", "sq"], f"1. aliases suggested by the type of the database: {aliases}")
        page.fill(f"{M} .cd-name", "V141 Cross")
        shot(page, "v141_dialog")
        page.click(f"{M} .modal-foot button:text-is('Save and connect')")
        page.wait_for_selector("#tree .tnode:has-text('fb – V141 Firebird')", timeout=20000)
        ok(page.locator("#tree .tnode:has-text('V141 Cross') .tdrv:text-is('cross-db'), #tree .trow:has-text('V141 Cross') :text-is('cross-db')").count() >= 1,
           "1. the navigator: the connection with an alias per database")
        # ---- 2. a query over the four databases
        page.locator("#tree .trow:has-text('V141 Cross')").first.click()
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        sql = ("SELECT a.NAZIV, s.ime, k.naziv AS kupec, SUM(p.kolicina) AS kol\nFROM fb.XA_ARTIKLI a\nJOIN pg.xa_prodaja p ON p.artikel_id = a.ID\n"
               "JOIN my.xa_skupine s ON s.id = a.SKUPINA\nJOIN sq.kupci k ON k.id = p.kupec_id\nWHERE a.SKUPINA = 2 AND p.datum >= '2026-06-01'\n"
               "GROUP BY a.NAZIV, s.ime, k.naziv\nORDER BY 4 DESC, 1, 3")
        page.locator(f"{A} .sqled textarea").fill(sql)
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
        ok(page.locator(f"{A} .vs-bottom .grid-rows .row").count() > 5, "2. the query over Firebird, PostgreSQL, MariaDB and SQLite returns rows")
        first = page.locator(f"{A} .vs-bottom .grid-rows .row").first.inner_text()
        ok("Skupina 2" in first, f"2. joined values from the databases: {first!r}")
        page.locator(f"{A} .vs-bottom .rtab:has-text('Messages'), {A} .vs-bottom :text-is('Messages')").first.click()
        msgs = page.locator(f"{A} .vs-bottom").inner_text()
        ok("Read from the databases" in msgs and "XA_ARTIKLI WHERE" in msgs, "2. Messages: the statements sent to the databases")
        shot(page, "v141_query")
        # ---- 3. the design view of the query
        page.click(f"{A} button[data-mode=design]")
        page.wait_for_selector(f"{A} .qd-table[data-id] .qd-dbalias")
        ok(page.locator(f"{A} .qd-table[data-id]").count() == 4, "3. four tables in the design")
        ok(sorted(page.locator(f"{A} .qd-dbalias").all_inner_texts()) == ["fb", "my", "pg", "sq"], "3. every table shows the alias of its database")
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .qd-push-e')].length >= 3", timeout=10000)
        push_a = page.locator(f"{A} .qd-table:has(.qd-tname:text-is('XA_ARTIKLI')) .qd-push").inner_text()
        ok("in the database" in push_a and "null" not in push_a, f"3. the condition of XA_ARTIKLI is sent to Firebird: {push_a!r}")
        push_p = page.locator(f"{A} .qd-table:has(.qd-tname:text-is('xa_prodaja')) .qd-push").inner_text()
        ok("1000 rows" in push_p or "1 k rows" in push_p, f"3. row estimate from the statistics of PostgreSQL: {push_p!r}")
        shot(page, "v141_design")
        # ---- 4. a design by hand: two databases, a join drawn between them
        page.click(f"{A} .qd-toolbar button:has-text('Clear')")
        page.select_option(f"{A} .qd-alias-pick", "fb")
        page.wait_for_selector(f"{A} .qd-obj:has-text('XA_ARTIKLI')")
        ok(page.locator(f"{A} .qd-obj .qd-objalias").all_inner_texts() and all(x == "fb" for x in page.locator(f"{A} .qd-obj .qd-objalias").all_inner_texts()),
           "4. the list shows the tables of the chosen database")
        page.locator(f"{A} .qd-obj:has-text('XA_ARTIKLI')").dblclick()
        page.select_option(f"{A} .qd-alias-pick", "my")
        page.wait_for_selector(f"{A} .qd-obj:has-text('xa_skupine')")
        page.locator(f"{A} .qd-obj:has-text('xa_skupine')").dblclick()
        page.wait_for_selector(f"{A} .qd-table:has(.qd-tname:text-is('xa_skupine')) .qd-col[data-col='ime']")

        def drag(src, dst):
            sb, db = page.locator(src).bounding_box(), page.locator(dst).bounding_box()
            page.mouse.move(sb["x"] + 30, sb["y"] + sb["height"] / 2)
            page.mouse.down()
            page.mouse.move(sb["x"] + 60, sb["y"] + sb["height"] / 2 + 5, steps=4)
            page.mouse.move(db["x"] + 40, db["y"] + db["height"] / 2, steps=8)
            page.mouse.up()
        ta = f"{A} .qd-table:has(.qd-tname:text-is('XA_ARTIKLI'))"
        ts = f"{A} .qd-table:has(.qd-tname:text-is('xa_skupine'))"
        page.wait_for_selector(f"{A} .qd-suggest")
        title = page.locator(f"{A} .qd-suggest title").first.text_content()
        ok("XA_ARTIKLI.SKUPINA = xa_skupine.id" in title or "xa_skupine.id = XA_ARTIKLI.SKUPINA" in title, f"4. a join between the databases is suggested: {title!r}")
        shot(page, "v141_suggest")
        page.locator(f"{A} .qd-suggest .pl").first.click(force=True)
        page.wait_for_selector(f"{A} .qd-join")
        ok(page.locator(f"{A} .qd-suggest").count() == 0 and page.locator(f"{A} .qd-join").count() == 1, "4. a click on the suggestion makes the join")
        drag(f"{ta} .qd-col[data-col='KODA']", f"{ts} .qd-col[data-col='id']")
        page.wait_for_selector(".toast:has-text('different kinds')")
        ok(True, "4. a join of char(6) with an integer across databases: a warning")
        page.locator(f"{ta} .qd-col[data-col='NAZIV']").dblclick()
        page.locator(f"{ts} .qd-col[data-col='ime']").dblclick()
        page.click(f"{A} button[data-mode=sql]")
        txt = page.locator(f"{A} .sqled textarea").input_value()
        ok("FROM fb.XA_ARTIKLI" in txt and "JOIN my.xa_skupine" in txt and "XA_ARTIKLI.SKUPINA" in txt.replace('"', ''), f"4. the SQL of the design: {txt!r}")
        # ---- 5. the rows of a query into a new table of PostgreSQL
        page.locator(f"{A} .sqled textarea").fill("SELECT a.ID, a.NAZIV, s.ime FROM fb.XA_ARTIKLI a JOIN my.xa_skupine s ON s.id = a.SKUPINA WHERE a.ID <= 7")
        page.click(f"{A} .xdb-into")
        page.wait_for_selector(".it-dlg")
        page.select_option(".it-dlg select >> nth=0", "pg")
        page.fill(".it-dlg .it-name", "xa_v141")
        ok(page.locator(".it-sql").inner_text().startswith("CREATE TABLE pg.xa_v141 AS\nSELECT a.ID"), "5. the statement that will run is shown")
        page.click(".modal-foot button:has-text('Run')")
        page.wait_for_selector(".toast:has-text('Created the table pg.xa_v141')", timeout=15000)
        import psycopg2
        pgc = psycopg2.connect(host="localhost", dbname="dbw", user="postgres", password="postgres")
        cur = pgc.cursor(); cur.execute("SELECT COUNT(*), MIN(nazIv) FROM xa_v141"); got = cur.fetchone()
        ok(got == (7, "Artikel 1"), f"5. the new table of PostgreSQL has the rows: {got}")
        # ---- 6. conditions, ORDER BY and LIMIT are sent to the database
        page.locator(f"{A} .sqled textarea").fill("SELECT a.ID, a.CENA FROM fb.XA_ARTIKLI a WHERE a.ID IN (5, 6, 7, 8) ORDER BY a.CENA DESC LIMIT 2")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
        page.locator(f"{A} .vs-bottom :text-is('Messages')").first.click()
        msgs = page.locator(f"{A} .vs-bottom").inner_text()
        ok("ID IN (?, ?, ?, ?) ORDER BY CENA DESC NULLS LAST OFFSET 0 ROWS FETCH NEXT 2 ROWS ONLY" in msgs, "6. IN, ORDER BY and LIMIT in the statement sent to Firebird")
        cur.execute("DROP TABLE IF EXISTS xa_v141"); pgc.commit(); pgc.close()
        ok(not errors, f"no page errors {errors}")
        print("ALL OK")
    finally:
        for c in api("connections", {}):
            if c["name"].startswith("V141"):
                api("connections/delete", {"id": c["id"]})
        b.close()
