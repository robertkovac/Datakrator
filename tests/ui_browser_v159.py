# Browser UI test v1.59 – Firebird files of older versions:
#   1. the hint under "Database path" in the connection dialog: which Firebird made the file (ODS), whether the
#      Firebird of this computer opens it without a server, through a server: which server it needs;
#   2. "Upgrade to ODS 13.1…" from the hint: the upgrade dialog, the plan (backup with Firebird 3, restore with 5),
#      the run with its progress and log, the new file goes into the connection dialog;
#   3. Tools ▸ Upgrade a Firebird database file…: a file of Firebird 2.5 (ODS 11.2) with the embedded Firebird 2.5;
#      a wrong password – the error in words; a file that is already the newest – said so.
# Needs a running server on :8765 with DBW_FB_TOOLS=/opt/fb25:/opt/fb5, the Firebird 3 server (3050) and its gbak.
import os
import shutil
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

errors = []
M = ".conn-dlg-m"
U = ".fbu-dlg"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def field(page, label): return page.locator(f"{M} .cd-field:has(> .cd-l:text-is('{label}'))")


D = tempfile.mkdtemp(prefix="dbw_v159_", dir="/tmp")
os.chmod(D, 0o777)
F3, F5, F25 = f"{D}/firma3.fdb", f"{D}/firma5.fdb", f"{D}/stara25.fdb"
for path, port in ((F3, 3050), (F5, 3055)):
    r = subprocess.run([sys.executable, "-c", "from firebird.driver import create_database\n"
                        f"with create_database('inet://127.0.0.1:{port}/{path}', user='SYSDBA', password='masterkey') as c:\n"
                        "    c.cursor().execute('CREATE TABLE T (ID INTEGER)'); c.commit()\n"], capture_output=True, text=True, cwd="/tmp", timeout=60)
    assert r.returncode == 0, r.stderr
    os.chmod(path, 0o666)
with open(f"{D}/m25.sql", "w") as f:
    f.write(f"CREATE DATABASE '{F25}' USER 'SYSDBA' PASSWORD 'masterkey';\nCREATE TABLE KUPCI (ID INTEGER, IME VARCHAR(20));\nINSERT INTO KUPCI VALUES (1, 'Ana');\nCOMMIT;\n")
r = subprocess.run(["/opt/fb25/bin/isql", "-q", "-i", f"{D}/m25.sql"], capture_output=True, text=True, timeout=60,
                   env=dict(os.environ, FIREBIRD="/opt/fb25", LD_LIBRARY_PATH="/opt/fb25/lib", TERM="dumb"))
