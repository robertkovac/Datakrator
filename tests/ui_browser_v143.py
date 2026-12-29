# Browser UI test v1.44 – an Excel workbook and a folder of CSV files as databases: the connection dialog (own types and
# icons), the navigator (sheets, Excel tables and files as tables), the SQL editor (a query over the sheets, read-only
# message for a change), a cross-database query of Excel + CSV + the demo SQLite database, the help (F1) pages.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import re
import shutil
import sys
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_filedb import make_workbook  # noqa: E402

errors = []
A = ".tab-page.active"
M = ".conn-dlg-m"
WORK = "/tmp/dbwtest/v143"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)
def field(page, label): return page.locator(f"{M} .cd-field:has(> .cd-l:text-is('{label}'))")


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/csv")
make_workbook(f"{WORK}/cenik.xlsx")
with open(f"{WORK}/csv/prodaja.csv", "w", encoding="cp1250") as f:
    f.write("Šifra;Kupec;Količina;Datum\nA1;1;4;3.1.2026\nA2;2;1,5;4.1.2026\nA1;2;2;5.1.2026\n")
with open(f"{WORK}/csv/mesta.tsv", "w", encoding="utf-8") as f:
    f.write("mesto\tregija\nCelje\tSavinjska\nLjubljana\tOsrednjeslovenska\n")


