# Browser UI test v1.14 – parameter compared with a primary key: rows of the table itself to choose from;
# parameter of a domain column: type from the domain (domain injected with page.route, SQLite has none).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"


def fake_params(route):
    r = route.fetch()
    d = r.json()
    if "OD" in d.get("types", {}):
        d["types"]["OD"] = {"type": "date", "sql_type": "DATE", "source": "narocila.datum", "domain": "D_DATUM"}
    route.fulfill(response=r, body=json.dumps(d), headers={**r.headers, "content-type": "application/json"})


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.route("**/api/query_params", fake_params)
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")

    # 1. primary key
    ta.fill("select id, naziv from kupci k where k.id = :id")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    ok("choose from the table" in page.locator(".params-dlg .p-fkref").inner_text(), "1. primary key parameter: rows of the table offered")
    info = page.evaluate("""() => { const v = document.querySelector('.params-dlg .p-val');
      return {w: v.getBoundingClientRect().width, list: v.getAttribute('list'), ac: v.getAttribute('autocomplete'), dl: document.querySelectorAll('.params-dlg datalist').length}; }""")
    ok(info["w"] >= 300 and info["list"] is None and info["ac"] == "off" and info["dl"] == 0, f"value field wide enough, no browser suggestion list {info}")
    ok(page.locator(".params-dlg .p-fk").count() == 1, "1. ▾ button for the primary key")
    v = page.locator(".params-dlg .p-val >> nth=0")
    v.fill("")
    v.press_sequentially("2")
    page.wait_for_selector(".fk-pop tbody td.key")
    ok("kupci – search in id only" in page.locator(".fk-pop .fk-head").inner_text(), "1. typing searches the key of the same table")
    v.fill("Podjetje 3 ")
    v.press("Control+Space")
    page.wait_for_function("document.querySelector('.fk-pop .fk-head')?.textContent.includes('all columns') && document.querySelectorAll('.fk-pop tbody tr').length")
    shot(page, "140_param_pk_lookup")
    v.press("Enter")
    ok(v.input_value() == "3", f"1. row chosen ({v.input_value()})")
    v.press("Enter")
    page.wait_for_timeout(700)
    ok(page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='0']").all_inner_texts() == ["3"], "1. query ran with :id = 3")

    # 2. domain
    ta.fill("select * from narocila where datum >= :od")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    hint = page.locator(".params-dlg .p-hint").inner_text()
    w = page.evaluate("document.querySelector('.params-dlg .p-val').getBoundingClientRect().width")
    ok(w >= 300, f"value field wide enough with a long hint ({w:.0f}px)")
    ok("D_DATUM" in hint and "= date" in hint, f"2. domain and its data type shown ({hint})")
    ok(page.locator(".params-dlg .p-type").input_value() == "date" and page.locator(".params-dlg .p-cal").is_visible(), "2. type of the parameter from the domain (Date, calendar)")
    shot(page, "141_param_domain")
    page.click(".params-dlg .modal-foot button:has-text('Cancel')")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.14 USPEŠNI")
