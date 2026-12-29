# Browser UI test v1.49 – a query moved with how its grid shows the results (sorting, filter, search, a computed
# column, widths); a table moved with its changes not committed (Commit in the new window writes them); a tab pulled
# out of the strip opens in a new window; reloading such a window keeps its tab; the SQL editor warns before a
# change of a file that another program has open; windows open when the program closed are opened again.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import shutil
import sqlite3
import urllib.request

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
R = ".tab-page.active .vs-bottom .subpage.active"
WORK = "/tmp/dbwtest/v149"
DEMO = "/tmp/dbwtest/demo.db"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
with open(f"{WORK}/csv/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nA1;1,50\nB2;3,20\n")


def grid_text(pg, sel):
    return pg.evaluate(f"""() => [...document.querySelectorAll('{sel} .grid-rows .row')].slice(0, 5)
        .map((r) => [...r.querySelectorAll('.c')].map((c) => c.innerText).join('|'))""")


def headers(pg, sel):
    return pg.evaluate(f"() => [...document.querySelectorAll('{sel} .grid-header .hc .hn, {sel} .grid-header .hcell .name')].map((x) => x.innerText)")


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
        # ---- 1. a query: its grid as it is shown
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT id, naziv, mesto, popust FROM kupci")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(f"{R} .grid-rows .row", timeout=20000)
        # sorted by popust descending, Maribor excluded, the search 'd.o.o', a computed column
        page.locator(f"{R} .grid-rows .c[data-r='0'][data-c='3']").click()
        page.click(f"{R} .grid-toolbar button[title^='Sort the current column descending']")
        page.locator(f"{R} .grid-rows .c[data-c='2']:text-is('Maribor')").first.click()
        page.click(f"{R} .grid-toolbar button[title^='Exclude the selected value']")
        page.fill(f"{R} .grid-toolbar input.search", "d.o.o")
        page.wait_for_timeout(400)
        page.click(f"{R} .grid-toolbar button:has-text('New column')")
        page.wait_for_selector(".modal .formula-input")
        page.locator(".modal input.input").first.fill("Dvojni")
        page.fill(".modal .formula-input", "=[@popust]*2")
        page.click(".modal button:has-text('Add column')")
        page.wait_for_timeout(400)
        before_rows = grid_text(page, R)
        before_info = page.inner_text(f"{R} .grid-info")
        ok(all("Maribor" not in r for r in before_rows) and len(before_rows) > 0, f"1. sorted, filtered, searched: {before_info!r}")
        solo = move()
        solo.wait_for_selector(f"{R} .grid-rows .row", timeout=20000)
        solo.wait_for_timeout(500)
        after_rows = grid_text(solo, R)
        ok(after_rows == before_rows, f"1. the same rows in the same order there: {after_rows[:2]}")
        ok(solo.inner_text(f"{R} .grid-info") == before_info, f"1. the same count with the filter ({before_info!r})")
        ok(solo.input_value(f"{R} .grid-toolbar input.search") == "d.o.o", "1. with the search")
        ok("Dvojni" in solo.inner_text(f"{R} .grid-header"), "1. with the computed column")
        shot(solo, "v149_query_view")
        solo.close()
        page.wait_for_timeout(2500)          # (closed well before the main window: not opened again later)
        # ---- 2. a table with changes not committed
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('kupci')")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        cell = page.locator(f"{A} .grid-rows .c[data-r='0'][data-c='2']")
        cell.dblclick()
        page.keyboard.press("Control+a")
        page.keyboard.type("Ptuj v149")
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{A} .dv-pending:has-text('1 unsaved'), {A} :text('1 unsaved')")
        solo = move()
        solo.wait_for_selector(f"{A} .grid-rows .row", timeout=20000)
        solo.wait_for_selector(f"{A} :text('1 unsaved')", timeout=10000)
        ok("Ptuj v149" in solo.inner_text(f"{A} .grid-rows"), "2. the table moved with its change not committed")
        page.wait_for_function("() => ![...document.querySelectorAll('.tab')].some((t) => t.innerText.includes('kupci'))", timeout=10000)
        ok(True, "2. the first window let it go (without asking)")
        shot(solo, "v149_table_pending")
        solo.click(f"{A} button:has-text('Commit')")
        solo.wait_for_function("() => !document.body.innerText.includes('1 unsaved')", timeout=10000)
        db = sqlite3.connect(DEMO)
        mesto = db.execute("SELECT mesto FROM kupci ORDER BY id LIMIT 1").fetchone()[0]
        db.close()
        ok(mesto == "Ptuj v149", f"2. Commit in the new window wrote it ({mesto!r})")
        # ---- 3. reloading such a window keeps its tab
        solo.reload()
        solo.wait_for_selector(f"{A} .grid-rows .row", timeout=20000)
        ok(solo.locator(".tab").count() == 1 and "kupci" in solo.inner_text(".tab.active"), "3. reloaded (F5): the tab is still there")
        solo.close()
        page.wait_for_timeout(2500)
        # ---- 4. a tab pulled out of the strip
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT 149 AS v")
        box = page.locator(".tab.active").bounding_box()
        page.mouse.move(box["x"] + 20, box["y"] + 10)
        page.mouse.down()
        page.mouse.move(box["x"] + 40, box["y"] + 60, steps=4)
        page.mouse.move(box["x"] + 80, box["y"] + 260, steps=6)
        ok(page.locator(".tab-tear").count() == 1, "4. pulled down: 'Release to open in a new window'")
        shot(page, "v149_tear_out")
        with ctx.expect_page() as info:
            page.mouse.up()
        pulled = info.value
        pulled.on("pageerror", lambda e: errors.append(f"pulled pageerror: {e}"))
        pulled.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        ok(pulled.input_value(f"{A} .sqled textarea") == "SELECT 149 AS v", "4. released: the tab in a new window")
        ok(page.locator(".tab-tear").count() == 0, "4. the hint is gone")
        # ---- 5. the SQL editor: a change of a file open in another program
        made.append(api("connections/save", {"cfg": {"name": "V149 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        open(f"{WORK}/csv/.~lock.cene.csv#", "w").write(",Ana Kovač,PC,26.12.2026 11:00,file:///x;\n")
        page.bring_to_front()
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V149 CSV')")
        page.wait_for_timeout(800)
        page.locator("#tree .trow:has-text('V149 CSV')").first.click()
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("UPDATE cene SET cena = 9 WHERE sifra = 'A1'")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(".modal:has-text('A file is in use')", timeout=10000)
        txt = page.inner_text(".modal")
        ok("cene.csv is open in LibreOffice (Ana Kovač)" in txt, f"5. warned before running: {txt[:120]!r}")
        page.wait_for_timeout(400)
        shot(page, "v149_sql_lock")
        page.click(".modal button:has-text('Cancel')")
        page.wait_for_timeout(500)
        ok("1,50" in open(f"{WORK}/csv/cene.csv", encoding="utf-8").read(), "5. cancelled: nothing ran")
        os.unlink(f"{WORK}/csv/.~lock.cene.csv#")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        for _ in range(40):
            if "A1;9" in open(f"{WORK}/csv/cene.csv", encoding="utf-8").read():
                break
            page.wait_for_timeout(250)
        ok(page.locator(".modal:has-text('A file is in use')").count() == 0 and "A1;9" in open(f"{WORK}/csv/cene.csv", encoding="utf-8").read(),
           "5. closed there: it runs without asking, written to the file")
        page.locator(f"{A} .sqled textarea").fill("SELECT * FROM cene")
        page.keyboard.press("Control+Enter")
        page.wait_for_timeout(500)
        ok(page.locator(".modal:has-text('A file is in use')").count() == 0, "5. a SELECT is not checked")
        # ---- 6. windows open when the program closed are opened again
        pulled.wait_for_timeout(4500)          # (a sign of life of the window)
        page.close()                           # the main window closes first, the other one with it
        pulled.close()
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        with ctx.expect_page(timeout=20000) as info:
            page.goto("http://localhost:8765/")
            page.wait_for_selector("#tree .trow")
            page.wait_for_timeout(1500)
            if page.locator(".reopen-bar button.btn").count():         # (the browser blocked it: one click opens it)
                page.click(".reopen-bar button.btn")
        again = info.value
        again.on("pageerror", lambda e: errors.append(f"again pageerror: {e}"))
        again.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        ok(again.input_value(f"{A} .sqled textarea") == "SELECT 149 AS v", "6. the window open at the close is opened again, with its tab")
        ok(len(ctx.pages) == 2, f"6. only that one (not those closed before): {len(ctx.pages)} pages")
        again.close()
        page.wait_for_timeout(4500)
        page.reload()
        page.wait_for_selector("#tree .trow")
        page.wait_for_timeout(1500)
        ok(len(ctx.pages) == 1 and page.locator(".reopen-bar").count() == 0, "6. once: a later start does not open it again")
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
