# Browser UI test v1.11 – SQL :parameters (asked before running, remembered per query, saved in the workspace),
# data types in the design view, "Add related table" (foreign keys) and selectable procedures in the design view
# (procedures injected with page.route, because SQLite has none).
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


def fake_connect(route):
    r = route.fetch()
    d = r.json()
    for c in (d if isinstance(d, list) else d.get("connections", [d]) if isinstance(d, dict) and "connections" in d else [d]):
        if isinstance(c, dict):
            c["selectable_types"] = ["procedure"]
    route.fulfill(response=r, body=json.dumps(d), headers={**r.headers, "content-type": "application/json"})


def fake_tree(route):
    body = json.loads(route.request.post_data or "{}")
    if (body.get("node") or {}).get("otype") == "procedure":
        route.fulfill(status=200, content_type="application/json", body=json.dumps([
            {"label": "SEL_KUPCI", "obj": {"name": "SEL_KUPCI", "type": "procedure", "schema": None}, "leaf": True}]))
    else:
        route.continue_()


def fake_routine(route):
    route.fulfill(status=200, content_type="application/json", body=json.dumps({
        "inputs": [{"name": "MIN_ID", "type": "INTEGER"}, {"name": "MESTO", "type": "VARCHAR(40)"}],
        "outputs": [{"name": "ID", "type": "INTEGER"}, {"name": "NAZIV", "type": "VARCHAR(80)"}], "selectable": True}))


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.route("**/api/connect", fake_connect)
    page.route("**/api/connections", fake_connect)
    page.route("**/api/tree", fake_tree)
    page.route("**/api/routine_columns", fake_routine)
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")

    # ---------------- 1. parameters
    ta.fill("select * from kupci where id >= :od_id and mesto <> ':ni' -- :tudi_ne\n  and naziv like :Ime")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    names = page.locator(".params-dlg .p-name .mono").all_inner_texts()
    ok(names == [":od_id", ":Ime"], f"1. dialog asks for the parameters of the query {names}")
    page.locator(".params-dlg .p-val >> nth=0").fill("2")
    page.locator(".params-dlg .p-val >> nth=1").fill("%")
    shot(page, "111_params_dialog")
    page.locator(".params-dlg .p-val >> nth=1").press("Enter")
    page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row", timeout=8000)
    page.wait_for_timeout(300)
    ids = page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='0']").all_inner_texts()
    ok(ids and min(int(x) for x in ids) == 2, f"1. query ran with :od_id = 2 ({ids[:5]})")
    # second run: the dialog offers the values used before
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    vals = [page.locator(".params-dlg .p-val").nth(i).input_value() for i in range(2)]
    ok(vals == ["2", "%"], f"1. values of the previous run are offered again {vals}")
    page.locator(".params-dlg .p-val >> nth=0").fill("4")
    page.click(".params-dlg .modal-foot button:has-text('Run')")
    page.wait_for_timeout(800)
    ids = page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='0']").all_inner_texts()
    ok(ids and min(int(x) for x in ids) == 4, f"1. rerun with :od_id = 4 ({ids[:5]})")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    page.click(".params-dlg .modal-foot button:has-text('Cancel')")
    page.wait_for_timeout(200)
    ok(page.locator(".params-dlg").count() == 0, "1. Cancel does not run the query")
    page.wait_for_timeout(3200)
    ws = json.load(open(WS))["current"]
    q = [t for t in ws["tabs"] if t["type"] == "query"][0]
    ok((q.get("params") or {}).get("od_id", {}).get("value") == "4", f"1. parameters saved with the query in the workspace {q.get('params')}")

    # ---------------- 4. data types / 3. related tables
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-table[data-id]")
    page.wait_for_selector(f"{A} .qd-col[data-col='naziv'] .qd-ctype")
    ok(page.locator(f"{A} .qd-col[data-col='naziv'] .qd-ctype").inner_text().strip() != "", "4. data type shown next to the column")
    page.click(f"{A} .qd-toolbar button:has-text('Clear')")
    page.dblclick(f"{A} .qd-obj:has-text('kupci')")
    page.wait_for_selector(f"{A} .qd-col[data-col='mesto']")
    types = page.locator(f"{A} .qd-table .qd-ctype").all_inner_texts()
    ok(len(types) >= 3, f"4. types in the table box {types}")
    page.click(f"{A} .qd-table .qd-thead .qd-tname", button="right")
    page.wait_for_selector(".ctx-menu .item:has-text('Add related table')")
    page.hover(".ctx-menu .item:has-text('Add related table')")
    page.wait_for_selector(".ctx-menu .ctx-menu .item")
    rel = page.locator(".ctx-menu .ctx-menu .item .lbl").all_inner_texts()
    ok(any(r.startswith("narocila") for r in rel) and any(r.startswith("dokumenti") for r in rel), f"3. tables linked by foreign keys {rel}")
    shot(page, "112_related_tables")
    page.click(".ctx-menu .ctx-menu .item:has-text('dokumenti')")
    page.wait_for_function("document.querySelectorAll('.tab-page.active .qd-join').length === 1", timeout=5000)
    page.locator(f"{A} .qd-table").filter(has=page.locator(".qd-tname:text-is('dokumenti')")).locator(".qd-col[data-col='naslov'] input").check()
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("JOIN dokumenti ON dokumenti.kupec_id = kupci.id" in sql, f"3. related table added with its join: {sql}")
    # related table from the referencing side (dokumenti → kupci) + context menu on the body of the box
    page.click(f"{A} .qd-toolbar button:has-text('Clear')")
    page.dblclick(f"{A} .qd-obj:has-text('narocila')")
    page.wait_for_selector(f"{A} .qd-col[data-col='kupec_id']")
    page.click(f"{A} .qd-table .qd-col[data-col='kupec_id'] .qd-cname", button="right")
    page.hover(".ctx-menu .item:has-text('Add related table')")
    page.click(".ctx-menu .ctx-menu .item:has-text('kupci')")
    page.wait_for_function("document.querySelectorAll('.tab-page.active .qd-join').length === 1", timeout=5000)
    ok(page.locator(f"{A} .qd-table[data-id]").count() == 2, "3. referenced table added from the column context menu")

    # ---------------- 2. selectable procedures
    page.click(f"{A} .qd-toolbar button:has-text('Clear')")
    ok(page.locator(f"{A} .qd-obj:has-text('SEL_KUPCI') .qd-objtype").inner_text() == "proc", "2. procedure in the design object list")
    page.dblclick(f"{A} .qd-obj:has-text('SEL_KUPCI')")
    page.wait_for_selector(f"{A} .qd-col[data-col='NAZIV']")
    ok(page.locator(f"{A} .qd-col[data-col='NAZIV'] .qd-ctype").inner_text() == "varchar(80)", "2./4. output columns of the procedure with types")
    page.locator(f"{A} .qd-col[data-col='NAZIV'] input").check()
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("FROM SEL_KUPCI(:MIN_ID, :MESTO)" in sql, f"2. procedure in FROM with :parameters as arguments: {sql}")
    page.dblclick(f"{A} .qd-table .qd-thead .qd-tname")
    page.wait_for_selector(".modal .p-table input")
    page.locator(".modal .p-table input >> nth=0").fill("10")
    page.locator(".modal .p-table input >> nth=1").fill("'Ljubljana'")
    shot(page, "113_procedure_args")
    page.click(".modal-foot button:has-text('OK')")
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("FROM SEL_KUPCI(10, 'Ljubljana')" in sql, f"2. procedure arguments changed: {sql}")
    ok(page.locator(f"{A} .qd-targs").inner_text() == "(10, 'Ljubljana')", "2. arguments shown in the box header")
    shot(page, "114_designer_procedure")
    # SQL → design with a procedure
    page.click(f"{A} .seg button:has-text('SQL')")
    ta.fill("select s.ID, k.mesto from SEL_KUPCI(:od, 'x') s inner join kupci k on k.id = s.ID")
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-join")
    page.wait_for_timeout(400)
    ok(page.locator(f"{A} .qd-targs").inner_text() == "(:od, 'x')" and page.locator(f"{A} .qd-col[data-col='NAZIV']").count() == 1,
       "2. SQL with a procedure opens in the design view")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.11 USPEŠNI")
