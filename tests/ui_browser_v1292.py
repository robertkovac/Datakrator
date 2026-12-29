# Browser UI test v1.29.2 – after a structure change the open tabs of related tables and views show the new structure
# (unsaved changes in them are kept). Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB.
import sqlite3
from playwright.sync_api import sync_playwright
DB = "/tmp/dbwtest/demo.db"
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def db(sql):
    c = sqlite3.connect(DB); r = c.execute(sql).fetchall(); c.close(); return r
A = ".tab-page.active"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has(.tlabel:text-is('Tables'))")
    page.click("#tree .trow:has(.tlabel:text-is('Views'))")

    def open_struct(name, sub="Structure"):
        page.dblclick(f"#tree .trow:has(.tlabel:text-is('{name}'))")
        page.wait_for_selector(f"{A} .grid-rows .row")
        page.click(f"{A} .subtab:has-text('{sub}')")
        page.wait_for_selector(f"{A} .st-table.cols")

    def len_of(col):
        row = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator(f"td.c-name input[value='{col}']"))
        return row.locator("td.c-len input").input_value()

    def tab(name):
        page.click(f"#tabstrip .tab:has(.lbl:text-is('{name}'))")
        page.wait_for_timeout(300)

    # related tabs: a view on the table, a table with a foreign key to it, and one with unsaved structure changes
    open_struct("v_promet", "Columns")
    ok(len_of("mesto") == "40", "view shows mesto VARCHAR(40)")
    open_struct("narocila")
    page.click(f"{A} .st-tabs .subtab:has-text('Foreign')")
    open_struct("dokumenti")
    page.click(f"{A} button:has-text('+ Column')")
    page.locator(f"{A} .st-table.cols tbody tr:last-child td.c-name input").fill("opomba2")
    page.wait_for_timeout(200)
    # the change: kupci.mesto VARCHAR(40) → VARCHAR(60) (SQLite: the table is rebuilt)
    open_struct("kupci")
    row = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='mesto']"))
    row.locator("td.c-len input").fill("60")
    row.locator("td.c-len input").dispatch_event("change")
    page.click(f"{A} button:has-text('Apply changes')")
    page.wait_for_selector(".mig-dlg .mig-summary")
    page.click(".mig-dlg .modal-foot button:has-text('Run all steps')")
    page.wait_for_selector(".mig-dlg .mig-summary.ok", timeout=30000)
    page.click(".mig-dlg .modal-foot button:has-text('Close')")
    page.wait_for_timeout(1200)
    ok("VARCHAR(60)" in db("SELECT sql FROM sqlite_master WHERE name = 'kupci'")[0][0], "kupci changed")
    toasts = " | ".join(page.locator(".toast").all_inner_texts())
    print("toasts:", toasts)
    ok("Refreshed the open related tabs" in toasts and "v_promet" in toasts and "narocila" in toasts, "toast lists the refreshed tabs")
    ok("dokumenti (unsaved structure changes kept)" in toasts, "tab with unsaved structure changes is not refreshed")
    shot(page, "v1292_toasts")
    tab("v_promet")
    ok(len_of("mesto") == "60", "the open view tab shows the new length without reopening")
    tab("dokumenti")
    ok(page.locator(f"{A} .st-table.cols tbody tr:last-child td.c-name input").input_value() == "opomba2"
       and "1 pending change" in page.inner_text(f"{A} .struct-host"), "unsaved new column in dokumenti kept")
    # a direct change (rename of the referenced key column): the foreign key in the open narocila tab follows
    tab("kupci")
    page.click(f"{A} .st-tabs .subtab:has-text('Columns')")
    page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("td.c-name input[value='id']")).locator("td.c-name input").fill("kupec_key")
    page.click(f"{A} button:has-text('Apply changes')")
    try:
        page.wait_for_selector(".modal .preview-ed, .mig-dlg .mig-summary", timeout=8000)
    except Exception:
        shot(page, "v1292_dbg"); print(page.locator(".toast").all_inner_texts()); raise
    if page.locator(".mig-dlg").count():
        shot(page, "v1292_rename_dlg")
        print("rename goes through the process:", page.inner_text(".mig-dlg .mig-summary"))
        page.click(".mig-dlg .modal-foot button:has-text('Run all steps')")
        page.wait_for_selector(".mig-dlg .mig-summary.ok", timeout=30000)
        page.click(".mig-dlg .modal-foot button:has-text('Close')")
    else:
        page.click(".modal-foot button.primary")
    page.wait_for_timeout(1500)
    print("db:", db("SELECT sql FROM sqlite_master WHERE name IN ('kupci', 'narocila')"))
    tab("narocila")
    fk = page.inner_text(f"{A} .st-scroll")
    ok("kupec_key" in fk, "narocila's open Foreign keys page shows the renamed referenced column")
    shot(page, "v1292_narocila_fk")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.29.2 USPEŠNI")