assert os.path.isfile(F25), r.stdout + r.stderr

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 950})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector(".welcome .card")
    try:
        # ---------------------------------------------------------- 1. the hint
        page.click(".welcome .card.add")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type:has(b:text-is('Firebird / InterBase'))")
        page.wait_for_selector(f"{M} .cd-field")
        db = field(page, "Database path / alias").locator("input")
        emb = page.locator(f"{M} .cd-field.cd-bool:has(b:text-is('Embedded server')) input")
        hint = page.locator(f"{M} .cd-ods")

        def hint_text():
            page.wait_for_timeout(700)
            return hint.inner_text() if hint.is_visible() else ""
        field(page, "Server").locator("input").fill("")
        db.fill(F5)
        if not emb.is_checked():
            emb.click()
        t = hint_text()
        ok(t.startswith("ODS 13.1 (Firebird 5)") and "can not open it without a server (it needs Firebird 5)" in t
           and "warn" in hint.get_attribute("class"), "1. a file of Firebird 5, embedded with Firebird 3: it does not open")
        ok("Upgrade" not in t, "1. the newest file: nothing to upgrade")
        db.fill(F3)
        t = hint_text()
        ok(t.startswith("ODS 12.0 (Firebird 3)") and "the Firebird of this computer (Firebird 3.0) opens it without a server" in t
           and "ok" in hint.get_attribute("class"), "1. a file of Firebird 3, embedded with Firebird 3: it opens")
        ok(hint.locator("button.cd-ods-up").inner_text() == "Upgrade to ODS 13.1 (Firebird 5)…", "1. offered: the upgrade to ODS 13.1")
        emb.click()
        field(page, "Server").locator("input").fill("localhost")
        t = hint_text()
        ok("through the server: it must be Firebird 3" in t, "1. through a server: which server it needs")
        db.fill(f"{D}/missing.fdb")
        ok(hint_text() == "", "1. no file (or a path on the server): no hint")
        field(page, "Server").locator("input").fill("")
        emb.click()
        db.fill(F3)
        hint_text()
        shot(page, "v159_hint")

        # ---------------------------------------------------------- 2. upgrade from the hint
        hint.locator("button.cd-ods-up").click()
        page.wait_for_selector(f"{U} .fbu-plan.ok")
        plan = page.locator(f"{U} .fbu-plan").inner_text()
        ok("ODS 12.0 (Firebird 3)" in plan and "ODS 13.1 (Firebird 5)" in plan, "2. the plan: from ODS 12.0 to 13.1")
        ok("Backup: Firebird 3.0" in plan and "restore: Firebird 5.0" in plan, "2. who backs up, who restores")
        ok(page.locator(f"{U} .fbu-src").input_value() == F3 and page.locator(f"{U} .fbu-dst").input_value() == f"{D}/firma3_fb5.fdb",
           "2. the old file and the proposed new one")
        page.click(f"{U} .modal-foot button:text-is('Upgrade')")
        page.wait_for_selector(f"{U}", state="detached", timeout=60000)      # (from the hint: done → the dialog closes)
        ok(os.path.isfile(f"{D}/firma3_fb5.fdb"), "2. the new file is there")
        ok(db.input_value() == f"{D}/firma3_fb5.fdb", "2. the new file is in the connection dialog")
        t = hint_text()
        ok(t.startswith("ODS 13.1 (Firebird 5)"), "2. the hint: the new file is ODS 13.1")
        page.wait_for_selector(".toast:has-text('Upgraded')")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        page.evaluate("document.querySelectorAll('.modal-back').forEach((m) => m.remove())")

        # ---------------------------------------------------------- 3. Tools ▸ Upgrade: Firebird 2.5
        page.click("#menubar .mb-item[data-menu='Tools']")
        page.wait_for_selector(".ctx-menu .item")
        page.click(".ctx-menu .item:has(.lbl:text-is('Upgrade a Firebird database file…'))")
        page.wait_for_selector(U)
        page.fill(f"{U} .fbu-src", F25)
        page.locator(f"{U} .fbu-src").dispatch_event("change")
        page.wait_for_selector(f"{U} .fbu-plan.ok")
        plan = page.locator(f"{U} .fbu-plan").inner_text()
        ok("ODS 11.2 (Firebird 2.5)" in plan and "Backup: Firebird 2.5" in plan, "3. a file of Firebird 2.5: the backup with Firebird 2.5")
        page.click(f"{U} .modal-foot button:text-is('Upgrade')")              # (no password: embedded 2.5 on Linux needs it)
        page.wait_for_selector(f"{U} .fbu-plan.warn", timeout=60000)
        err = page.locator(f"{U} .fbu-plan").inner_text()
        ok(err.startswith("Backup failed") and "password" in err.lower(), f"3. a wrong password: the error in words ({err[:80]})")
        ok("err" in page.locator(f"{U} .fbu-bar").get_attribute("class") and not os.path.exists(f"{D}/stara25_fb5.fdb"),
           "3. the red bar, no new file left behind")
        page.fill(f"{U} .fbu-pass", "masterkey")
        page.click(f"{U} .modal-foot button:text-is('Upgrade')")
        page.wait_for_selector(f"{U} .fbu-bar.ok", timeout=60000)
        done = page.locator(f"{U} .fbu-plan").inner_text()
        ok(f"{D}/stara25_fb5.fdb" in done and "ODS 11.2 (Firebird 2.5) → ODS 13.1 (Firebird 5)" in done, "3. done: ODS 11.2 → 13.1")
        log = page.locator(f"{U} .fbu-log").inner_text()
        ok("Backup: done" in log and "Restore: done" in log and "-password ***" in log and "masterkey" not in log,
           "3. the log of gbak, without the password")
        shot(page, "v159_upgrade")
        out = subprocess.run(["/opt/fb5/bin/isql", "-q", "-user", "SYSDBA", f"{D}/stara25_fb5.fdb"], input="SELECT IME FROM KUPCI;",
                             capture_output=True, text=True, env=dict(os.environ, FIREBIRD="/opt/fb5", LD_LIBRARY_PATH="/opt/fb5/lib")).stdout
        ok("Ana" in out, "3. the data are in the new file (read with Firebird 5)")
        page.fill(f"{U} .fbu-src", F5)
        page.locator(f"{U} .fbu-src").dispatch_event("change")
        page.wait_for_selector(f"{U} .fbu-plan.warn")
        ok("nothing to upgrade" in page.locator(f"{U} .fbu-plan").inner_text(), "3. a file of Firebird 5: nothing to upgrade")
        ok(not errors, f"no page errors: {errors}")
    except Exception:
        shot(page, "v159_fail")
        raise
    finally:
        b.close()
        shutil.rmtree(D, ignore_errors=True)

print("ERRORS:", errors)
print("ALL OK")
