# Browser UI test v1.30 – Tools menu: data pump, data compare (+ synchronisation), schema compare (+ script), search.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and local Firebird (dbw.fdb, dbw2.fdb) and PostgreSQL (dbw2)
# test servers – skipped without them.
import json
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_tools as TT  # noqa: E402
from datakrator.core import datapump, dbtools as T  # noqa: E402

try:
    FB, FB2, PG2 = (T.open_copy(*TT.SERVERS[k]) for k in ("fb", "fb2", "pg2"))
except Exception as e:      # noqa: BLE001
    print("SKIPPED – test servers not reachable:", e)
    print("VSI TESTI v1.30 USPEŠNI")
    sys.exit(0)
TT.make_source(FB)
TT.drop_all(PG2)
TT.drop_all(FB2)
datapump.run(T.Progress("t"), FB, FB2, {"tables": [{"source": n} for n in TT.names(FB)]})
TT.run_sql(FB2, "ALTER TABLE TT_EMP ADD EXTRA INTEGER", "ALTER TABLE TT_EMP ALTER COLUMN NAME TYPE VARCHAR(90)", quiet=False)

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 950})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree")
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    ids = []

    def tool(name):
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_selector(".ctx-menu")
        page.wait_for_timeout(150)
        page.click(f".ctx-menu .lbl:text-is('{name}…')")
        page.wait_for_selector(f"{P} .tool-dbs")

    def pick(side, name):
        page.locator(f"{P} .tool-dbcol").nth(side).locator(f".tool-db:has-text('{name}')").first.click()
        page.wait_for_function("(n) => [...document.querySelectorAll('.tab-page.active .tool-page:not([hidden]) .tool-db.on')].length >= n", arg=side + 1)

    def nxt():
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_timeout(300)

    def only_tt():
        page.wait_for_selector(f"{P} .tool-trow")
        page.fill(f"{P} .tool-tbar input", "")
        page.click(f"{P} .tool-tbar button:has-text('None')")
        page.fill(f"{P} .tool-tbar input", "TT_")
        page.click(f"{P} .tool-tbar button:has-text('All')")
        page.wait_for_timeout(100)
    try:
        for name, k in (("T Firebird", "fb"), ("T Firebird 2", "fb2"), ("T Postgres 2", "pg2")):
            cfg, params = TT.SERVERS[k]
            ids.append(api("connections/save", {"cfg": {"name": name, "driver": cfg["driver"], "save_password": True, "autocommit": True, "params": params}})["id"])
        page.reload()
        page.wait_for_selector("#tree .trow")

        # ---- 1. menu and start page
        ok(page.locator(".welcome .welcome-tool").count() == 10, "1. start page shows the tools")
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_selector(".ctx-menu")
        items = page.locator(".ctx-menu .lbl").all_inner_texts()
        ok(items[:3] == ["Schema compare…", "Data compare…", "Data pump…"] and "Search in database…" in items, f"1. Tools menu {items}")
        page.keyboard.press("Escape")
        page.mouse.click(900, 600)

        # ---- 2. data pump Firebird → PostgreSQL (new tables)
        tool("Data pump")
        pick(0, "T Firebird")
        pick(1, "T Postgres 2")
        nxt()
        only_tt()
        ok(page.inner_text(f"{P} .tool-tbar .muted").startswith("4 of "), "2. the four test tables chosen")
        ok(page.locator(f"{P} .tool-trow .tool-badge.new").count() == 4, "2. all four are new in the target")
        nxt()
        nxt()
        page.wait_for_selector(f"{P} .tool-review", timeout=30000)
        levels = page.locator(f"{P} .tool-level").all_inner_texts()
        flat = " | ".join(levels)
        ok(flat.index("tt_dept") < flat.index("tt_orders") < flat.index("tt_items") and flat.index("tt_emp") < flat.index("tt_orders"),
           "2. order of filling: parents first")
        ok("created after the data" in flat, "2. foreign keys in a cycle: created after the data")
        shot(page, "v130_pump_order")
        page.click(f"{A} .tool-foot button:has-text('Start copying')")
        try:
            page.wait_for_selector(f"{P} .tool-report", timeout=60000)
        except Exception:
            shot(page, "v130_dbg"); print(page.inner_text(f"{P}")[:1500]); raise
        ok("1,103" in page.inner_text(f"{P} .tool-chips"), "2. 1,103 rows inserted")
        ok(page.locator(f"{P} .tool-rrow.ok").count() == 4, "2. every table ok")
        shot(page, "v130_pump_report")
        ok(TT.counts(PG2, TT.EXPECT) == TT.EXPECT, "2. rows in PostgreSQL")
        ok(len(PG2.get_foreign_keys("tt_emp")) == 2 and len(PG2.get_foreign_keys("tt_dept")) == 1, "2. foreign keys created after the data")
        PG2.commit()

        # ---- 3. data compare + synchronisation
        TT.run_sql(PG2, "UPDATE tt_emp SET name = 'spremenjeno' WHERE id IN (5, 6)", "DELETE FROM tt_items WHERE order_id = 3", quiet=False)
        tool("Data compare")
        pick(0, "T Firebird")
        pick(1, "T Postgres 2")
        nxt()
        only_tt()
        nxt()
        nxt()
        page.wait_for_selector(f"{P} .tool-results", timeout=60000)
        chips = page.inner_text(f"{P} .tool-results > .tool-chips")
        ok("2\ndifferent rows" in chips and "3\nonly in source" in chips, f"3. differences found: {chips!r}")
        page.click(f"{P} .tool-mrow:has-text('TT_EMP')")
        ok(page.locator(f"{P} .tool-grid tr.different").count() == 2 and page.locator(f"{P} .tool-grid td.d").count() == 2,
           "3. the two different rows with the changed cell")
        shot(page, "v130_datacmp")
        page.click(f"{P} .tool-sync button:has-text('Synchronise now')")
        page.click(".modal-foot button:has-text('Synchronise')")
        page.wait_for_selector(f"{P} .tool-sync .tool-line.ok", timeout=30000)
        ok("3 inserted, 2 updated, 0 deleted" in page.inner_text(f"{P} .tool-sync"), "3. synchronised")
        page.click(f"{P} .tool-sync button:has-text('Compare again')")
        page.wait_for_selector(f"{P} .tool-results", timeout=60000)
        ok("4\nidentical tables" in page.inner_text(f"{P} .tool-results > .tool-chips"), "3. identical after the synchronisation")

        # ---- 4. schema compare Firebird → Firebird 2, script in the SQL editor
        tool("Schema compare")
        pick(0, "T Firebird")
        pick(1, "T Firebird 2")
        nxt()
        page.click(f"{P} button:has-text('Only tables')")
        nxt()
        nxt()
        page.wait_for_selector(f"{P} .tool-results", timeout=60000)
        page.click(f"{P} .tool-mrow:has-text('TT_EMP')")
        det = page.inner_text(f"{P} .tool-detail")
        ok("EXTRA" in det and "VARCHAR(60) ↔ VARCHAR(90)" in det, "4. differences of TT_EMP")
        ok(page.locator(f"{P} .tool-dl.mod, {P} .tool-dl.add").count() >= 2, "4. side by side DDL with marked lines")
        shot(page, "v130_schema")
        page.click(f"{P} button:has-text('Open the synchronisation script')")
        page.wait_for_selector(f"{A} .sqled textarea")
        sql = page.input_value(f"{A} .sqled textarea")
        ok("TT_EMP" in sql and "Step" in sql, "4. the script (with the process for the shorter column) is in a new SQL editor")

        # ---- 5. search
        tool("Search in database")
        pick(0, "T Firebird")
        nxt()
        page.locator(f"{P} .tool-field input").first.fill("zaposleni 12")
        nxt()
        only_tt()
        nxt()
        page.wait_for_selector(f"{P} .tool-results", timeout=60000)
        ok("11\nrows" in page.inner_text(f"{P} .tool-results > .tool-chips") and page.locator(f"{P} .tool-grid mark").count() == 11,
           "5. 11 rows found and marked")
        shot(page, "v130_search")
    finally:
        for i in ids:
            try:
                api("disconnect", {"id": i})
            except Exception:      # noqa: BLE001
                pass
            api("connections/delete", {"id": i})
        for d in (FB, FB2, PG2):
            T._try(lambda: TT.drop_all(d), None)
            T.close_quietly(d)
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.30 USPEŠNI")
