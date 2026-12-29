# Browser UI test v1.52 – a tab of a window of single tabs goes back to the main window with one click (⇤); the bars
# that say a file is open in another program go away by themselves once it is closed there: in the grid of a CSV
# table, in the import (Order & checks) and in the export to an existing workbook.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import shutil
import time
import urllib.request

import openpyxl
from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
P = ".tab-page.active .tool-page:not([hidden])"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v152"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
os.makedirs(f"{WORK}/src")
with open(f"{WORK}/csv/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nA1;1,50\n")
with open(f"{WORK}/src/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nC3;4,10\n")
wb = openpyxl.Workbook()
wb.active.title = "Cenik"
wb.save(f"{WORK}/porocilo.xlsx")
CSV_LOCK = f"{WORK}/csv/.~lock.cene.csv#"
XLS_LOCK = f"{WORK}/~$porocilo.xlsx"


def gone_by_itself(pg, sel, what):
    t0 = time.time()
    pg.wait_for_selector(sel, state="detached", timeout=12000) if "ex-lockwarn" in sel or "tool-lockwarn" in sel else \
        pg.wait_for_selector(sel, state="hidden", timeout=12000)
    ok(True, f"{what}: the bar went away by itself in {time.time() - t0:.1f} s (no click)")


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    page.wait_for_timeout(600)
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    made = []
    try:
        # ---- 1. ⇤ on the tab of a window of single tabs
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT 152")
        ok(page.locator(".tab .ret").count() == 0, "1. the main window has no ⇤ on its tabs")
        page.locator(".tab.active").click(button="right")
        page.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            page.click(".ctx-menu .lbl:text-is('Open in a new window')")
        solo = info.value
        solo.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
        solo.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        ok(solo.locator(".tab.active .ret").count() == 1, "1. a window of single tabs: ⇤ on the tab")
        shot(solo, "v152_return_button")
        with solo.expect_event("close", timeout=15000):
            solo.click(".tab.active .ret")
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page .sqled textarea')].some((t) => t.value === 'SELECT 152')", timeout=15000)
        ok(True, "1. one click: the tab is back in the main window, the other window closed")
        # ---- 2. the grid of a CSV table
        made.append(api("connections/save", {"cfg": {"name": "V152 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        open(CSV_LOCK, "w").write(",Ana Kovač,PC,26.12.2026 16:00,file:///x;\n")
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V152 CSV')")
        page.wait_for_timeout(600)
        page.locator("#tree .trow:has-text('V152 CSV')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .tnode:has-text('V152 CSV') .trow:has-text('Tables')")
        page.locator("#tree .tnode:has-text('V152 CSV') .trow:has-text('Tables')").last.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('cene')")
        page.dblclick("#tree .trow:has-text('cene')")
        page.wait_for_selector(f"{A} .lock-bar:not([hidden])", timeout=15000)
        os.unlink(CSV_LOCK)
        gone_by_itself(page, f"{A} .lock-bar", "2. the grid")
        # ---- 3. the import
        open(CSV_LOCK, "w").write(",Ana Kovač,PC,26.12.2026 16:00,file:///x;\n")
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/src/cene.csv")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t", timeout=30000)
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.locator(f"{P} .tool-db:has-text('V152 CSV')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        for _ in range(3):
            page.click(f"{A} .tool-foot button.primary")
            page.wait_for_timeout(600)
        page.wait_for_selector(f"{P} .tool-lockwarn", timeout=15000)
        os.unlink(CSV_LOCK)
        gone_by_itself(page, f"{P} .tool-lockwarn", "3. the import")
        page.wait_for_selector(".toast:has-text('cene.csv is closed – the rows can be written now')", timeout=5000)
        ok(True, "3. with a short notice")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-report", timeout=30000)
        ok("C3" in open(f"{WORK}/csv/cene.csv", encoding="utf-8").read(), "3. then the import runs")
        # ---- 4. the export to an existing workbook
        demo = "#tree .tnode:has(> .trow:has-text('Demo SQLite'))"
        page.locator(f"{demo} > .trow").first.dblclick()
        page.wait_for_selector(f"{demo} .trow:has-text('Tables')")
        page.locator(f"{demo} .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector(f"{demo} .trow:has-text('kupci')")
        page.dblclick(f"{demo} .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        open(XLS_LOCK, "w").write("x")
        page.click(f"{A} .grid-toolbar button[title^='Export data']")
        page.wait_for_selector(f"{D} .ex-stepper")
        page.click(f"{D} .ex-step[data-i='0']")
        page.click(f"{D} .ex-fmt:has(b:text-is('Excel workbook'))")
        page.click(f"{D} .ex-step[data-i='2']")
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('Export to')) select").select_option("add")
        page.wait_for_selector(f"{D} .ex-book")
        page.fill(f"{D} .ex-book", f"{WORK}/porocilo.xlsx")
        page.wait_for_selector(f"{D} .ex-lockwarn", timeout=10000)
        os.unlink(XLS_LOCK)
        gone_by_itself(page, f"{D} .ex-lockwarn", "4. the export")
        page.wait_for_selector(".toast:has-text('porocilo.xlsx is closed – the sheet can be added now')", timeout=5000)
        ok(True, "4. with a short notice")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".toast:has-text('to the sheet')", timeout=20000)
        ok(len(openpyxl.load_workbook(f"{WORK}/porocilo.xlsx").sheetnames) == 2, "4. then the export writes the sheet")
    finally:
        for f in (CSV_LOCK, XLS_LOCK):
            try:
                os.unlink(f)
            except OSError:
                pass
        for cid in made:
            try:
                api("connections/delete", {"id": cid})
            except Exception as e:  # noqa: BLE001
                print("cleanup:", e)
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
