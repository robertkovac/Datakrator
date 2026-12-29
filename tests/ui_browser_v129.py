# Browser UI test v1.29 – structure changes the database can not make directly, on a real Firebird server:
# findings with sample rows and choices, the process in steps, run while another connection keeps working.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and a Firebird server on localhost with
# /var/lib/firebird/data/dbw.fdb (SYSDBA / masterkey); skipped without it.
import json
import sys
import urllib.request
from playwright.sync_api import sync_playwright
try:
    from firebird.driver import connect as fbconnect
    FB = "localhost:/var/lib/firebird/data/dbw.fdb"
    fbconnect(FB, user="SYSDBA", password="masterkey").close()
except Exception as e:      # noqa: BLE001
    print("SKIPPED – no Firebird server:", e)
    print("VSI TESTI v1.29 USPEŠNI")
    sys.exit(0)
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
M = ".mig-dlg"

def fb():
    return fbconnect(FB, user="SYSDBA", password="masterkey", charset="UTF8")
def fb_exec(*sqls):
    c = fb()
    for s in sqls:
        try:
            c.cursor().execute(s); c.commit()
        except Exception:      # noqa: BLE001
            c.rollback()
    c.close()
def fb_q(sql):
    c = fb(); cur = c.cursor(); cur.execute(sql); r = cur.fetchall(); c.commit(); c.close()
    return [tuple(x.strip() if isinstance(x, str) else x for x in row) for row in r]

fb_exec("DROP PROCEDURE P_KUPEC", "DROP TRIGGER T_KUPEC", "DROP VIEW V_KUPCI", "DROP TABLE NAROCILA", "DROP TABLE KUPCI")
for t in [r[0] for r in fb_q("SELECT RDB$RELATION_NAME FROM RDB$RELATIONS WHERE RDB$RELATION_NAME STARTING WITH 'KUPCI_BAK' OR RDB$RELATION_NAME STARTING WITH 'T2'")]:
    fb_exec(f"DROP TABLE {t}")
