# Browser UI test v1.13 – calendar and foreign key lookup in the parameter dialog, "all columns" only in SELECT,
# JOIN … ON foreign key conditions in code completion, recent files (open / save with real paths), the order of the
# designer table menu and the editor's own context menu.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import os
import re
import shutil
from playwright.sync_api import sync_playwright
FILES = "/tmp/dbwtest/files"
shutil.rmtree(FILES, ignore_errors=True)
os.makedirs(FILES)
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def menu(page, top, item):
    page.click(f"#menubar .mb-item[data-menu='{top}']")
    page.wait_for_selector(".ctx-menu .item")
    page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")
def ac_labels(page):
    page.wait_for_timeout(450)
    if not page.locator(f"{A} .sqled .ac-pop").is_visible():
        return []
    return page.locator(f"{A} .sqled .ac-pop .ac-label").all_inner_texts()
def set_text(ta, text, pos=None):
    ta.fill(text)
    p = len(text) if pos is None else pos
    ta.evaluate("(t, p) => { t.focus(); t.setSelectionRange(p, p); }", p)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")

    # ---------------- 1./2. parameter dialog: calendar, foreign key lookup
    ta.fill("select * from narocila where kupec_id = :kupec and datum >= :od")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    ok("→ kupci.id" in page.locator(".params-dlg .p-fkref").inner_text(), "2. foreign key of the parameter shown")
    ok(not page.locator(".params-dlg .p-cal >> nth=0").is_visible() and page.locator(".params-dlg .p-cal >> nth=1").is_visible(),
       "1. calendar button only for the date parameter")
    page.click(".params-dlg .p-cal >> nth=1")
    page.wait_for_selector(".dp-pop .dp-day")
    shot(page, "130_param_calendar")
    page.click(".dp-pop .dp-day:text-is('15')")
    v = page.locator(".params-dlg .p-val >> nth=1").input_value()
    ok(re.fullmatch(r"\d{4}-\d{2}-15", v), f"1. date picked in the calendar ({v})")
    page.locator(".params-dlg .p-val >> nth=1").fill("2000-01-01")
    k = page.locator(".params-dlg .p-val >> nth=0")
    k.fill("")
    k.press_sequentially("1")
    page.wait_for_selector(".fk-pop .fk-table td")
    ok("search in id only" in page.locator(".fk-pop .fk-head").inner_text(), "2. typing searches in the key column")
    keys = page.locator(".fk-pop tbody td.key").all_inner_texts()
    ok(keys and all(x.startswith("1") for x in keys), f"2. rows of kupci whose id starts with 1 {keys[:5]}")
    ok("naziv" in page.locator(".fk-pop thead").inner_text(), "2. all columns of the referenced table shown")
    k.press("Escape")
    page.wait_for_timeout(150)
    ok(page.locator(".fk-pop").count() == 0 and page.locator(".params-dlg").count() == 1, "2. Esc closes only the list")
    k.fill("Podjetje 7 ")
    k.press("Control+Space")
    page.wait_for_function("document.querySelector('.fk-pop .fk-head')?.textContent.includes('all columns') && document.querySelectorAll('.fk-pop tbody tr').length")
    shot(page, "131_param_fk_lookup")
    k.press("Enter")
    ok(k.input_value() == "7", f"2. row chosen with Ctrl+Space + Enter ({k.input_value()})")
    ok(page.locator(".params-dlg").count() == 1, "2. Enter in the list does not run the query")
    k.press("Enter")
    page.wait_for_timeout(800)
    ok(page.locator(".params-dlg").count() == 0, "2. second Enter runs")
    kc = page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='1']").all_inner_texts()
    ok(kc and set(kc) == {"7"}, f"2. query ran with :kupec = 7 ({kc[:4]})")

    # ---------------- 3. "all columns" only in SELECT
    set_text(ta, "select  from kupci k", 7)
    ta.press("Control+Space")
    labels = ac_labels(page)
    ok(any("all" in x and "columns" in x for x in labels), f"3. all columns offered in SELECT {labels[:3]}")
    ta.press("Escape")
    set_text(ta, "select * from kupci k where ")
    ta.press("Control+Space")
    labels = ac_labels(page)
    ok(labels and not any("all" in x and "columns" in x for x in labels), f"3. no all columns in WHERE {labels[:3]}")
    ta.press("Escape")
    set_text(ta, "select * from kupci k where k")
    ta.press(".")
    labels = ac_labels(page)
    ok(labels and not any("columns" in x for x in labels), f"3. no all columns after k. in WHERE {labels[:3]}")
    ta.press("Escape")
    set_text(ta, "select * from kupci k join narocila n on n.kupec_id = k")
    ta.press(".")
    labels = ac_labels(page)
    ok(labels and not any("columns" in x for x in labels), f"3. no all columns in ON {labels[:3]}")
    ta.press("Escape")

    # ---------------- 4. JOIN … ON: foreign key conditions
    set_text(ta, "select * from kupci k join narocila n on")
    ta.press(" ")
    labels = ac_labels(page)
    ok(labels == ["n.kupec_id = k.id"], f"4. typing ON offers the foreign key condition {labels}")
    shot(page, "132_join_on")
    ta.press("Enter")
    ok(ta.input_value() == "select * from kupci k join narocila n on n.kupec_id = k.id", f"4. whole condition inserted: {ta.input_value()}")
    set_text(ta, "select * from narocila n join kupci k on k.id = n.kupec_id inner join artikli a on ")
    ta.press("Control+Space")
    labels = ac_labels(page)
    ok(labels and labels[0] == "a.id = n.artikel_id", f"4. condition with an earlier table, first in the list {labels[:3]}")
    ta.press("Escape")

    # ---------------- 7. own context menu in the editor
    set_text(ta, "select id, naziv from kupci where id < 3")
    ta.click(button="right")
    page.wait_for_selector(".ctx-menu .item")
    items = page.locator(".ctx-menu .item .lbl").all_inner_texts()
    ok(all(x in items for x in ["Run statement at cursor", "Cut", "Copy", "Paste", "Format SQL", "Copy as", "Paste from", "Code completion"]),
       f"7. editor context menu {items}")
    shot(page, "133_editor_menu")
    page.click(".ctx-menu .item:has(.lbl:text-is('Select all'))")
    sel = ta.evaluate("t => [t.selectionStart, t.selectionEnd]")
    ok(sel == [0, len("select id, naziv from kupci where id < 3")], "7. Select all from the menu")
    ta.click(button="right")
    page.click(".ctx-menu .item:has(.lbl:text-is('Run selection'))")
    page.wait_for_timeout(700)
    ok(page.locator(f"{A} .vs-bottom .grid-rows .row").count() == 2, "7. Run from the menu")

    # ---------------- 5. files: save with a real path, recent files
    ta.fill("select * from artikli;")
    page.click(f"{A} .ob-save")
    page.wait_for_selector(".file-dlg .fd-path")
    page.fill(".file-dlg .fd-path", FILES)
    page.press(".file-dlg .fd-path", "Enter")
    try:
        page.wait_for_function(f"document.querySelector('.file-dlg .fd-path').value === '{FILES}'", timeout=8000)
    except Exception:
        shot(page, "dbg_fd")
        print("DBG", page.locator(".file-dlg .fd-path").input_value(), page.locator(".toast").all_inner_texts())
        raise
    page.fill(".file-dlg .fd-name", "artikli")
    page.click(".file-dlg .modal-foot button:has-text('Save')")
    page.wait_for_timeout(500)
    ok(open(f"{FILES}/artikli.sql").read() == "select * from artikli;", "5. saved into the chosen file (.sql added)")
    ok(page.locator(".tab.active .tab-label, .tab.active").first.inner_text().strip().startswith("artikli.sql"), "5. tab named after the file")
    ta.fill("select * from artikli where id = 1;")
    ta.press("Control+s")
    page.wait_for_timeout(500)
    ok(page.locator(".file-dlg").count() == 0 and open(f"{FILES}/artikli.sql").read() == "select * from artikli where id = 1;", "5. Ctrl+S saves into the same file")
    open(f"{FILES}/druga.sql", "w").write("select 2;")
    menu(page, "Editors", "New query (SQL editor)")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click(f"{A} .ob-open")
    page.wait_for_selector(".file-dlg .fd-rec")
    ok(page.locator(".file-dlg .fd-rec .fd-rn").all_inner_texts() == ["artikli.sql"], "5. recent files in the Open dialog")
    page.wait_for_selector(".file-dlg .fd-row.file")
    ok(page.locator(".file-dlg .fd-path").input_value() == FILES, "5. Open starts in the folder of the last file")
    page.dblclick(".file-dlg .fd-row.file[data-name='druga.sql']")
    page.wait_for_timeout(400)
    ok(page.locator(f"{A} .sqled textarea >> nth=0").input_value() == "select 2;", "5. file opened from the folder list")
    menu(page, "Editors", "New query (SQL editor)")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click(f"{A} .ob-recent")
    page.wait_for_selector(".ctx-menu .item")
    rec = page.locator(".ctx-menu .item .lbl").all_inner_texts()
    ok(rec[:2] == ["druga.sql", "artikli.sql"], f"5. recent files in the ▾ menu, newest first {rec}")
    shot(page, "134_recent_files")
    page.click(".ctx-menu .item:has(.lbl:text-is('artikli.sql'))")
    page.wait_for_timeout(400)
    ok(page.locator(f"{A} .sqled textarea >> nth=0").input_value() == "select * from artikli where id = 1;", "5. recent file opened")

    # ---------------- 6. designer: "Add related table" under "Add all columns to the grid"
    page.locator(f"{A} .sqled textarea >> nth=0").fill("select * from kupci")
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-table .qd-thead")
    page.click(f"{A} .qd-table .qd-thead .qd-tname", button="right")
    page.wait_for_selector(".ctx-menu .item:has-text('Add related table')")
    items = page.locator(".ctx-menu > .item .lbl").all_inner_texts()
    ok(items.index("Remove table") == items.index("Add related table") + 1
       and items.index("Remove all columns from the grid") == items.index("Add all columns to the grid") + 1, f"6. menu order {items}")
    page.keyboard.press("Escape")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.13 USPEŠNI")
