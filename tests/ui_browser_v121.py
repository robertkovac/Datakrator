# Browser UI test v1.21 – SQL design view: Bring to front / Send to back (Z-order of the boxes), the context menu closes
# when a box is moved, "Remove all columns from the grid".
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
from playwright.sync_api import sync_playwright
WS = "/tmp/dbwtest/home/.datakrator/workspaces.json"
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def box(page, name): return page.locator(f"{A} .qd-table").filter(has=page.locator(f".qd-tname:text-is('{name}')"))
def head(page, name): return box(page, name).locator(".qd-thead .qd-tname")
def top_at(page, x, y):
    return page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('.qd-table')?.querySelector('.qd-tname')?.textContent", [x, y])
def menu_items(page): return page.locator(".ctx-menu > .item .lbl").all_inner_texts()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill("select k.naziv, k.mesto, n.id from kupci k inner join narocila n on n.kupec_id = k.id")
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-join")

    # overlap the boxes: drag narocila onto kupci (the box moved later is not automatically on top)
    kb = box(page, "kupci").bounding_box()
    nb = head(page, "narocila").bounding_box()
    page.mouse.move(nb["x"] + 20, nb["y"] + 5)
    page.mouse.down()
    page.mouse.move(kb["x"] + 80, kb["y"] + 40, steps=8)
    page.mouse.up()
    page.wait_for_timeout(200)
    kb = box(page, "kupci").bounding_box()
    nbx = box(page, "narocila").bounding_box()
    ox, oy = max(kb["x"], nbx["x"]) + 10, max(kb["y"], nbx["y"]) + 60     # a point covered by both boxes
    first = top_at(page, ox, oy)

    # 1. Z-order
    under = "kupci" if first == "narocila" else "narocila"
    head(page, under).click(button="right")
    page.wait_for_selector(".ctx-menu .item")
    items = menu_items(page)
    ok("Bring to front" in items and "Send to back" in items, f"1. Z-order in the context menu {items}")
    page.click(".ctx-menu .item:has(.lbl:text-is('Bring to front'))")
    ok(top_at(page, ox, oy) == under, f"1. Bring to front: {under} is drawn over {first}")
    shot(page, "210_bring_to_front")
    head(page, under).click(button="right")
    ok(page.locator(".ctx-menu .item:has(.lbl:text-is('Bring to front'))").get_attribute("class").count("disabled") == 1, "1. Bring to front disabled for the top box")
    page.click(".ctx-menu .item:has(.lbl:text-is('Send to back'))")
    ok(top_at(page, ox, oy) == first, f"1. Send to back: {first} is on top again")
    page.wait_for_timeout(3500)
    lay = [t for t in json.load(open(WS))["current"]["tabs"] if t["type"] == "query"][0]
    z = {x["name"]: x.get("z") for x in (lay.get("designLayout") or lay.get("layout") or [])} if (lay.get("designLayout") or lay.get("layout")) else None
    ok(z and z["kupci"] != z["narocila"] and max(z, key=z.get) == first, f"1. Z-order saved with the workspace {z}")

    # 2. the context menu closes when a box is moved (boxes apart first, so the menu does not cover the other box)
    hb = head(page, "narocila").bounding_box()
    page.mouse.move(hb["x"] + 20, hb["y"] + 5); page.mouse.down(); page.mouse.move(hb["x"] + 520, hb["y"] + 5, steps=6); page.mouse.up()
    head(page, "kupci").click(button="right")
    page.wait_for_selector(".ctx-menu .item")
    hb = head(page, "narocila").bounding_box()
    page.mouse.move(hb["x"] + 20, hb["y"] + 5)
    page.mouse.down()
    page.mouse.move(hb["x"] + 60, hb["y"] + 30, steps=4)
    page.mouse.up()
    ok(page.locator(".ctx-menu").count() == 0, "2. context menu closed when a box is moved")

    # 3. Remove all columns from the grid
    head(page, "kupci").click(button="right")
    items = menu_items(page)
    ok(items.index("Remove all columns from the grid") == items.index("Add all columns to the grid") + 1
       and items.index("Remove table") == items.index("Add related table") + 1, f"3. menu item {items}")
    page.click(".ctx-menu .item:has(.lbl:text-is('Remove all columns from the grid'))")
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("k.naziv" not in sql and "k.mesto" not in sql and "n.id" in sql and "JOIN" in sql, f"3. columns of kupci removed, the join kept: {sql}")
    ok(not box(page, "kupci").locator(".qd-col input:checked").count(), "3. check boxes of kupci cleared")
    box(page, "kupci").locator(".qd-col .qd-cname >> nth=1").click(button="right")
    ok(page.locator(".ctx-menu .item:has(.lbl:text-is('Remove all columns from the grid'))").get_attribute("class").count("disabled") == 1,
       "3. disabled when the table has no columns in the grid")
    page.keyboard.press("Escape")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.21 USPEŠNI")
