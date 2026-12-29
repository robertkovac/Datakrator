# Browser UI test v1.20 – stored procedures: parameters edited like the columns of a table (Firebird simulated with
# intercepted API responses – SQLite has no procedures) and parameters with a default value left out in the designer.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"

SRC = """CREATE OR ALTER PROCEDURE SEL_KUPCI (
  MIN_ID INTEGER NOT NULL,
  MESTO VARCHAR(40) CHARACTER SET UTF8 COLLATE UNICODE_CI = 'Ljubljana'
)
RETURNS (
  ID INTEGER,
  NAZIV VARCHAR(80)
)
AS
BEGIN
  FOR SELECT id, naziv FROM kupci WHERE id >= :min_id INTO :id, :naziv DO SUSPEND;
END"""
applied = []


def as_firebird(route):
    r = route.fetch()
    d = r.json()
    for c in (d if isinstance(d, list) else [d]):
        if isinstance(c, dict):
            c["dialect"] = "firebird"
            c["selectable_types"] = ["procedure"]
    route.fulfill(response=r, body=json.dumps(d), headers={**r.headers, "content-type": "application/json"})


def tree(route):
    body = json.loads(route.request.post_data or "{}")
    node = body.get("node") or {}
    if node.get("kind") == "conn":
        r = route.fetch()
        d = r.json() + [{"kind": "folder", "label": "Procedures", "otype": "procedure", "schema": None, "counted": True}]
        route.fulfill(response=r, body=json.dumps(d), headers={**r.headers, "content-type": "application/json"})
    elif node.get("otype") == "procedure":
        route.fulfill(status=200, content_type="application/json", body=json.dumps([
            {"kind": "object", "label": "SEL_KUPCI", "obj": {"name": "SEL_KUPCI", "type": "procedure", "schema": None}, "leaf": True}]))
    else:
        route.continue_()


def tree_names(route):
    body = json.loads(route.request.post_data or "{}")
    if body.get("otype") == "procedure":
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"otype": "procedure", "names": ["SEL_KUPCI"]}))
    else:
        route.continue_()


