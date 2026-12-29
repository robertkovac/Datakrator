# Browser UI test v1.46 – the export to Excel as a new sheet of an existing workbook; the navigator of file connections
# (✎ when changes are allowed, Open the folder / Open the workbook); Import from a file with a new numbered primary key.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home, DBW_OPEN_COMMAND=/tmp/dbw_open.sh – runui.sh does that).
import json
import os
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
D = ".export-dlg"
WORK = "/tmp/dbwtest/v145"
DEMO = "/tmp/dbwtest/demo.db"
OPENED = "/tmp/dbw_opened.txt"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
make_workbook(f"{WORK}/porocilo.xlsx")
with open(f"{WORK}/csv/stranke.csv", "w", encoding="utf-8") as f:
    f.write("naziv;mesto\nAlfa;Celje\nBeta;Kranj\nGama;Celje\n")
if os.path.exists(OPENED):
    os.unlink(OPENED)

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
    made = []
    try:
        # ---- 1. the navigator of file connections
        made.append(api("connections/save", {"cfg": {"name": "V145 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        made.append(api("connections/save", {"cfg": {"name": "V145 Zvezek", "driver": "excel", "params": {"file": f"{WORK}/porocilo.xlsx"}}})["id"])
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V145 CSV')")
        badges = {n: page.locator(f"#tree .trow:has-text('{n}') .tbadge").inner_text() for n in ("V145 CSV", "V145 Zvezek")}
        ok(badges == {"V145 CSV": "csv ✎", "V145 Zvezek": "excel"}, f"1. ✎ when changes are allowed {badges}")
        ok("written to the files" in page.locator("#tree .trow:has-text('V145 CSV') .tbadge").get_attribute("title"), "1. … explained in the tooltip")
        page.locator("#tree .trow:has-text('V145 CSV')").first.click(button="right")
        page.wait_for_selector(".ctx-menu")
        page.click(".ctx-menu .lbl:text-is('Open the folder')")
        page.wait_for_timeout(800)
        page.locator("#tree .trow:has-text('V145 Zvezek')").first.click(button="right")
        page.wait_for_selector(".ctx-menu")
        ok(page.locator(".ctx-menu .lbl:text-is('Show the file in its folder')").count() == 1, "1. a workbook: Show the file in its folder")
        page.click(".ctx-menu .lbl:text-is('Open the workbook (Excel / Calc)')")
        page.wait_for_timeout(800)
        opened = open(OPENED).read().splitlines() if os.path.exists(OPENED) else []
        ok(opened == [f"{WORK}/csv", f"{WORK}/porocilo.xlsx"], f"1. opened in the programs of the system: {opened}")
        # ---- 2. the export as a new sheet of an existing workbook
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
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
        ok(page.locator(f"{D} .modal-foot button:text-is('⇩ Export')").is_disabled(), "2. without the workbook the export waits")
        page.fill(f"{D} .ex-book", f"{WORK}/porocilo.xlsx")
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('Sheet name')) input").fill("Kupci")
        shot(page, "v145_export_sheet")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".toast:has-text('to the sheet Kupci')", timeout=20000)
        import openpyxl
        wb = openpyxl.load_workbook(f"{WORK}/porocilo.xlsx")
        ok(wb.sheetnames[-1] == "Kupci" and wb["Kupci"].max_row == 61 and wb["Kupci"]["A1"].value == "id", f"2. a new sheet with 60 rows + names {wb.sheetnames}")
        ok(wb["Cenik"]["A2"].value == "A1" and os.path.exists(f"{WORK}/porocilo.xlsx.bak"), "2. the other sheets stay, a copy .bak")
        page.keyboard.press("Escape")
        # ---- 3. import with a new numbered primary key
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/csv/stranke.csv")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.locator(f"{P} .tool-db:has-text('Demo SQLite')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-trow")
        page.locator(f"{P} .tool-trow:has-text('stranke') .tool-open").first.click()
        d = page.locator(f"{P} .tool-trow.open:has-text('stranke') + .tool-tdetail")
        d.locator(".tool-keymode").select_option("new")
        d = page.locator(f"{P} .tool-trow.open:has-text('stranke') + .tool-tdetail")
        d.locator(".tool-keyname").fill("ID")
        d.locator(".tool-keyname").press("Tab")
        page.wait_for_timeout(300)
        shot(page, "v145_import_key")
        page.click(f"{A} .tool-foot button.primary")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-review", timeout=30000)
        ok("numbered 1, 2, 3" in page.inner_text(f"{P} .tool-review"), "3. order & checks: the new key column")
        page.click(f"{A} .tool-foot button:has-text('Start the import')")
        page.wait_for_selector(f"{P} .tool-report", timeout=60000)
        db = sqlite3.connect(DEMO)
        rows = db.execute("SELECT * FROM stranke ORDER BY 1").fetchall()
        pk = [r[1] for r in db.execute("PRAGMA table_info(stranke)") if r[5]]
        db.close()
        ok(rows == [(1, "Alfa", "Celje"), (2, "Beta", "Kranj"), (3, "Gama", "Celje")] and pk == ["ID"], f"3. rows numbered, ID is the primary key {rows} {pk}")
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
