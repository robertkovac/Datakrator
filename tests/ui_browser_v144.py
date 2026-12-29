# Browser UI test v1.45 – Tools ▸ Import from a file (a workbook into the demo SQLite database: sheets chosen, a new
# table and an existing one with mapped columns, the report), a CSV folder with "Allow changes" (UPDATE in SQL and an
# edit in the grid written back to the file in its own form), the search in the user guide (F1).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import re
import shutil
import sqlite3
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_filedb import make_workbook  # noqa: E402

errors = []
A = ".tab-page.active"
P = ".tab-page.active .tool-page:not([hidden])"
M = ".conn-dlg-m"
WORK = "/tmp/dbwtest/v144"
DEMO = "/tmp/dbwtest/demo.db"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
make_workbook(f"{WORK}/uvoz.xlsx")
with open(f"{WORK}/csv/cene.csv", "w", encoding="cp1250") as f:
    f.write("Šifra;Cena;Velja\nA1;1,50;1.2.2026\nB2;3,20;15.3.2026\n")
db = sqlite3.connect(DEMO)                      # an existing table for the import (other names of the columns)
db.execute("DROP TABLE IF EXISTS skupine_uvoz")
db.execute("CREATE TABLE skupine_uvoz (koda TEXT PRIMARY KEY, opis TEXT)")
db.execute("INSERT INTO skupine_uvoz VALUES ('G0', 'obstoječa')")
db.commit()
db.close()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree")
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    def nxt():
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_timeout(300)
    made = []
    try:
        # ---- 1. Tools ▸ Import from a file
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_selector(".ctx-menu .lbl:text-is('Import from a file…')", timeout=10000)
        ok(True, "1. Tools menu: Import from a file")
        page.keyboard.press("Escape")
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/uvoz.xlsx")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t")
        sheets = page.locator(f"{P} .imp-t b").all_inner_texts()
        ok(sheets == ["Cenik", "Poročilo", "Skupine"], f"1. the sheets / tables of the workbook: {sheets}")
        ok("Poročilo!B4" in page.inner_text(f"{P} .imp-preview"), "1. where the table was found (under a title)")
        shot(page, "v144_import_file")
        nxt()
        page.wait_for_selector(f"{P} .tool-dbs")
        ok(page.locator(f"{P} .tool-dbcol").count() == 1, "1. one side: the target database")
        ok(page.locator(f"{P} .tool-db:has-text('uvoz.xlsx')").count() == 0, "1. the file is not one of the connections")
        page.locator(f"{P} .tool-db:has-text('Demo SQLite')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        nxt()
        page.wait_for_selector(f"{P} .tool-trow")
        # Cenik → new table uvoz_cenik; Skupine → the existing skupine_uvoz (Skupina → koda, Opis → opis); not Poročilo
        page.click(f"{P} .tool-tbar button:has-text('None')")
        for name in ("Cenik", "Skupine"):
            page.locator(f"{P} .tool-trow:has-text('{name}') input[type=checkbox]").first.check()
        def detail(name):
            page.locator(f"{P} .tool-trow:has-text('{name}') .tool-open").first.click()
            d = page.locator(f"{P} .tool-trow.open:has-text('{name}') + .tool-tdetail")
            d.wait_for()
            return d
        d = detail("Cenik")
        d.locator(".tool-field:has-text('Target table') input").fill("uvoz_cenik")
        d.locator(".tool-field:has-text('Target table') input").press("Tab")
        page.wait_for_timeout(300)
        page.locator(f"{P} .tool-trow:has-text('Cenik') .tool-open").first.click()       # (closed again)
        d = detail("Skupine")
        d.locator(".tool-field:has-text('Target table') input").fill("skupine_uvoz")
        d.locator(".tool-field:has-text('Target table') input").press("Tab")
        d = page.locator(f"{P} .tool-trow.open:has-text('Skupine') + .tool-tdetail")
        d.locator("select").first.wait_for()
        sels = d.locator(".tool-crow:not(.head) select")
        sels.nth(0).select_option("koda")
        sels.nth(1).select_option("opis")
        shot(page, "v144_import_sheets")
        nxt()                                      # options (add the rows)
        nxt()                                      # order & checks
        page.wait_for_selector(f"{P} .tool-review", timeout=30000)
        rev = page.inner_text(f"{P} .tool-review")
        ok("uvoz_cenik" in rev and "skupine_uvoz" in rev and "uvoz.xlsx" in rev, "1. order & checks: the file → the demo database")
        page.click(f"{A} .tool-foot button:has-text('Start the import')")
        page.wait_for_selector(f"{P} .tool-report", timeout=60000)
        ok(page.locator(f"{P} .tool-rrow.ok").count() == 2, "1. the report: both tables ok")
        shot(page, "v144_import_report")
        db = sqlite3.connect(DEMO)
        got = db.execute("SELECT \"Šifra\", Cena, \"Velja od\", Aktiven FROM uvoz_cenik ORDER BY 1").fetchall()
        grp = db.execute("SELECT koda, opis FROM skupine_uvoz ORDER BY 1").fetchall()
        db.close()
        ok(len(got) == 5 and got[1] == ("A2", 3.0, "2026-01-02", 0), f"1. a new table with the rows of the sheet {got[:2]}")
        ok(grp == [("G0", "obstoječa"), ("G1", "prva"), ("G2", "druga")], f"1. rows added to an existing table, columns mapped {grp}")
        ok(all("uvoz.xlsx" not in c["name"] for c in api("connections", {})), "1. the file is not saved as a connection")
        # ---- 2. a CSV folder with Allow changes
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+N")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type[data-k='csv']")
        page.wait_for_selector(f"{M} .cd-field:has(> .cd-l:text-is('Folder with the files'))")
        page.locator(f"{M} .cd-field:has(> .cd-l:text-is('Folder with the files')) input").first.fill(f"{WORK}/csv")
        page.locator(f"{M} label:has-text('Allow changes') input[type=checkbox]").check()
        page.fill(f"{M} .cd-name", "V144 CSV")
        page.click(f"{M} .modal-foot button:text-is('Save and connect')")
        page.wait_for_function("() => document.querySelector('#tree').innerText.includes('V144 CSV')")
        made = [c["id"] for c in api("connections", {}) if c["name"] == "V144 CSV"]
        page.locator("#tree .trow:has-text('V144 CSV')").first.click()
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("UPDATE cene SET Cena = 2.75 WHERE \"Šifra\" = 'A1'")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_timeout(1200)
        text = open(f"{WORK}/csv/cene.csv", encoding="cp1250").read()
        ok(text.splitlines()[1] == "A1;2,75;1.2.2026", f"2. UPDATE written back to the CSV file in its own form: {text.splitlines()[1]!r}")
        ok(os.path.exists(f"{WORK}/csv/cene.csv.bak"), "2. a copy .bak before the first change")
        # the grid of the table: an edit, Commit
        page.locator("#tree .trow:has-text('V144 CSV')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_function("() => document.querySelector('#tree').innerText.includes('Tables')")
        page.locator("#tree .trow:has-text('V144 CSV') ~ * .trow:has-text('Tables'), #tree .tnode:has-text('V144 CSV') .trow:has-text('Tables')").last.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('cene')")
        page.locator("#tree .trow:has-text('cene')").last.dblclick()
        page.wait_for_selector(f"{A} .grid-rows .row")
        names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
        page.locator(f"{A} .grid-rows .c[data-r='1'][data-c='{names.index('Cena')}']").dblclick()
        page.wait_for_selector(f"{A} .cell-editor")
        page.fill(f"{A} .cell-editor", "4.5")
        page.keyboard.press("Enter")
        page.locator(f"{A} button:has-text('Commit')").first.click()
        page.wait_for_timeout(1500)
        text = open(f"{WORK}/csv/cene.csv", encoding="cp1250").read()
        ok(text.splitlines()[2] == "B2;4,5;15.3.2026", f"2. an edit in the grid written back on Commit: {text.splitlines()[2]!r}")
        shot(page, "v144_csv_grid")
        # ---- 3. search in the user guide
        page.evaluate("localStorage.setItem('dbw:helpLang', JSON.stringify('en'))")
        page.keyboard.press("F1")
        page.wait_for_selector(".help-search")
        page.fill(".help-search", "bak copy")
        page.wait_for_selector(".help-hit", timeout=10000)
        hits = page.locator(".help-hit").all_inner_texts()
        ok(any("Files as databases" in x for x in hits), f"3. search: hits in the guide {[x.splitlines()[0] for x in hits][:4]}")
        ok(page.locator(".help-hit mark.help-mark").count() > 0, "3. the words are marked in the hits")
        shot(page, "v144_help_search")
        page.locator(".help-hit:has-text('Files as databases')").first.click()
        page.wait_for_selector(".help-content h1:text-is('Files as databases: Excel and CSV')")
        ok(page.locator(".help-content mark.help-mark").count() > 0, "3. the page opens with the words marked")
        page.select_option(".help-lang", "sl")
        page.fill(".help-search", "datoteke brisejo")
        page.wait_for_function("() => [...document.querySelectorAll('.help-hit')].some((x) => x.innerText.includes('Datoteke kot baze'))", timeout=10000)
        ok(True, "3. search in the Slovenian guide (without diacritics too)")
        page.select_option(".help-lang", "en")
        page.click(".help-modal .modal-foot button:has-text('Close')")
    finally:
        for cid in made:
            try:
                api("connections/delete", {"id": cid})
            except Exception as e:  # noqa: BLE001
                print("cleanup:", e)
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