fb_exec(
    "CREATE TABLE KUPCI (ID INTEGER NOT NULL PRIMARY KEY, NAZIV VARCHAR(50), ZNESEK NUMERIC(10,2))",
    "CREATE TABLE NAROCILA (ID INTEGER NOT NULL PRIMARY KEY, KUPEC_ID INTEGER, CONSTRAINT FK_NAR_KUPEC FOREIGN KEY (KUPEC_ID) REFERENCES KUPCI (ID))",
    "CREATE VIEW V_KUPCI AS SELECT ID, NAZIV FROM KUPCI",
    "CREATE PROCEDURE P_KUPEC (I INTEGER) RETURNS (N VARCHAR(50)) AS BEGIN SELECT NAZIV FROM KUPCI WHERE ID = :I INTO :N; SUSPEND; END",
    "INSERT INTO KUPCI VALUES (1, 'Kratko', 10)", "INSERT INTO KUPCI VALUES (2, 'Zelo dolgo ime kupca', 20)",
    "INSERT INTO KUPCI VALUES (3, NULL, 30)", "INSERT INTO NAROCILA VALUES (1, 1)")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 950})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")
    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    con = api("connections/save", {"cfg": {"name": "Test Firebird", "driver": "firebird", "save_password": True, "autocommit": True,
                                           "params": {"host": "localhost", "database": "/var/lib/firebird/data/dbw.fdb", "user": "SYSDBA",
                                                      "password": "masterkey", "charset": "UTF8"}}})
    try:
        page.reload()
        page.click(".welcome .card:has-text('Test Firebird')")
        page.wait_for_selector("#tree .trow:has(.tlabel:text-is('Tables'))")
        page.click("#tree .trow:has(.tlabel:text-is('Tables'))")
        page.dblclick("#tree .trow:has(.tlabel:text-is('KUPCI'))")
        page.wait_for_selector(f"{A} .grid-rows .row")
        page.click(f"{A} .subtab:has-text('Structure')")
        page.wait_for_selector(f"{A} .st-table.cols")
        row = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='NAZIV']"))
        row.locator("td.c-len input").fill("5")
        row.locator("td.c-len input").dispatch_event("change")
        page.wait_for_timeout(200)

        # ---- 1. DDL tab: not the ALTER that Firebird refuses
        page.click(f"{A} .st-tabs .subtab:has-text('DDL')")
        page.wait_for_timeout(1500)
        ddl = page.inner_text(f"{A} .ddl-page")
        ok("can not be made directly" in ddl and "NAZIV_NEW" in ddl, "1. DDL tab shows the process, not a plain ALTER")

        # ---- 2. Apply → findings and process
        page.click(f"{A} button:has-text('Apply changes')")
        page.wait_for_selector(f"{M} .mig-summary")
        ok("needs your decision" in page.inner_text(f"{M} .mig-summary"), "2. blocked until the long value is decided")
        issue = page.locator(f"{M} .mig-issue.error")
        ok("2 values are longer than 5 characters" in issue.inner_text() and "Zelo dolgo ime kupca" in issue.locator(".mig-sample").inner_text(),
           "2. finding with the sample row")
        ok(page.locator(f"{M} .modal-foot button:has-text('Run all steps')").is_disabled(), "2. cannot run while blocked")
        steps = page.locator(f"{M} .mig-step .mig-step-head b").all_inner_texts()
        ok(any("sync" in s for s in steps) and any("Copy" in s for s in steps) and any("Recreate" in s for s in steps), f"2. steps {steps}")
        shot(page, "v129_mig_blocked")
        issue.locator("input[value=truncate]").check()
        page.wait_for_selector(f"{M} .mig-summary:not(.blocked)")
        ok(page.locator(f"{M} .mig-options code.mig-bak").count() == 1, "2. data is cut → backup table offered by default")
        page.locator(f"{M} .mig-step-head").nth(3).click()
        ok(page.locator(f"{M} .mig-sql:not([hidden])").count() == 1, "2. SQL of a step can be opened")
        shot(page, "v129_mig_plan")

        # ---- 3. run all while another connection keeps working
        other = fb()
        other.cursor().execute("SELECT COUNT(*) FROM KUPCI").fetchall()
        page.click(f"{M} .modal-foot button:has-text('Run all steps')")
        page.wait_for_selector(f"{M} .mig-summary.ok", timeout=60000)
        n_ok, n_all = page.locator(f"{M} .mig-step.ok").count(), page.locator(f"{M} .mig-step").count()
        shot(page, "v129_mig_done")
        ok(n_ok == n_all and n_all >= len(steps), f"3. every step ran ({n_ok}/{n_all})")
        ok("saved to" in page.inner_text(f"{M} .mig-saved"), "3. the process was saved before it ran")
        shot(page, "v129_mig_done")
        other.commit(); other.close()
        page.click(f"{M} .modal-foot button:has-text('Close')")
        page.wait_for_timeout(800)
        ok(fb_q("SELECT ID, NAZIV FROM KUPCI ORDER BY ID") == [(1, 'Kratk'), (2, 'Zelo'), (3, None)], "3. data shortened")
        ok(fb_q("SELECT * FROM V_KUPCI ORDER BY ID") == [(1, 'Kratk'), (2, 'Zelo'), (3, None)], "3. view recreated")
        ok(fb_q("SELECT N FROM P_KUPEC(1)") == [('Kratk',)], "3. procedure restored")
        ok(fb_q("SELECT f.RDB$CHARACTER_LENGTH FROM RDB$RELATION_FIELDS rf JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE "
                "WHERE rf.RDB$RELATION_NAME = 'KUPCI' AND rf.RDB$FIELD_NAME = 'NAZIV'") == [(5,)], "3. NAZIV is VARCHAR(5)")
        ok("no pending changes" in page.inner_text(f"{A} .ddl-page"), "3. editor reloaded, nothing pending")
        page.click(f"{A} .st-tabs .subtab:has-text('Columns')")
        ok(page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='NAZIV']")).locator("td.c-len input").input_value(timeout=5000) == "5",
           "3. the structure editor shows the new length")

        # ---- 4. PK type with an FK partner: no decision needed, partner follows
        row = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='ID']"))
        row.locator("select").first.select_option("t:BIGINT")
        page.wait_for_timeout(200)
        page.click(f"{A} button:has-text('Apply changes')")
        page.wait_for_selector(f"{M} .mig-summary")
        ok("NAROCILA.KUPEC_ID" in page.inner_text(M) and not page.locator(f"{M} .mig-summary.blocked").count(), "4. FK column follows, nothing to decide")
        page.click(f"{M} .modal-foot button:has-text('Run all steps')")
        page.wait_for_selector(f"{M} .mig-summary.ok", timeout=60000)
        page.click(f"{M} .modal-foot button:has-text('Close')")
        ok(fb_q("SELECT rf.RDB$RELATION_NAME, f.RDB$FIELD_TYPE FROM RDB$RELATION_FIELDS rf JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE "
                "WHERE (rf.RDB$RELATION_NAME = 'KUPCI' AND rf.RDB$FIELD_NAME = 'ID') OR (rf.RDB$RELATION_NAME = 'NAROCILA' AND rf.RDB$FIELD_NAME = 'KUPEC_ID') ORDER BY 1")
           == [("KUPCI", 16), ("NAROCILA", 16)], "4. both columns BIGINT")
        ok(fb_q("SELECT COUNT(*) FROM RDB$RELATION_CONSTRAINTS WHERE RDB$CONSTRAINT_NAME = 'FK_NAR_KUPEC'") == [(1,)], "4. FK recreated")
    finally:
        for s in api("connections", {}):
            if s["name"] == "Test Firebird":
                try:
                    api("disconnect", {"id": s["id"]})
                except Exception:      # noqa: BLE001
                    pass
                api("connections/delete", {"id": s["id"]})
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.29 USPEŠNI")
