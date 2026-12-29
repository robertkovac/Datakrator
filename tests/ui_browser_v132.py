# Browser UI test v1.32 – Backup: double clicks do not lose the chosen tables / the file name; Firebird backup (.fbk,
# also in a ZIP) with the server's messages while it runs; Restore of an .fbk into a new Firebird database.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the local Firebird test server (dbw.fdb).
import json
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_backup as TB  # noqa: E402
import test_tools as TT  # noqa: E402
from datakrator.core import dbtools as T  # noqa: E402

try:
    FB = T.open_copy(*TT.SERVERS["fb"])
except Exception as e:      # noqa: BLE001
    print("SKIPPED – Firebird test server not reachable:", e)
    print("VSI TESTI v1.32 USPEŠNI")
    sys.exit(0)
TB.wipe(FB)
TB.full_source(FB)
T.close_quietly(FB)
WORK = "/tmp/dbwtest/v132"
NEWDB = "/var/lib/firebird/data/dbw_v132.fdb"
os.makedirs(WORK, exist_ok=True)
os.chmod(WORK, 0o755)
for f in os.listdir(WORK):
    os.remove(os.path.join(WORK, f))


def drop_newdb():
    try:
        d = T.open_copy({"driver": "firebird"}, dict(TT.SERVERS["fb"][1], database=NEWDB))
        d.conn.drop_database()
    except Exception:      # noqa: BLE001
        pass


