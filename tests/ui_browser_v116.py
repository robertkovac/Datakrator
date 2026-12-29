# Browser UI test v1.16 – lookups in computed columns (like Excel): XLOOKUP / VLOOKUP / INDEX+MATCH with
# Table[Column] references to other tables, completion of table and column names in the formula box.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import sqlite3
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def names(page): return page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
def col_values(page, col):
    i = names(page).index(col)
    return [v.replace("↗", "").strip() for v in page.locator(f"{A} .grid-rows .c[data-c='{i}']").all_inner_texts()]
db = sqlite3.connect("/tmp/dbwtest/demo.db")
kupci = dict(db.execute("select id, naziv from kupci").fetchall())

def add_column(page, name, formula):
    page.click(f"{A} button:has-text('ƒx')")
    page.wait_for_selector(".modal .formula-input")
    page.locator(".modal input.input >> nth=0").fill(name)
    page.fill(".modal .formula-input", formula)
    page.wait_for_timeout(500)
    page.click(".modal .modal-foot button:has-text('Add column')")
    page.wait_for_timeout(600)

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

    # completion of tables and their columns in the formula box
    page.click(f"{A} button:has-text('ƒx')")
    page.wait_for_selector(".modal .formula-input")
    fx = page.locator(".modal .formula-input")
    fx.fill("=XLOOKUP([@kupec_id], ")
    fx.press_sequentially("kup")
    page.wait_for_selector(".fx-ac .ac-item")
    labels = page.locator(".fx-ac .ac-label").all_inner_texts()
    ok("kupci" in labels, f"table offered in the formula completion {labels}")
    page.locator(".fx-ac .ac-item:has(.ac-label:text-is('kupci'))").click()
    page.wait_for_function("[...document.querySelectorAll('.fx-ac .ac-label')].some(e => e.textContent === 'naziv')")
    ok(fx.input_value().endswith("kupci["), "Table[ inserted, its columns offered")
    page.locator(".fx-ac .ac-item:has(.ac-label:text-is('id'))").click()
    ok(fx.input_value().endswith("kupci[id]"), f"column of the other table inserted: {fx.input_value()}")
    fx.press_sequentially(", kupci[naziv])")
    page.locator(".modal input.input >> nth=0").fill("Kupec")
    page.wait_for_function("document.querySelector('.fx-preview .fx-table td.res') && !document.querySelector('.fx-preview').textContent.includes('#N/A')")
    prev = page.locator(".fx-preview").inner_text()
    ok("Podjetje" in prev, "preview shows values of the other table")
    shot(page, "160_lookup_formula")
    page.click(".modal .modal-foot button:has-text('Add column')")
    page.wait_for_timeout(600)
    kid = col_values(page, "kupec_id")
    kup = col_values(page, "Kupec")
    ok(kup and all(kup[i] == kupci[int(k)] for i, k in enumerate(kid) if k not in ("", "NULL")), f"XLOOKUP: name of the customer for every row {kup[:3]}")

    add_column(page, "Mesto", "=VLOOKUP([@kupec_id], kupci, 3, FALSE)")
    mesta = dict(db.execute("select id, mesto from kupci").fetchall())
    mv = col_values(page, "Mesto")
    ok(all(mv[i] == (mesta[int(k)] or "") for i, k in enumerate(kid) if k not in ("", "NULL")), f"VLOOKUP with the whole table {mv[:3]}")
    add_column(page, "Artikel", "=INDEX(artikli[naziv]; MATCH([@artikel_id]; artikli[id]; 0))")
    art = dict(db.execute("select id, naziv from artikli").fetchall())
    av = col_values(page, "Artikel")
    aid = col_values(page, "artikel_id")
    ok(all(av[i] == art[int(k)] for i, k in enumerate(aid) if k not in ("", "NULL")), f"INDEX / MATCH {av[:3]}")
    add_column(page, "Napaka", "=XLOOKUP([@kupec_id], nikjer[id], nikjer[x])")
    ok(set(col_values(page, "Napaka")) == {"#REF!"}, "missing table → #REF!")
    shot(page, "161_lookup_columns")

    # lookups in a query result too
    page.click(".tab:has-text('Query 1')")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill("select id, kupec_id from narocila order by id")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
    page.click(f"{A} .vs-bottom button:has-text('ƒx')")
    page.wait_for_selector(".modal .formula-input")
    page.locator(".modal input.input >> nth=0").fill("Kupec")
    page.fill(".modal .formula-input", '=XLOOKUP([@kupec_id], kupci[id], kupci[naziv], "?")')
    page.wait_for_timeout(500)
    page.click(".modal .modal-foot button:has-text('Add column')")
    page.wait_for_timeout(700)
    vals = page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='2']").all_inner_texts()
    ok(vals and all(v.startswith("Podjetje") or v == "?" for v in vals), f"lookup in a query result {vals[:3]}")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.16 USPEŠNI")
