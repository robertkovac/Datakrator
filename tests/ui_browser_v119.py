# Browser UI test v1.19 – navigator: number of objects of every group before it is opened; with a filter also how
# many objects match it.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
def count(page, group):
    return page.locator(f"#tree .trow:has(.tlabel:text-is('{group}')) .tcount").inner_text().strip()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    import time
    slow = {"on": True}
    def delayed(route):
        if slow["on"]:
            time.sleep(0.8)
        route.continue_()
    page.route("**/api/tree_names", delayed)
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector("#tree .trow:has(.tlabel:text-is('Indexes'))")
    ok(page.locator("#tree .tcount.counting").count() >= 3, "groups are shown at once, the numbers are counted in the background")
    # the navigator can be used while counting: a group opened meanwhile shows its objects and its number
    page.click("#tree .trow:has(.tlabel:text-is('Views'))")
    page.wait_for_selector("#tree .trow:has(.tlabel:text-is('v_promet'))")
    ok(count(page, "Views") == "1", "group opened during counting")
    page.click("#tree .trow:has(.tlabel:text-is('Views'))")
    page.wait_for_function("!document.querySelector('#tree .tcount.counting')", timeout=15000)
    slow["on"] = False
    ok(page.locator("#tree .tnode.open:has(> .trow .tlabel:text-is('Tables'))").count() == 0, "groups are closed")
    got = {g: count(page, g) for g in ["Tables", "Views", "Triggers", "Indexes"]}
    ok(got["Tables"] == "4" and got["Views"] == "1" and got["Triggers"] == "1", f"numbers shown before the groups are opened {got}")
    shot(page, "190_tree_counts")
    page.click("#tree-filter")
    page.fill("#tree-filter", "k")
    page.wait_for_timeout(300)
    t = count(page, "Tables")
    ok(t.replace(" ", "") == "3/4", f"with a filter: matching / all ({t})")    # artikli, dokumenti, kupci
    ok(count(page, "Triggers").replace(" ", "") == "1/1", f"triggers matching 'k' ({count(page, 'Triggers')})")   # trg_artikli
    ok(page.locator("#tree .trow:has(.tlabel:text-is('Views')) .tcount.none").count() == 1, "group without a match is dimmed")
    shot(page, "191_tree_counts_filter")
    page.click("#tree .trow:has(.tlabel:text-is('Tables'))")
    page.wait_for_selector("#tree .trow:has(.tlabel:text-is('kupci'))")
    vis = [x for x in page.locator("#tree .tnode:has(> .trow .tlabel:text-is('Tables')) .tkids .tnode").all() if x.is_visible()]
    ok(len(vis) == 3 and count(page, "Tables").replace(" ", "") == "3/4", "opened group: the same objects as the number says")
    page.click("#tree-filter")
    page.fill("#tree-filter", "")
    page.wait_for_timeout(300)
    ok(count(page, "Tables") == "4", "filter cleared: only the number of objects")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.19 USPEŠNI")