def fulfill(route, data):
    route.fulfill(status=200, content_type="application/json", body=json.dumps(data))


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.route("**/api/connect", as_firebird)
    page.route("**/api/connections", as_firebird)
    page.route("**/api/tree", tree)
    page.route("**/api/tree_names", tree_names)
    page.route("**/api/source", lambda r: fulfill(r, {"source": SRC, "editable": True, "call_sql": "SELECT * FROM SEL_KUPCI(1)"}))
    page.route("**/api/routine_params", lambda r: fulfill(r, {
        "dialect": "firebird",
        "type_catalog": [{"name": n, "params": pp} for n, pp in [("INTEGER", ""), ("SMALLINT", ""), ("VARCHAR", "L"), ("CHAR", "L"),
                                                                   ("NUMERIC", "PS"), ("DATE", ""), ("TIMESTAMP", "")]],
        "domains": ["D_DATUM", "D_ZNESEK"],
        "charsets": {"default": "WIN1250", "charsets": [{"name": "UTF8", "collations": ["UTF8", "UNICODE", "UNICODE_CI"]},
                                                          {"name": "WIN1250", "collations": ["WIN1250", "PXW_SLOV"]}]},
        "tables": ["kupci", "narocila"],
        "comments": [{"name": "MIN_ID", "output": False, "comment": "Smallest id"}],
        "param_comments": True}))
    page.route("**/api/apply", lambda r: (applied.append(json.loads(r.request.post_data)), fulfill(r, {"ok": True, "message": ""})))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector("#tree .trow:has(.tlabel:text-is('Procedures'))")
    page.click("#tree .trow:has(.tlabel:text-is('Procedures'))")
    page.dblclick("#tree .trow:has(.tlabel:text-is('SEL_KUPCI'))")
    page.wait_for_selector(f"{A} .code-tabs .subtab:has-text('Parameters')")
    src = page.locator(f"{A} .code-src textarea >> nth=0")
    page.wait_for_function("document.querySelector('.tab-page.active .code-src textarea').value.includes('SUSPEND')")

    # ---- 1. the parameter editor
    page.click(f"{A} .code-tabs .subtab:has-text('Parameters')")
    page.wait_for_selector(f"{A} .pe-inputs tbody tr .pe-name")
    ins = page.locator(f"{A} .pe-inputs .pe-name")
    ok([ins.nth(i).input_value() for i in range(ins.count())] == ["MIN_ID", "MESTO"], "1. input parameters read from the source")
    outs = page.locator(f"{A} .pe-outputs .pe-name")
    ok([outs.nth(i).input_value() for i in range(outs.count())] == ["ID", "NAZIV"], "1. output parameters (RETURNS)")
    heads = page.locator(f"{A} .pe-inputs thead th").all_inner_texts()
    ok(heads[2:-1] == ["Name", "Type / domain", "Length / prec.", "Scale", "Not null", "Default", "Character set", "Collation", "Description"],
       f"1. columns of input parameters {heads}")
    oheads = page.locator(f"{A} .pe-outputs thead th").all_inner_texts()
    ok("Default" not in oheads and "Not null" in oheads, "1. output parameters have no default")
    row = page.locator(f"{A} .pe-inputs tbody tr >> nth=1")
    ok(row.locator(".pe-len").input_value() == "40" and row.locator(".pe-charset").input_value() == "UTF8"
       and row.locator(".pe-collation").input_value() == "UNICODE_CI" and row.locator(".pe-default").input_value() == "'Ljubljana'",
       "1. length, character set, collation, default")
    ok(page.locator(f"{A} .pe-inputs tbody tr >> nth=0").locator(".pe-notnull").is_checked(), "1. not null")
    ok(page.locator(f"{A} .pe-inputs tbody tr >> nth=0").locator(".pe-comment").input_value() == "Smallest id", "1. description from the database")
    ok(page.locator(f"{A} .pe-inputs tbody tr >> nth=0").locator(".pe-charset").is_disabled(), "1. character set only for character types")
    shot(page, "200_proc_params")

    # change: default of MIN_ID, new parameter with a domain, TYPE OF COLUMN, reorder, delete an output, description
    page.locator(f"{A} .pe-inputs tbody tr >> nth=0").locator(".pe-notnull").uncheck()
    page.click(f"{A} .pe-inputs .pe-add")
    newrow = page.locator(f"{A} .pe-inputs tbody tr >> nth=2")
    newrow.locator(".pe-name").fill("DATUM_OD")
    newrow.locator(".pe-type").select_option(value="d:D_DATUM")
    newrow.locator(".pe-default").fill("CURRENT_DATE")
    newrow.locator(".pe-comment").fill("Od datuma")
    page.click(f"{A} .pe-inputs .pe-add")
    r4 = page.locator(f"{A} .pe-inputs tbody tr >> nth=3")
    r4.locator(".pe-name").fill("IME")
    r4.locator(".pe-type").select_option(value="c:")
    r4.locator(".pe-tcol-table").select_option("kupci")
    page.wait_for_function("document.querySelectorAll('.tab-page.active .pe-tcol-col option').length > 2")
    r4.locator(".pe-tcol-col").select_option("naziv")
    page.locator(f"{A} .pe-outputs tbody tr >> nth=1").locator(".pe-type").select_option(value="t:NUMERIC")
    page.locator(f"{A} .pe-outputs tbody tr >> nth=1").locator(".pe-len").fill("15")
    page.locator(f"{A} .pe-outputs tbody tr >> nth=1").locator(".pe-scale").fill("2")
    page.locator(f"{A} .pe-outputs tbody tr >> nth=0").locator(".pe-del").click()
    page.locator(f"{A} .pe-inputs tbody tr >> nth=1").locator("button[title='Move up']").click()
    shot(page, "201_proc_params_edited")
    w = page.evaluate("""() => [...document.querySelectorAll('.tab-page.active .pe-table')].map(t => [t.offsetWidth, t.parentElement.offsetWidth])""")
    ok(all(a <= b for a, b in w), f"3. parameter tables fit the window {w}")
    gap = page.evaluate("""() => { const r = document.querySelector('.tab-page.active .pe-inputs tbody tr');
      return r.querySelector('.pe-name').getBoundingClientRect().left - r.querySelector('.st-move').getBoundingClientRect().right; }""")
    ok(gap < 20, f"3. no gap between ▲▼ and the name ({gap:.0f}px)")
    page.click(f"{A} .code-tabs .subtab:has-text('Source')")
    s = src.input_value()
    ok("""CREATE OR ALTER PROCEDURE SEL_KUPCI (
  MESTO VARCHAR(40) CHARACTER SET UTF8 COLLATE UNICODE_CI = 'Ljubljana',
  MIN_ID INTEGER,
  DATUM_OD D_DATUM = CURRENT_DATE,
  IME TYPE OF COLUMN "kupci"."naziv"
)
RETURNS (
  NAZIV NUMERIC(15,2)
)
AS
BEGIN""" in s, f"1. the source written from the parameters:\n{s}")
    ok(s.rstrip().endswith("DO SUSPEND;\nEND"), "1. the body is kept")
    # editing the source changes the parameters
    src.fill(s.replace("MIN_ID INTEGER,", "MIN_ID BIGINT NOT NULL,"))
    page.click(f"{A} .code-tabs .subtab:has-text('Parameters')")
    page.wait_for_selector(f"{A} .pe-inputs tbody tr .pe-name")
    r = page.locator(f"{A} .pe-inputs tbody tr >> nth=1")
    ok(r.locator(".pe-notnull").is_checked() and r.locator(".pe-type").input_value() == "x:" and r.locator(".pe-custom").input_value() == "BIGINT",
       "1. parameters read again after editing the source (BIGINT is not in this type list → 'other type')")
    page.click(f"{A} button:has-text('Apply')")
    page.wait_for_timeout(500)
    body = applied[-1]
    ok(body["proc_name"] == "SEL_KUPCI" and "DATUM_OD D_DATUM = CURRENT_DATE" in body["source"], "1. Apply sends the source")
    pc = {x["name"]: x["comment"] for x in body["param_comments"]}
    ok(pc == {"MIN_ID": "Smallest id", "DATUM_OD": "Od datuma"}, f"1. descriptions applied after the procedure {pc}")

    # ---- 2. designer: parameters with a default value can be left out
    page.route("**/api/routine_columns", lambda r: fulfill(r, {
        "inputs": [{"name": "MIN_ID", "type": "INTEGER", "default": None}, {"name": "MESTO", "type": "VARCHAR(40)", "default": "'Ljubljana'"},
                   {"name": "DATUM_OD", "type": "DATE", "default": "CURRENT_DATE"}],
        "outputs": [{"name": "ID", "type": "INTEGER"}, {"name": "NAZIV", "type": "VARCHAR(80)"}], "selectable": True}))
    page.click(".tab:has-text('Query 1')")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-obj:has-text('SEL_KUPCI')")
    page.dblclick(f"{A} .qd-obj:has-text('SEL_KUPCI')")
    page.wait_for_selector(f"{A} .qd-col[data-col='NAZIV']")
    page.locator(f"{A} .qd-col[data-col='NAZIV'] input").check()
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("FROM SEL_KUPCI(:MIN_ID) " in sql + " ", f"2. parameters with a default are left out of the call: {sql}")
    ok(page.locator(f"{A} .qd-targs").inner_text() == "(:MIN_ID)", "2. box header shows only the given arguments")
    page.dblclick(f"{A} .qd-table .qd-thead .qd-tname")
    page.wait_for_selector(".modal .qd-arg")
    ok(page.locator(".modal .qd-argdef").count() == 2 and page.locator(".modal .qd-argdef >> nth=0").is_checked(), "2. 'Use default' for parameters with a default")
    ok(page.locator(".modal .qd-arg >> nth=1").is_disabled() and "default: 'Ljubljana'" in page.locator(".modal .qd-arg >> nth=1").get_attribute("placeholder"),
       "2. the default value is shown")
    shot(page, "202_designer_defaults")
    page.locator(".modal .qd-argdef >> nth=1").uncheck()
    page.locator(".modal .qd-arg >> nth=2").fill("'2026-01-01'")
    page.click(".modal-foot button:has-text('OK')")
    page.wait_for_timeout(200)
    sql = " ".join(ta.input_value().split())
    ok("FROM SEL_KUPCI(:MIN_ID, 'Ljubljana', '2026-01-01')" in sql, f"2. a left-out parameter before a given one is written as its default: {sql}")
    # SQL → design: the missing (default) arguments stay left out
    page.click(f"{A} .seg button:has-text('SQL')")
    ta.fill("select s.ID from SEL_KUPCI(5) s")
    page.click(f"{A} .seg button:has-text('Design')")
    page.wait_for_selector(f"{A} .qd-targs")
    page.wait_for_timeout(300)
    ok(page.locator(f"{A} .qd-targs").inner_text() == "(5)", "2. SQL with fewer arguments opens in the design view")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.20 USPEŠNI")
