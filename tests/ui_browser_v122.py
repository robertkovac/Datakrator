# Browser UI test v1.22 – many open tabs: the page never scrolls sideways (the navigator stays on the screen),
# ‹ › scroll the tab strip, ▾ lists all tabs; the connection of the current tab is shown as a visible badge.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def menu(page, top, item):
    page.click(f"#menubar .mb-item[data-menu='{top}']")
    page.wait_for_selector(".ctx-menu .item")
    page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")
def page_shift(page):
    return page.evaluate("""() => ({doc: document.scrollingElement.scrollLeft, body: document.body.scrollLeft,
      main: document.querySelector('.main').scrollLeft, sidebar: document.querySelector('#sidebar').getBoundingClientRect().left,
      docw: document.documentElement.scrollWidth, vw: innerWidth})""")
def visible_in_strip(page, locator):
    return page.evaluate("""(el) => { const b = document.querySelector('#tabbar').getBoundingClientRect(), r = el.getBoundingClientRect();
      return r.left >= b.left - 1 && r.right <= b.right + 1; }""", locator.element_handle())

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1300, "height": 860}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(".tab-page.active .sqled textarea")

    # connection badge
    badge = page.locator("#status-conn")
    ok("conn-badge" in badge.get_attribute("class") and "on" in badge.get_attribute("class") and "Demo SQLite" in badge.inner_text(),
       f"1. connection badge ({badge.inner_text()})")
    ok("null" not in badge.inner_text(), "1. no stray text in the badge")
    st = page.evaluate("getComputedStyle(document.querySelector('#status-conn'))['background-color']")
    ok(st not in ("rgba(0, 0, 0, 0)", "transparent"), f"1. the badge has a coloured background ({st})")

    ok(not page.locator("#tab-left").is_visible(), "2. no scroll buttons while the tabs fit")
    for i in range(24):
        menu(page, "Editors", "New query (SQL editor)")
    page.wait_for_timeout(300)
    sh = page_shift(page)
    ok(sh["doc"] == 0 and sh["body"] == 0 and sh["main"] == 0 and sh["sidebar"] == 0 and sh["docw"] <= sh["vw"],
       f"2. with 25 tabs the page does not move – the navigator stays on the screen {sh}")
    ok(page.locator("#tab-left").is_visible() and page.locator("#tab-right").is_visible(), "2. ‹ › shown when the tabs do not fit")
    ok(visible_in_strip(page, page.locator(".tab.active")), "2. the active (newest) tab is visible")
    ok(page.locator("#tab-right").is_disabled() and not page.locator("#tab-left").is_disabled(), "2. at the right end: › disabled")
    shot(page, "220_many_tabs")
    first = page.locator("#tabbar .tab >> nth=0")
    for _ in range(12):
        if page.locator("#tab-left").is_disabled():
            break
        page.click("#tab-left")
        page.wait_for_timeout(350)
    ok(visible_in_strip(page, first) and page.locator("#tab-left").is_disabled(), "2. ‹ scrolls to the first tab")
    ok(page_shift(page)["sidebar"] == 0, "2. the navigator did not move")

    # the list of all tabs
    page.click("#tab-list")
    page.wait_for_selector(".ctx-menu.tab-list-menu .item")
    labels = page.locator(".ctx-menu.tab-list-menu .item .lbl").all_inner_texts()
    ok(len(labels) == page.locator("#tabbar .tab").count(), f"2. ▾ lists all {len(labels)} tabs")
    shot(page, "221_tab_list")
    target = labels[-3]
    page.click(f".ctx-menu.tab-list-menu .item >> nth={len(labels) - 3}")
    page.wait_for_timeout(300)
    act = page.locator(".tab.active")
    ok(act.locator(".lbl").inner_text() == target and visible_in_strip(page, act), f"2. tab chosen from the list is active and visible ({target})")
    sh = page_shift(page)
    ok(sh["doc"] == 0 and sh["body"] == 0 and sh["sidebar"] == 0, f"2. the page still does not move {sh}")
    # clicking tabs repeatedly / closing does not move the page either
    for i in range(3):
        page.locator(".tab.active .x").click()
        page.wait_for_timeout(100)
    ok(page_shift(page)["sidebar"] == 0, "2. closing tabs does not move the page")
    # Window menu: all open windows; Start page offered when it is closed
    page.click("#menubar .mb-item[data-menu='Window']")
    page.wait_for_selector(".ctx-menu .item")
    wl = page.locator(".ctx-menu > .item .lbl").all_inner_texts()
    n = page.locator("#tabbar .tab").count()
    wl = [x for x in wl if x not in ("Next tab", "Previous tab", "Close tab", "Close all tabs", "Open this tab in a new window")]       # the commands of 1.35 / 1.36
    ok(wl[1:] == page.locator("#tabbar .tab .lbl").all_inner_texts() and "Show Start page" not in wl, f"2. Window menu lists the {n} open windows")
    ok(page.locator("#tab-list .tl-n").inner_text() == str(n), "1. ▾ shows the number of tabs")
    page.click(".ctx-menu .item:has(.lbl:text-is('Query 5'))")
    page.wait_for_timeout(200)
    ok(page.locator(".tab.active .lbl").inner_text() == "Query 5" and visible_in_strip(page, page.locator(".tab.active")), "2. window chosen in the Window menu")
    page.locator(".tab:has(.lbl:text-is('Start')) .x").click()
    page.wait_for_timeout(200)
    page.click("#menubar .mb-item[data-menu='Window']")
    page.wait_for_selector(".ctx-menu .item")
    shot(page, "222_window_menu")
    ok(page.locator(".ctx-menu > .item .lbl").all_inner_texts()[0] == "Show Start page", "2. Start page offered (first) when it is closed")
    page.click(".ctx-menu .item:has(.lbl:text-is('Show Start page'))")
    page.wait_for_selector(".tab.active:has(.lbl:text-is('Start'))")
    ok(True, "2. Start page shown again")
    page.click("#menubar .mb-item[data-menu='Window']")
    page.click(".ctx-menu .item:has(.lbl:text-is('Close all windows except the active one'))")
    page.wait_for_timeout(500)
    ok(page.locator("#tabbar .tab").count() == 1 and not page.locator("#tab-left").is_visible(), "2. close all except the active one")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.22 USPEŠNI")
