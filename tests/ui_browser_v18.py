# Browser UI test v1.8 – table designer: PK column second, default context variables, computed-by editor with
# completion + validation; Firebird-only parts (character set, collation, description, UNIQUE / CHECK constraints)
# are exercised by injecting Firebird capabilities into the structure response of the SQLite demo table.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"

FB_CAPS = {
    "column_extras": ["charset", "collation", "comment"], "constraint_editor": True,
    "charsets": {"default": "UTF8", "charsets": [{"name": "UTF8", "collations": ["UNICODE", "UNICODE_CI", "UNICODE_CI_AI", "UTF8"]},
                                                 {"name": "WIN1250", "collations": ["PXW_CSY", "PXW_SLOV", "WIN1250"]}]},
    "uniques": [{"name": "UQ_KUPCI_TELEFON", "columns": ["telefon"]}],
    "checks": [{"name": "CK_KUPCI_POPUST", "expr": "popust >= 0"}],
}

def inject(route):
    resp = route.fetch()
    data = resp.json()
    body = json.loads(route.request.post_data or "{}")
    if body.get("obj", {}).get("name") == "kupci":
        data.update(FB_CAPS)
        for c in data["columns"]:
            if c["name"] == "naziv": c["charset"], c["collation"], c["comment"] = "UTF8", "UNICODE_CI", "Customer name"
    route.fulfill(response=resp, body=json.dumps(data), headers={**resp.headers, "content-type": "application/json"})

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has-text('Tables')")
    # ---------------- real SQLite: narocila
    page.dblclick("#tree .trow:has-text('narocila')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    page.click(f"{A} .subtab:has-text('Structure')")
    page.wait_for_selector(f"{A} .st-table.cols")
    heads = page.locator(f"{A} .st-table.cols thead th").all_inner_texts()
    ok(heads[0] == "#" and page.locator(f"{A} .st-table.cols thead th:nth-child(3) .ico.k-pk").count() == 1, f"1. PK column after the move buttons {heads[:4]}")
    ok(page.locator(f"{A} .st-table.cols tbody tr:first-child td.pkcell input").is_checked(), "1. PK checkbox")
    ok(page.locator(f"{A} .st-tabs .subtab:has-text('Constraints')").count() == 0 and "Character set" not in heads, "SQLite: no Firebird extras")
    # 5. default context variables (DATE column)
    datum = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("input[value='datum']"))
    datum.locator("td.c-def .in-btn").click()
    page.wait_for_selector(".ctx-menu .item")
    opts = page.locator(".ctx-menu .item .lbl").all_inner_texts()
    ok(opts == ["CURRENT_DATE", "NULL"], f"5. defaults offered for DATE: {opts}")
    page.click(".ctx-menu .item:has-text('CURRENT_DATE')")
    ok(datum.locator("td.c-def input").input_value() == "CURRENT_DATE", "5. context variable chosen as default")
    datum.locator("td.c-def input").fill("")          # SQLite cannot alter a column – keep only the new column below
    # 6. computed-by editor
    page.click(f"{A} button:has-text('+ Column')")
    last = page.locator(f"{A} .st-table.cols tbody tr:last-child")
    last.locator("td.c-name input").fill("skupaj")
    last.locator("td.c-comp .in-btn").click()
    page.wait_for_selector(".expr-dlg .expr-ed textarea")
    ta = page.locator(".expr-dlg .expr-ed textarea")
    ta.click(); page.keyboard.type("kol")
    page.keyboard.press("Control+Space")
    page.wait_for_selector(".ac-item")
    items = page.locator(".ac-item .ac-label").all_inner_texts()
    ok("kolicina" in items and not any("all" in i for i in items), f"6. code completion offers the columns {items[:5]}")
    page.keyboard.press("Enter")
    page.keyboard.type(" * nope")
    page.click(".expr-dlg .modal-foot button:has-text('Validate')")
    page.wait_for_selector(".expr-result.err")
    ok("nope" in page.inner_text(".expr-result"), f"6. validation reports the error: {page.inner_text('.expr-result')}")
    ta.fill("kolicina * 2")
    page.click(".expr-dlg .modal-foot button:has-text('Validate')")
    page.wait_for_selector(".expr-result.ok")
    shot(page, "90_computed_editor")
    ok(True, "6. valid expression accepted")
    page.click(".expr-dlg .modal-foot button:has-text('OK')")
    ok(last.locator("td.c-comp input").input_value() == "kolicina * 2", "6. expression written back to the column")
    page.click(f"{A} .st-tabs .subtab:has-text('DDL')")
    page.wait_for_function("!document.querySelector('.tab-page.active .ddl-page').innerText.includes('generating')", timeout=5000)
    ddl = page.inner_text(f"{A} .ddl-page")
    ok("GENERATED ALWAYS AS (kolicina * 2)" in ddl, "6. DDL of the computed column")
    page.click(f"{A} button:has-text('Discard')")
    page.wait_for_timeout(300)
    if page.locator(".modal").count(): page.click(".modal-foot button.primary, .modal-foot button.danger")
    # ---------------- Firebird capabilities injected: kupci
    page.route("**/api/structure", inject)
    page.dblclick("#tree .trow:has-text('kupci')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    page.click(f"{A} .subtab:has-text('Structure')")
    page.wait_for_selector(f"{A} .st-table.cols")
    heads = page.locator(f"{A} .st-table.cols thead th").all_inner_texts()
    ok(heads[11:14] == ["Character set", "Collation", "Description"], f"2. character set, collation, description columns {heads}")
    ok(heads[:4] == ["#", "", "", "Identity"], f"1. move buttons before PK, Identity right after PK {heads[:5]}")
    naziv = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("input[value='naziv']"))
    ok(naziv.locator("td.c-cs select").input_value() == "UTF8" and naziv.locator("td.c-co select").input_value() == "UNICODE_CI"
       and naziv.locator("td.c-desc input").input_value() == "Customer name", "2. values shown")
    popust = page.locator(f"{A} .st-table.cols tbody tr").filter(has=page.locator("input[value='popust']"))
    ok(popust.locator("td.c-cs select").is_disabled(), "2. no character set for numeric columns")
    naziv.locator("td.c-cs select").select_option("WIN1250")
    co = naziv.locator("td.c-co select option").all_inner_texts()
    ok(co == ["(default)", "PXW_CSY", "PXW_SLOV"], f"2. collations follow the character set {co}")
    naziv.locator("td.c-co select").select_option("PXW_SLOV")
    ok(naziv.get_attribute("class") == "mod", "2. change marked")
    naziv.locator("td.c-desc .in-btn").click()
    page.wait_for_selector(".text-dlg-ta")
    page.fill(".text-dlg-ta", "Customer name\nas printed on invoices")
    page.click(".modal-foot button:has-text('OK')")
    ok(naziv.locator("td.c-desc input").input_value() == "Customer name\nas printed on invoices" or "invoices" in naziv.locator("td.c-desc input").input_value(), "3. description edited in a larger window")
    shot(page, "91_fb_columns")
    # 4. constraints tab
    page.click(f"{A} .st-tabs .subtab:has-text('Constraints')")
    page.wait_for_selector(f"{A} .st-table.cons")
    ok(page.locator(f"{A} .st-table.cons input[value='UQ_KUPCI_TELEFON']").count() == 1 and page.locator(f"{A} .st-table.cons input[value='popust >= 0']").count() == 1, "4. unique and check constraints listed")
    page.click(f"{A} button:has-text('+ Unique')")
    page.wait_for_selector(".modal .colpick-row")
    page.locator(".modal .colpick-row").filter(has_text="naziv").locator("input").check()
    page.click(".modal-foot .btn.primary")
    ck = page.locator(f"{A} .st-table.cons input[value='popust >= 0']")
    ck.fill("popust >= 0 AND popust <= 50")
    page.click(f"{A} button:has-text('+ Check')")
    page.wait_for_selector(".expr-dlg .expr-ed textarea")
    page.locator(".expr-dlg .expr-ed textarea").fill("length(telefon) > 5")
    page.click(".expr-dlg .modal-foot button:has-text('Validate')")
    page.wait_for_selector(".expr-result.ok")
    page.click(".expr-dlg .modal-foot button:has-text('OK')")
    ok(page.locator(f"{A} .st-tabs .subtab:has-text('Constraints') .cnt").inner_text() == "3", "4. three constraint changes counted")
    shot(page, "92_constraints")
    page.click(f"{A} .st-tabs .subtab:has-text('DDL')")
    page.wait_for_function("!document.querySelector('.tab-page.active .ddl-page').innerText.includes('generating')", timeout=5000)
    ddl = page.inner_text(f"{A} .ddl-page")
    print(ddl)
    # the table is really SQLite (Firebird capabilities injected): since v1.29 the constraints are changed by rebuilding it
    ok("CONSTRAINT CK_KUPCI_POPUST CHECK (popust >= 0 AND popust <= 50)" in ddl
       and "UNIQUE (naziv)" in ddl and "CHECK (length(telefon) > 5)" in ddl, "4. DDL of the constraint changes")
    # 2. sticky header on a long column list
    page.click(f"{A} .st-tabs .subtab:has-text('Columns')")
    for _ in range(30): page.click(f"{A} button:has-text('+ Column')")
    page.locator(f"{A} .st-scroll").evaluate("e => e.scrollTop = 600")
    page.wait_for_timeout(200)
    th = page.locator(f"{A} .st-table.cols thead th >> nth=4").bounding_box()
    sc = page.locator(f"{A} .st-scroll").bounding_box()
    bar = page.locator(f"{A} .st-actions.sticky").bounding_box()
    ok(abs(bar["y"] - sc["y"]) < 3 and abs(th["y"] - (bar["y"] + bar["height"])) < 3,
       f"2. '+ Column' bar and the header stay visible while scrolling (bar {bar['y']:.0f}/{bar['height']:.0f}, header {th['y']:.0f}, top {sc['y']:.0f})")
    page.click(f"{A} button:has-text('+ Column')")
    ok(page.locator(f"{A} .st-table.cols tbody tr").count() == 36, "2. '+ Column' usable after scrolling")
    shot(page, "93_sticky_header")
    print("ERRORS:", errors)
    b.close()
