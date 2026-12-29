# Browser UI test v1.47 – a tab in a new tab of the browser (only that tab, without the navigator; the tab moves, its
# SQL goes with it; closing it closes the browser tab); the export replacing a sheet of the same name; Import from a
# file with an index and a foreign key to an existing table.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import os
import shutil
import sqlite3
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_filedb import make_workbook  # noqa: E402

errors = []
A = ".tab-page.active"
P = ".tab-page.active .tool-page:not([hidden])"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v146"
DEMO = "/tmp/dbwtest/demo.db"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(WORK)
make_workbook(f"{WORK}/zvezek.xlsx")
with open(f"{WORK}/obiski.csv", "w", encoding="utf-8") as f:
    f.write("datum;kupec_id;opomba\n2026-12-01;3;prvi\n2026-12-02;5;drugi\n2026-12-03;3;tretji\n")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    # ---- 1. a query tab in a new tab of the browser
    page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
    page.wait_for_selector("#tree .trow:has-text('Tables')")
    page.locator("#tree .trow:has-text('Demo SQLite')").first.click()
    page.keyboard.press("Control+Alt+n")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.locator(f"{A} .sqled textarea").fill("SELECT naziv, mesto FROM kupci WHERE mesto = 'Celje' ORDER BY 1")
    title = page.locator(".tab.active .lbl").inner_text().replace("•", "").strip()
    n_before = page.locator(".tab").count()
    page.locator(".tab.active").click(button="right")
    page.wait_for_selector(".ctx-menu")
    with ctx.expect_page() as info:
        page.click(".ctx-menu .lbl:text-is('Open in a new window')")
    solo = info.value
    solo.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
    solo.wait_for_selector(".tab-page.active .sqled textarea", timeout=20000)
    ok("?tab=" in solo.url, f"1. a new tab of the browser: {solo.url}")
    ok(solo.locator(".tab-page.active .sqled textarea").input_value().startswith("SELECT naziv, mesto FROM kupci"), "1. the SQL of the tab went with it")
    ok(solo.locator(".tab").count() == 1 and solo.locator(".tab .lbl").inner_text().replace("•", "").strip() == title, f"1. only that tab ({title}), no Start page")
    ok(not solo.locator("#sidebar").is_visible(), "1. without the navigator")
    ok(solo.title().startswith(title), f"1. the title of the browser tab: {solo.title()!r}")
    page.wait_for_function(f"() => document.querySelectorAll('.tab').length === {n_before - 1}")
    ok(page.locator(".tab .lbl").filter(has_text=title).count() == 0, "1. the tab moved: it is no longer in the first window")
    solo.locator(".tab-page.active .sqled textarea").click()
    solo.keyboard.press("Control+Enter")
    solo.wait_for_selector(".tab-page.active .vs-bottom .grid-rows .row", timeout=20000)
    ok("Celje" in solo.inner_text(".tab-page.active .vs-bottom .grid-rows"), "1. the query runs there")
    solo.click("#menubar .mb-item[data-menu=Window]")
    solo.wait_for_selector(".ctx-menu")
    solo.click(".ctx-menu .lbl:text-is('Show the navigator')")
    ok(solo.locator("#sidebar").is_visible(), "1. Window ▸ Show the navigator")
    shot(solo, "v146_solo")
    page.wait_for_timeout(600)
    ws = page.evaluate("fetch('/api/workspace', {method: 'POST', headers: {'X-DBW-Token': document.querySelector('meta[name=dbw-token]').content, 'Content-Type': 'application/json'}, body: '{}'}).then((r) => r.json())")
    ok(all(t.get("title") != title for t in (ws.get("current") or {}).get("tabs", [])), "1. the workspace of the first window does not get the tab back")
    solo.locator(".tab .x").click()
    solo.wait_for_selector(".modal .modal-foot button:text-is('Close')")          # (the query is not saved: asked as usual)
    with solo.expect_event("close", timeout=10000):
        solo.click(".modal .modal-foot button:text-is('Close')")
    ok(True, "1. its last tab closed: the browser tab closes")
    # ---- 2. the export replacing a sheet of the same name
    if not page.locator("#tree .trow:has-text('Tables')").first.is_visible():
        page.locator("#tree .trow:has-text('Demo SQLite')").first.click()
    page.locator("#tree .trow:has-text('Tables')").first.click()
    page.keyboard.press("ArrowRight")
    page.dblclick("#tree .trow:has-text('kupci')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    page.click(f"{A} .grid-toolbar button[title^='Export data']")
    page.wait_for_selector(f"{D} .ex-stepper")
    page.click(f"{D} .ex-step[data-i='0']")
    page.click(f"{D} .ex-fmt:has(b:text-is('Excel workbook'))")
    page.click(f"{D} .ex-step[data-i='2']")
    page.locator(f"{D} .ex-options label.field:has(> span:text-is('Export to')) select").select_option("add")
    page.wait_for_selector(f"{D} .ex-book")
    page.fill(f"{D} .ex-book", f"{WORK}/zvezek.xlsx")
    page.locator(f"{D} .ex-options label.field:has(> span:text-is('Sheet name')) input").fill("Cenik")
    page.locator(f"{D} label.chk:has-text('replace it') input").check()
    page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
    page.wait_for_selector(".toast:has-text('the sheet was replaced')", timeout=20000)
    import openpyxl
    wb = openpyxl.load_workbook(f"{WORK}/zvezek.xlsx")
    ok(wb.sheetnames[0] == "Cenik" and wb["Cenik"]["A1"].value == "id" and wb["Cenik"].max_row == 61, f"2. the sheet Cenik replaced in its place {wb.sheetnames}")
    page.keyboard.press("Escape")
    # ---- 3. import with an index and a foreign key to kupci
    page.keyboard.press("Control+Alt+Shift+I")
    page.wait_for_selector(f"{P} .imp-path")
    page.fill(f"{P} .imp-path", f"{WORK}/obiski.csv")
    page.press(f"{P} .imp-path", "Tab")
    page.click(f"{P} .tool-actions button:has-text('Read the file')")
    page.wait_for_selector(f"{P} .imp-t")
    page.click(f"{A} .tool-foot button.primary")
    page.wait_for_selector(f"{P} .tool-dbs")
    page.locator(f"{P} .tool-db:has-text('Demo SQLite')").first.click()
    page.wait_for_selector(f"{P} .tool-db.on")
    page.click(f"{A} .tool-foot button.primary")
    page.wait_for_selector(f"{P} .tool-trow")
    page.locator(f"{P} .tool-trow:has-text('obiski') .tool-open").first.click()
    d = page.locator(f"{P} .tool-trow.open:has-text('obiski') + .tool-tdetail")
    d.locator(".tool-keymode").select_option("new")
    d = page.locator(f"{P} .tool-trow.open:has-text('obiski') + .tool-tdetail")
    d.locator(".tool-extras summary").click()
    d.locator(".tool-ixrow:has-text('datum') select").select_option("index")
    d.locator(".tool-fks button:has-text('Foreign key')").click()
    d.locator(".tool-fkrow select").nth(0).select_option("kupec_id")
    d.locator(".tool-fkrow select").nth(1).select_option("kupci")
    shot(page, "v146_import_fk")
    page.click(f"{A} .tool-foot button.primary")
    page.click(f"{A} .tool-foot button.primary")
    page.wait_for_selector(f"{P} .tool-review", timeout=30000)
    rev = page.inner_text(f"{P} .tool-review")
    ok("foreign key kupec_id → kupci(id)" in rev and "index on datum" in rev, "3. order & checks: the index and the foreign key")
    page.click(f"{A} .tool-foot button:has-text('Start the import')")
    page.wait_for_selector(f"{P} .tool-report", timeout=60000)
    db = sqlite3.connect(DEMO)
    fk = db.execute("PRAGMA foreign_key_list(obiski)").fetchall()
    ix = [r[1] for r in db.execute("PRAGMA index_list(obiski)").fetchall()]
    n = db.execute("SELECT COUNT(*) FROM obiski").fetchone()[0]
    db.close()
    ok(n == 3 and [(r[2], r[3], r[4]) for r in fk] == [("kupci", "kupec_id", "id")], f"3. the rows and the foreign key {fk}")
    ok(any("datum" in x for x in ix), f"3. the index {ix}")
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
