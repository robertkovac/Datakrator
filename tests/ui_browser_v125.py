# Browser UI test v1.25 – connection dialog: database types with icons, settings in sections, drop-down lists for
# fixed choices and an editable field with a list (▾ / Alt+↓) for suggested values, Browse… for files and folders;
# database icons on the Start page and in the navigator; Export button with text in the grid toolbar.
# v1.26: "more settings below" bar, logos built into the program, Browse… with the system dialog (here without a
# desktop it falls back to the built-in one). v1.26.3: no own pictures from a folder any more.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import base64
import json
import os
import shutil
import urllib.request
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
M = ".conn-dlg-m"
def field(page, label): return page.locator(f"{M} .cd-field:has(> .cd-l:text-is('{label}'))")
def choose_type(page, name): page.click(f"{M} .cd-type:has(b:text-is('{name}'))")
def sections(page): return page.locator(f"{M} .cd-form .cd-sec-h").all_inner_texts()

# a picture in the former folder for own icons – must be ignored now
ICONS = "/tmp/dbwtest/home/.datakrator/db-icons"
os.makedirs(ICONS, exist_ok=True)
open(f"{ICONS}/sqlite.png", "wb").write(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFklEQVR42mNk+M9QzwAEjDAGNzYAAE8NBf9Pa6Y3AAAAAElFTkSuQmCC"))
open(f"{ICONS}/unknown.png", "wb").write(b"x")       # not a database type – ignored

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 900}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector(".welcome .card")
    ok(page.locator(".welcome .card:has-text('Demo SQLite') .dbico.dbimg img").count() == 1, "logo of SQLite on the Start page card")

    # ---- 1. new connection: types with icons
    page.click(".welcome .card.add")
    page.wait_for_selector(f"{M} .cd-type")
    n = page.locator(f"{M} .cd-type").count()
    ok(n >= 8 and page.locator(f"{M} .cd-type .dbico").count() == n, f"1. {n} database types, each with an icon")
    own = page.locator(f"{M} .cd-type[data-k='sqlite'] .dbico img").get_attribute("src")
    ok(not own.startswith("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAAC"), "1. a picture in the former own-icons folder is ignored")
    ok(page.locator(f"{M} .cd-type[data-k='firebird'] .dbico img").count() == 1, "1. logo built into the program")
    ok(page.locator(f"{M} .cd-type[data-k='odbc'] .dbico img").count() == 0 and page.locator(f"{M} .cd-type[data-k='odbc'] .dbico svg").count() == 1,
       "1. drawn icon where there is no logo")
    ok(page.locator(f"{M} .cd-iconnote").count() == 0 and "Own icons" not in page.locator(f"{M} .cd-left").inner_text(), "1. no note about own icons")
    ok("trademarks of their respective owners" in page.locator(f"{M} .cd-tm").inner_text(), "1. trademark line in the connection dialog")
    choose_type(page, "Firebird / InterBase")
    ok(page.locator(f"{M} .cd-head .cd-title").inner_text() == "Firebird / InterBase", "1. header with the chosen type")
    ok(sections(page) == ["SERVER", "DATABASE", "SIGN-IN", "OPTIONS"] or [s.upper() for s in sections(page)] == ["SERVER", "DATABASE", "SIGN-IN", "OPTIONS"], f"1. sections {sections(page)}")

    # ---- 1b. more settings below
    page.wait_for_timeout(300)
    more = page.locator(f"{M} .cd-more")
    ok(more.is_visible() and "More settings below" in more.inner_text(), f"1b. bar 'more settings below' shown: {more.inner_text()}")
    shot(page, "v126_conn_more")
    clicks = 0
    while more.is_visible() and clicks < 6:
        more.click()
        clicks += 1
        page.wait_for_timeout(700)
    ok(not more.is_visible() and clicks >= 1, f"1b. click scrolls on; bar hidden at the end of the settings ({clicks} clicks)")
    page.locator(f"{M} .cd-right").evaluate("e => e.scrollTop = 0")
    page.wait_for_timeout(300)
    ok(more.is_visible(), "1b. bar shown again after scrolling up")

    # ---- 2. fixed choice = drop-down list
    iso = field(page, "Transaction isolation").locator("select")
    ok(iso.count() == 1 and iso.locator("option").all_inner_texts() == ["read committed", "snapshot", "snapshot table stability"],
       "2. Transaction isolation is a drop-down list")
    ok(iso.input_value() == "read committed", "2. default read committed")
    iso.select_option("snapshot")
    ok("other programs" in field(page, "Transaction isolation").locator(".cd-help").inner_text(), "2. explanation under the field")

    # ---- 3. suggested values = editable field with a list
    cs = field(page, "Character set")
    ok(cs.locator(".cd-combo input").input_value() == "UTF8", "3. character set default UTF8")
    cs.locator(".cd-combo-btn").click()
    page.wait_for_selector(".cd-combo-pop .cd-opt")
    opts = page.locator(".cd-combo-pop .cd-opt").all_inner_texts()
    ok("WIN1250" in opts and len(opts) >= 6, f"3. the whole list is shown {opts}")
    ok(page.locator(".cd-combo-pop .cd-opt.on").inner_text() == "UTF8", "3. the current value is marked")
    shot(page, "v125_conn_firebird_list")
    page.click(".cd-combo-pop .cd-opt:text-is('WIN1250')")
    ok(cs.locator("input").input_value() == "WIN1250" and page.locator(".cd-combo-pop").count() == 0, "3. value chosen, list closed")
    cs.locator("input").focus()
    page.keyboard.press("Alt+ArrowDown")
    page.wait_for_selector(".cd-combo-pop")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    ok(cs.locator("input").input_value() == opts[opts.index("WIN1250") + 1], "3. keyboard: Alt+↓, ↓, Enter")
    page.keyboard.press("Alt+ArrowDown")
    page.keyboard.press("Escape")
    ok(page.locator(".cd-combo-pop").count() == 0 and page.locator(M).count() == 1, "3. Escape closes only the list")
    cs.locator("input").fill("KOI8R")
    ok(cs.locator("input").input_value() == "KOI8R", "3. any other value can be typed")
    field(page, "Database path / alias").locator("input").fill("/data/firma.fdb")

    # ---- 4. switching types keeps what was typed
    choose_type(page, "SQLite")
    ok(sections(page) in (["DATABASE"], ["Database"]), f"4. SQLite: only the database file {sections(page)}")
    choose_type(page, "Firebird / InterBase")
    ok(field(page, "Character set").locator("input").input_value() == "KOI8R"
       and field(page, "Transaction isolation").locator("select").input_value() == "snapshot", "4. Firebird values kept")

    # ---- 5. Browse… for a file and a folder
    choose_type(page, "SQLite")
    field(page, "Database file").locator("button:text-is('Browse…')").click()
    page.wait_for_selector(".file-dlg .fd-path")
    page.locator(".file-dlg .fd-path").fill("/tmp/dbwtest")
    page.keyboard.press("Enter")
    page.wait_for_selector(".file-dlg .fd-row.file[data-name='demo.db']")
    ok(page.locator(".file-dlg .fd-row.file[data-name='demo.bak']").count() == 0, "5. only database files listed")
    ok(page.locator(".file-dlg .fd-side").count() == 0 and page.locator(".file-dlg button:has-text('Upload')").count() == 0, "5. no recent SQL files / upload")
    page.dblclick(".file-dlg .fd-row.file[data-name='demo.db']")
    page.wait_for_timeout(300)
    ok(field(page, "Database file").locator("input").input_value() == "/tmp/dbwtest/demo.db", "5. chosen file filled in")
    choose_type(page, "dBase / FoxPro (DBF)")
    page.locator(f"{M} .cd-field:has(.cd-l:text-is('Folder with DBF files')) button").click()
    page.wait_for_selector(".file-dlg .fd-path")
    page.locator(".file-dlg .fd-path").fill("/tmp/dbwtest/home")
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    page.click(".file-dlg .modal-foot button:text-is('Choose this folder')")
    page.wait_for_timeout(300)
    ok(page.locator(f"{M} .cd-field:has(.cd-l:text-is('Folder with DBF files')) input").input_value() == "/tmp/dbwtest/home", "5. folder chosen")
    ok(page.locator(f"{M} .cd-field:has(.cd-l:text-is('Code page')) .cd-combo").count() == 1, "5. Code page has a list")

    # ---- 6. save a Firebird connection: the chosen values are stored
    choose_type(page, "Firebird / InterBase")
    page.fill(f"{M} .cd-name", "Firma FB")
    shot(page, "v125_conn_firebird")
    page.click(f"{M} .modal-foot button:text-is('Save and connect')")
    page.wait_for_timeout(1500)
    while page.locator(".modal-back").count():
        page.locator(".modal-back").last.locator(".modal-foot button").first.click()
        page.wait_for_timeout(200)
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")
    req = urllib.request.Request("http://localhost:8765/api/connections", data=b"{}", headers={"X-DBW-Token": token, "Content-Type": "application/json"})
    conns = json.loads(urllib.request.urlopen(req).read())
    fb = [c for c in conns if c["name"] == "Firma FB"][0]
    ok(fb["driver"] == "firebird" and fb["params"]["isolation"] == "snapshot" and fb["params"]["charset"] == "KOI8R"
       and fb["params"]["database"] == "/data/firma.fdb", f"6. saved {fb['params']}")
    ok(page.locator("#tree .tnode:has(.tlabel:text-is('Firma FB')) .dbico-s").count() == 1, "6. icon of the type in the navigator")

    # ---- 7. editing an existing connection opens on its type
    page.click("#tree .trow:has(.tlabel:text-is('Demo SQLite'))", button="right")
    page.click(".ctx-menu .item:has(.lbl:text-is('Edit connection…'))")
    page.wait_for_selector(f"{M} .cd-type.on")
    ok(page.locator(f"{M} .cd-type.on b").inner_text() == "SQLite" and field(page, "Database file").locator("input").input_value() == "/tmp/dbwtest/demo.db",
       "7. existing connection: type and file shown")
    page.click(f"{M} .modal-foot button:text-is('Cancel')")

    # ---- 8. Export button with text, no Copy selection button
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has-text('artikli')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    btn = page.locator(f"{A} .grid-toolbar .export-btn")
    ok(btn.count() == 1 and btn.inner_text().replace("⇩", "").strip() == "Export", "8. Export button with text")
    ok(page.locator(f"{A} .grid-toolbar button[title^='Copy selection']").count() == 0, "8. no Copy selection button")
    shot(page, "v125_export_button")
    btn.click()
    page.wait_for_selector(".export-dlg")
    ok(True, "8. Export opens the dialog")

    shutil.rmtree(ICONS)
    # remove the test connection again
    req = urllib.request.Request("http://localhost:8765/api/connections/delete", data=json.dumps({"id": fb["id"]}).encode(),
                                 headers={"X-DBW-Token": token, "Content-Type": "application/json"})
    urllib.request.urlopen(req).read()
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.25 USPEŠNI")
