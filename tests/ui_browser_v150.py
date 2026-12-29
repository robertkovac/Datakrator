# Browser UI test v1.50 – a table moved with its detail table (and the changes not committed in the detail); a tab
# that comes back goes to its place in the strip; a tab dragged from a window of single tabs into the strip of the
# main window; the Window menu lists the other windows and brings one to the front; the import (data pump) warns
# about a target file open in another program.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import shutil
import sqlite3
import urllib.request

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
P = ".tab-page.active .tool-page:not([hidden])"
WORK = "/tmp/dbwtest/v150"
DEMO = "/tmp/dbwtest/demo.db"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
os.makedirs(f"{WORK}/src")
with open(f"{WORK}/csv/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nA1;1,50\nB2;3,20\n")
with open(f"{WORK}/src/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nC3;4,10\nD4;5,20\n")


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
        # ---- 1. a table with its detail table and a change in the detail
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.keyboard.press("Control+Alt+n")                              # tabs: Start, Query 1, kupci, Query 2
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('kupci')")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        page.click(f"{A} .detail-btn")
        page.click(".ctx-menu .item:has-text('narocila')")
        page.wait_for_selector(f"{A} .dp-body .dv-banner:has-text('DETAIL')", timeout=15000)
        page.wait_for_timeout(800)
        n_detail = page.locator(f"{A} .dp-body .grid-rows .row").count()
        names = page.evaluate("[...document.querySelectorAll('.tab-page.active .dp-body .grid-header .hn, .tab-page.active .dp-body .grid-header .name')].map((x) => x.innerText)")
        page.locator(f"{A} .dp-body .grid-rows .c[data-r='0'][data-c='3']").dblclick()
        page.keyboard.press("Control+a")
        page.keyboard.type("77")
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{A} .dp-body :text('1 unsaved')")
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(".tab:has-text('kupci')").click()
        before = tabs(page)
        ok(before.index("kupci") == 2, f"1. the strip: {before}")
        solo = move()
        solo.wait_for_selector(f"{A} .dp-body .grid-rows .row", timeout=20000)
        solo.wait_for_selector(f"{A} .dp-body :text('1 unsaved')", timeout=10000)
        ok(solo.locator(f"{A} .dp-body .grid-rows .row").count() == n_detail and "77" in solo.inner_text(f"{A} .dp-body .grid-rows"),
           f"1. the table moved with its detail ({n_detail} rows) and its change not committed")
        ok("DETAIL" in solo.inner_text(f"{A} .dp-body .dv-banner"), "1. still linked to the master table")
        shot(solo, "v150_detail_moved")
        solo.click(f"{A} .dp-body button:has-text('Commit')")
        solo.wait_for_function("() => !document.querySelector('.tab-page.active .dp-body').innerText.includes('1 unsaved')", timeout=10000)
        db = sqlite3.connect(DEMO)
        kol = db.execute("SELECT kolicina FROM narocila WHERE kupec_id = 1 ORDER BY id LIMIT 1").fetchone()[0]
        db.close()
        ok(kol == 77, f"1. Commit of the detail in the new window wrote it ({kol})")
        # ---- 2. back to its place in the strip
        solo.locator(".tab.active").click(button="right")
        solo.wait_for_selector(".ctx-menu")
        with solo.expect_event("close", timeout=15000):
            solo.click(".ctx-menu .lbl:text-is('Return to the main window')")
        page.wait_for_function("() => [...document.querySelectorAll('#tabbar .tab')].some((t) => t.innerText.includes('kupci'))", timeout=15000)
        ok(tabs(page) == before, f"2. back at its place: {tabs(page)}")
        ok(page.locator(f"{A} .dp-body .grid-rows .row").count() == n_detail, "2. with its detail")
        # ---- 3. the Window menu: the other windows
        page.locator(".tab:has-text('Query 2')").click()
        solo = move()
        solo.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        raised = []
        solo.on("console", lambda m: raised.append(m.text) if m.text == "dbw:raise" else None)
        page.wait_for_timeout(4500)                    # (its sign of life, the list of the main window)
        page.click("#menubar .mb-item[data-menu='Window']")
        page.wait_for_selector(".ctx-menu .item:has-text('Other windows')")
        ok(page.locator(".ctx-menu .item:has-text('Query 2')").count() >= 1, "3. Window: the other window is listed")
        shot(page, "v150_window_menu")
        page.locator(".ctx-menu .item:has(.ico:text-is('⧉')):has-text('Query 2')").last.click()
        page.wait_for_timeout(800)
        ok(raised, "3. a click brings it to the front")
        # ---- 4. dragged from that window into the strip of the main window
        data = solo.evaluate("""() => { const dt = new DataTransfer(); const b = document.querySelector('#tabbar .tab');
            b.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: dt })); return dt.getData('application/x-datakrator-tab'); }""")
        ok(json.loads(data)["title"] == "Query 2", "4. the tab is dragged with what it is")
        n_main = page.locator("#tabbar .tab").count()
        with solo.expect_event("close", timeout=15000):
            page.evaluate("""(data) => { const bar = document.querySelector('#tabbar'); const first = bar.querySelectorAll('.tab')[1].getBoundingClientRect();
                const dt = new DataTransfer(); dt.setData('application/x-datakrator-tab', data);
                const at = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: first.left + 3, clientY: first.top + 5 };
                bar.dispatchEvent(new DragEvent('dragover', at)); bar.dispatchEvent(new DragEvent('drop', at)); }""", data)
        page.wait_for_function(f"() => document.querySelectorAll('#tabbar .tab').length === {n_main + 1}", timeout=15000)
        ok(tabs(page)[1] == "Query 2", f"4. dropped into the strip, at the place of the drop: {tabs(page)}")
        # ---- 5. the import into a CSV file open in another program
        made.append(api("connections/save", {"cfg": {"name": "V150 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        open(f"{WORK}/csv/.~lock.cene.csv#", "w").write(",Ana Kovač,PC,26.12.2026 11:00,file:///x;\n")
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V150 CSV')")
        page.wait_for_timeout(800)
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/src/cene.csv")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t", timeout=30000)
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.locator(f"{P} .tool-db:has-text('V150 CSV')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        for _ in range(3):                                                # Sheets, Options → Order & checks
            page.click(f"{A} .tool-foot button.primary")
            page.wait_for_timeout(600)
        page.wait_for_selector(f"{P} .tool-lockwarn", timeout=15000)
        warn = page.inner_text(f"{P} .tool-lockwarn")
        ok("cene.csv is open in LibreOffice (Ana Kovač)" in warn, f"5. the import warns: {warn[:90]!r}")
        shot(page, "v150_import_lock")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_timeout(800)
        ok(page.locator(f"{A} .tool-msg:has-text('close it there first')").count() == 1, "5. and does not start")
        os.unlink(f"{WORK}/csv/.~lock.cene.csv#")
        try:                                  # (since 1.52 the bar also goes away by itself)
            page.click(f"{P} .tool-lockwarn button:has-text('Check again')", timeout=2000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_selector(f"{P} .tool-lockwarn", state="detached", timeout=10000)
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-report", timeout=30000)
        text = open(f"{WORK}/csv/cene.csv", encoding="utf-8").read()
        ok("C3" in text and "D4" in text, "5. closed there: the import runs, the rows are in the file")
    finally:
        try:
            os.unlink(f"{WORK}/csv/.~lock.cene.csv#")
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
