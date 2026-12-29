# Browser UI test v1.60 – Datakrator:
#   1. the start screen: shown in a new session before the program, it closes by itself (after the animation) and
#      does not come back on a reload; a key closes it at once; Settings ▸ Show the start screen off – none;
#      the windows of tabs (?tab=) never show it;
#   2. the themes: the button goes light → dark → Datakrator → light; Datakrator = data-theme dark + the palette;
#      Settings ▸ Theme ▸ Datakrator sticks across a reload (no flash: boot.js sets it before the first paint);
#   3. the name and the icons: the title, the logo in the header, the favicon, the brand files (SVG as image/svg+xml);
#   4. Help ▸ About Datakrator: the logo and the author (Robert Kovač), in the report to copy too.
# Needs a running server on :8765.
import json
import os
import urllib.request

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
errors = []
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)


def theme(page):
    return page.evaluate("[document.documentElement.dataset.theme, document.documentElement.dataset.palette || '']")


with sync_playwright() as p:
    b = p.chromium.launch()
    # ---------------------------------------------------------------- 3. files
    for path, ctype in (("/static/favicon.svg", "image/svg+xml"), ("/static/brand/logo.svg", "image/svg+xml"),
                        ("/static/brand/splash.svg", "image/svg+xml"), ("/static/brand/icon.svg", "image/svg+xml"),
                        ("/static/brand/wordmark-dark.svg", "image/svg+xml"), ("/static/icon.png", "image/png"),
                        ("/static/js/boot.js", "text/javascript")):
        with urllib.request.urlopen(BASE + path) as r:
            ok(r.status == 200 and r.headers["Content-Type"].startswith(ctype), f"3. {path} ({r.headers['Content-Type']})")
    splash = urllib.request.urlopen(BASE + "/static/brand/splash.svg").read().decode()
    ok("@keyframes draw" in splash and "prefers-reduced-motion" in splash, "3. the start screen is animated, also without motion")

    # ---------------------------------------------------------------- 1. the start screen
    ctx = b.new_context(viewport={"width": 1300, "height": 820})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "/")
    ok(page.evaluate("document.documentElement.classList.contains('splash-on')"), "1. a new session: the start screen")
    ok(page.locator("#splash img").is_visible(), "1. its picture is shown")
    page.wait_for_timeout(500)
    shot(page, "v160_splash")
    page.wait_for_selector("#splash", state="detached", timeout=7000)
    ok(not page.evaluate("document.documentElement.classList.contains('splash-on')"), "1. it closes by itself")
    ok(page.title() == "Datakrator", f"3. the title: {page.title()!r}")
    ok(page.locator(".topbar img.logo").evaluate("i => i.complete && i.naturalWidth > 0"), "3. the logo in the header")
    ok(page.locator("link[rel=icon]").get_attribute("href").startswith("/static/favicon.svg"), "3. the favicon")
    page.reload()
    page.wait_for_timeout(300)
    ok(not page.evaluate("document.documentElement.classList.contains('splash-on')") and page.locator("#splash").count() == 0,
       "1. not again on a reload (once a session)")
    # a key closes it at once
    ctx2 = b.new_context(viewport={"width": 1300, "height": 820})
    p2 = ctx2.new_page()
    p2.goto(BASE + "/")
    p2.wait_for_selector("#splash img")
    p2.wait_for_timeout(250)
    p2.keyboard.press("Shift")
    p2.wait_for_selector("#splash", state="detached", timeout=1500)
    ok(True, "1. a key closes it at once")
    # a window of a tab: never
    p3 = ctx2.new_page()
    p3.add_init_script("sessionStorage.clear()")
    p3.goto(BASE + "/?tab=none")
    p3.wait_for_timeout(200)
    ok(not p3.evaluate("document.documentElement.classList.contains('splash-on')"), "1. a window of a tab: no start screen")
    ctx2.close()
    # off in the settings
    ctx3 = b.new_context()
    ctx3.add_init_script('localStorage.setItem("dbw:settings", JSON.stringify({splash: false}))')
    p4 = ctx3.new_page()
    p4.goto(BASE + "/")
    p4.wait_for_timeout(200)
    ok(not p4.evaluate("document.documentElement.classList.contains('splash-on')"), "1. off in the settings: none")
    ctx3.close()

    # ---------------------------------------------------------------- 2. the themes
    page.evaluate("localStorage.removeItem('dbw:settings')")
    page.reload()
    page.wait_for_timeout(500)
    start = theme(page)
    order = ["light", "dark", "datakrator"]
    cur = "datakrator" if start[1] == "datakrator" else start[0]
    for _ in range(3):
        page.click("#theme-btn")
        page.wait_for_timeout(100)
        nxt = order[(order.index(cur) + 1) % 3]
        want = ["light", ""] if nxt == "light" else ["dark", "datakrator" if nxt == "datakrator" else ""]
        ok(theme(page) == want, f"2. the button: {cur} → {nxt} {theme(page)}")
        cur = nxt
        if cur == "datakrator":
            bg = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel').trim()")
            ok(bg.lower() == "#0f172a", f"2. Datakrator: the panels are Dark Slate ({bg})")
            ok("Datakrator" in page.get_attribute("#theme-btn", "title"), "2. the button says the theme")
            shot(page, "v160_theme_datakrator")
    # in the settings: it sticks
    page.keyboard.press("Control+,")
    page.wait_for_selector(".set-general select")
    sel = page.locator(".set-general select").first
    ok(sel.locator("option[value=datakrator]").count() == 1, "2. Settings ▸ Theme offers Datakrator")
    sel.select_option("datakrator")
    ok(page.locator(".set-general label:has-text('Show the start screen') input").is_checked(), "1. Settings: the start screen is on")
    page.locator(".modal button:text-is('Save'), .modal button:text-is('OK')").first.click()
    page.wait_for_timeout(300)
    ok(theme(page) == ["dark", "datakrator"], "2. saved: the theme Datakrator")
    page.reload()
    first = page.evaluate("document.documentElement.dataset.palette || ''")
    ok(first == "datakrator", "2. after a reload: Datakrator at once (boot.js)")
    s = json.loads(page.evaluate("localStorage.getItem('dbw:settings')"))
    ok(s.get("theme") == "datakrator", "2. kept in the settings")

    # ---------------------------------------------------------------- 4. About
    page.wait_for_timeout(500)
    page.click(".menubar >> text=Help")
    page.click("text=About Datakrator")
    page.wait_for_selector(".about-dlg .about-comps")
    ok(page.locator(".about-dlg .about-author").inner_text().startswith("Author: Robert Kovač"), "4. the author")
    ok("© 2026 Robert Kovač" in page.locator(".about-dlg .about-author").inner_text(), "4. the copyright")
    ok(page.locator(".about-dlg img.about-wordmark").evaluate("i => i.complete && i.naturalWidth > 0 && i.src.includes('wordmark-dark')"),
       "4. the logo (dark on a dark theme)")
    shot(page, "v160_about")
    about = json.loads(urllib.request.urlopen(urllib.request.Request(BASE + "/api/app/about", data=b"{}", method="POST",
                       headers={"X-DBW-Token": page.evaluate("document.querySelector('meta[name=dbw-token]').content"),
                                "Content-Type": "application/json"})).read())
    ok(about.get("author") == "Robert Kovač" and "Author: Robert Kovač" in about.get("text", ""), "4. the author in the report to copy")
    page.evaluate("localStorage.removeItem('dbw:settings')")
    b.close()

ok(not errors, f"no errors on the page: {errors}")
print("ALL OK")
