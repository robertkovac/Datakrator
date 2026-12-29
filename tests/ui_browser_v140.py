# Browser UI test v1.40 – Firebird GTT mirror: the tool (Tools menu, Ctrl+Alt+Shift+G), the table with its analysis,
# the choice of the connection, the mirror of another connection's temporary rows (open transaction / committed rows,
# new rows marked), the log of changes with details and Open in SQL editor, a difference reported (procedure), Stop.
import json
import os
import re
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_fbgtt import DDL, DROP, _fb  # noqa: E402

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


c = _fb()
for s in DDL:
    try:
        c.execute_immediate(s); c.commit()
    except Exception:
        c.rollback()
other = None
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    cid = api("connections/save", {"cfg": {"name": "FB gtt v140", "driver": "firebird", "save_password": True, "params": {
        "host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}}})["id"]
    try:
        api("connect", {"id": cid})
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree")
        page.wait_for_timeout(600)
        page.click("#menubar .mb-item[data-menu='Tools']")
        page.wait_for_selector(".ctx-menu .item")
        item = page.locator(".ctx-menu > .item:has-text('Firebird GTT mirror')")
        ok(item.count() == 1 and item.locator(".tool-ico").count() == 1, "Tools menu has Firebird GTT mirror with an icon")
        page.keyboard.press("Escape")
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+G")
        page.wait_for_selector(f"{A} .tool-head:has-text('Firebird GTT mirror')")
        ok(True, "Ctrl+Alt+Shift+G opens the tool")
        page.locator(f"{P} .tool-db:has-text('FB gtt v140')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        # ---- table and its analysis
        page.wait_for_selector(f"{P} .gt-tgrid tr:has-text('TG_D')")
        page.locator(f"{P} .gt-tgrid tr:has-text('TG_D')").click()
        page.wait_for_selector(f"{P} .gt-unsafe")
        ok("TG_AUDIT" in page.locator(f"{P} .gt-unsafe").inner_text() and "Identity" in page.locator(f"{P} .gt-anal").inner_text(),
           "analysis: unsafe trigger and identity column of TG_D")
        page.locator(f"{P} .gt-tgrid tr:has-text('TG_P')").click()
        page.wait_for_selector(f"{P} .gt-writers")
        ok("TG_P_FILL" in page.locator(f"{P} .gt-writers").inner_text(), "analysis: the procedure that writes to TG_P")
        ok(page.locator(f"{P} .gt-anal .tool-badge:has-text('repeated in the mirror')").count() == 1, "analysis: the safe trigger is repeated")
        shot(page, "v140_table")
        page.click(NEXT)
        # ---- connection
        other = _fb()
        oid = other.info.id
        page.click(f"{P} .tr-atts-h button")
        page.wait_for_function("(id) => [...document.querySelectorAll('.tab-page.active .tr-attgrid tbody td:first-child')].some((td) => td.textContent == String(id))", arg=oid)
        page.locator(f"{P} .tr-attgrid tbody tr").filter(has=page.locator(f"td:first-child:text-is('{oid}')")).click()
        page.click(NEXT)
        # ---- mirror
        page.wait_for_selector(f"{P} .tr-dot.on", timeout=15000)
        ok(page.locator(".tab.busy").count() >= 1, "the tab shows that the mirror runs")
        cur = other.cursor()
        cur.execute("insert into tg_p (id, name, amount) values (?, ?, ?)", (1, "ana", 10))
        cur.execute("insert into tg_p (id, name, amount) values (?, ?, ?)", (2, "bor", 20))
        page.wait_for_function("() => document.querySelectorAll('.tab-page.active .gt-grid tbody tr').length == 2", timeout=15000)
        ok(page.locator(f"{P} .gt-tra.on.gt-act").count() == 1, "the open transaction is shown, with its rows")
        ok(page.locator(f"{P} .gt-grid tbody tr:has-text('ANA')").count() == 1, "the safe trigger ran in the mirror (UPPER)")
        page.locator(f"{P} .gt-tra:has-text('Committed rows')").click()
        page.wait_for_selector(f"{P} .gt-data .tool-empty:has-text('No rows')")
        ok(True, "committed rows: none yet")
        other.commit()
        page.wait_for_function("() => document.querySelectorAll('.tab-page.active .gt-grid tbody tr').length == 2", timeout=15000)
        cur.execute("update tg_p set amount = amount + 5 where id = ?", (2,))
        other.commit()
        page.wait_for_selector(f"{P} .gt-grid tbody tr.gt-chg:has-text('25.00')", timeout=15000)
        ok(True, "a changed row is marked")
        ok(page.locator(f"{P} .tr-state .tool-badge:has-text('matches the original')").count() == 1, "status: matches the original")
        ok(page.locator(f"{P} .tr-state .tool-badge:has-text(\"in Datakrator's connection\")").count() == 1, "the rows go to Datakrator's connection")
        shot(page, "v140_mirror")
        # the committed rows in a SQL editor of Datakrator
        page.click(f"{P} .gt-sqled")
        page.wait_for_selector(f"{A} .sqled textarea")
        ok(page.locator(f"{A} .sqled textarea").input_value() == "SELECT * FROM TG_P", "Open in SQL editor: SELECT * FROM TG_P")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
        res = page.locator(f"{A} .vs-bottom .grid-rows").inner_text()
        ok("ANA" in res and "BOR" in res and "25" in res, "the SQL editor of Datakrator sees the mirrored rows")
        shot(page, "v140_sqleditor")
        page.locator(".tab:has-text('Firebird GTT mirror')").click()
        # SQL on the picture of an open transaction (not committed rows)
        cur.execute("insert into tg_p (id, name, amount) values (?, ?, ?)", (3, "cene", 100))
        page.wait_for_selector(f"{P} .gt-tra.gt-act:has-text('1 change')", timeout=15000)
        page.locator(f"{P} .gt-tra.gt-act").click()
        page.wait_for_function("() => document.querySelectorAll('.tab-page.active .gt-grid tbody tr').length == 3", timeout=15000)
        page.click(f"{P} .gt-sqlbtn")
        page.fill(f"{P} .gt-sqltext", "select count(*) as n, sum(amount) as total from tg_p")
        page.click(f"{P} .gt-sqlbox button:has-text('Run')")
        page.wait_for_selector(f"{P} .gt-sqlout table")
        out = page.locator(f"{P} .gt-sqlout").inner_text()
        ok("3" in out and "135" in out and "transaction" in out, "SQL on the picture: the rows of the open transaction")
        shot(page, "v140_sqlpicture")
        other.commit()
        # log: details and Open in SQL editor
        page.locator(f"{P} .gt-loggrid tr.gl-ok:has-text('update tg_p')").click()
        ok("param0 = integer, \"2\"" in page.locator(f"{P} .gt-detail").inner_text(), "log details: SQL and parameters")
        # a procedure writes to the table: reported
        cur.execute("execute procedure tg_p_fill(9)")
        other.commit()
        page.wait_for_selector(f"{P} .tr-state .tool-badge:has-text('difference')", timeout=15000)
        ok(page.locator(f"{P} .gt-loggrid tr.gl-missed").count() == 1, "a change the mirror can not repeat is reported")
        shot(page, "v140_differs")
        # Run: the statement the mirror could not repeat is run on request
        page.locator(f"{P} .gt-loggrid tr.gl-missed").click()
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .gt-tra')].some((b) => b.textContent.includes('committed') && !b.textContent.includes('Committed rows'))")
        page.click(f"{P} .gt-detail .gt-run")
        page.wait_for_selector(".modal")
        ok("repeats everything it does" in page.locator(".modal").inner_text(), "Run asks first and says what it does")
        page.click(".modal-foot button:has-text('Run')")
        page.wait_for_selector(f"{P} .gt-loggrid tr.gl-forced", timeout=10000)
        page.locator(f"{P} .gt-tra:has-text('Committed rows')").click()
        page.wait_for_selector(f"{P} .gt-tra.on:has-text('Committed rows')")
        page.wait_for_selector(f"{P} .gt-grid tbody tr:has-text('PROC')", timeout=10000)
        ok(page.locator(f"{P} .gt-loggrid tr.gl-missed.gl-done").count() == 1, "Run: the row of the procedure is in the mirror, the line is done")
        ok(page.locator(f"{P} .tr-state .tool-badge:has-text('matches the original')").count() == 1, "Run: the difference is gone")
        shot(page, "v140_run")
        page.click(f"{P} .tr-stop")
        page.wait_for_selector(f"{P} .tr-stop:has-text('Start again')")
        ok(page.locator(".tab.busy").count() == 0, "Stop: the tab is no longer busy")
        page.locator(f"{P} .gt-loggrid tr.gl-ok:has-text('update tg_p')").click()
        page.click(f"{P} .gt-detail button:has-text('Open in SQL editor')")
        page.wait_for_selector(f"{A} .sqled textarea")
        txt = page.locator(f"{A} .sqled textarea").input_value()
        ok("update tg_p" in txt and "param0" in txt, "Open in SQL editor")
        ok(not errors, f"no page errors {errors}")
        print("ALL OK")
    finally:
        if other is not None:
            try:
                other.close()
            except Exception:
                pass
        try:
            api("connections/delete", {"id": cid})
        except Exception:
            pass
        b.close()
c.close()
c = _fb()
time.sleep(0.5)
for s in DROP:
    try:
        c.execute_immediate(s); c.commit()
    except Exception:
        c.rollback()
c.close()
