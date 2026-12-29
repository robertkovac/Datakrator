# Browser UI test v1.35 – the menus from the keyboard (Alt + letter, the letters in a menu, arrows), the shortcuts of
# the program (Ctrl+Alt + letter; AltGr characters stay characters in a text field), tool icons in the lists of
# windows, the log in a result step fills the height that is left in the window.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB.
import time

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
P = f"{A} .tool-page:not([hidden])"
NEXT = f"{A} .tool-foot button.primary"
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)
def active_tab(page):
    return page.locator(".tab.active").inner_text().strip()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1400, "height": 860})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree")                       # the focus out of the editor

    # ---- 1. Alt + letter opens a menu, the letters are underlined, a letter runs an item
    page.keyboard.press("Alt+t")
    page.wait_for_selector(".ctx-menu.kbd")
    ok(page.locator(".ctx-menu .item.kb").count() == 1, "1. Alt+T: Tools opened from the keyboard, the first item chosen")
    ok(page.locator(".ctx-menu .item u.mn").count() >= 7, "1. access letters in the menu")
    ok(page.locator("#menubar .mb-item u.mn").count() == 6, "1. access letters in the menubar")
    shot(page, "v135_tools_menu_keyboard")
    letter = page.locator(".ctx-menu .item:has-text('Backup') u.mn").inner_text().lower()
    page.keyboard.press(letter)
    page.wait_for_selector(f"{P} .tool-dbs")
    ok(active_tab(page).startswith("Backup"), f"1. letter {letter!r} opened Backup")

    # ---- 2. arrows: ↓ ↓ Enter, → to the next menu, Esc
    page.keyboard.press("Alt+w")
    page.wait_for_selector(".ctx-menu.kbd")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(200)
    ok(page.locator("#menubar .mb-item.open").inner_text() == "Help", "2. → on the top level: the next menu (Help)")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(200)
    ok(page.locator("#menubar .mb-item.open").inner_text() == "Window", "2. ← back to Window")
    page.keyboard.press("Escape")
    ok(page.locator(".ctx-menu").count() == 0, "2. Esc closes the menu")
    page.keyboard.press("Alt+f")
    page.wait_for_selector(".ctx-menu.kbd")
    first = page.locator(".ctx-menu .item.kb .lbl").inner_text()
    page.keyboard.press("ArrowDown")
    second = page.locator(".ctx-menu .item.kb .lbl").inner_text()
    ok(first != second, f"2. ↓ moves the choice ({first} → {second})")
    page.keyboard.press("Escape")

    # ---- 3. tool icons in the Window menu and in the list of tabs
    page.click("#menubar .mb-item[data-menu=Window]")
    page.wait_for_selector(".ctx-menu .item")
    ok(page.locator(".ctx-menu .item:has-text('Backup') .ico svg").count() == 1, "3. Window menu: the Backup tab with the tool's icon")
    shot(page, "v135_window_menu")
    page.keyboard.press("Escape")
    page.click("#tab-list")
    page.wait_for_selector(".ctx-menu.tab-list-menu .item")
    ok(page.locator(".ctx-menu .item:has-text('Backup') .ico svg").count() == 1, "3. list of tabs: the tool's icon")
    page.keyboard.press("Escape")

    # ---- 4. shortcuts of the program
    page.click("#tree")
    page.keyboard.press("Control+Alt+s")
    page.wait_for_selector(f"{P} .tool-dbs")
    ok(active_tab(page).startswith("Search in database"), "4. Ctrl+Alt+S: Search in database")
    page.keyboard.press("Control+Alt+Shift+b")
    page.wait_for_timeout(600)
    ok(active_tab(page).startswith("Restore"), "4. Ctrl+Alt+Shift+B: Restore")
    page.keyboard.press("Control+Alt+PageUp")
    page.wait_for_timeout(300)
    ok(active_tab(page).startswith("Search in database"), "4. Ctrl+Alt+PgUp: previous tab")
    page.keyboard.press("Control+Alt+h")
    page.wait_for_timeout(300)
    ok(active_tab(page).startswith("Start"), "4. Ctrl+Alt+H: Start page")
    page.keyboard.press("Control+Alt+t")
    page.wait_for_selector(".modal .tp-dialog")
    ok("Table editor" in page.inner_text(".modal"), "4. Ctrl+Alt+T: Table editor (choose a table)")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    page.keyboard.press("Control+Alt+n")
    page.wait_for_selector(f"{A} .sqled textarea")
    ok("Query" in active_tab(page) or "SQL" in active_tab(page) or page.locator(f"{A} .sqled").count() == 1, "4. Ctrl+Alt+N: new query")
    # AltGr (Ctrl+Alt on Windows) + V types @ in the editor – no View editor
    ta = page.locator(f"{A} .sqled textarea").first
    ta.click()
    page.evaluate("""() => { const t = document.querySelector('.tab-page.active .sqled textarea');
        t.dispatchEvent(new KeyboardEvent('keydown', { key: '@', code: 'KeyV', ctrlKey: true, altKey: true, bubbles: true, cancelable: true })); }""")
    page.wait_for_timeout(300)
    ok(page.locator(".modal .tp-dialog").count() == 0, "4. AltGr+V (= @) in the editor stays a character")
    page.click("#tree")
    page.evaluate("""() => document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '@', code: 'KeyV', ctrlKey: true, altKey: true, bubbles: true, cancelable: true }))""")
    page.wait_for_selector(".modal .tp-dialog")
    ok("View editor" in page.inner_text(".modal"), "4. the same keys outside a text field: View editor")
    page.keyboard.press("Escape")
    page.keyboard.press("F1")                       # (in the navigator F1 opens its guide; the shortcuts are the first topic)
    page.wait_for_selector(".help-modal .help-tn.on")
    page.click(".help-tn[data-t=keys]")
    page.wait_for_selector(".modal .help")
    ok("Ctrl+Alt+Shift+B" in page.inner_text(".modal .help") and "Alt+D" in page.inner_text(".modal .help"), "4. Help lists the shortcuts and menus")
    shot(page, "v135_help")
    page.keyboard.press("Escape")

    # ---- 5. the log in Results fills the height that is left
    page.click(".tab:has-text('Search in database')")
    page.click(f"{P} .tool-db:has-text('Demo SQLite')")
    page.wait_for_selector(f"{P} .tool-db.on")
    page.click(NEXT)
    page.locator(f"{P} .tool-field input").first.fill("a")
    page.click(NEXT)
    page.wait_for_selector(f"{P} .tool-trow")
    page.click(NEXT)
    page.wait_for_selector(f"{A} .tool-page[data-step=results]:not([hidden]) .tool-logcard[open]", timeout=30000)
    page.wait_for_timeout(400)
    body = page.locator(f"{A} .tool-body").bounding_box()
    card = page.locator(f"{P} .tool-logcard").bounding_box()
    sh = page.evaluate("() => { const b = document.querySelector('.tab-page.active .tool-body'); return [b.scrollHeight, b.clientHeight]; }")
    ok(card["y"] + card["height"] <= body["y"] + body["height"] + 1 and sh[0] <= sh[1] + 2, f"5. search: the log ends inside the window ({card}, scroll {sh})")
    ok(card["height"] >= 150, f"5. search: the log keeps a usable height ({card['height']:.0f})")
    shot(page, "v135_search_results_log")
    # the log closes and opens
    page.click(f"{P} .tool-logcard-h")
    ok(page.locator(f"{P} .tool-logcard[open]").count() == 0 and not page.locator(f"{P} .tool-resultlog").is_visible(), "5. the log closes")
    page.click(f"{P} .tool-logcard-h")
    ok(page.locator(f"{P} .tool-resultlog").is_visible(), "5. and opens")
    # backup result: the log takes the rest of the height
    page.click(".tab:has-text('Backup')")
    page.click(f"{P} .tool-db:has-text('Demo SQLite')")
    page.wait_for_selector(f"{P} .tool-db.on")
    page.click(NEXT)
    page.wait_for_selector(f"{P} .tool-formats")          # 1.37: Format comes before Tables
    page.fill(f"{P} .tool-path", "/tmp/dbwtest/v135.sql")
    page.locator(f"{P} .tool-path").dispatch_event("change")
    page.click(NEXT)
    page.wait_for_selector(f"{P} .tool-trow")
    page.click(NEXT)
    page.wait_for_selector(f"{P} .tool-options")
    page.click(f"{A} .tool-foot button:has-text('Back up')")
    page.wait_for_selector(f"{P} .tool-logcard[open]", timeout=30000)
    ok(page.locator(f"{A} .tool-page[data-step=run] .tool-logbox[open]").count() == 1, "5. 1.38: the log of the run is open from the start")
    page.wait_for_timeout(400)
    body = page.locator(f"{A} .tool-body").bounding_box()
    card = page.locator(f"{P} .tool-logcard").bounding_box()
    sh = page.evaluate("() => { const b = document.querySelector('.tab-page.active .tool-body'); return [b.scrollHeight, b.clientHeight]; }")
    gap = body["y"] + body["height"] - (card["y"] + card["height"])
    ok(sh[0] <= sh[1] + 2 and gap < 120, f"5. backup: the log reaches down to the end of the window (gap {gap:.0f}, scroll {sh})")
    shot(page, "v135_backup_result_log")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.35 USPEŠNI")
