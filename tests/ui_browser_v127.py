# Browser UI test v1.27 – navigator: the type of the database also for connections that are not connected (grey
# label, logo in colour), larger expand arrows, number of system tables before the group is opened.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
import urllib.request
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name, clip=None): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png", clip=clip)
def ok(c, msg):
    assert c, msg
    print("OK", msg)
NAV = {"x": 0, "y": 40, "width": 300, "height": 330}

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1200, "height": 700}, device_scale_factor=2)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")
    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    fb = api("connections/save", {"cfg": {"name": "Firma (Firebird)", "driver": "firebird", "params": {"host": "localhost", "database": "/data/firma.fdb"}}})
    page.reload()
    page.wait_for_selector("#tree .tnode:has(.tlabel:text-is('Firma (Firebird)'))")
    try:
        demo = page.locator("#tree > .tnode:has(> .trow .tlabel:text-is('Demo SQLite'))")
        firma = page.locator("#tree > .tnode:has(> .trow .tlabel:text-is('Firma (Firebird)'))")

        # ---- 1. type also when not connected
        ok(firma.locator("> .trow .tbadge.off").inner_text() == "firebird", "1. not connected Firebird: grey type label")
        ok(demo.locator("> .trow .tbadge.off").inner_text() == "sqlite", "1. not connected SQLite: grey type label")
        flt = firma.locator("> .trow .dbico-s").evaluate("e => getComputedStyle(e).filter + ' ' + getComputedStyle(e).opacity")
        ok(flt == "none 1", f"1. logo in colour, not greyed out ({flt})")
        ok("not connected" in firma.locator("> .trow").get_attribute("title"), "1. tooltip says not connected")

        # ---- 2. larger arrows
        tw = demo.locator("> .trow .twisty svg")
        box = tw.bounding_box()
        ok(tw.count() == 1 and box["width"] >= 12 and box["height"] >= 12, f"2. drawn arrow {box['width']:.0f}×{box['height']:.0f} px")
        shot(page, "v127_nav_disconnected", NAV)

        # ---- 3. number of system tables before opening the group
        # double-click connects and opens the connection (before: connected, but stayed closed)
        demo.locator("> .trow").dblclick()
        page.wait_for_selector("#tree > .tnode.connected.open .trow:has(.tlabel:text-is('Tables'))", timeout=10000)
        page.wait_for_timeout(500)
        ok(page.locator("#tree > .tnode.connected.open").count() == 1 and page.locator("#tree > .tnode").count() == 2, "4. double-click: connected and opened")
        page.wait_for_selector("#tree .trow:has(.tlabel:text-is('Tables')) .tcount:not(.counting)")
        ok(demo.locator("> .trow .tbadge:not(.off)").inner_text() == "sqlite", "1. connected: green type label")
        page.locator("label:has-text('system objects') input").check()
        sysrow = page.locator("#tree .trow:has(.tlabel:text-is('System tables'))")
        sysrow.wait_for()
        page.wait_for_selector("#tree .trow:has(.tlabel:text-is('System tables')) .tcount:not(.counting)", timeout=10000)
        n = sysrow.locator(".tcount").inner_text()
        ok(n.isdigit() and int(n) >= 1 and not sysrow.locator("xpath=..").evaluate("e => e.classList.contains('open')"),
           f"3. System tables: {n} – counted without opening the group")
        tables_box = page.locator("#tree .trow:has(.tlabel:text-is('Tables')) .twisty svg").bounding_box()
        ok(tables_box["width"] >= 12, "2. arrows of the object types are larger too")
        shot(page, "v127_nav_system", NAV)
        sysrow.click()
        page.wait_for_timeout(600)
        shown = page.locator("#tree .trow:has(.tlabel:text-is('System tables')) + .tkids .trow").count()
        ok(shown == int(n), f"3. the number matches the objects in the group ({shown})")
        page.locator("label:has-text('system objects') input").uncheck()
    finally:
        api("connections/delete", {"id": fb["id"]})
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.27 USPEŠNI")
