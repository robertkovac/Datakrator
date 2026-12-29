# Browser UI test v1.18 – Ctrl+Space / ▾ open the foreign key list searched in one (the key) column; in the open list
# Ctrl+Space / ▾ switch between all columns and the key column – in the data view and in the parameter dialog.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
from playwright.sync_api import sync_playwright
errors = []
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def cell(page, row, col_name):
    names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    return page.locator(f"{A} .grid-rows .c[data-r='{row}'][data-c='{names.index(col_name)}']")
def head(page):
    page.wait_for_selector(".fk-pop .fk-head")
    page.wait_for_timeout(150)
    return page.inner_text(".fk-pop .fk-head")
def mode(page):
    t = head(page)
    return "all" if "– search in all columns" in t else "key" if "– search in id only" in t else t

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has-text('narocila')")
    page.wait_for_selector(f"{A} .grid-rows .row")

    # ---- data view
    cell(page, 2, "kupec_id").click()
    page.keyboard.press("Control+Space")
    ok(mode(page) == "key", "grid: Ctrl+Space opens the list searched in the key column")
    val = cell(page, 2, "kupec_id").inner_text().replace("↗", "").strip()
    page.wait_for_timeout(300)
    keys = page.locator(".fk-pop tbody td.key").all_inner_texts()
    ok(keys and all(k.startswith(val) for k in keys), f"grid: only rows matching the value of the cell ({val}: {keys})")
    ok(page.locator(".fk-pop tbody tr.sel td.key").inner_text() == val, "grid: the row of the current value is selected")
    ok("Ctrl+Space: search in all columns" in head(page), "grid: the list says how to switch")
    page.keyboard.press("Control+Space")
    ok(mode(page) == "all", "grid: Ctrl+Space again → all columns")
    ok("Ctrl+Space: search in id only" in head(page), "grid: … and how to switch back")
    page.keyboard.type("Celje")
    page.wait_for_timeout(500)
    n = page.locator(".fk-pop tbody tr").count()
    ok(n > 0, f"grid: all columns searched ({n} rows with Celje)")
    page.keyboard.press("Control+Space")
    ok(mode(page) == "key", "grid: Ctrl+Space again → key column")
    page.wait_for_timeout(400)
    ok(page.locator(".fk-pop tbody tr").count() == 0, "grid: 'Celje' is not found in the key column")
    page.keyboard.press("Escape"); page.keyboard.press("Escape")
    cell(page, 3, "kupec_id").dblclick()
    page.wait_for_selector(f"{A} .cell-pick")
    page.locator(f"{A} .cell-pick").dispatch_event("mousedown")
    ok(mode(page) == "key", "grid: ▾ opens the list searched in the key column")
    page.locator(f"{A} .cell-pick").dispatch_event("mousedown")
    ok(mode(page) == "all", "grid: ▾ again → all columns")
    page.keyboard.press("Escape"); page.keyboard.press("Escape")

    # ---- parameter dialog
    page.click(".tab:has-text('Query 1')")
    page.locator(f"{A} .sqled textarea >> nth=0").fill("select * from narocila where kupec_id = :k")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    v = page.locator(".params-dlg .p-val")
    v.fill("3")
    v.press("Escape")
    page.wait_for_timeout(150)
    v.press("Control+Space")
    ok(mode(page) == "key", "parameters: Ctrl+Space opens the list searched in the key column")
    page.wait_for_timeout(300)
    keys = page.locator(".fk-pop tbody td.key").all_inner_texts()
    ok(keys and all(k.startswith("3") for k in keys), f"parameters: only rows matching the entered value {keys}")
    v.press("Control+Space")
    ok(mode(page) == "all", "parameters: Ctrl+Space again → all columns")
    v.press("Control+Space")
    ok(mode(page) == "key", "parameters: and back to the key column")
    v.press("Escape")
    page.wait_for_timeout(150)
    page.click(".params-dlg .p-fk")
    ok(mode(page) == "key", "parameters: ▾ opens the list searched in the key column")
    page.click(".params-dlg .p-fk")
    ok(mode(page) == "all", "parameters: ▾ again → all columns")
    v.press("Escape")
    page.click(".params-dlg .modal-foot button:has-text('Cancel')")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.18 USPEŠNI")