def run_sql(page, sql, rows=True):
    page.locator(f"{A} .sqled textarea").fill(sql)
    page.locator(f"{A} .sqled textarea").click()
    page.keyboard.press("Control+Enter")
    if rows:
        try:
            page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row", timeout=20000)
        except Exception:
            shot(page, "v143_fail")
            print("BOTTOM", page.locator(f"{A} .vs-bottom").inner_text()[-600:])
            raise
        return page.locator(f"{A} .vs-bottom .grid-rows").inner_text()
    page.wait_for_timeout(1500)
    page.locator(f"{A} .vs-bottom .rtab:has-text('Messages'), {A} .vs-bottom :text-is('Messages')").first.click()
    return page.locator(f"{A} .vs-bottom").inner_text()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    token = re.search(r'name="dbw-token" content="([^"]+)"', urllib.request.urlopen("http://localhost:8765/").read().decode()).group(1)

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    made = []
    try:
        page.goto("http://localhost:8765/")
        page.wait_for_selector("#tree")
        page.wait_for_timeout(500)
        # ---- 1. Excel workbook through the connection dialog
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+N")
        page.wait_for_selector(f"{M} .cd-type")
        ok(page.locator(f"{M} .cd-type[data-k='excel'] .dbico svg").count() == 1
           and page.locator(f"{M} .cd-type[data-k='csv'] .dbico svg").count() == 1, "1. Excel and CSV types with own drawn icons")
        page.click(f"{M} .cd-type[data-k='excel']")
        page.wait_for_selector(f"{M} .cd-field:has(> .cd-l:text-is('Workbook'))")
        field(page, "Workbook").locator("input").first.fill(f"{WORK}/cenik.xlsx")
        page.fill(f"{M} .cd-name", "V143 Cenik")
        shot(page, "v143_excel_dialog")
        page.click(f"{M} .modal-foot button:text-is('Save and connect')")
        page.wait_for_selector("#tree .trow:has-text('Tables')", timeout=15000)
        page.wait_for_timeout(300)
        if "Poročilo" not in page.locator("#tree").inner_text():
            page.locator("#tree .trow:has-text('Tables')").last.click()
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(600)
        tree = page.locator("#tree").inner_text()
        ok(all(n in tree for n in ("Cenik", "Poročilo", "Skupine")), "1. the navigator: sheets and the Excel table as tables")
        def conn_ids():
            r = api("connections", {})
            lst = r.get("connections", r) if isinstance(r, dict) else r
            return {c["name"]: c["id"] for c in lst}
        made += [v for k, v in conn_ids().items() if k.startswith("V143")]
        # ---- 2. SQL over the workbook
        page.locator("#tree .trow:has-text('V143 Cenik')").first.click()
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        txt = run_sql(page, 'SELECT c.Naziv, SUM(p."Količina") AS kol\nFROM Cenik c JOIN "Poročilo" p ON p."Šifra" = c."Šifra"\nGROUP BY 1 ORDER BY 1')
        ok("Artikel 1" in txt and "13" in txt and "Artikel 2" in txt, "2. a join of two sheets (the table under a title in B4)")
        shot(page, "v143_excel_sql")
        msg = run_sql(page, "UPDATE Cenik SET Cena = 1", rows=False)
        ok("read only" in msg.lower(), "2. a change is refused: the workbook is read-only")
        # ---- 3. a folder of CSV / TSV files
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+N")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type[data-k='csv']")
        page.wait_for_selector(f"{M} .cd-field:has(> .cd-l:text-is('Folder with the files'))")
        field(page, "Folder with the files").locator("input").first.fill(f"{WORK}/csv")
        page.fill(f"{M} .cd-name", "V143 CSV")
        page.click(f"{M} .modal-foot button:text-is('Save and connect')")
        page.wait_for_selector("#tree .trow:has-text('V143 CSV') ~ * .trow:has-text('Tables'), #tree .tnode:has-text('V143 CSV') .trow:has-text('Tables')", timeout=15000)
        if "prodaja" not in page.locator("#tree").inner_text():
            page.locator("#tree .trow:has-text('Tables')").last.click()
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(600)
        ok("mesta" in page.locator("#tree").inner_text(), "3. the navigator: every .csv / .tsv file is a table")
        # ---- 4. cross-database: Excel + CSV + the demo SQLite
        ids = conn_ids()
        made = [ids["V143 Cenik"], ids["V143 CSV"]]
        page.click("#tree")
        page.keyboard.press("Control+Alt+Shift+N")
        page.wait_for_selector(f"{M} .cd-type")
        page.click(f"{M} .cd-type:has(b:text-is('Cross-database'))")
        page.wait_for_selector(f"{M} .xdb-members")
        page.click(f"{M} .xdb-foot button")
        rows = page.locator(f"{M} .xdb-row")
        for i, name in enumerate(["V143 Cenik", "V143 CSV", "Demo SQLite"]):
            sel = rows.nth(i).locator("select")
            sel.select_option(label=[o for o in sel.locator("option").all_inner_texts() if o.startswith(name)][0])
        aliases = [rows.nth(i).locator("input").input_value() for i in range(3)]
        ok(aliases == ["xl", "csv", "sq"], f"4. aliases of Excel and CSV: {aliases}")
        page.fill(f"{M} .cd-name", "V143 Cross")
        page.click(f"{M} .modal-foot button:text-is('Save and connect')")
        page.wait_for_function("() => document.querySelector('#tree').innerText.includes('xl – V143 Cenik')", timeout=20000)
        made = [v for k, v in conn_ids().items() if k.startswith("V143")]
        n_tabs = page.locator(".tab-page").count()
        page.locator("#tree .trow:has-text('V143 Cross')").first.click()
        page.keyboard.press("Control+Alt+n")
        page.wait_for_function(f"() => document.querySelectorAll('.tab-page').length > {n_tabs}")
        page.wait_for_selector(f"{A} .sqled textarea")
        txt = run_sql(page, 'SELECT c.Naziv, k.naziv AS kupec, p."Količina" AS kol\nFROM csv.prodaja p\nJOIN xl.Cenik c ON c."Šifra" = p."Šifra"\n'
                            'JOIN sq.kupci k ON k.id = p.Kupec\nORDER BY p.Datum')
        ok("Artikel 1" in txt and "1.5" in txt.replace(",", ".") and "Artikel 2" in txt, "4. CSV + Excel + SQLite in one query")
        page.locator(f"{A} .vs-bottom .rtab:has-text('Messages'), {A} .vs-bottom :text-is('Messages')").first.click()
        ok("Read from the databases" in page.locator(f"{A} .vs-bottom").inner_text(), "4. Messages: what each file / database was asked")
        shot(page, "v143_cross")
        # ---- 5. F1 help: the guides of the new and the older parts
        page.evaluate("localStorage.setItem('dbw:helpLang', JSON.stringify('en'))")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("F1")
        page.wait_for_selector(".help-nav .help-tn.on")
        ok(page.locator(".help-tn.on").inner_text() == "Cross-database queries", "5. F1 in a cross-database query: its guide")
        nav = page.locator(".help-nav").inner_text()
        for t in ("Connections", "SQL editor", "Design view", "Grid", "Structure", "Tools", "Files as databases", "Cross-database"):
            ok(t in nav, f"5. help topic: {t}")
        page.click(".help-tn:has-text('Files as databases')")
        page.wait_for_function("() => (document.querySelector('.help-content')?.innerText || '').includes('Excel')")
        ok("CSV" in page.locator(".help-content").inner_text(), "5. the page on files as databases")
        page.select_option(".help-lang", "sl")
        page.wait_for_function("() => (document.querySelector('.help-content')?.innerText || '').includes('Excel') && (document.querySelector('.help-content')?.innerText || '').includes('mapa')")
        ok(True, "5. … also in Slovenian")
        shot(page, "v143_help")
        page.select_option(".help-lang", "en")
        page.click(".help-modal .modal-foot button:has-text('Close')")
        # F1 by context: the data of a table = the grid, its structure = structure, the navigator = connections
        page.wait_for_selector(".help-modal", state="detached")
        page.locator("#tree .trow:has-text('Demo SQLite')").first.click()
        page.keyboard.press("F1")
        page.wait_for_selector(".help-nav .help-tn.on")
        onv = page.locator(".help-tn.on").inner_text(); ok(onv == "Connections & navigator", f"5. F1 in the navigator: connections {onv!r}")
        page.click(".help-modal .modal-foot button:has-text('Close')")
    finally:
        for cid in made:
            try:
                api("connections/delete", {"id": cid})
            except Exception as e:  # noqa: BLE001
                print("cleanup:", e)
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
