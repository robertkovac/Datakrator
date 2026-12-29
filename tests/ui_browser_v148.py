# Browser UI test v1.48 – the whole state of a tab in another window: a query with its results (the loaded rows, and
# more rows read from the same cursor there), a tool on its step with its choices, a running import taken over (the
# report comes in the new window); Return to the main window; the warning of a table whose file is open in another
# program; comparing two saved trace sessions without a trace.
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
WORK = "/tmp/dbwtest/v148"
DEMO = "/tmp/dbwtest/demo.db"
BASE = "/tmp/dbwtest/home/.datakrator/trace-baselines"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
with open(f"{WORK}/velika.csv", "w", encoding="utf-8") as f:            # big enough for a run of a few seconds
    f.write("id;naziv;cena\n")
    for i in range(150_000):
        f.write(f"{i};Artikel {i};{i % 97},5\n")
with open(f"{WORK}/csv/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nA1;1,50\nB2;3,20\n")
os.makedirs(BASE, exist_ok=True)
EV = ("{ts} (1:0x1) EXECUTE_STATEMENT_FINISH\n\t/data/x.fdb (ATT_7, SYSDBA:NONE, NONE, TCPv4:127.0.0.1/1)\n\t/usr/bin/app:1\n"
      "\t\t(TRA_9, READ_COMMITTED | WAIT | READ_WRITE)\n\nStatement {n}:\n" + "-" * 79 + "\n{sql}\n" + "^" * 79 + "\n1 records fetched\n      {ms} ms, 3 fetch(es)\n")
