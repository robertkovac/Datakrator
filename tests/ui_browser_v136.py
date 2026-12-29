# Browser UI test v1.36 – the log in Results takes the height there is; Close tab / Close all tabs in the Window
# menu; a spinner on the tab of a running query / tool; dragging a tab animates the others; Copy as: the indentation
# of SQL lines goes in front of the literal (setting in Settings ▸ Copy as / Paste from).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB.
import json
import os
import sqlite3
import urllib.request

from playwright.sync_api import sync_playwright

BIG = "/tmp/dbwtest/v136.db"
if not os.path.exists(BIG):
    c = sqlite3.connect(BIG)
    c.executescript("""CREATE TABLE zbig (id INTEGER PRIMARY KEY, a VARCHAR(40), b VARCHAR(40), c VARCHAR(40));
    WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 12000000)
    INSERT INTO zbig SELECT i, 'value ' || i, 'text ' || (i * 7), 'more ' || (i % 1000) FROM r;""")
    c.commit()
    c.close()
errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)
def menu_labels(page, name):
    page.click(f"#menubar .mb-item[data-menu='{name}']")
    page.wait_for_selector(".ctx-menu .item")
    out = page.locator(".ctx-menu > .item .lbl").all_inner_texts()
    page.keyboard.press("Escape")
    return out


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1400, "height": 860})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    import re
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    cid = api("connections/save", {"cfg": {"name": "T v136", "driver": "sqlite", "params": {"database": BIG}}})["id"]
    try:
        api("connect", {"id": cid})
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree")
        page.wait_for_timeout(800)
        if not page.locator(".welcome .card:has-text('Demo SQLite')").is_visible():
            page.click("#tree")
            page.keyboard.press("Control+Alt+h")          # Start page (a workspace of an earlier run was restored)
        page.click(".welcome .card:has-text('Demo SQLite')")
        page.wait_for_selector(f"{A} .sqled textarea")
        # ---- 2. Close tab / Close all tabs: in Window, not in File
        f, w = menu_labels(page, "File"), menu_labels(page, "Window")
        ok("Close tab" not in f and "Close all tabs" not in f, "2. File has no Close commands")
        ok("Close tab" in w and "Close all tabs" in w, "2. Window has Close tab and Close all tabs")

        # ---- 3a. a running query: spinner on its tab, also when another tab is active
        ta = page.locator(f"{A} .sqled textarea").first
        ta.fill("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 30000000) SELECT COUNT(*) FROM r")
        qtab = page.locator("#tabbar .tab").filter(has_text=page.locator(".tab.active .lbl").inner_text())
        page.click(f"{A} button:has-text('Run')")
        page.wait_for_timeout(300)
        ok("busy" in qtab.get_attribute("class") and qtab.locator(".tab-spin").is_visible(), "3. the query tab shows the spinner while it runs")
        page.click(".tab:has-text('Start')")
        page.wait_for_timeout(200)
        ok(qtab.locator(".tab-spin").is_visible(), "3. the spinner stays when the tab is not active")
        shot(page, "v136_tab_spinner")
        page.wait_for_function("() => !document.querySelector('.tab.busy')", timeout=60000)
        ok(True, "3. the spinner goes away when the query is done")

        # ---- 3b. a running tool: spinner on its tab
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_timeout(150)
        page.click(".ctx-menu .lbl:text-is('Search in database…')")
        page.click(f"{P} .tool-db:has-text('T v136')")
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        page.locator(f"{P} .tool-field input").first.fill("nothing like this")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-trow")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-item.run", timeout=20000)
        ttab = page.locator("#tabbar .tab").filter(has_text="Search in database")
        ok("busy" in ttab.get_attribute("class"), "3. the tool tab shows the spinner while the tool runs")
        page.wait_for_selector(f"{A} .tool-page[data-step=results]:not([hidden])", timeout=90000)
        ok("busy" not in ttab.get_attribute("class"), "3. and not after it")

        # ---- 1. the log in Results takes the height there is
        page.wait_for_timeout(400)
        body = page.locator(f"{A} .tool-body").bounding_box()
        card = page.locator(f"{P} .tool-logcard").bounding_box()
        split = page.locator(f"{P} .tool-split").bounding_box()
        ok(card["height"] >= 0.38 * body["height"] and card["y"] + card["height"] <= body["y"] + body["height"] + 1,
           f"1. search: the log shares the height with the results ({card['height']:.0f} of {body['height']:.0f}, results {split['height']:.0f})")
        gap = body["y"] + body["height"] - (card["y"] + card["height"])
        ok(gap < 30, f"1. search: results and log fill the window down to its end (gap {gap:.0f})")
        shot(page, "v136_search_log")
        page.click(".tab:has-text('Query')")
        page.click("#menubar .mb-item[data-menu=Tools]")
        page.wait_for_timeout(150)
        page.click(".ctx-menu .lbl:text-is('Backup…')")
        page.click(f"{P} .tool-db:has-text('Demo SQLite')")
        page.wait_for_selector(f"{P} .tool-db.on")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-formats")          # 1.37: Format comes before Tables
        page.fill(f"{P} .tool-path", "/tmp/dbwtest/v136.sql")
        page.locator(f"{P} .tool-path").dispatch_event("change")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-trow")
        page.click(NEXT)
        page.wait_for_selector(f"{P} .tool-options")
        page.click(f"{A} .tool-foot button:has-text('Back up')")
        page.wait_for_selector(f"{P} .tool-logcard[open]", timeout=30000)
        page.wait_for_timeout(400)
        card = page.locator(f"{P} .tool-logcard").bounding_box()
        body = page.locator(f"{A} .tool-body").bounding_box()
        gap = body["y"] + body["height"] - (card["y"] + card["height"])
        ok(card["height"] >= 0.3 * 860 and gap < 40, f"1. backup: the log fills the height down to the end of the window ({card['height']:.0f}, gap {gap:.0f})")
        shot(page, "v136_backup_log")

        # ---- 3c. dragging a tab: it follows the mouse, the others glide
        tabs = page.locator("#tabbar .tab")
        n = tabs.count()
        first = tabs.nth(1).bounding_box()
        names0 = tabs.all_inner_texts()
        page.mouse.move(first["x"] + 20, first["y"] + first["height"] / 2)
        page.mouse.down()
        page.mouse.move(first["x"] + 60, first["y"] + 10, steps=4)
        target = tabs.nth(n - 1).bounding_box()
        page.mouse.move(target["x"] + target["width"] - 5, first["y"] + 10, steps=12)
        dragged = page.locator("#tabbar .tab.dragging")
        ok(dragged.count() == 1 and "translateX" in (dragged.get_attribute("style") or ""), "3. the dragged tab follows the mouse")
        glide = page.evaluate("() => [...document.querySelectorAll('#tabbar .tab:not(.dragging)')].some((t) => (t.style.transition || '').includes('transform'))")
        ok(glide, "3. the other tabs glide to their new places")
        page.mouse.up()
        page.wait_for_timeout(400)
        names1 = page.locator("#tabbar .tab").all_inner_texts()
        ok(names1 != names0 and names1[-1] == names0[1], "3. the tab moved to the end")
        ok(page.evaluate("() => [...document.querySelectorAll('#tabbar .tab')].every((t) => !t.style.transform)"), "3. no tab is left shifted")

        # ---- 4. Copy as: the indentation in front of the literal (default), setting in Settings
        code = page.evaluate("""async () => { const m = await import('/static/js/codecopy.js');
            const l = m.DEFAULT_LANGUAGES.find((x) => x.id === 'delphi');
            return [m.toCode("SELECT a\\nFROM t\\n  JOIN u ON u.id = t.id\\nWHERE 1 = 1\\n  AND x = 'y'", l), m.indentOutside()]; }""")
        ok(code[1] is True, "4. default: indentation in front of the literal")
        lines = code[0].split("\n")
        ok(lines[2] == "    'JOIN u ON u.id = t.id ' +" and lines[4] == "    'AND x = ''y''';", f"4. Delphi: the whole line is indented, no spaces inside the quote {lines}")
        page.click("#menubar .mb-item[data-menu=File]")
        page.click(".ctx-menu .item:has(.lbl:text-is('Settings…'))")
        page.wait_for_selector(".modal")
        page.click(".modal :text('Copy as / Paste from')")
        page.wait_for_selector(".modal .cl-indent input")
        ok(page.locator(".modal .cl-indent input").is_checked(), "4. Settings: the option is on")
        prev = page.inner_text(".modal .cl-preview")
        page.locator(".modal .cl-indent input").uncheck()
        prev2 = page.inner_text(".modal .cl-preview")
        ok(prev != prev2, "4. the preview follows the option")
        shot(page, "v136_settings_indent")
        page.click(".modal-foot button:has-text('Save'), .modal-foot button.primary")
        page.wait_for_timeout(300)
        ok(page.evaluate("async () => (await import('/static/js/codecopy.js')).indentOutside()") is False, "4. saved: spaces inside the string")
        page.evaluate("async () => (await import('/static/js/codecopy.js')).setIndentOutside(true)")
    finally:
        try:
            api("disconnect", {"id": cid})
        except Exception:      # noqa: BLE001
            pass
        api("connections/delete", {"id": cid})
        if os.path.exists(BIG):
            os.remove(BIG)             # a large file: it slowed the file lists of later tests
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.36 USPEŠNI")
