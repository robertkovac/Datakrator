# Browser UI test v1.15 – the SQL is checked before the parameter dialog opens; invalid SQL: error shown, no dialog.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")

    ta.fill("select id, nazivv from kupci where id = :id")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".toast.error")
    page.wait_for_timeout(300)
    ok(page.locator(".params-dlg").count() == 0, "invalid SQL: the parameter dialog is not opened")
    ok("no such column: nazivv" in page.locator(".toast.error").first.inner_text(), "invalid SQL: message shown")
    log = page.locator(f"{A} .vs-bottom").inner_text()
    ok("no such column: nazivv" in log and "not run" in log, "error in the messages of the query")
    ok(page.locator(f"{A} .marks .mark.error, {A} .marks .error").count() >= 1, "statement marked in the editor")
    shot(page, "150_sql_check")

    # a script: only the wrong statement is reported, with its position
    ta.fill("select 1;\nselect * from kupci wher id = :id;")
    page.click(f"{A} button:has-text('Script')")
    page.wait_for_timeout(700)
    ok(page.locator(".params-dlg").count() == 0 and "syntax error" in page.locator(f"{A} .vs-bottom").inner_text(), "script: syntax error reported, no dialog")

    # valid SQL: the dialog opens as before
    ta.fill("select id, naziv from kupci where id = :id")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    ok(True, "valid SQL: the parameter dialog opens")
    page.locator(".params-dlg .p-val").fill("5")
    page.locator(".params-dlg .p-val").press("Enter")      # the row of the list (id is the primary key)
    page.wait_for_timeout(200)
    if page.locator(".params-dlg").count():
        page.locator(".params-dlg .p-val").press("Enter")
    page.wait_for_timeout(700)
    ok(page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='0']").all_inner_texts() == ["5"], "valid SQL ran")

    # selection: the position of the error is inside the selection
    ta.fill("select 1;\n\nselect * from kupci where idd = :id")
    ta.evaluate("t => { t.focus(); t.setSelectionRange(11, t.value.length); }")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_timeout(700)
    ok(page.locator(".params-dlg").count() == 0 and "no such column: idd" in page.locator(f"{A} .vs-bottom").inner_text(), "selected statement checked")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.15 USPEŠNI")
