# Browser UI test v1.28 – SQL editor: changing the alias of a table changes the references "alias.column" of the
# statement too (when the alias edit is finished: caret leaves the alias, Run, focus elsewhere).
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
from playwright.sync_api import sync_playwright
errors = []
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
TA = f"{A} .sqled textarea >> nth=0"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1400, "height": 850})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(TA)
    def text(): return ta.input_value()
    def set_text(s):
        ta.fill(s)
        page.wait_for_timeout(50)
    def caret_after(s, nth=0):
        v = text()
        i = -1
        for _ in range(nth + 1):
            i = v.index(s, i + 1)
        pos = i + len(s)
        ta.evaluate(f"(t) => {{ t.focus(); t.setSelectionRange({pos}, {pos}); }}")
    def select(s, nth=0):
        v = text()
        i = -1
        for _ in range(nth + 1):
            i = v.index(s, i + 1)
        ta.evaluate(f"(t) => {{ t.focus(); t.setSelectionRange({i}, {i + len(s)}); }}")
    status = lambda: page.locator("#status-msg").inner_text()

    # ---- 1. type a letter at the end of the alias, leave it with End
    set_text("select k.naziv, k.cena from artikli k where k.id > 1 order by k.naziv")
    caret_after("artikli k")
    page.keyboard.type("u")
    ok(text().startswith("select k.naziv"), "1. while typing the alias the references stay")
    page.keyboard.press("End")
    page.wait_for_timeout(100)
    ok(text() == "select ku.naziv, ku.cena from artikli ku where ku.id > 1 order by ku.naziv", f"1. references renamed: {text()}")
    ok("k → ku: 4 references" in status(), f"1. status: {status()}")

    # ---- 2. undo
    page.keyboard.press("Control+z")
    page.wait_for_timeout(100)
    ok(text() == "select k.naziv, k.cena from artikli ku where k.id > 1 order by k.naziv", f"2. Ctrl+Z undoes the renaming in one step: {text()}")
    page.keyboard.press("Control+y")
    page.wait_for_timeout(100)
    if text() != "select ku.naziv, ku.cena from artikli ku where ku.id > 1 order by ku.naziv":
        page.keyboard.press("Control+Shift+z")
        page.wait_for_timeout(100)
    ok(text() == "select ku.naziv, ku.cena from artikli ku where ku.id > 1 order by ku.naziv", "2. redo")

    # ---- 3. select the alias, type a new one, run at once with Ctrl+Enter
    select("ku", 2)          # the alias after "artikli"
    page.keyboard.type("a")
    page.keyboard.press("Control+Enter")
    page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
    ok(text() == "select a.naziv, a.cena from artikli a where a.id > 1 order by a.naziv", f"3. renamed before running: {text()}")
    ok(page.locator(f"{A} .vs-bottom .grid-rows .row").count() > 0 and not page.locator(f"{A} .vs-bottom .errbox, {A} .vs-bottom .res-error").count(),
       "3. the query runs without errors")

    # ---- 4. delete the alias completely, type a new one, click elsewhere with the mouse
    caret_after("artikli a")
    page.keyboard.press("Backspace")
    page.keyboard.type("art")
    page.mouse.click(*[v + 5 for v in list(ta.bounding_box().values())[:2]])
    page.wait_for_timeout(150)
    ok(text() == "select art.naziv, art.cena from artikli art where art.id > 1 order by art.naziv", f"4. delete and retype: {text()}")

    # ---- 5. a new alias for a table without one; typing "where" after a table does not rename
    set_text("select artikli.naziv from artikli")
    caret_after("from artikli")
    page.keyboard.type(" where artikli.id = 1")
    page.wait_for_timeout(100)
    ok(text() == "select artikli.naziv from artikli where artikli.id = 1", f"5. typing WHERE after the table changes nothing: {text()}")
    caret_after("from artikli")
    page.keyboard.type(" x")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("End")
    page.wait_for_timeout(100)
    ok(text() == "select x.naziv from artikli x where x.id = 1", f"5. new alias: table name references become the alias: {text()}")
    # removing the alias again
    caret_after("artikli x")
    page.keyboard.press("Backspace")
    page.keyboard.press("Backspace")
    page.keyboard.press("End")
    page.wait_for_timeout(100)
    ok(text() == "select artikli.naziv from artikli where artikli.id = 1", f"5. alias removed: back to the table name: {text()}")

    # ---- 6. the Run button right after typing
    set_text("select n.id, k.naziv from narocila n join kupci k on k.id = n.kupec_id")
    caret_after("kupci k")
    page.keyboard.type("upec")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_timeout(800)
    ok(text() == "select n.id, kupec.naziv from narocila n join kupci kupec on kupec.id = n.kupec_id", f"6. Run button: renamed first: {text()}")

    # ---- 7. conflict: the new alias is already used
    caret_after("kupci kupec")
    for _ in range(5):
        page.keyboard.press("Backspace")
    page.keyboard.type("n")
    page.keyboard.press("End")
    page.wait_for_timeout(100)
    ok("kupec.naziv" in text() and "already used" in status(), f"7. not renamed when the alias is already used: {status()}")

    # ---- 8. only the statement with the alias
    set_text("select k.naziv from kupci k;\nselect k.naziv from kupci k")
    caret_after("kupci k")
    page.keyboard.type("1")
    page.keyboard.press("Control+End")
    page.wait_for_timeout(100)
    ok(text() == "select k1.naziv from kupci k1;\nselect k.naziv from kupci k", f"8. other statements unchanged: {text()!r}")

    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.28 USPEŠNI")
