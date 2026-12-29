# Browser UI test v1.51 – the import names CSV files and workbooks as what they are (not "sqlite"); a window of a
# single tab has the connection in its title; a tab moves into a window that is open already (context menu, or pulled
# out of the strip and dropped on that window); Window ▸ Merge all windows; the export to an existing workbook warns
# when the workbook is open in Excel and does not write then.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import shutil
import urllib.request

import openpyxl
from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
P = ".tab-page.active .tool-page:not([hidden])"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v151"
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
wb.active.append(["sifra", "cena"])
wb.save(f"{WORK}/porocilo.xlsx")
LOCK = f"{WORK}/~$porocilo.xlsx"


def tabs(pg):
    return pg.evaluate("[...document.querySelectorAll('#tabbar .tab .lbl')].map((x) => x.innerText.replace(' •', ''))")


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

    def move(pg=None):
        pg = pg or page
        pg.locator(".tab.active").click(button="right")
        pg.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            pg.click(".ctx-menu .lbl:text-is('Open in a new window')")
        s = info.value
        s.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
        return s
    made = []
    try:
        # ---- 1. the import: what the source and the target are
        made.append(api("connections/save", {"cfg": {"name": "V151 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V151 CSV')")
        page.wait_for_timeout(600)
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/src/cene.csv")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t", timeout=30000)
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.locator(f"{P} .tool-db:has-text('V151 CSV')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        for _ in range(3):
            page.click(f"{A} .tool-foot button.primary")
            page.wait_for_timeout(600)
        page.wait_for_selector(f"{P} .tool-sum", timeout=15000)
        sums = page.evaluate("[...document.querySelectorAll('.tab-page.active .tool-page:not([hidden]) .tool-sum small')].map((x) => x.innerText)")
        ok(sums[0] == "CSV file" and sums[1] == "CSV files" and "sqlite" not in " ".join(sums), f"1. the cards say what they are: {sums[:2]}")
        shot(page, "v151_import_kinds")
        page.locator(".tab.active .x").click()
        page.wait_for_timeout(500)
        if page.locator(".modal:has-text('Close')").count():
            page.click(".modal button.primary")
        # ---- 2. the export to a workbook open in Excel
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        open(LOCK, "w").write("x")
        page.click(f"{A} .grid-toolbar button[title^='Export data']")
        page.wait_for_selector(f"{D} .ex-stepper")
        page.click(f"{D} .ex-step[data-i='0']")
        page.click(f"{D} .ex-fmt:has(b:text-is('Excel workbook'))")
        page.click(f"{D} .ex-step[data-i='2']")
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('Export to')) select").select_option("add")
        page.wait_for_selector(f"{D} .ex-book")
        page.fill(f"{D} .ex-book", f"{WORK}/porocilo.xlsx")
        page.wait_for_selector(f"{D} .ex-lockwarn", timeout=10000)
        warn = page.inner_text(f"{D} .ex-lockwarn")
        ok("porocilo.xlsx is open in Excel" in warn, f"2. said before the export: {warn[:80]!r}")
        shot(page, "v151_export_lock")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".toast:has-text('close it there first')", timeout=15000)
        ok(openpyxl.load_workbook(f"{WORK}/porocilo.xlsx").sheetnames == ["Cenik"], "2. and the workbook is not written")
        os.unlink(LOCK)
        try:                                  # (since 1.52 the bar also goes away by itself)
            page.click(f"{D} .ex-lockwarn button:has-text('Check again')", timeout=2000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_selector(f"{D} .ex-lockwarn", state="detached", timeout=10000)
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".toast:has-text('to the sheet')", timeout=20000)
        ok(len(openpyxl.load_workbook(f"{WORK}/porocilo.xlsx").sheetnames) == 2, "2. closed there: the sheet is added")
        page.keyboard.press("Escape")
        # ---- 3. the title of a window of a single tab
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT 151")
        solo = move()
        solo.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        solo.wait_for_function("() => document.title.includes('Demo SQLite')", timeout=10000)
        ok(solo.title() == "Query 1 – Demo SQLite – Datakrator", f"3. the title of the window: {solo.title()!r}")
        page.wait_for_timeout(4500)                    # (its sign of life: the main window knows it)
        # ---- 4. into that window: the context menu
        page.locator(".tab:has-text('kupci')").click()
        page.locator(".tab.active").click(button="right")
        page.wait_for_selector(".ctx-menu")
        item = page.locator(".ctx-menu .lbl:has-text('Move to the window: Query 1 – Demo SQLite')")
        ok(item.count() == 1, "4. the context menu offers the open window")
        item.click()
        solo.wait_for_function("() => [...document.querySelectorAll('#tabbar .tab')].some((t) => t.innerText.includes('kupci'))", timeout=15000)
        solo.wait_for_selector(f"{A} .grid-rows .row", timeout=15000)
        ok(tabs(solo) == ["Query 1", "kupci"], f"4. it is there: {tabs(solo)}")
        page.wait_for_function("() => ![...document.querySelectorAll('#tabbar .tab')].some((t) => t.innerText.includes('kupci'))", timeout=10000)
        ok("kupci" not in tabs(page), "4. and no longer here")
        # ---- 5. pulled out of the strip and dropped on that window
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT 5")
        box = page.locator(".tab.active").bounding_box()
        page.mouse.move(box["x"] + 20, box["y"] + 10)
        page.mouse.down()
        page.mouse.move(box["x"] + 40, box["y"] + 60, steps=4)
        page.mouse.move(box["x"] + 80, box["y"] + 300, steps=6)
        page.wait_for_selector(".tab-targets .tt-win")
        t = page.locator(".tab-targets .tt-win").first.bounding_box()
        page.mouse.move(t["x"] + 30, t["y"] + t["height"] / 2, steps=6)
        ok(page.locator(".tab-targets .tt-win.on").count() == 1 and "Release to move it to" in page.inner_text(".tab-tear"),
           "5. over the window: 'Release to move it to …'")
        shot(page, "v151_drop_on_window")
        page.mouse.up()
        solo.wait_for_function("() => document.querySelectorAll('#tabbar .tab').length === 3", timeout=15000)
        ok(tabs(solo)[-1] == "Query 2" and len(ctx.pages) == 2, f"5. dropped: in that window, no new one ({tabs(solo)})")
        # ---- 6. Window ▸ Merge all windows
        page.click("#menubar .mb-item[data-menu='Window']")
        page.wait_for_selector(".ctx-menu .lbl:text-is('Merge all windows into this one')")
        with solo.expect_event("close", timeout=20000):
            page.click(".ctx-menu .lbl:text-is('Merge all windows into this one')")
        page.wait_for_function("() => ['Query 1', 'kupci', 'Query 2'].every((n) => [...document.querySelectorAll('#tabbar .tab')].some((t) => t.innerText.includes(n)))", timeout=15000)
        ok(len(ctx.pages) == 1, f"6. all tabs back here, the other window closed: {tabs(page)}")
    finally:
        try:
            os.unlink(LOCK)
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