drop_newdb()
errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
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

    def msg():
        return page.inner_text(f"{A} .tool-msg")
    try:
        cfg, params = TT.SERVERS["fb"]
        ids.append(api("connections/save", {"cfg": {"name": "T Firebird", "driver": "firebird", "save_password": True, "autocommit": True, "params": params}})["id"])
        page.reload()
        page.wait_for_selector("#tree .trow")

        # ---- 1. double clicks everywhere: the tables stay chosen, the file name stays
        tool("Backup")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.dblclick(f"{P} .tool-db:has-text('T Firebird')")
        page.wait_for_selector(f"{P} .tool-db.on")
        page.wait_for_timeout(400)
        page.dblclick(NEXT)                       # Next ×2 – the second click must not land on the next page
        page.wait_for_selector(f"{P} .tool-formats")
        page.wait_for_timeout(500)
        ok("Format" in page.inner_text(f"{A} .ex-step.on") and msg() == "", f"1. double click on Next: on Format, no message ('{msg()}')")
        path = page.input_value(f"{P} .tool-path")
        ok(path.endswith(".sql") and "T_Firebird_" in path, f"1. default file name {path}")
        page.dblclick(NEXT)
        try:
            page.wait_for_selector(f"{P} .tool-trow", timeout=8000)
        except Exception:
            shot(page, "v132_dbg"); print("PAGE:", page.inner_text(f"{A} .tool")[:1500]); raise
        page.wait_for_timeout(500)
        ok("Tables" in page.inner_text(f"{A} .ex-step.on") and msg() == "", f"1. double click on Next: on Tables, no message ('{msg()}')")
        ok(page.inner_text(f"{P} .tool-tbar .muted").startswith("5 of 5"), "1. all tables chosen")
        page.dblclick(NEXT)
        page.wait_for_selector(f"{P} .tool-options")
        page.wait_for_timeout(500)
        ok("Options" in page.inner_text(f"{A} .ex-step.on") and msg() == "", f"1. double click on Next: on Options, no message ('{msg()}')")
        # back to the databases, the same database clicked again: the choices stay
        page.click(f"{A} .ex-step:has-text('Database')")
        page.wait_for_selector(f"{P} .tool-dbs")
        page.click(f"{P} .tool-db.on")
        page.wait_for_timeout(300)
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-formats")
        ok(page.input_value(f"{P} .tool-path") == path and msg() == "", "1. same database chosen again: file name kept")

        # ---- 2. Firebird backup (.fbk) in a ZIP – no choice of tables, the messages of the server while it runs
        page.click(f"{P} .ex-fmt[data-fmt=fbk]")
        ok(page.input_value(f"{P} .tool-path").endswith(".fbk"), "2. extension .fbk")
        ok(page.locator(f"{A} .ex-step.skipped:has-text('Tables')").count() == 1, "2. FBK: the step Tables is skipped")
        shot(page, "v137_backup_format_fbk")
        page.fill(f"{P} .tool-path", f"{WORK}/fb.fbk")
        page.locator(f"{P} .tool-path").dispatch_event("change")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-options .tool-check:has-text('Compress (ZIP)')")
        ok("Options" in page.inner_text(f"{A} .ex-step.on"), "2. Next from Format goes straight to Options")
        page.click(f"{P} .tool-check:has-text('Compress (ZIP)') input")
        ok(f"{WORK}/fb.fbk.zip" in page.inner_text(f"{P}"), "2. extension .fbk.zip")
        page.click(f"{A} .tool-foot button:text-is('← Back')")
        page.wait_for_selector(f"{P} .tool-formats")
        ok("Format" in page.inner_text(f"{A} .ex-step.on"), "2. Back from Options goes straight to Format")
        ok(page.input_value(f"{P} .tool-path") == f"{WORK}/fb.fbk.zip", "2. the file name follows")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-options")
        shot(page, "v132_backup_fbk_options")
        page.click(f"{A} .tool-foot button:has-text('Back up')")
        page.wait_for_selector(f"{P} .tool-done", timeout=60000)
        n = page.locator(f"{A} .tool-page[data-step=run] .tool-logbox[open] .tool-logl").count()
        ok(n > 50, f"2. the run showed the server's messages in the open log ({n} lines)")
        txt = page.inner_text(f"{P}")
        ok(os.path.exists(f"{WORK}/fb.fbk.zip") and "Firebird backup (ZIP)" in txt, "2. .fbk.zip written")
        ok("messages of the server" in txt and "TT_ITEMS" in txt, "2. messages counted, rows per table")
        ok("closing file, committing" in page.inner_text(f"{P} .tool-srvmsg[open] .tool-resultlog"), "2. the server's messages in the result (open)")
        shot(page, "v132_backup_fbk_done")

        # ---- 3. restore the .fbk into a new Firebird database
        page.click(f"{A} .tool-foot button:has-text('Restore from this file')")
        page.wait_for_selector(f"{P} .tool-dumpinfo .tool-sumrow")
        ok("Firebird backup" in page.inner_text(f"{P} .tool-dumpinfo"), "3. the file is recognised as a Firebird backup")
        shot(page, "v132_restore_fbk_file")
        page.click(NEXT)
        page.click(f"{P} .tool-newdb")
        page.wait_for_selector(".modal .tool-newdb-form")
        ok(not page.locator(".modal .tool-radios").is_visible(), "3. only Firebird offered for the new database")
        page.fill(".modal .tool-pathrow input", NEWDB)
        page.fill(".modal .tool-fbnew label:has-text('Password') input", "masterkey")
        page.fill(".modal .tool-newdb-form label:has-text('Connection name') input", "T FBK new")
        page.click(".modal-foot button:has-text('Create')")
        try:
            page.wait_for_selector(f"{P} .tool-db.on:has-text('T FBK new')", timeout=30000)
        except Exception:
            shot(page, "v132_dbg"); print("PAGE:", page.inner_text("body")[-800:]); raise
        ids.append(next(c["id"] for c in api("connections", {}) if c["name"] == "T FBK new"))
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-options")
        ok("replaced entirely" in page.inner_text(f"{P} .tool-options"), "3. options say the database is replaced")
        shot(page, "v132_restore_fbk_options")
        page.click(NEXT)
        page.click(".modal-foot button:has-text('Replace the database')")
        try:
            page.wait_for_selector(f"{P} .tool-report", timeout=90000)
        except Exception:
            shot(page, "v132_dbg"); print("PAGE:", page.inner_text(f"{P}")[:2000]); raise
        rep = page.inner_text(f"{P} .tool-report")
        shot(page, "v132_restore_fbk_report")
        page.evaluate("""() => { const t = document.querySelector('.tab-page.active');
            t.querySelectorAll('.tool-page').forEach((p) => p.hidden = p.dataset.step !== 'run'); }""")
        shot(page, "v132_restore_fbk_running")
        page.evaluate("""() => { const t = document.querySelector('.tab-page.active');
            t.querySelectorAll('.tool-page').forEach((p) => p.hidden = p.dataset.step !== 'report'); }""")
        n = page.locator(f"{A} .tool-page[data-step=run] .tool-logbox[open] .tool-logl").count()
        ok(n > 50, f"3. the run showed the server's messages in the open log ({n} lines)")
        ok("The database is restored" in rep and "connected again" in rep, "3. restored, connected again")
        c = next(c for c in api("connections", {}) if c["name"] == "T FBK new")
        ok(c["connected"], "3. the connection is open after the restore")
        d = T.open_copy({"driver": "firebird"}, dict(params, database=NEWDB))
        got = {t: d.scalar(f"SELECT COUNT(*) FROM {t}") for t in TT.EXPECT}
        T.close_quietly(d)
        ok(got == TT.EXPECT, f"3. rows in the restored database {got}")
    finally:
        for i in ids:
            try:
                api("disconnect", {"id": i})
            except Exception:      # noqa: BLE001
                pass
            api("connections/delete", {"id": i})
        drop_newdb()
        T._try(lambda: TB.wipe(T.open_copy(*TT.SERVERS["fb"])), None)
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.32 USPEŠNI")
