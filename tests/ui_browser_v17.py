# Browser UI test v1.7 (no "New…" in object forms; new table with indexes, foreign keys and triggers).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import sqlite3
from playwright.sync_api import sync_playwright
DB = "/tmp/dbwtest/demo.db"
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def pick_columns(page, names):
    page.wait_for_selector(".modal .colpick-row")
    for n in names:
        page.locator(".modal .colpick-row").filter(has_text=n).locator("input").check()
    page.click(".modal-foot .btn.primary")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    # 1. forms have the picker but no "New…"
    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has-text('kupci')")
    page.wait_for_selector(f"{A} .objbar .table-picker")
    ok(page.locator(f"{A} .objbar-new").count() == 0, "table form: picker without New…")
    page.click("#tree .trow:has-text('Triggers')")
    page.dblclick("#tree .trow:has-text('trg_artikli')")
    page.wait_for_selector(f"{A} .objbar .table-picker")
    ok(page.locator(f"{A} .objbar-new, {A} button:has-text('New…')").count() == 0, "trigger form: picker without New…")
    # 2. new table from Editors ▸ Table… ▸ New
    page.click("#menubar .mb-item[data-menu='Editors']")
    page.click(".ctx-menu .item:has(.lbl:text-is('Table…'))")
    page.wait_for_selector(".tp-dialog .tp-new")
    page.click(".tp-dialog .tp-new")
    page.wait_for_selector(f"{A} .st-tabs")
    tabs = [t.split()[0] for t in page.locator(f"{A} .st-tabs .subtab").all_inner_texts()]
    ok(tabs == ["Columns", "Indexes", "Foreign", "Triggers", "DDL"], f"new table: same tabs as an existing table {tabs}")
    page.fill(f"{A} .st-toolbar input.input.sm", "racuni")
    page.click(f"{A} button:has-text('+ Column')")
    last = page.locator(f"{A} .st-table.cols tbody tr:last-child")
    last.locator("td.c-name input").fill("kupec_id")
    last.locator("select").select_option("t:INTEGER")
    # index
    page.click(f"{A} .st-tabs .subtab:has-text('Indexes')")
    page.click(f"{A} button:has-text('+ Index')")
    pick_columns(page, ["name"])
    # foreign key
    page.click(f"{A} .st-tabs .subtab:has-text('Foreign')")
    page.click(f"{A} button:has-text('+ Foreign key')")
    pick_columns(page, ["kupec_id"])
    row = page.locator(f"{A} .st-table tbody tr").first
    row.locator("select >> nth=0").select_option("kupci")
    page.wait_for_timeout(300)
    row.locator("button[title='Choose referenced columns']").click()
    pick_columns(page, ["id"])
    row.locator("select >> nth=1").select_option("CASCADE")
    shot(page, "80_new_table_fk")
    # trigger
    page.click(f"{A} .st-tabs .subtab:has-text('Triggers')")
    page.click(f"{A} button:has-text('+ Trigger')")
    page.wait_for_timeout(500)
    ok("racuni" in page.locator(f"{A} .trg-editor textarea").input_value(), "new trigger template uses the new table name")
    page.locator(f"{A} .trg-editor textarea").fill("CREATE TRIGGER trg_racuni AFTER INSERT ON racuni BEGIN SELECT 1; END")
    cnt = page.locator(f"{A} .st-tabs").inner_text()
    page.click(f"{A} .st-tabs .subtab:has-text('DDL')")
    page.wait_for_function("!document.querySelector('.tab-page.active .ddl-page').innerText.includes('generating')", timeout=5000)
    ddl = page.inner_text(f"{A} .ddl-page")
    print(ddl)
    ok("CREATE TABLE racuni" in ddl and "FOREIGN KEY (kupec_id) REFERENCES kupci (id) ON DELETE CASCADE" in ddl
       and "CREATE INDEX IX_racuni_name ON racuni (\"name\")" in ddl and "CREATE TRIGGER trg_racuni" in ddl, "DDL: table + FK + index + trigger")
    shot(page, "81_new_table_ddl")
    page.click(f"{A} button:has-text('Create table')")
    page.wait_for_selector(".modal")
    page.click(".modal-foot button.primary")
    page.wait_for_timeout(1200)
    c = sqlite3.connect(DB)
    fks = c.execute("PRAGMA foreign_key_list(racuni)").fetchall()
    idx = [r[1] for r in c.execute("PRAGMA index_list(racuni)").fetchall()]
    trg = c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='racuni'").fetchall()
    ok(fks and fks[0][2] == "kupci" and fks[0][6] == "CASCADE" and "IX_racuni_name" in idx and trg == [("trg_racuni",)], f"created: fk={fks} idx={idx} trg={trg}")
    ok(page.locator(f"{A} .objbar .tp-name").inner_text() == "racuni", "after creating, the form shows the new table")
    print("ERRORS:", errors)
    b.close()
