# Browser UI test v1.17 – computed (ƒx) columns of the referenced table in the foreign key lists: typing in a foreign
# key cell of the data view and in a query parameter compared with a foreign key column.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import sqlite3
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def cell(page, row, col_name):
    names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    return page.locator(f"{A} .grid-rows .c[data-r='{row}'][data-c='{names.index(col_name)}']")
db = sqlite3.connect("/tmp/dbwtest/demo.db")
k2 = db.execute("select naziv, mesto from kupci where id = 2").fetchone()
n2 = db.execute("select count(*) from narocila where kupec_id = 2").fetchone()[0]

def add_column(page, name, formula, after=None):
    page.click(f"{A} button:has-text('ƒx')")
    page.wait_for_selector(".modal .formula-input")
    page.locator(".modal input.input >> nth=0").fill(name)
    if after:
        page.locator(".modal select >> nth=1").select_option(label=after)
    page.fill(".modal .formula-input", formula)
    page.wait_for_timeout(400)
    page.click(".modal .modal-foot button:has-text('Add column')")
    page.wait_for_timeout(500)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has-text('Tables')")
    # computed columns of kupci (one of them with a lookup into another table)
    page.dblclick("#tree .trow:has-text('kupci')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    add_column(page, "Oznaka", '=[@naziv] & " – " & [@mesto]', after="naziv")
    add_column(page, "Naročil", "=COUNTIF(narocila[kupec_id], [@id])")
    view = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    ok(view == ["id", "naziv", "Oznaka", "mesto", "popust", "telefon", "Naročil"], f"computed columns added to kupci {view}")

    # 1. typing in a foreign key cell of narocila
    page.dblclick("#tree .trow:has-text('narocila')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    cell(page, 3, "kupec_id").click()
    page.keyboard.type("2")
    page.wait_for_selector(".fk-pop .fk-table th.computed")
    heads = page.locator(".fk-pop thead th").all_inner_texts()
    ok([h.replace("ƒx", "") for h in heads] == view, f"1. ƒx columns of kupci in the list, in the order of the data view {heads}")
    row = page.locator(".fk-pop tbody tr").filter(has=page.locator("td.key:text-is('2')"))
    vals = row.locator("td.computed").all_inner_texts()
    ok(vals == [f"{k2[0]} – {k2[1] or ''}", str(n2)], f"1. computed values (also with a lookup) {vals}")
    shot(page, "170_fk_list_computed")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    cell(page, 4, "kupec_id").click()
    page.keyboard.press("F2")
    page.keyboard.press("Control+Space")
    page.wait_for_selector(".fk-pop .fk-table th.computed")
    ok(page.locator(".fk-pop th.computed").count() == 2, "1. ƒx columns also in the list of all columns (Ctrl+Space)")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")

    # 2. query parameter compared with the foreign key column
    page.click(".tab:has-text('Query 1')")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill("select * from narocila where kupec_id = :kupec")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    v = page.locator(".params-dlg .p-val")
    v.fill("")
    v.press_sequentially("2")
    page.wait_for_selector(".fk-pop .fk-table th.computed")
    row = page.locator(".fk-pop tbody tr").filter(has=page.locator("td.key:text-is('2')"))
    ok(row.locator("td.computed").all_inner_texts() == [f"{k2[0]} – {k2[1] or ''}", str(n2)], "2. ƒx columns in the parameter list")
    shot(page, "171_param_list_computed")
    v.press("Escape")
    page.click(".params-dlg .modal-foot button:has-text('Cancel')")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.17 USPEŠNI")
