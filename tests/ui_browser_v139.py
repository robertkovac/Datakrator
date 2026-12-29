# Browser UI test v1.39 – Firebird trace & audit: the tool in the Tools menu (Ctrl+Alt+Shift+T), the choice of the
# connections (all / one from the list / this program), the live trace (events of statements, filter, details, Open in
# SQL editor, Stop / Start again), and the audit (switch on → restart of the server → the log as it grows → switch off).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home), the local Firebird 3 service and root (for the audit part).
import json
import os
import re
import subprocess
import time
import urllib.request

from playwright.sync_api import sync_playwright

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_fbtrace import restart_firebird  # noqa: E402

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
CONF = "/etc/firebird/3.0/firebird.conf"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


orig_conf = open(CONF, encoding="utf-8").read()
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    cid = api("connections/save", {"cfg": {"name": "FB trace v139", "driver": "firebird", "save_password": True, "params": {
        "host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}}})["id"]
    other = None
    try:
        api("connect", {"id": cid})
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree")
        page.wait_for_timeout(600)
        # ---- the tool in the menu, with its icon
        page.click("#menubar .mb-item[data-menu='Tools']")
        page.wait_for_selector(".ctx-menu .item")
        item = page.locator(".ctx-menu > .item:has-text('Firebird trace & audit')")
        ok(item.count() == 1 and item.locator(".tool-ico").count() == 1, "Tools menu has Firebird trace & audit with an icon")
        page.keyboard.press("Escape")
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+T")
        page.wait_for_selector(f"{A} .tool-head:has-text('Firebird trace & audit')")
        ok(True, "Ctrl+Alt+Shift+T opens the tool")
        page.locator(f"{P} .tool-db:has-text('FB trace v139')").first.click()
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        # ---- connections: the list of the open connections, this program marked
        from firebird.driver import connect
        other = connect("localhost:/var/lib/firebird/data/dbw.fdb", user="SYSDBA", password="masterkey")
        other_id = other.info.id
        page.click(f"{P} .tr-atts-h button")
        page.wait_for_selector(f"{P} .tr-attgrid tbody tr")
        page.wait_for_function("(id) => [...document.querySelectorAll('.tab-page.active .tr-attgrid tbody td:first-child')].some((td) => td.textContent == String(id))", arg=other_id)
        ok(page.locator(f"{P} .tr-attgrid tr:has(.tool-badge:has-text('this program'))").count() == 1, "the connection of this program is marked")
        page.locator(f"{P} .tr-attgrid tbody tr").filter(has=page.locator(f"td:first-child:text-is('{other_id}')")).click()
        ok(page.locator(f"{P} .tool-radio.on:has-text('One connection')").count() == 1, "a click on a row chooses 'One connection'")
        shot(page, "v139_scope")
        page.locator(f"{P} .tool-radio:has-text('All connections')").click()
        ok(page.locator(f"{P} .tool-radio.on:has-text('All connections') input:checked").count() == 1, "back to all connections")
        page.click(NEXT)
        # ---- events: options
        page.wait_for_selector(f"{P} .tool-check:has-text('Transactions')")
        page.locator(f"{P} .tool-check:has-text('Transactions') input").check()
        shot(page, "v139_events")
        page.click(NEXT)
        # ---- live trace
        page.wait_for_selector(f"{P} .tr-dot.on", timeout=15000)
        ok(page.locator(".tab.busy").count() >= 1, "the tab shows that the trace runs")
        ok("all connections" in page.locator(f"{P} .tr-state").inner_text(), "the trace watches all connections")
        cur = other.cursor()
        cur.execute("SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$RELATION_ID = ?", (3,))
        cur.fetchall()
        cur.execute("SELECT COUNT(*) FROM RDB$FIELDS")
        cur.fetchall()
        other.commit()
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].some((td) => td.textContent.includes('RDB$RELATION_ID = ?'))", timeout=15000)
        ok(True, "a statement of another connection appears in the live trace")
        ok(page.locator(f"{P} .tr-grid tr.k-transaction").count() >= 1, "transactions are shown")
        page.locator(f"{P} .tr-grid tr:has(td.tr-sql:has-text('RDB$RELATION_ID = ?'))").first.click()
        det = page.locator(f"{P} .tr-detail")
        ok("param0 = smallint, \"3\"" in det.inner_text() and "PLAN" in det.inner_text(), "details show parameters and plan")
        ok(det.locator(".tr-f:has-text('Connection')").inner_text().endswith(str(other_id)), "details show the connection")
        shot(page, "v139_live")
        # filter: text and kind
        page.fill(f"{P} .tr-bar input[type=search]", "RDB$FIELDS")
        page.wait_for_timeout(200)
        rows = page.locator(f"{P} .tr-grid tbody tr").all_inner_texts()
        ok(rows and all("RDB$FIELDS" in r for r in rows), "the text filter shows only matching events")
        page.fill(f"{P} .tr-bar input[type=search]", "")
        page.select_option(f"{P} .tr-bar select", "transaction")
        page.wait_for_timeout(200)
        ok(page.locator(f"{P} .tr-grid tbody tr").count() == page.locator(f"{P} .tr-grid tbody tr.k-transaction").count() > 0, "the kind filter")
        page.select_option(f"{P} .tr-bar select", "")
        page.fill(f"{P} .tr-bar input[placeholder=User]", "nobody")
        page.wait_for_timeout(200)
        ok(page.locator(f"{P} .tr-grid tbody tr").count() == 0, "the user filter (client side)")
        page.fill(f"{P} .tr-bar input[placeholder=User]", "")
        # statistics: the statements grouped by their text without the values
        for v in (11, 12, 13):
            cur.execute("SELECT COUNT(*) FROM RDB$RELATIONS WHERE RDB$RELATION_ID > ?", (v,))
            cur.fetchall()
        other.commit()
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].filter((td) => td.textContent.includes('RDB$RELATION_ID > ?')).length >= 3", timeout=15000)
        page.click(f"{P} .tr-statsbtn")
        page.wait_for_selector(f"{P} .tr-statsgrid tbody tr")
        row = page.locator(f"{P} .tr-statsgrid tbody tr").filter(has_text="RDB$RELATION_ID > ?")
        ok(row.count() == 1 and row.locator("td").nth(1).inner_text() == "3", "statistics: three runs of one statement in one row")
        shot(page, "v139_stats")
        page.click(f"{P} .tr-statsgrid th:has-text('Runs')")
        ok(page.locator(f"{P} .tr-statsgrid th.sorted:has-text('Runs')").count() == 1, "statistics: sorted by a column")
        row.click()
        page.wait_for_selector(f"{P} .tr-group:not([hidden])")
        ok(page.locator(f"{P} .tr-grid tbody tr").count() == 3 and "RDB$RELATION_ID > ?" in page.locator(f"{P} .tr-detail").inner_text(),
           "statistics: a click shows the runs of the statement, the longest one in the details")
        page.click(f"{P} .tr-group:not([hidden]) button")
        # save the events as .log, then compare the statistics with it and open it
        import shutil as _sh
        work = "/tmp/dbwtest/v139"
        _sh.rmtree(work, ignore_errors=True); os.makedirs(work)
        def builtin_dialog(folder, name=None, file=None, button="Open"):
            page.wait_for_selector(".file-dlg .fd-path")
            page.wait_for_selector(".file-dlg .fd-row", timeout=10000)      # (its first folder is shown: then the path is typed)
            page.wait_for_timeout(300)
            page.fill(".file-dlg .fd-path", folder)
            page.press(".file-dlg .fd-path", "Enter")
            for _ in range(40):                      # (the dialog shows the folder)
                if page.input_value(".file-dlg .fd-path") == folder:
                    break
                page.wait_for_timeout(200)
            if name:
                page.fill(".file-dlg .fd-name", name)
            if file:
                row = f".file-dlg .fd-row.file[data-name='{file}']"
                for _ in range(10):                  # (the folder is read again if the file is not listed yet)
                    if page.locator(row).count():
                        break
                    page.wait_for_timeout(500)
                    if not page.locator(row).count():
                        page.press(".file-dlg .fd-path", "Enter")
                if not page.locator(row).count():
                    shot_names = page.evaluate("[...document.querySelectorAll('.file-dlg .fd-row')].map((r) => r.dataset.name).join(',')")
                    print("FD ROWS", shot_names, page.input_value(".file-dlg .fd-path"), os.listdir(folder))
                page.click(row)
            page.click(f".file-dlg .modal-foot button:has-text('{button}')")
        page.locator(f"{P} .tr-bar button:has-text('Save')").click()
        builtin_dialog(work, name="before.log", button="Save")
        page.wait_for_selector(".toast:has-text('Saved')")
        saved = open(f"{work}/before.log", encoding="utf-8").read()
        ok(saved.count("EXECUTE_STATEMENT_FINISH") >= 3, "the events saved as .log (the text of the server)")
        for v in (14, 15):
            cur.execute("SELECT COUNT(*) FROM RDB$RELATIONS WHERE RDB$RELATION_ID > ?", (v,))
            cur.fetchall()
        other.commit()
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].filter((td) => td.textContent.includes('RDB$RELATION_ID > ?')).length >= 5", timeout=15000)
        page.click(f"{P} .tr-compare")
        builtin_dialog(work, file="before.log")
        page.wait_for_selector(f"{P} .tr-cmpgrid tbody tr")
        crow = page.locator(f"{P} .tr-cmpgrid tbody tr").filter(has_text="RDB$RELATION_ID > ?")
        cells = crow.locator("td").all_inner_texts()
        ok(cells[1] == "3" and cells[2] == "5", f"compared with the saved log: 3 runs before, 5 in this list {cells[:3]}")
        shot(page, "v139_compare")
        page.click(f"{P} .tr-cmpchip button")
        page.click(f"{P} .tr-statsbtn")
        page.click(f"{P} .tr-open")
        builtin_dialog(work, file="before.log")
        page.wait_for_selector(f"{P} .tr-filechip:not([hidden])")
        n_file = page.locator(f"{P} .tr-grid tbody tr").count()
        ok(n_file == saved.count("\n20") + (1 if saved.startswith("20") else 0) or n_file > 0, f"the saved log opened in the list ({n_file} events)")
        ok(page.locator(f"{P} .tr-grid tbody tr").filter(has_text="RDB$RELATION_ID > ?").count() == 3, "the list shows the events of the file")
        page.click(f"{P} .tr-filechip button")
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].filter((td) => td.textContent.includes('RDB$RELATION_ID > ?')).length >= 5")
        ok(True, "✕: back to the live events")
        # a saved session in which a statement becomes slower: ⚠ in the statistics, the chart of its runs
        ev = []
        for i in range(12):
            ms = 10 if i < 6 else 60
            ev.append(f"2026-12-20T10:{i:02d}:00.0000 (1:0x1) EXECUTE_STATEMENT_FINISH\n"
                      "\t/data/x.fdb (ATT_7, SYSDBA:NONE, NONE, TCPv4:127.0.0.1/1)\n\t/usr/bin/app:1\n\t\t(TRA_9, READ_COMMITTED | WAIT | READ_WRITE)\n\n"
                      f"Statement {i + 1}:\n{'-' * 79}\nSELECT * FROM NAROCILA WHERE KUPEC = {i}\n{'^' * 79}\nPLAN (NAROCILA NATURAL)\n"
                      f"1 records fetched\n      {ms} ms, 30 fetch(es)\n")
        with open(f"{work}/slower.log", "w", encoding="utf-8") as fh:
            fh.write("\n".join(ev))
        page.click(f"{P} .tr-open")
        builtin_dialog(work, file="slower.log")
        page.wait_for_selector(f"{P} .tr-filechip:not([hidden])")
        page.wait_for_function("() => document.querySelector('.tab-page.active .tr-statsbtn').textContent.includes('⚠ 1')")
        ok(True, "a statement 6× slower at the end: Σ Statistics ⚠ 1")
        page.click(f"{P} .tr-statsbtn")
        page.wait_for_selector(f"{P} .tr-statsgrid tr.tr-slow")
        ok(page.locator(f"{P} .tr-statsgrid tr.tr-slow .tr-warn").count() == 1 and page.locator(f"{P} .tr-statsgrid .tr-spark.slow").count() == 1,
           "the statistics: ⚠ and an orange trend line")
        page.locator(f"{P} .tr-statsgrid tr.tr-slow").click()
        page.wait_for_selector(f"{P} .tr-trendbox:not([hidden]) svg.tr-chart")
        ok(page.locator(f"{P} .tr-chart circle").count() == 12 and "+500 %" in page.inner_text(f"{P} .tr-trendhead"),
           f"the chart of its 12 runs, the slow-down in the header: {page.inner_text(f'{P} .tr-trendhead')!r}")
        shot(page, "v139_trend")
        page.click(f"{P} .tr-group:not([hidden]):not(.tr-filechip):not(.tr-cmpchip) button")
        ok(page.locator(f"{P} .tr-trendbox[hidden]").count() == 1, "✕ on the statement: the chart is hidden")
        # the baseline of a saved session: in base.log the same statement took 50 ms – 60 ms is not 50 % slower
        with open(f"{work}/base.log", "w", encoding="utf-8") as fh:
            fh.write("\n".join(x.replace("      10 ms", "      50 ms").replace("      60 ms", "      50 ms").replace("2026-12-20", "2026-12-19") for x in ev))
        page.click(f"{P} .tr-statsbtn")
        page.wait_for_selector(f"{P} .tr-statsgrid")
        page.click(f"{P} .tr-compare")
        builtin_dialog(work, file="base.log")
        page.wait_for_selector(f"{P} .tr-cmpgrid tbody tr")
        page.wait_for_function("() => !document.querySelector('.tab-page.active .tr-statsbtn').textContent.includes('⚠')")
        ok(True, "against base.log (50 ms) the statement is not slower: no ⚠")
        page.click(f"{P} .tr-cmpchip button")
        page.wait_for_function("() => document.querySelector('.tab-page.active .tr-statsbtn').textContent.includes('⚠ 1')")
        ok(True, "the comparison ended: against its first runs again ⚠ 1")
        page.click(f"{P} .tr-statsbtn")
        page.click(f"{P} .tr-filechip button")
        # stop
        page.click(f"{P} .tr-stop")
        page.wait_for_selector(f"{P} .tr-stop:has-text('Start again')")
        time.sleep(1)
        sessions = subprocess.run(["python3", "-c", "from firebird.driver import connect_server\nwith connect_server('localhost', user='SYSDBA', password='masterkey') as s: print(len([x for x in s.trace.sessions.values() if 'Datakrator' in (x.name or '')]))"],
                                  capture_output=True, text=True).stdout.strip()
        ok(sessions == "0", "Stop ends the trace session on the server")
        ok(page.locator(".tab.busy").count() == 0, "the tab is no longer busy")
        # Open in SQL editor
        page.locator(f"{P} .tr-grid tr:has(td.tr-sql:has-text('RDB$RELATION_ID = ?'))").first.click()
        page.click(f"{P} .tr-detail button:has-text('Open in SQL editor')")
        page.wait_for_selector(f"{A} .sqled textarea")
        txt = page.locator(f"{A} .sqled textarea").input_value()
        ok("RDB$RELATION_ID = ?" in txt and "param0" in txt, "Open in SQL editor: the SQL with its parameters as a comment")
        page.locator(".tab:has-text('Firebird trace')").click()
        # ---- audit
        page.click(NEXT)                       # Audit →
        page.wait_for_selector(f"{P} .tr-auditcard")
        ok(page.locator(f"{P} .tr-auditcard .tool-badge:has-text('off')").count() == 1, "audit: off at the start")
        shot(page, "v139_audit_off")
        page.click(f"{P} .tr-enable")
        page.wait_for_selector(f"{P} .tr-restart")
        ok("AuditTraceConfigFile = /etc/firebird/3.0/dbw_audit.conf" in open(CONF).read(), "audit: firebird.conf points to dbw_audit.conf")
        ok(page.locator(f"{P} .tr-auditcard .tool-badge:has-text('on')").count() == 1, "audit: shown as on, with the restart note")
        other.close(); other = None
        restart_firebird()
        page.click(f"{P} .tr-auditact button:has-text('Refresh')")
        page.wait_for_selector(f"{P} .tr-auditlive", timeout=15000)
        c2 = connect("localhost:/var/lib/firebird/data/dbw.fdb", user="SYSDBA", password="masterkey")
        cur = c2.cursor(); cur.execute("SELECT 'audited statement' FROM RDB$DATABASE"); cur.fetchall(); c2.commit(); c2.close()
        page.wait_for_function("() => [...document.querySelectorAll('.tab-page.active .tr-grid td.tr-sql')].some((td) => td.textContent.includes('audited statement'))", timeout=15000)
        ok(True, "audit: the log is shown as the server writes it")
        shot(page, "v139_audit_on")
        page.click(f"{P} .tr-disable")
        page.wait_for_selector(f"{P} .tr-auditcard .tool-badge:has-text('off')")
        ok("#AuditTraceConfigFile = " in open(CONF).read(), "audit: switched off in firebird.conf")
        ok(not errors, f"no page errors {errors}")
        print("ALL OK")
    finally:
        if other is not None:
            try:
                other.close()
            except Exception:
                pass
        open(CONF, "w", encoding="utf-8").write(orig_conf)
        for f in ("/etc/firebird/3.0/dbw_audit.conf", CONF + ".dbw-backup", "/var/log/firebird/dbw_audit.log"):
            if os.path.exists(f):
                os.remove(f)
        restart_firebird()
        try:
            api("connections/delete", {"id": cid})
        except Exception:
            pass
        b.close()
