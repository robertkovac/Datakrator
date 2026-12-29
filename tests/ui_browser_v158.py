# Browser UI test v1.58 – which Firebird opens which database file (ODS), in the connection dialog:
#   a file of Firebird 5 through the server of Firebird 5: "Connection successful: Firebird 5… · ODS 13.1 (Firebird 5)"
#   a file of Firebird 3 through the server of Firebird 5: the explanation (the server is Firebird 5, the file of 3, gbak)
#   a file of Firebird 5 through the server of Firebird 3: "an older Firebird never opens the files of a newer one"
#   a file of Firebird 5 without a server, with the client of Firebird 3 (the one of this computer): the embedded engine
#   port 3055 – also in the address (before 1.58 the port 3050 was left out and the client took its own default)
# Needs a running server on :8765 and the Firebird test servers 3050 (3), 3054 (4), 3055 (5).
import os
import shutil
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

errors = []
M = ".conn-dlg-m"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def field(page, label): return page.locator(f"{M} .cd-field:has(> .cd-l:text-is('{label}'))")


# database files made by Firebird 3 and 5 (each by its own server)
D = tempfile.mkdtemp(prefix="dbw_v158_", dir="/tmp")
os.chmod(D, 0o777)
FILES = {}
for v, port in ((3, 3050), (5, 3055)):
    path = f"{D}/fb{v}.fdb"
    r = subprocess.run([sys.executable, "-c", "from firebird.driver import create_database\n"
                        f"create_database('inet://127.0.0.1:{port}/{path}', user='SYSDBA', password='masterkey').close()"],
                       capture_output=True, text=True, cwd="/tmp", timeout=60)
    assert r.returncode == 0, r.stderr
    os.chmod(path, 0o666)
    FILES[v] = path

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 950})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector(".welcome .card")
    try:
        page.click(".welcome .card.add")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type:has(b:text-is('Firebird / InterBase'))")
        page.wait_for_selector(f"{M} .cd-field")

        def setconn(host, port, db, embedded=False):
            field(page, "Server").locator("input").fill(host)
            field(page, "Port").locator("input").fill(str(port))
            field(page, "Database path / alias").locator("input").fill(db)
            field(page, "Password").locator("input").fill("masterkey")
            cb = page.locator(f"{M} .cd-field.cd-bool:has(b:text-is('Embedded server')) input")
            if cb.is_checked() != embedded:
                cb.click()

        def test():
            page.click(".modal-foot button:text-is('Test connection')")
            page.wait_for_selector(".toast:has-text('Connection successful'), .modal:has(.modal-head span:text-is('Test failed')) .errbox", timeout=30000)
            err = page.locator(".modal:has(.modal-head span:text-is('Test failed')) .errbox")
            if err.count():
                t = err.inner_text()
                return "ERR", t
            t = page.locator(".toast:has-text('Connection successful')").last.inner_text()
            page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")
            return "OK", t

        def close_err():
            page.click(".modal:has(.modal-head span:text-is('Test failed')) .modal-foot button:text-is('Close')")
            page.wait_for_selector(".modal:has(.modal-head span:text-is('Test failed'))", state="detached")

        # ---- 1. the file of Firebird 5 through its server (port 3055 – also in the address)
        setconn("127.0.0.1", 3055, FILES[5])
        st, t = test()
        ok(st == "OK" and "Firebird 5" in t and "ODS 13.1 (Firebird 5)" in t, f"1. Firebird 5 server, file of Firebird 5: {t}")

        # ---- 2. the file of Firebird 3 through the server of Firebird 5
        setconn("127.0.0.1", 3055, FILES[3])
        st, t = test()
        ok(st == "ERR" and t.startswith("The server is Firebird 5 (it opens ODS 13.0–13.1)"), "2. the server of Firebird 5 refuses the file of Firebird 3")
        ok(f"{FILES[3]} was made by Firebird 3 (ODS 12.0)" in t and "the engine that opens the file that matters, not the version of fbclient" in t,
           "2. which Firebird made the file; the engine decides, not fbclient")
        ok("Connect to a Firebird 3 server" in t and "gbak -b with Firebird 3, then gbak -c with Firebird 5" in t, "2. what to do: the right server or gbak")
        shot(page, "v158_ods_server5_file3")
        close_err()

        # ---- 3. the file of Firebird 5 through the server of Firebird 3 (port 3050 – now also in the address)
        setconn("127.0.0.1", 3050, FILES[5])
        st, t = test()
        ok(st == "ERR" and t.startswith("The server is Firebird 3 (it opens ODS 12.x)") and "made by Firebird 5 (ODS 13.1)" in t,
           "3. the server of Firebird 3 refuses the file of Firebird 5")
        ok("an older Firebird never opens the files of a newer one" in t, "3. an older Firebird never opens a newer file")
        close_err()
        setconn("127.0.0.1", 3050, FILES[3])
        st, t = test()
        ok(st == "OK" and "ODS 12.0 (Firebird 3)" in t, f"3. Firebird 3 server, file of Firebird 3: {t}")

        # ---- 4. without a server: the engine of the client library of this computer (Firebird 3)
        setconn("", 3050, FILES[5], embedded=True)
        st, t = test()
        ok(st == "ERR" and t.startswith("The engine of the client library (embedded – no server) is Firebird 3"), "4. embedded: the engine of Firebird 3 refuses ODS 13.1")
        shot(page, "v158_ods_embedded")
        close_err()
        setconn("", 3050, FILES[3], embedded=True)
        st, t = test()
        ok(st == "OK" and "ODS 12.0 (Firebird 3)" in t, f"4. embedded: the file of Firebird 3 opens: {t}")
        ok(not errors, f"no page errors: {errors}")
    except Exception:
        shot(page, "v158_fail")
        raise
    finally:
        b.close()
        shutil.rmtree(D, ignore_errors=True)

print("ERRORS:", errors)
print("ALL OK")
