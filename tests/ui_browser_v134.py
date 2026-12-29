# Browser UI test v1.34 – structure change: a new foreign key on a table with rows that have no match (the choice
# delete / set NULL / stop in the process dialog; with no such rows the question whether to check in the script);
# the type of a foreign-key column can not be changed (said at once); Search in database: the log lists the tables
# (also in Results) and Cancel stops a long search at once, with nothing left spinning.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import re
import sqlite3
import time
import urllib.request

from playwright.sync_api import sync_playwright

DB = "/tmp/dbwtest/v134.db"
if os.path.exists(DB):
    os.remove(DB)
c = sqlite3.connect(DB)
c.executescript("""
CREATE TABLE p (id INTEGER PRIMARY KEY, name VARCHAR(20));
CREATE TABLE c (id INTEGER PRIMARY KEY, pid INTEGER, note VARCHAR(20));
CREATE TABLE k (id INTEGER PRIMARY KEY, pid INTEGER REFERENCES p (id), note VARCHAR(20));
INSERT INTO p VALUES (1, 'a'), (2, 'b');
INSERT INTO c VALUES (1, 1, 'ok'), (2, 7, 'orphan'), (3, 2, 'ok'), (4, 9, 'orphan');
INSERT INTO k VALUES (1, 1, 'x');
CREATE TABLE c2 (id INTEGER PRIMARY KEY, pid INTEGER);
INSERT INTO c2 VALUES (1, 1);
CREATE TABLE zbig (id INTEGER PRIMARY KEY, a VARCHAR(40), b VARCHAR(40), c VARCHAR(40), d VARCHAR(40));
WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 15000000)
INSERT INTO zbig SELECT i, 'value ' || i, 'text ' || (i * 7), 'more ' || (i % 1000), 'last ' || i FROM r;
""")
c.commit()
c.close()

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)
def q(sql):
    con = sqlite3.connect(DB)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()
