# Browser UI test v1.23 – tabs moved with the mouse (order kept in the workspace); Settings ▸ Data display: thousands
# separator, decimal separator, decimal places, date and timestamp formats in the data grids.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
import sqlite3
from playwright.sync_api import sync_playwright
WS = "/tmp/dbwtest/home/.datakrator/workspaces.json"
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
def labels(page): return page.locator("#tabbar .tab .lbl").all_inner_texts()
def col(page, name):
    names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    return [x.replace("↗", "").strip() for x in page.locator(f"{A} .grid-rows .c[data-c='{names.index(name)}']").all_inner_texts()]
db = sqlite3.connect("/tmp/dbwtest/demo.db")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 900}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    menu(page, "Editors", "New query (SQL editor)")
    menu(page, "Editors", "New query (SQL editor)")
    ok(labels(page) == ["Start", "Query 1", "Query 2", "Query 3"], f"tabs {labels(page)}")

    # ---- 1. move tabs with the mouse
    src = page.locator(".tab:has(.lbl:text-is('Query 3'))").bounding_box()
    dst = page.locator(".tab:has(.lbl:text-is('Query 1'))").bounding_box()
    page.mouse.move(src["x"] + 20, src["y"] + 10)
    page.mouse.down()
    page.mouse.move(src["x"] - 40, src["y"] + 10, steps=4)
    page.mouse.move(dst["x"] + 5, dst["y"] + 10, steps=8)
    ok(page.locator(".tab.dragging").count() == 1, "1. the tab is dragged")
    page.mouse.up()
    ok(labels(page) == ["Start", "Query 3", "Query 1", "Query 2"], f"1. Query 3 moved before Query 1 {labels(page)}")
    ok(page.locator(".tab.active .lbl").inner_text() == "Query 3", "1. the moved tab is active")
    page.wait_for_timeout(300)          # 1.36: the tabs glide to their places
    q1 = page.locator(".tab:has(.lbl:text-is('Query 1'))").bounding_box()
    page.mouse.move(q1["x"] + 20, q1["y"] + 10); page.mouse.down()
    page.mouse.move(page.viewport_size["width"] - 120, q1["y"] + 10, steps=10); page.mouse.up()
    ok(labels(page) == ["Start", "Query 3", "Query 2", "Query 1"], f"1. moved to the end {labels(page)}")
    page.click(".tab:has(.lbl:text-is('Query 2'))")
    ok(page.locator(".tab.active .lbl").inner_text() == "Query 2" and labels(page)[2] == "Query 2", "1. a plain click only activates")
    page.wait_for_timeout(3500)
    ws = json.load(open(WS))["current"]["tabs"]
    ok([t.get("title") for t in ws][-3:] == ["Query 3", "Query 2", "Query 1"] or [t.get("title") for t in ws if t["type"] == "query"] == ["Query 3", "Query 2", "Query 1"],
       f"1. order saved in the workspace {[t.get('title') for t in ws]}")

    # ---- 2. Settings ▸ Data display
    menu(page, "File", "Settings…")
    page.wait_for_selector(".settings-dlg .set-nav-item:has-text('Data display')")
    page.click(".settings-dlg .set-nav-item:has-text('Data display')")
    page.check(".ds-intgroup")
    ok(page.locator(".set-warn").inner_text() == "", "2. whole numbers alone: no warning about the decimal separator")
    page.select_option(".ds-int-thousand", ".")
    page.check(".ds-decgroup")
    page.select_option(".ds-thousand", ".")
    page.select_option(".ds-decimal", ",")
    page.select_option(".ds-decimals", "scale")
    opts = page.locator(".ds-date option").all_inner_texts()
    ok(len(opts) >= 8 and any(o.startswith("dd.mm.yyyy") and "07.03.2026" in o for o in opts) and opts[-1] == "Custom…",
       f"2. common date formats in a list, with an example {opts[:3]}")
    page.select_option(".ds-date", "dd.mm.yyyy")
    page.select_option(".ds-ts", "")
    page.wait_for_selector(".ds-ts-custom:visible")
    page.fill(".ds-ts-custom", "d.m.yyyy hh:nn")
    ok(page.locator(".ds-ts option:checked").inner_text() == "Custom…", "2. own format with Custom…")
    ex = page.locator(".set-display .set-example").all_inner_texts()
    ok(ex[0] == "1.234.567" and ex[1].startswith("1.234.567,89") and ex[2] == "07.03.2026" and ex[3] == "7.3.2026 09:05", f"2. examples {ex}")
    page.select_option(".ds-decimal", ".")
    ok("same character" in page.locator(".set-warn").inner_text(), "2. warning when both separators are the same")
    page.select_option(".ds-decimal", ",")
    shot(page, "230_display_settings")
    page.click(".settings-dlg .modal-foot button:has-text('Save')")
    page.wait_for_timeout(300)

    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has-text('artikli')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    rows = db.execute("select cena, zaloga, vrednost from artikli order by id").fetchall()
    cena, zaloga, vred = col(page, "cena"), col(page, "zaloga"), col(page, "vrednost")
    def si(x, d=2):
        s = f"{x:,.{d}f}" if d else f"{x:,}"
        return s.replace(",", "X").replace(".", ",").replace("X", ".")
    ok(cena[:3] == [si(r[0]) for r in rows[:3]], f"2. decimal column NUMERIC(10,2): {cena[:3]}")
    ok(zaloga[:3] == [si(r[1], 0) for r in rows[:3]], f"2. whole numbers: {zaloga[:3]}")
    big = [v for v in vred if len(v.split(",")[0]) > 3]
    ok(all("." in v for v in big) and vred[1] == "1.687,20", f"2. thousands separator, 2 decimals from the column type: {vred[:3]}")
    shot(page, "231_formatted_numbers")
    page.dblclick("#tree .trow:has-text('dokumenti')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    d = db.execute("select datum, ustvarjen from dokumenti order by id").fetchone()
    ok(col(page, "datum")[0] == f"{d[0][8:10]}.{d[0][5:7]}.{d[0][:4]}", f"2. date format {col(page, 'datum')[0]}")
    u = d[1]
    ok(col(page, "ustvarjen")[0] == f"{int(u[8:10])}.{int(u[5:7])}.{u[:4]} {u[11:16]}", f"2. timestamp format {col(page, 'ustvarjen')[0]}")
    # editing shows the value itself
    names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    page.locator(f"{A} .grid-rows .c[data-r='0'][data-c='{names.index('datum')}']").dblclick()
    page.wait_for_selector(f"{A} .cell-editor")
    ev = page.locator(f"{A} .cell-editor").input_value()
    ok(ev == d[0], f"2. the editor shows the value itself ({ev})")
    page.keyboard.press("Escape")
    # decimals fixed to 1
    menu(page, "File", "Settings…")
    page.click(".settings-dlg .set-nav-item:has-text('Data display')")
    page.select_option(".ds-decimals", "1")
    page.click(".settings-dlg .modal-foot button:has-text('Save')")
    page.click(".tab:has(.lbl:text-is('artikli'))")
    page.wait_for_timeout(300)
    ok(col(page, "cena")[0] == si(rows[0][0], 1), f"2. fixed number of decimals, open grids refreshed {col(page, 'cena')[0]}")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.23 USPEŠNI")
