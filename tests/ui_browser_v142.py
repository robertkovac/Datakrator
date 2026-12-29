# Browser UI test v1.42 – help (F1) with the user guide: the guide of the open tool, Slovenian / English, pictures,
# links between the pages, the shortcuts; the guide as web pages (/docs, both languages, the same structure).
import json
import re
import urllib.request

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
def ok(c, msg):
    assert c, msg
    print("OK", msg)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree")
    page.evaluate("localStorage.setItem('dbw:helpLang', JSON.stringify('en'))")
    # ---- F1 on the start page: the shortcuts
    page.keyboard.press("F1")
    page.wait_for_selector(".help-modal .help-tn.on")
    ok(page.locator(".help-modal .help-tn.on").inner_text() == "Keys and shortcuts" and "Ctrl+Alt+Shift+T" in page.locator(".help-content").inner_text(),
       "F1: the shortcuts, with the tools")
    page.click(".help-modal .modal-foot button:has-text('Close')")
    # ---- F1 in the GTT mirror tool: its guide
    page.click("#tree")
    page.keyboard.press("Control+Alt+Shift+G")
    page.wait_for_selector(f"{A} .tool-head:has-text('Firebird GTT mirror')")
    page.keyboard.press("F1")
    page.wait_for_selector(".help-content h1")
    ok(page.locator(".help-content h1").inner_text() == "Firebird GTT mirror" and page.locator(".help-tn.on").inner_text() == "Firebird GTT mirror",
       "F1 in a tool: the guide of the tool")
    page.wait_for_function("() => [...document.querySelectorAll('.help-content img')].every((i) => i.complete && i.naturalWidth > 0)")
    ok(page.locator(".help-content img").count() >= 2, "pictures of the guide are shown")
    page.click(".help-content a[href='#safety']") if page.locator(".help-content a[href='#safety']").count() else None
    # ---- Slovenian
    page.select_option(".help-lang", "sl")
    page.wait_for_function("() => document.querySelector('.help-content h2')?.textContent === 'Kako deluje'")
    ok("Vrstice globalne začasne tabele" in page.locator(".help-content .lead").inner_text(), "the guide in Slovenian")
    page.click(".help-tn:has-text('Overview')")
    page.wait_for_selector(".help-content h1:text-is('Datakrator – navodila')")
    page.click(".help-content .cards a:has-text('Poizvedbe čez več baz')")
    page.wait_for_selector(".help-content h1:text-is('Poizvedbe čez več baz')")
    ok(page.locator(".help-tn.on").inner_text() == "Cross-database queries", "a link between the pages opens the page inside the help")
    page.screenshot(path="/tmp/dbwtest/shots/v142_help.png")
    page.click(".help-modal .modal-foot button:has-text('Close')")
    ok(page.evaluate("JSON.parse(localStorage.getItem('dbw:helpLang'))") == "sl", "the language is remembered")
    # ---- the guide as web pages
    g = b.new_page(viewport={"width": 1280, "height": 860})
    g.goto("http://localhost:8765/docs")
    ok(g.locator(".cards a").count() == 2, "/docs: the choice of the language")
    pages = {}
    for lang in ("en", "sl"):
        for name in ("index", "connections", "sql-editor", "design-view", "grid", "structure", "tools", "files", "import",
                     "trace-audit", "gtt-mirror", "cross-database"):
            g.goto(f"http://localhost:8765/static/docs/{lang}/{name}.html")
            ids = g.eval_on_selector_all("main h2[id]", "els => els.length")
            imgs = g.eval_on_selector_all("main img", "els => els.map((i) => i.complete && i.naturalWidth > 0)")
            pages[(lang, name)] = (ids, imgs)
            ok(g.locator(".top nav a.on").count() == 1 and g.locator(".toc a").count() == ids and all(imgs), f"{lang}/{name}: navigation, contents, {len(imgs)} pictures")
    ok(all(pages[("en", n)][0] == pages[("sl", n)][0] for n in ("connections", "sql-editor", "design-view", "grid", "structure", "tools", "files", "import", "trace-audit", "gtt-mirror", "cross-database")), "both languages have the same sections")
    g.goto("http://localhost:8765/static/docs/en/cross-database.html")
    g.click(".top .lang")
    ok(g.url.endswith("/sl/cross-database.html"), "the language link opens the same page in the other language")
    g.screenshot(path="/tmp/dbwtest/shots/v142_guide.png", full_page=False)
    ok(not errors, f"no page errors {errors}")
    print("ALL OK")
    b.close()