for name, ms in (("v148 pred", 10), ("v148 po", 40)):
    with open(f"{BASE}/{name}.log", "w", encoding="utf-8") as f:
        f.write("\n".join(EV.format(ts=f"2026-12-20T10:00:0{i}.0000", n=i + 1, sql=f"SELECT * FROM ARTIKLI WHERE ID = {i}", ms=ms) for i in range(4)))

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

    def move(tab_sel=".tab.active"):
        page.locator(tab_sel).click(button="right")
        page.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            page.click(".ctx-menu .lbl:text-is('Open in a new window')")
        s = info.value
        s.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
        return s
    made = []
    try:
        # ---- 1. a query with its results
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} label.lbl-inline:has-text('Rows:') select").select_option("1000")
        page.locator(f"{A} .sqled textarea").fill("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2500) SELECT i FROM n;\nSELECT COUNT(*) AS n FROM kupci;")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Shift+Enter")
        page.wait_for_selector(f"{A} .vs-bottom .subtab:text-is('Result 2')", timeout=20000)
        page.click(f"{A} .vs-bottom .subtab:text-is('Result 1')")
        loaded = page.evaluate("document.querySelector('.tab-page.active .vs-bottom .subpage.active .grid-info')?.innerText || ''")
        ok("1,000" in loaded and "only the first" in loaded, f"1. the first 1,000 of 2,500 rows loaded: {loaded!r}")
        solo = move()
        solo.wait_for_selector(".tab-page.active .vs-bottom .subtab:text-is('Result 2')", timeout=20000)
        ok(solo.locator(".tab-page.active .vs-bottom .subtab.active").inner_text() == "Result 1", "1. the results are there, the same one shown")
        info = solo.evaluate("document.querySelector('.tab-page.active .vs-bottom .subpage.active .grid-info').innerText")
        ok("1,000" in info and "only the first" in info, f"1. with the rows loaded so far: {info!r}")
        msgs = solo.evaluate("[...document.querySelectorAll('.tab-page.active .messages .msg')].length")
        ok(msgs >= 2, f"1. and the messages ({msgs})")
        solo.click(".tab-page.active .vs-bottom .subpage.active button:text-is('Load all')")
        solo.wait_for_function("() => (document.querySelector('.tab-page.active .vs-bottom .subpage.active .grid-info')?.innerText || '').includes('2,500')", timeout=15000)
        ok(True, "1. the rest of the rows read there from the same cursor of the server")
        shot(solo, "v148_query_results")
        # ---- 2. Return to the main window
        n_main = page.locator(".tab").count()
        solo.locator(".tab.active").click(button="right")
        solo.wait_for_selector(".ctx-menu")
        with solo.expect_event("close", timeout=15000):
            solo.click(".ctx-menu .lbl:text-is('Return to the main window')")
        page.wait_for_function(f"() => document.querySelectorAll('.tab').length === {n_main + 1}", timeout=15000)
        ok(page.locator(".toast:has-text('is back in this window')").count() >= 1, "2. Return to the main window: the tab is back")
        ok("2,500" in page.evaluate("document.querySelector('.tab-page.active .vs-bottom .subpage.active .grid-info')?.innerText || ''"),
           "2. with its results (all 2,500 rows now)")
        # ---- 3. a tool on its step, with its choices
        page.keyboard.press("Control+Alt+Shift+I")
        page.wait_for_selector(f"{P} .imp-path")
        page.fill(f"{P} .imp-path", f"{WORK}/velika.csv")
        page.press(f"{P} .imp-path", "Tab")
        page.click(f"{P} .tool-actions button:has-text('Read the file')")
        page.wait_for_selector(f"{P} .imp-t", timeout=30000)
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.locator(f"{P} .tool-db:has-text('Demo SQLite')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_selector(f"{P} .tool-trow")
        page.locator(f"{P} .tool-trow:has-text('velika') .tool-open").first.click()
        d = page.locator(f"{P} .tool-trow.open:has-text('velika') + .tool-tdetail")
        d.locator(".tool-field:has-text('Target table') input").fill("velika_uvoz")
        d.locator(".tool-field:has-text('Target table') input").press("Tab")
        page.wait_for_timeout(300)
        solo = move()
        try:
            solo.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tool-trow", timeout=20000)
        except Exception:
            shot(solo, "v148_fail")
            print("STATUS", solo.inner_text("body")[:1500])
            raise
        ok(solo.locator(".tab-page.active .tool-stepper .ex-step.on").first.inner_text().find("Sheets") >= 0
           or "Sheets" in solo.inner_text(".tab-page.active .tool-head"), "3. the tool in the new window on the same step (Sheets)")
        ok("velika_uvoz" in solo.inner_text(".tab-page.active .tool-page:not([hidden])"), "3. with its choices (the target table)")
        # ---- 4. the run: started there, moved once more while it runs – the report comes in the third window
        solo.click(".tab-page.active .tool-foot button.primary")
        solo.click(".tab-page.active .tool-foot button.primary")
        solo.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tool-review", timeout=60000)
        solo.locator(".tab-page.active .tool-foot select, .tab-page.active .tool-page:not([hidden]) select").count()
        solo.click(".tab-page.active .tool-foot button:has-text('Start the import')")
        solo.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tool-bar-fill", timeout=20000)
        solo.locator(".tab.active").click(button="right")
        solo.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            solo.click(".ctx-menu .lbl:text-is('Open in another new window')")
        third = info.value
        third.on("pageerror", lambda e: errors.append(f"third pageerror: {e}"))
        third.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tool-report", timeout=120000)
        ok(True, "4. a running import moved to another window: it goes on there, the report comes there")
        db = sqlite3.connect(DEMO)
        n = db.execute("SELECT COUNT(*) FROM velika_uvoz").fetchone()[0]
        db.close()
        ok(n == 150_000, f"4. all rows once ({n})")
        shot(third, "v148_import_report")
        third.close()
        # ---- 5. a table whose file is open in another program
        made.append(api("connections/save", {"cfg": {"name": "V148 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        open(f"{WORK}/csv/.~lock.cene.csv#", "w").write(",Ana Kovač,PC,26.12.2026 11:00,file:///x;\n")
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V148 CSV')")
        page.locator("#tree .trow:has-text('V148 CSV')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_function("() => document.querySelector('#tree').innerText.includes('Tables')")
        page.locator("#tree .tnode:has-text('V148 CSV') .trow:has-text('Tables')").last.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('cene')")
        page.locator("#tree .trow:has-text('cene')").last.dblclick()
        page.wait_for_selector(f"{A} .lock-bar:not([hidden])", timeout=15000)
        bar = page.inner_text(f"{A} .lock-bar")
        ok("cene.csv is open in LibreOffice (Ana Kovač)" in bar, f"5. warned before editing: {bar!r}")
        shot(page, "v148_lock_bar")
        page.locator(f"{A} .grid-rows .c[data-r='0'][data-c='0']").click()
        page.keyboard.press("F1")
        page.wait_for_selector(".help-content img[src*='files-lock-bar']", state="attached", timeout=10000)
        ok(True, "5. F1 on the grid of a file: the guide of the files, with the warning")
        page.click(".help-modal .modal-foot button:has-text('Close')")
        os.unlink(f"{WORK}/csv/.~lock.cene.csv#")
        btn = page.locator(f"{A} .lock-bar:not([hidden]) button:has-text('Check again')")
        if btn.count():                     # (since 1.52 the bar also goes away by itself within a few seconds)
            try:
                btn.click(timeout=2000)
            except Exception:  # noqa: BLE001
                pass
        page.wait_for_selector(f"{A} .lock-bar[hidden]", state="attached", timeout=10000)
        ok(True, "5. closed there: the warning goes away")
        # ---- 6. two saved trace sessions side by side, without a trace
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+T")
        page.wait_for_selector(f"{A} .tool-foot .tr-cmpsessions")
        page.click(f"{A} .tool-foot .tr-cmpsessions")
        page.wait_for_selector(".tr-cmpdlg .tr-cmpdlg-sel")
        sels = page.locator(".tr-cmpdlg .tr-cmpdlg-sel")
        sels.nth(0).select_option("v148 pred")
        sels.nth(1).select_option("v148 po")
        page.wait_for_selector(".tr-cmpdlg .tr-cmpgrid tbody tr")
        row = page.locator(".tr-cmpdlg .tr-cmpgrid tbody tr").first.locator("td").all_inner_texts()
        ok(row[1:6] == ["4", "4", "10", "40", "+300 %"], f"6. compared without a trace: {row[1:6]}")
        ok("1 slower" in page.inner_text(".tr-cmpdlg .tr-cmpdlg-sum"), "6. the summary: 1 slower")
        shot(page, "v148_compare_sessions")
        page.click(".tr-cmpdlg .modal-foot button:text-is('Close')")
    finally:
        for name in ("v148 pred", "v148 po"):
            try:
                os.unlink(f"{BASE}/{name}.log")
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
