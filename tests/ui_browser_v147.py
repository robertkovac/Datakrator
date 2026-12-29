# Browser UI test v1.47 – Firebird trace: named baselines (keep the list under a name, compare with it in a click,
# delete) and a running trace moved to a new tab of the browser (the events go on there, the first window no longer
# has it; Stop there ends the session on the server).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the local Firebird 3 service.
import json
import os
import re
import subprocess
import time
import urllib.request

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


def sessions():
    return subprocess.run(["python3", "-c", "from firebird.driver import connect_server\nwith connect_server('localhost', user='SYSDBA', password='masterkey') as s: "
                           "print(len([x for x in s.trace.sessions.values() if 'Datakrator' in (x.name or '')]))"], capture_output=True, text=True).stdout.strip()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    cid = api("connections/save", {"cfg": {"name": "FB trace v147", "driver": "firebird", "save_password": True, "params": {
        "host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}}})["id"]
    from firebird.driver import connect
    other = connect("localhost:/var/lib/firebird/data/dbw.fdb", user="SYSDBA", password="masterkey")

    def run(sql, *args):
        cur = other.cursor()
        cur.execute(sql, args)
        cur.fetchall()
        other.commit()
    try:
        api("connect", {"id": cid})
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree .trow")
        page.wait_for_timeout(800)
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+T")
        page.wait_for_selector(f"{A} .tool-head:has-text('Firebird trace & audit')")
        page.locator(f"{P} .tool-db:has-text('FB trace v147')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        page.click(NEXT)
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tr-dot.on", timeout=15000)
        for v in (3, 4, 5):
            run("SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$RELATION_ID = ?", v)
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].filter((td) => td.textContent.includes('RDB$RELATION_ID = ?')).length >= 3", timeout=15000)
        # ---- 1. a named baseline
        page.click(f"{P} .tr-baselines")
        page.wait_for_selector(".ctx-menu")
        page.click(".ctx-menu .lbl:has-text('Keep this list as a baseline')")
        page.wait_for_selector(".modal input.input")
        page.fill(".modal input.input", "pred indeksom")
        page.click(".modal .modal-foot button:text-is('OK')")
        page.wait_for_selector(".toast:has-text('Baseline \"pred indeksom\" kept')")
        ok(os.path.exists("/tmp/dbwtest/home/.datakrator/trace-baselines/pred indeksom.log"), "1. the baseline kept as a file of the program")
        page.click(f"{P} .tr-baselines")
        page.wait_for_selector(".ctx-menu")
        page.click(".ctx-menu .lbl:text-is('pred indeksom')")
        page.wait_for_selector(f"{P} .tr-cmpchip:not([hidden])")
        ok("baseline pred indeksom" in page.inner_text(f"{P} .tr-cmpchip"), "1. compared with the baseline in one click")
        row = page.locator(f"{P} .tr-cmpgrid tbody tr").filter(has_text="RDB$RELATION_ID = ?")
        ok(row.count() == 1, "1. the comparison has the statement")
        shot(page, "v147_baseline")
        page.click(f"{P} .tr-cmpchip button")
        page.click(f"{P} .tr-statsbtn")
        # ---- 2. the running trace moved to a new tab of the browser
        page.locator(".tab.active").click(button="right")
        page.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            page.click(".ctx-menu .lbl:text-is('Open in a new window')")
        solo = info.value
        solo.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
        solo.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tr-dot.on", timeout=20000)
        ok(True, "2. the trace goes on in the new tab of the browser (Tracing)")
        solo.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].filter((td) => td.textContent.includes('RDB$RELATION_ID = ?')).length >= 3", timeout=15000)
        ok(True, "2. with the events received before the move")
        page.wait_for_function("() => ![...document.querySelectorAll('.tab .lbl')].some((l) => l.textContent.includes('Firebird trace'))")
        ok(sessions() == "1", "2. the first window let it go without stopping it: one session on the server")
        run("SELECT COUNT(*) FROM RDB$FIELDS WHERE RDB$FIELD_LENGTH > ?", 7)
        solo.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].some((td) => td.textContent.includes('RDB$FIELD_LENGTH > ?'))", timeout=15000)
        ok(True, "2. a new statement arrives in the new window")
        shot(solo, "v147_trace_window")
        solo.click(".tab-page.active .tool-page:not([hidden]) .tr-stop")
        solo.wait_for_selector(".tab-page.active .tool-page:not([hidden]) .tr-stop:has-text('Start again')")
        time.sleep(1)
        ok(sessions() == "0", "2. Stop in the new window ends the session on the server")
    finally:
        try:
            api("trace/baseline_delete", {"name": "pred indeksom"})
        except Exception:      # noqa: BLE001
            pass
        other.close()
        api("connections/delete", {"id": cid})
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
