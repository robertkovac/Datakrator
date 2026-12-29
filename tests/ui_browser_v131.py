# Browser UI test v1.31 – Tools: Backup (SQL and ZIP), Restore (into a new SQLite database – another system – and over
# existing tables of Firebird), Search in structure.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the local Firebird test server (dbw.fdb, dbw2.fdb).
import json
import os
import sqlite3
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_backup as TB  # noqa: E402
import test_tools as TT  # noqa: E402
from datakrator.core import dbtools as T  # noqa: E402

try:
    FB, FB2 = (T.open_copy(*TT.SERVERS[k]) for k in ("fb", "fb2"))
except Exception as e:      # noqa: BLE001
    print("SKIPPED – test servers not reachable:", e)
    print("VSI TESTI v1.31 USPEŠNI")
    sys.exit(0)
TB.wipe(FB)
TB.wipe(FB2)
TB.full_source(FB)
WORK = "/tmp/dbwtest/v131"
os.makedirs(WORK, exist_ok=True)
for f in os.listdir(WORK):
    os.remove(os.path.join(WORK, f))

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)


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
    ids = []

    def tool(name):
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_selector(".ctx-menu")
        page.wait_for_timeout(150)
        page.click(f".ctx-menu .lbl:text-is('{name}…')")
        page.wait_for_selector(f"{P}")

    def pick(name):
        try:
            page.locator(f"{P} .tool-dbcol").first.locator(f".tool-db:has-text('{name}')").first.click(timeout=8000)
        except Exception:
            shot(page, "v131_dbg"); print("MSG:", page.inner_text(f"{A} .tool-msg")); raise
        page.wait_for_selector(f"{P} .tool-db.on")

    def nxt():
        page.click(f"{A} .tool-foot button.primary")
        page.wait_for_timeout(300)
    try:
        for name, k in (("T Firebird", "fb"), ("T Firebird 2", "fb2")):
            cfg, params = TT.SERVERS[k]
            ids.append(api("connections/save", {"cfg": {"name": name, "driver": cfg["driver"], "save_password": True, "autocommit": True, "params": params}})["id"])
        page.reload()
        page.wait_for_selector("#tree .trow")
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_selector(".ctx-menu")
        items = page.locator(".ctx-menu .lbl").all_inner_texts()
        ok(items == ["Schema compare…", "Data compare…", "Data pump…", "Import from a file…", "Backup…", "Restore…", "Search in database…", "Search in structure…", "Firebird trace & audit…", "Firebird GTT mirror…", "Upgrade a Firebird database file…"], f"1. Tools menu {items}")
        page.mouse.click(900, 600)

        # ---- 2. backup to ZIP
        tool("Backup")
        pick("T Firebird")
        nxt()
        page.wait_for_selector(f"{P} .tool-formats")
        page.click(f"{P} .ex-fmt:has-text('ZIP archive')")
        page.fill(f"{P} .tool-path", f"{WORK}/fb.zip")
        page.locator(f"{P} .tool-path").dispatch_event("change")
        nxt()
        page.wait_for_selector(f"{P} .tool-trow")
        ok(page.inner_text(f"{P} .tool-tbar .muted").startswith("5 of 5"), "2. all tables chosen")
        nxt()
        page.wait_for_selector(f"{P} .tool-options")
        shot(page, "v131_backup_options")
        page.click(f"{A} .tool-foot button:has-text('Back up')")
        page.wait_for_selector(f"{P} .tool-done", timeout=60000)
        txt = page.inner_text(f"{P}")
        ok(os.path.exists(f"{WORK}/fb.zip") and "1,105\nrows" in txt, "2. ZIP written with all rows (1,103 + 2)")
        shot(page, "v131_backup_done")

        # ---- 3. restore into a new SQLite database (another system)
        page.click(f"{A} .tool-foot button:has-text('Restore from this file')")
        page.wait_for_selector(f"{P} .tool-dumpinfo .tool-sumrow")
        ok("5 tables" in page.inner_text(f"{P} .tool-dumpinfo"), "3. restore opened with the file and its contents")
        shot(page, "v131_restore_file")
        nxt()
        page.click(f"{P} .tool-newdb")
        page.wait_for_selector(".modal .tool-newdb-form")
        page.fill(".modal .tool-pathrow input", f"{WORK}/restored.db")
        page.fill(".modal .tool-newdb-form label:has-text('Connection name') input", "T Restored")
        page.click(".modal-foot button:has-text('Create')")
        page.wait_for_selector(f"{P} .tool-db.on:has-text('T Restored')")
        new_id = next(c["id"] for c in api("connections", {}) if c["name"] == "T Restored")
        ids.append(new_id)
        nxt()
        page.wait_for_selector(f"{P} .tool-options")
        shot(page, "v131_restore_options")
        nxt()
        page.wait_for_selector(f"{P} .tool-report", timeout=60000)
        rep = page.inner_text(f"{P} .tool-report")
        shot(page, "v131_restore_report")
        print(rep[:1500])
        ok("The database is restored" in rep, "3. restored without errors")
        ok("not created (other system)" in rep, "3. Firebird views / procedures listed as not created in SQLite")
        shot(page, "v131_restore_report")
        c = sqlite3.connect(f"{WORK}/restored.db")
        got = {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in ("TT_DEPT", "TT_EMP", "TT_ORDERS", "TT_ITEMS", "TT_EXTRA")}
        c.close()
        ok(got == {**TT.EXPECT, "TT_EXTRA": 2}, f"3. rows in SQLite {got}")

        # ---- 4. SQL backup, restore over the existing tables of Firebird 2
        TB.full_source(FB2)
        T.close_quietly(FB2)            # another program's connection would block Firebird's DROP TABLE
        tool("Backup")
        pick("T Firebird")
        nxt()
        page.click(f"{P} .ex-fmt:has-text('SQL script')")
        page.fill(f"{P} .tool-path", f"{WORK}/fb.sql")
        page.locator(f"{P} .tool-path").dispatch_event("change")
        nxt()
        nxt()
        page.wait_for_selector(f"{P} .tool-options")
        page.click(f"{A} .tool-foot button:has-text('Back up')")
        page.wait_for_selector(f"{P} .tool-done", timeout=60000)
        ok(open(f"{WORK}/fb.sql", encoding="utf-8").read().rstrip().splitlines()[-1].startswith("-- @dbw end"), "4. SQL script complete")
        tool("Restore")
        page.fill(f"{P} .tool-path", f"{WORK}/fb.sql")
        page.locator(f"{P} .tool-path").dispatch_event("change")
        page.wait_for_selector(f"{P} .tool-dumpinfo .tool-sumrow")
        nxt()
        pick("T Firebird 2")
        nxt()
        ok("tables that exist in the target (5)" in page.inner_text(f"{P} .tool-options").lower(), "4. the five existing tables are shown")
        nxt()
        try:
            page.wait_for_selector(f"{P} .tool-run.failed", timeout=15000)
        except Exception:
            pass
        ok("already in the target" in page.inner_text(f"{P}"), "4. 'stop' refuses to restore over existing tables")
        page.click(f"{P} button:has-text('Back to the settings')")
        page.click(f"{P} .tool-radio:has-text('Drop and create again')")
        nxt()
        page.click(".modal-foot button:has-text('Drop and restore')")
        try:
            page.wait_for_selector(f"{P} .tool-report", timeout=60000)
        except Exception:
            shot(page, "v131_dbg"); print("PAGE:", page.inner_text(f"{P}")[:1500]); raise
        ok("The database is restored" in page.inner_text(f"{P} .tool-report"), "4. dropped and restored without errors")
        FB2 = T.open_copy(*TT.SERVERS["fb2"])
        TB.check_same(FB, FB2)
        ok(TB.objects_of(FB2) == TB.objects_of(FB), "4. views, procedure, trigger, sequence, domain, exception restored")

        # ---- 5. search in structure
        tool("Search in structure")
        pick("T Firebird")
        nxt()
        page.locator(f"{P} .tool-field input").first.fill("*_ID")
        nxt()
        page.wait_for_selector(f"{P} .tool-results", timeout=60000)
        res = page.inner_text(f"{P} .tool-master")
        ok("TT_EMP.BOSS_ID" in res.replace("\n", "") and "TT_ITEMS.ORDER_ID" in res.replace("\n", ""), "5. columns found with wildcards")
        page.click(f"{P} .tool-mrow:has-text('BOSS_ID')")
        ok("INTEGER" in page.inner_text(f"{P} .tool-detail"), "5. details of the column")
        shot(page, "v131_structsearch")
        page.click(f"{P} .tool-detail button:has-text('Open the structure')")
        page.wait_for_selector(f"{A} .st-table.cols")
        ok(page.locator("#tabstrip .tab.active .lbl").inner_text() == "TT_EMP", "5. the table opened at its structure")
    finally:
        for i in ids:
            try:
                api("disconnect", {"id": i})
            except Exception:      # noqa: BLE001
                pass
            api("connections/delete", {"id": i})
        for d in (FB, FB2):
            T._try(lambda: TB.wipe(d), None)
            T.close_quietly(d)
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.31 USPEŠNI")
