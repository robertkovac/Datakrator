# Browser UI test v1.12 – query parameters: data type guessed from the column the parameter is compared with,
# every run kept as a set of values, choosing / naming / deleting sets (shared by all queries).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import json
from playwright.sync_api import sync_playwright
SETS = "/tmp/dbwtest/home/.datakrator/param_sets.json"
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
def menu(page, top, item):
    page.click(f"#menubar .mb-item[data-menu='{top}']")
    page.wait_for_selector(".ctx-menu .item")
    page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")
def vals(page): return [page.locator(".params-dlg .p-val").nth(i).input_value() for i in range(page.locator(".params-dlg .p-val").count())]
def types(page): return [page.locator(".params-dlg .p-type").nth(i).input_value() for i in range(page.locator(".params-dlg .p-type").count())]
def set_labels(page): return page.locator(".params-dlg .p-sets option").all_inner_texts()
def choose_set(page, text):
    v = page.evaluate("""(t) => [...document.querySelectorAll('.params-dlg .p-sets option')].find(o => o.textContent.includes(t))?.value""", text)
    page.select_option(".params-dlg .p-sets", v)
def open_dialog(page):
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(".params-dlg .p-val")
    page.wait_for_function("!document.querySelector('.params-dlg .p-sets option')?.textContent.includes('loading')")
def run(page, values):
    for i, v in enumerate(values):
        page.locator(".params-dlg .p-val").nth(i).fill(v)
    page.click(".params-dlg .modal-foot button:has-text('Run')")
    page.wait_for_timeout(700)
def col(page, c): return page.locator(f"{A} .vs-bottom .grid-rows .c[data-c='{c}']").all_inner_texts()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1500, "height": 920}, bypass_csp=True)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill("select * from kupci k where k.id >= :od_id and naziv like :ime and mesto = :mesto and :popust <= popust")
    # 1. types guessed
    open_dialog(page)
    ok(types(page) == ["int", "text", "text", "dec"], f"1. types guessed from the columns {types(page)}")
    hints = page.locator(".params-dlg .p-hint").all_inner_texts()
    ok("kupci.id" in hints[0] and "integer" in hints[0] and "kupci.popust" in hints[3], f"1. column and data type shown {hints}")
    ok(set_labels(page)[0].startswith("— no saved sets"), "2. no sets yet")
    shot(page, "120_param_types")
    run(page, ["2", "%", "Ljubljana", "0"])
    ok(set(col(page, 2)) == {"Ljubljana"}, "1. query ran")
    open_dialog(page)
    run(page, ["4", "%", "Kranj", "5"])
    ok(set(col(page, 2)) <= {"Kranj"}, "1. second run")
    # 2. sets: every run kept, choose one
    open_dialog(page)
    labels = set_labels(page)
    ok(len(labels) == 3 and "mesto=Kranj" in labels[1] and "mesto=Ljubljana" in labels[2], f"2. both runs kept as sets (newest first) {labels}")
    choose_set(page, "mesto=Ljubljana")
    ok(vals(page) == ["2", "%", "Ljubljana", "0"], f"2. chosen set fills the values {vals(page)}")
    page.click(".params-dlg button:has-text('Save as…')")
    page.wait_for_selector(".modal .field input")
    page.fill(".modal .field input", "Ljubljana od 2")
    page.keyboard.press("Enter")
    page.wait_for_function("[...document.querySelectorAll('.params-dlg .p-sets option')].some(o => o.textContent.includes('★ Ljubljana od 2'))")
    ok(page.locator(".params-dlg .p-sets").input_value() != "", "2. named set saved and selected")
    shot(page, "121_param_sets")
    page.click(".params-dlg .modal-foot button:has-text('Cancel')")
    data = json.load(open(SETS))
    ok(len(data) == 2 and any(s["name"] == "Ljubljana od 2" and s["values"]["MESTO"]["value"] == "Ljubljana" for s in data), f"2. sets stored on the server {data}")
    # same values again → only moved to the top
    open_dialog(page)
    choose_set(page, "mesto=Kranj")
    run(page, [])
    ok(len(json.load(open(SETS))) == 2, "2. the same values do not make a new set")
    # another query with only one of the parameters: sets offered too, named first among the complete ones
    menu(page, "Editors", "New query (SQL editor)")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.locator(f"{A} .sqled textarea >> nth=0").fill("select naziv, mesto from kupci where mesto = :MESTO")
    open_dialog(page)
    labels = set_labels(page)
    ok(len(labels) == 3 and labels[1].startswith("★ Ljubljana od 2") and labels[1].lower().index("mesto=") < labels[1].lower().index("od_id="),
       f"2. sets with this parameter offered in another query {labels}")
    choose_set(page, "★ Ljubljana od 2")
    ok(vals(page) == ["Ljubljana"], "2. value taken from the named set")
    page.click(".params-dlg button:has-text('Delete')")
    page.wait_for_function("document.querySelectorAll('.params-dlg .p-sets option').length === 2")
    ok(not any("★" in x for x in set_labels(page)), "2. set deleted")
    run(page, [])
    ok(set(col(page, 1)) == {"Ljubljana"}, "2. query ran with the value of the set")
    ok(len(json.load(open(SETS))) == 2, "2. one-parameter run kept as its own set (the named one was deleted)")
    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.12 USPEŠNI")
