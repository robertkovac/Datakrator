# Browser UI test v1.33 – system file dialogs (SQL Query Open / Save as, Restore: new database Browse, Backup: saving
# the log), the log in the Backup result, the kinds of a new database inside its dialog, Search in database:
# "Open in table" goes to the found row.
# Starts its own server on :8766 with a virtual X display (Xvfb); the system dialog (Qt) is answered by typing into it
# through XTest (tests/xtype.py). Skipped without Xvfb.
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if not shutil.which("Xvfb"):
    print("SKIPPED – no Xvfb")
    print("VSI TESTI v1.33 USPEŠNI")
    sys.exit(0)
WORK = "/tmp/dbwtest/v133"
shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(WORK)
ENV = dict(os.environ, DISPLAY=":98", HOME="/tmp/dbwtest/home")
xvfb = subprocess.Popen(["Xvfb", ":98", "-screen", "0", "1280x900x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
srv = subprocess.Popen([sys.executable, "-m", "datakrator.web", "--no-browser", "--port", "8766"], cwd=ROOT, env=ENV,
                       stdout=open("/tmp/dbwtest/server133.log", "w"), stderr=subprocess.STDOUT)
time.sleep(2.5)


def answer(path, wait=4.5):
    """type the path into the system dialog that is open now, and press Enter"""
    time.sleep(wait)
    subprocess.run([sys.executable, os.path.join(HERE, "xtype.py"), "--select-all", path], env=ENV, check=True)


errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def menu(page, top, item):
    page.click(f"#menubar .mb-item[data-menu='{top}']")
    page.wait_for_selector(".ctx-menu .item")
    page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")


try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        page = b.new_page(viewport={"width": 1500, "height": 950})
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto("http://localhost:8766/")
        page.wait_for_selector("#tree .trow")
        token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")

        def api(path, body):
            req = urllib.request.Request(f"http://localhost:8766/api/{path}", data=json.dumps(body).encode(),
                                         headers={"X-DBW-Token": token, "Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req).read())
        demo = next(c for c in api("connections", {}) if c["name"] == "Demo SQLite")
        api("connect", {"id": demo["id"]})
        page.reload()
        page.wait_for_selector("#tree .trow")
        created = []

        def tool(name):
            page.click("#menubar .mb-item[data-menu=Tools]")
            page.wait_for_selector(".ctx-menu")
            page.wait_for_timeout(150)
            page.click(f".ctx-menu .lbl:text-is('{name}…')")
            page.wait_for_selector(f"{P}")
        try:
            # ---- 4. SQL Query: Save as / Open with the system dialog
            page.click("#tree .trow:has-text('Demo SQLite')")
            menu(page, "Editors", "New query (SQL editor)")
            page.wait_for_selector(f"{A} .sqled textarea")
            ta = page.locator(f"{A} .sqled textarea >> nth=0")
            ta.fill("select * from kupci;")
            page.click(f"{A} .ob-save")
            answer(f"{WORK}/q1")
            page.wait_for_timeout(800)
            ok(os.path.exists(f"{WORK}/q1.sql") and open(f"{WORK}/q1.sql").read() == "select * from kupci;", "4. Save: system dialog, .sql added, written")
            ok(page.locator(".file-dlg").count() == 0, "4. no built-in dialog")
            ta.fill("select 2;")
            page.click(f"{A} .ob-saveas")
            page.click(".ctx-menu .item:has(.lbl:text-is('Save as…'))")
            answer(f"{WORK}/q2.sql")
            page.wait_for_timeout(800)
            ok(open(f"{WORK}/q2.sql").read() == "select 2;", "4. Save as: system dialog")
            menu(page, "Editors", "New query (SQL editor)")
            page.wait_for_selector(f"{A} .sqled textarea")
            page.click(f"{A} .ob-open")
            answer(f"{WORK}/q1.sql")
            page.wait_for_function("() => document.querySelector('.tab-page.active .sqled textarea').value === 'select * from kupci;'", timeout=8000)
            ok(True, "4. Open: system dialog, file loaded")

            # ---- 1. Backup: the log in the result, saved through the system dialog
            tool("Backup")
            page.click(f"{P} .tool-db:has-text('Demo SQLite')")
            page.wait_for_selector(f"{P} .tool-db.on")
            page.click(NEXT)
            page.wait_for_selector(f"{P} .tool-formats")          # 1.37: Format comes before Tables
            page.fill(f"{P} .tool-path", f"{WORK}/demo.sql")
            page.locator(f"{P} .tool-path").dispatch_event("change")
            page.click(NEXT)
            page.wait_for_selector(f"{P} .tool-trow")
            page.click(NEXT)
            page.wait_for_selector(f"{P} .tool-options")
            page.click(f"{A} .tool-foot button:has-text('Back up')")
            page.wait_for_selector(f"{P} .tool-done", timeout=60000)
            ok(page.locator(f"{P} .tool-srvmsg[open] .tool-logl").count() > 3, "1. the log is shown (open) in the result")
            shot(page, "v133_backup_result_log")
            page.click(f"{P} .tool-savelog")
            answer(f"{WORK}/demo-backup.log")
            page.wait_for_timeout(800)
            ok(os.path.exists(f"{WORK}/demo-backup.log") and "kupci" in open(f"{WORK}/demo-backup.log").read(), "1. log saved through the system dialog")

            # ---- 3. Restore → New database: the kinds inside the dialog; Browse = system dialog
            page.click(f"{A} .tool-foot button:has-text('Restore from this file')")
            page.wait_for_selector(f"{P} .tool-dumpinfo .tool-sumrow")
            page.click(NEXT)
            page.click(f"{P} .tool-newdb")
            page.wait_for_selector(".modal .tool-newdb-form")
            m = page.locator(".modal").last.bounding_box()
            r = page.locator(".modal .tool-hradios").bounding_box()
            ok(r["x"] >= m["x"] and r["x"] + r["width"] <= m["x"] + m["width"] + 1 and r["y"] >= m["y"], f"3. kinds inside the dialog {r} in {m}")
            shot(page, "v133_newdb_dialog")
            page.click(".modal .tool-pathrow button:has-text('Browse')")
            answer(f"{WORK}/restored")
            page.wait_for_function("() => document.querySelector('.modal .tool-pathrow input').value.endsWith('restored.db')", timeout=8000)
            ok(True, "3. Browse: system dialog, .db added")
            page.fill(".modal .tool-newdb-form label:has-text('Connection name') input", "T v133")
            page.click(".modal-foot button:has-text('Create')")
            page.wait_for_selector(f"{P} .tool-db.on:has-text('T v133')", timeout=20000)
            created.append(next(c["id"] for c in api("connections", {}) if c["name"] == "T v133"))

            # ---- 2. Search in database → Open in table goes to the row
            tool("Search in database")
            page.click(f"{P} .tool-db:has-text('Demo SQLite')")
            page.wait_for_selector(f"{P} .tool-db.on")
            page.click(NEXT)
            page.locator(f"{P} .tool-field input").first.fill("Kranj")
            page.click(NEXT)
            page.wait_for_selector(f"{P} .tool-trow")
            page.click(NEXT)
            page.wait_for_selector(f"{P} .tool-results", timeout=60000)
            page.click(f"{P} .tool-mrow:has-text('kupci')")
            rows = page.locator(f"{P} .tool-pickrows tbody tr")
            ok(rows.count() >= 3, f"2. sample rows ({rows.count()})")
            want = rows.nth(2).locator("td").first.inner_text()
            rows.nth(2).click()
            shot(page, "v133_search_pick")
            page.click(f"{P} .tool-openrow")
            page.wait_for_selector(f"{A} .grid-rows .row")
            page.wait_for_timeout(600)
            ok("kupci" in page.locator(".tab.active").inner_text(), "2. the table is open")
            cur = page.evaluate("""() => { const c = document.querySelector('.tab-page.active .grid-rows .c.cur, .tab-page.active .grid-rows .c.sel');
                return c ? c.parentElement.querySelector('.c').textContent.trim() : null; }""")
            shot(page, "v133_search_open_row")
            ok(cur == want, f"2. positioned on the found row (id {cur} = {want})")
            # double click on another row
            page.click(".tab:has-text('Search in database')")
            want2 = rows.nth(0).locator("td").first.inner_text()
            rows.nth(0).dblclick()
            page.wait_for_timeout(800)
            cur = page.evaluate("""() => { const c = document.querySelector('.tab-page.active .grid-rows .c.cur, .tab-page.active .grid-rows .c.sel');
                return c ? c.parentElement.querySelector('.c').textContent.trim() : null; }""")
            ok(cur == want2, f"2. double click: on row {want2} ({cur})")
        finally:
            for i in created:
                try:
                    api("disconnect", {"id": i})
                except Exception:      # noqa: BLE001
                    pass
                api("connections/delete", {"id": i})
        ok(not errors, f"no page errors {errors}")
        b.close()
finally:
    srv.kill()
    xvfb.kill()
print("VSI TESTI v1.33 USPEŠNI")