def pick_columns(page, names):
    page.wait_for_selector(".modal .colpick-row")
    for n in names:
        page.locator(".modal .colpick-row").filter(has_text=n).locator("input").check()
    page.click(".modal-foot .btn.primary")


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
    cid = api("connections/save", {"cfg": {"name": "T v134", "driver": "sqlite", "params": {"database": DB}}})["id"]
    try:
        api("connect", {"id": cid})
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('T v134')")

        def open_structure(table):
            rowsel = page.locator("#tree .trow").filter(has=page.get_by_text(table, exact=True))
            page.wait_for_timeout(800)        # the tree may be refreshing after a structure change
            if not rowsel.count():
                if not page.locator("#tree .trow:has-text('Tables')").count():
                    page.click("#tree .trow:has-text('T v134')")
                    page.wait_for_selector("#tree .trow:has-text('Tables')", timeout=8000)
                    page.wait_for_timeout(300)
                if not rowsel.count():
                    page.click("#tree .trow:has-text('Tables')")
                rowsel.first.wait_for(timeout=10000)
            rowsel.first.click(button="right")
            page.click(".ctx-menu .item:has(.lbl:text-is('Edit structure'))")
            page.wait_for_selector(f"{A} .st-tabs")
            page.wait_for_timeout(300)

        # ---- 1. a new foreign key on c: 2 rows have no match in p
        open_structure("c")
        page.click(f"{A} .st-tabs .subtab:has-text('Foreign')")
        page.click(f"{A} button:has-text('+ Foreign key')")
        pick_columns(page, ["pid"])
        row = page.locator(f"{A} .st-table.fks tbody tr").first
        row.locator("select >> nth=0").select_option("p")
        page.wait_for_timeout(400)
        page.click(f"{A} button:has-text('Apply changes')")
        page.wait_for_selector(".mig-dlg .mig-issue")
        txt = page.inner_text(".mig-dlg")
        ok("2 rows of c have a value in pid that p does not have" in txt, "1. the rows without a match are found")
        ok(page.locator(".mig-dlg .mig-sample tr").count() == 3, "1. sample of the 2 rows")
        labels = page.locator(".mig-dlg .mig-actions label").all_inner_texts()
        ok(any("Delete these 2 rows" in x for x in labels) and any("Set pid to NULL" in x for x in labels), f"1. choices {labels}")
        ok(page.locator(".mig-dlg .modal-foot button:has-text('Run all steps')").is_disabled(), "1. blocked until chosen")
        page.wait_for_timeout(300)
        shot(page, "v134_fk_orphans")
        page.locator(".mig-dlg .mig-actions label").filter(has_text="Set pid to NULL").locator("input").check()
        page.wait_for_function("() => !document.querySelector('.mig-dlg .modal-foot .btn.primary').disabled", timeout=8000)
        ok("Set pid to NULL" in page.inner_text(".mig-dlg .mig-steps"), "1. the step that clears the values is in the process")
        page.click(".mig-dlg .modal-foot button:has-text('Run all steps')")
        page.wait_for_selector(".mig-dlg .mig-summary.ok:has-text('Done')", timeout=20000)
        ok(q("SELECT id, pid FROM c ORDER BY id") == [(1, 1), (2, None), (3, 2), (4, None)], "1. values without a match set to NULL")
        ok(q("PRAGMA foreign_key_list(c)")[0][2] == "p", "1. the foreign key exists")
        page.click(".mig-dlg .modal-foot button:has-text('Close')")

        # ---- 2. no rows without a match: the question whether to check in the script
        open_structure("c2")
        page.click(f"{A} .st-tabs .subtab:has-text('Foreign')")
        page.click(f"{A} button:has-text('+ Foreign key')")
        pick_columns(page, ["pid"])
        page.locator(f"{A} .st-table.fks tbody tr").first.locator("select >> nth=0").select_option("p")
        page.wait_for_timeout(400)
        page.click(f"{A} button:has-text('Apply changes')")
        page.wait_for_selector(".mig-dlg .mig-issue")
        txt = page.inner_text(".mig-dlg")
        ok("Every existing value of pid → p has a match now" in txt and "check the existing values" in txt, "2. the question whether to check")
        ok(page.locator(".mig-dlg .mig-actions input:checked").evaluate("e => e.value") == "check", "2. default: check in the script")
        ok("Check the values of pid → p" in page.inner_text(".mig-dlg .mig-steps"), "2. the check is a step of the process")
        shot(page, "v134_fk_check")
        page.click(".mig-dlg .modal-foot button:has-text('Run all steps')")
        page.wait_for_selector(".mig-dlg .mig-summary.ok:has-text('Done')", timeout=20000)
        page.click(".mig-dlg .modal-foot button:has-text('Close')")
        ok(q("PRAGMA foreign_key_list(c2)")[0][2] == "p", "2. foreign key added after the check")

        # ---- 3. the type of a foreign-key column: said at once
        open_structure("k")
        page.click(f"{A} .st-tabs .subtab:has-text('Columns')")
        r = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='pid']"))
        r.locator("select >> nth=0").select_option("t:VARCHAR")
        page.wait_for_selector(".modal:has-text('The column is linked by a foreign key')")
        dlg = page.inner_text(".modal:has-text('The column is linked by a foreign key')")
        ok("p.id" in dlg and "Change the column id in table p" in dlg, "3. the dialog names the referenced column")
        page.wait_for_timeout(400)
        shot(page, "v134_fk_column")
        ok(r.locator("select >> nth=0").input_value() == "t:INTEGER", "3. the type stays as it was")
        page.click(".modal-foot button:has-text('Open p – Structure')")
        page.wait_for_timeout(600)
        ok("p" == page.locator(".tab.active").inner_text().strip().split("\n")[0].strip() or "p" in page.locator(".tab.active").inner_text(), "3. table p opened")

        # ---- 4. Search in database: log per table, Cancel at once
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_timeout(150)
        page.click(".ctx-menu .lbl:text-is('Search in database…')")
        page.click(f"{P} .tool-db:has-text('T v134')")
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        page.locator(f"{P} .tool-field input").first.fill("nothing like this")
        page.locator(f"{P} label:has-text('All columns') input, {P} select").first.evaluate("e => e.tagName")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-trow")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-item.run", timeout=20000)
        page.wait_for_selector(f"{P} .tool-item.run:has-text('zbig')", timeout=20000)
        time.sleep(0.5)
        t0 = time.time()
        page.click(f"{P} .tool-runfoot button:has-text('Cancel')")
        page.click(".modal-foot button:has-text('Stop')")
        try:
            page.wait_for_selector(f"{A} .tool-page[data-step=results]:not([hidden]), {A} .tool-run.cancelled", timeout=15000, state="attached")
        except Exception:
            shot(page, "v134_dbg"); print("STEPS", page.evaluate("() => [...document.querySelectorAll('.tab-page.active .tool-page')].map((p) => p.dataset.step + ':' + p.hidden + ':' + p.getAttribute('hidden'))")); raise
        took = time.time() - t0
        ok(took < 3, f"4. the search stopped {took:.1f} s after Cancel")
        run = f"{A} .tool-page[data-step=run]"
        ok(page.locator(f"{run} .tool-st.run").count() == 0, "4. no table left as running")
        ok(page.locator(f"{run} .tool-run.cancelled").count() == 1, "4. the run is shown as cancelled (grey, nothing spins)")
        log = page.inner_text(f"{run} .tool-log")
        ok("c: not found" in log and "Cancelled by the user" in log, "4. the log lists the searched tables")
        if page.locator(f"{A} .tool-page[data-step=results]:not([hidden])").count():
            res_log = page.inner_text(f"{A} .tool-page[data-step=results] .tool-resultlog")
            ok("p: not found" in res_log, "4. the log is in Results too")
            shot(page, "v134_search_results_log")
    finally:
        try:
            api("disconnect", {"id": cid})
        except Exception:      # noqa: BLE001
            pass
        api("connections/delete", {"id": cid})
        if os.path.exists(DB):
            os.remove(DB)             # a large file: it slowed the file lists of later tests
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.34 USPEŠNI")
