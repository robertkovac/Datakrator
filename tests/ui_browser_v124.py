# Browser UI test v1.24 / v1.26 – export of grid data (wizard: Format · Rows & columns · Options · Preview & export): SQL (INSERT / UPDATE / INSERT OR UPDATE), Excel, delimited text,
# fixed width, XML, JSON, HTML, Markdown; all rows / range / selected cells; column choice and order; clipboard and
# SQL editor; fetching the remaining rows of a large result before the export.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home) and the demo SQLite DB at /tmp/dbwtest/demo.db.
import io
import json
import shutil
import sqlite3
import xml.etree.ElementTree as ET
import openpyxl
from playwright.sync_api import sync_playwright
errors = []
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(c, msg):
    assert c, msg
    print("OK", msg)
A = ".tab-page.active"
D = ".export-dlg"
def step(page, i):
    page.click(f"{D} .ex-step[data-i='{i}']")
    page.wait_for_timeout(150)
def fmt(page, label):
    step(page, 0)
    page.click(f"{D} .ex-fmt:has(b:text-is('{label}'))")
def opt(page, label):
    if not page.locator(f"{D} .ex-page:not([hidden]) .ex-options").count():
        step(page, 2)
    return page.locator(f"{D} .ex-options label.field:has(> span:text-is('{label}'))").locator("select, input").first
def preview(page):
    step(page, 3)
    page.wait_for_timeout(250)
    return page.locator(f"{D} .export-preview").inner_text()
def col_row(page, name):
    if not page.locator(f"{D} .ex-page:not([hidden]) .export-cols").count():
        step(page, 1)
    return page.locator(f"{D} .export-col:has(.nm:text-is('{name}'))")
def checked_cols(page):
    if not page.locator(f"{D} .ex-page:not([hidden]) .export-cols").count():
        step(page, 1)
    return [r.locator(".nm").inner_text().strip() for r in page.locator(f"{D} .export-col:not(.head)").all() if r.locator("input[type=checkbox]").first.is_checked()]
def export(page):
    with page.expect_download() as dl:
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
    d = dl.value
    page.wait_for_timeout(200)
    return d.suggested_filename, open(d.path(), "rb").read()
def open_export(page):
    page.click(f"{A} .grid-toolbar button[title^='Export data']")
    page.wait_for_selector(f"{D} .ex-stepper")
    page.wait_for_timeout(150)

# a table with default values (for the column list)
_db = sqlite3.connect("/tmp/dbwtest/demo.db")
_db.execute("create table if not exists t_def (id integer primary key, status varchar(10) default 'new', n integer default 0, opomba text)")
_db.execute("insert into t_def (opomba) values ('a'), ('b')")
_db.commit()
_db.close()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1500, "height": 900}, accept_downloads=True)
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="http://localhost:8765")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has-text('artikli')")
    page.wait_for_selector(f"{A} .grid-rows .row")

    # ---- 1. dialog, defaults
    open_export(page)
    ok(page.locator(f"{D} .ex-step").count() == 4 and page.locator(f"{D} .ex-step.on[data-i='0']").count() == 1, "1. wizard with 4 steps, starts with the format")
    ok(page.locator(f"{D} .ex-fmt").count() == 8 and page.locator(f"{D} .ex-fmt .fmt-ico svg").count() == 8, "1. eight formats, each with an icon")
    ok(page.locator(f"{D} .ex-fmt.on b").inner_text() == "Excel workbook", "1. Excel is the first default")
    shot(page, "v126_export_step1")
    step(page, 1)
    ok(page.locator(f"{D} input[name=export-scope][value=all]").is_checked(), "1. all rows when nothing is selected")
    ok(checked_cols(page) == ["id", "sifra", "naziv", "cena", "zaloga", "skupina", "vrednost"], f"1. all visible columns {checked_cols(page)}")
    ok(col_row(page, "id").locator(".ex-badge.pk").count() == 1, "1. primary key marked")
    ok(col_row(page, "vrednost").locator(".ex-badge.gen").count() == 1 and "cena*zaloga" in col_row(page, "vrednost").locator(".ex-badge.gen").get_attribute("title"),
       "1. column computed by the database marked (with its expression)")
    ok("120 rows · 7 columns" in page.locator(f"{D} .ex-step[data-i='1'] small").inner_text(), "1. stepper shows rows and columns")
    shot(page, "v126_export_step2")
    pv = preview(page)
    ok(page.locator(f"{D} .export-xlsx-prev tr").count() == 13, "1. Excel preview table")
    ok("120 rows · 7 columns" in page.locator(f"{D} .ex-summary").inner_text(), "1. summary of the export")
    ok(not page.locator(f"{D} .modal-foot button:text-is('Copy to clipboard')").is_visible()
       and not page.locator(f"{D} .modal-foot button:text-is('Open in SQL editor')").is_visible(), "1. Excel: no clipboard / SQL editor")
    shot(page, "v126_export_step4")

    # ---- 2. Excel file
    name, data = export(page)
    ok(name == "artikli.xlsx", f"2. file name {name}")
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    rows = list(ws.iter_rows(values_only=True))
    db = sqlite3.connect("/tmp/dbwtest/demo.db")
    first = db.execute("select id, sifra, naziv, cena, zaloga, skupina from artikli order by id limit 1").fetchone()
    ok(len(rows) == 121 and rows[0] == ("id", "sifra", "naziv", "cena", "zaloga", "skupina", "vrednost"), f"2. Excel: header + 120 rows ({len(rows)})")
    ok(rows[1][:6] == first and isinstance(rows[1][3], (int, float)), f"2. Excel values are real numbers {rows[1]} / {first}")
    ok(abs(rows[1][6] - first[3] * first[4]) < 1e-6, f"2. computed column exported with its value {rows[1][6]}")
    ok(ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:G121", "2. frozen header and AutoFilter")
    ok(page.locator(D).count() == 0, "2. dialog closed after the export")

    # ---- 3. SQL: INSERT for a range, column choice and order
    open_export(page)
    fmt(page, "SQL script")
    ok(opt(page, "Table").input_value() == "artikli" and opt(page, "SQL dialect").input_value() == "sqlite", "3. target table and dialect of the connection")
    step(page, 1)
    page.check(f"{D} input[name=export-scope][value=range]")
    page.locator(f"{D} .export-range input >> nth=0").fill("5")
    page.locator(f"{D} .export-range input >> nth=1").fill("7")
    ok(not col_row(page, "vrednost").locator("input[type=checkbox]").is_checked() and "computed by the database" in page.locator(f"{D} .ex-cols-note").inner_text(),
       "3. SQL: the column computed by the database is left out")
    col_row(page, "zaloga").locator("input[type=checkbox]").uncheck()
    col_row(page, "naziv").locator("button[title='Move up']").click()
    col_row(page, "naziv").locator("button[title='Move up']").click()
    shot(page, "v126_export_cols_sql")
    ok(checked_cols(page) == ["naziv", "id", "sifra", "cena", "skupina"], f"3. order and choice of columns {checked_cols(page)}")
    pv = preview(page)
    ok(pv.count("INSERT INTO artikli (naziv, id, sifra, cena, skupina) VALUES (") == 3, "3. three INSERT statements in the preview")
    opt(page, "Rows per INSERT").fill("10")
    pv = preview(page)
    ok(pv.count("INSERT INTO") == 1 and pv.count("\n  (") == 3, "3. one multi-row INSERT")
    shot(page, "v124_export_sql")
    name, data = export(page)
    ok(name == "artikli.sql", f"3. file name {name}")
    ids = [r[0] for r in db.execute("select id from artikli order by id").fetchall()][4:7]
    copy = sqlite3.connect(":memory:")
    copy.execute("create table artikli (id integer primary key, sifra, naziv, cena, zaloga, skupina)")
    copy.executescript(data.decode("utf-8-sig"))
    ok([r[0] for r in copy.execute("select id from artikli order by id")] == ids, f"3. the script inserts rows 5–7 (ids {ids})")

    # ---- 4. INSERT OR UPDATE and UPDATE need a key
    open_export(page)
    ok(page.locator(f"{D} .ex-fmt.on b").inner_text() == "SQL script", "4. the last format is remembered")
    step(page, 3)
    ok(page.locator(f"{D} .modal-foot button:text-is('Open in SQL editor')").is_visible(), "4. SQL: Open in SQL editor offered")
    opt(page, "Statements").select_option("upsert")
    ok(col_row(page, "id").locator(".c input[type=checkbox]").is_checked(), "4. primary key marked as the key")
    ok("ON CONFLICT (id) DO UPDATE SET" in preview(page), "4. upsert for SQLite")
    opt(page, "SQL dialect").select_option("firebird")
    ok('UPDATE OR INSERT INTO "artikli"' in preview(page) and 'MATCHING ("id");' in preview(page), "4. Firebird: UPDATE OR INSERT … MATCHING")
    opt(page, "SQL dialect").select_option("mssql")
    ok("MERGE INTO artikli AS t" in preview(page), "4. MS SQL: MERGE")
    col_row(page, "id").locator(".c input[type=checkbox]").uncheck()
    page.wait_for_timeout(200)
    ok(page.locator(f"{D} .export-problem").is_visible() and page.locator(f"{D} .modal-foot button:text-is('⇩ Export')").is_disabled(), "4. without a key the export is not possible")
    ok(page.locator(f"{D} .ex-step.bad[data-i='1']").count() == 1, "4. the step with the problem is marked")
    col_row(page, "id").locator(".c input[type=checkbox]").check()
    opt(page, "Statements").select_option("update")
    opt(page, "SQL dialect").select_option("sqlite")
    ok("UPDATE artikli SET sifra = " in preview(page) and "WHERE id = " in preview(page), "4. UPDATE … WHERE id")
    # open in the SQL editor
    step(page, 3)
    page.click(f"{D} .modal-foot button:text-is('Open in SQL editor')")
    page.wait_for_selector(f"{A} .sqled textarea")
    page.wait_for_timeout(300)
    script = page.locator(f"{A} .sqled textarea >> nth=0").input_value()
    ok(script.count("UPDATE artikli SET") == 120, "4. script opened in a new SQL editor")
    page.click(".tab:has(.lbl:text-is('artikli'))")
    page.wait_for_timeout(200)

    # ---- 5. delimited text in Windows-1250, JSON, XML, fixed width, HTML, Markdown
    open_export(page)
    ok("vrednost" not in checked_cols(page), "5. dialog opened with SQL: computed column left out")
    fmt(page, "Delimited text")
    ok("vrednost" in checked_cols(page), "5. other format: the computed column is back")
    opt(page, "Encoding").select_option("cp1250")
    opt(page, "Delimiter").select_option("tab")
    name, data = export(page)
    text = data.decode("cp1250")
    lines = text.split("\r\n")
    ok(name == "artikli.csv" and lines[0] == "id\tsifra\tnaziv\tcena\tzaloga\tskupina\tvrednost" and len([l for l in lines if l]) == 121, f"5. tab-delimited text, {len(lines)} lines")
    open_export(page)
    fmt(page, "JSON")
    name, data = export(page)
    js = json.loads(data)
    ok(len(js) == 120 and {k: js[0][k] for k in list(js[0])[:6]} == dict(zip(["id", "sifra", "naziv", "cena", "zaloga", "skupina"], first)), f"5. JSON array of objects {js[0]}")
    open_export(page)
    fmt(page, "Fixed-width text")
    lines = preview(page).split("\n")
    ok(len(set(len(l) for l in lines[:2])) == 1 and lines[1].startswith("--"), "5. fixed width: header and dashes")
    fmt(page, "Markdown table")
    ok(preview(page).startswith("| id | sifra | naziv | cena | zaloga | skupina | vrednost |\n| ---: |"), "5. Markdown table")
    fmt(page, "HTML table")
    ok("<table>" in preview(page), "5. HTML table")
    # clipboard
    fmt(page, "Delimited text")
    step(page, 3)
    page.click(f"{D} .modal-foot button:text-is('Copy to clipboard')")
    page.wait_for_timeout(400)
    clip = page.evaluate("navigator.clipboard.readText()")
    ok(clip.startswith("id\tsifra") and clip.count("\r\n") == 121, "5. copied to the clipboard")

    # ---- 6. selected cells → XML
    names = page.locator(f"{A} .hrow.names .hc .nm").all_inner_texts()
    names = [n.replace("↗", "").strip() for n in names]
    page.locator(f"{A} .grid-rows .c[data-r='1'][data-c='{names.index('naziv')}']").click()
    page.locator(f"{A} .grid-rows .c[data-r='3'][data-c='{names.index('cena')}']").click(modifiers=["Shift"])
    page.locator(f"{A} .grid-rows .c[data-r='2'][data-c='{names.index('naziv')}']").click(button="right")
    page.click(".ctx-menu .item:has(.lbl:text-is('Export the selection…'))")
    page.wait_for_selector(f"{D} .ex-step.on[data-i='1']")
    ok(page.locator(f"{D} input[name=export-scope][value=selection]").is_checked(), "6. scope: selected cells – opens on step 2")
    ok(checked_cols(page) == ["naziv", "cena"], f"6. only the selected columns {checked_cols(page)}")
    fmt(page, "XML")
    shot(page, "v124_export_selection_xml")
    name, data = export(page)
    root = ET.fromstring(data)
    exp = db.execute("select naziv, cena from artikli order by id limit 3 offset 1").fetchall()
    got = [(r.find("naziv").text, float(r.find("cena").text)) for r in root]
    ok(root.tag == "artikli" and got == [(a, float(c)) for a, c in exp], f"6. XML with the 3 selected rows {got}")

    # ---- 7. query result: table name from the SQL, the rest of a large result is fetched first
    page.keyboard.press("Control+Alt+n")
    page.wait_for_selector(f"{A} .sqled textarea")
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill("create table t_exp as with recursive c(x) as (select 1 union all select x + 1 from c where x < 12000) select x as id, 'vrstica ' || x as naziv from c")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_timeout(800)
    ta.fill("select * from t_exp order by id")
    page.click(f"{A} button:has-text('Run')")
    page.wait_for_selector(f"{A} .vs-bottom .grid-rows .row")
    page.click(f"{A} .vs-bottom .grid-toolbar button[title^='Export data']")
    page.wait_for_selector(f"{D} .ex-stepper")
    step(page, 1)
    ok("rest are fetched from the server" in page.locator(f"{D} .export-scope-info").inner_text(), "7. note that the rest is fetched")
    fmt(page, "SQL script")
    ok(opt(page, "Table").input_value() == "t_exp", "7. target table taken from the query")
    fmt(page, "Delimited text")
    opt(page, "Encoding").select_option("utf8")
    ok(opt(page, "Delimiter").input_value() == "tab", "7. options of the format are remembered")
    opt(page, "Delimiter").select_option(";")
    name, data = export(page)
    lines = [l for l in data.decode("utf-8").split("\r\n") if l]
    ok(len(lines) == 12001 and lines[-1] == "12000;vrstica 12000", f"7. all 12.000 rows exported ({len(lines) - 1})")
    ok(name == "t_exp.csv", f"7. file name {name}")

    # ---- 8. default values in the column list
    page.click("#tree .trow:has(.tlabel:text-is('Demo SQLite'))", button="right")
    page.click(".ctx-menu .item:has(.lbl:text-is('Refresh'))")
    page.wait_for_timeout(800)
    page.dblclick("#tree .trow:has-text('t_def')")
    page.wait_for_selector(f"{A} .grid-rows .row")
    open_export(page)
    step(page, 1)
    ok(col_row(page, "status").locator(".dflt code").inner_text() == "'new'" and col_row(page, "n").locator(".dflt code").inner_text() == "0"
       and col_row(page, "opomba").locator(".dflt code").count() == 0, "8. default values shown")
    page.click(f"{D} .modal-foot button:text-is('Cancel')")

    ok(not errors, f"no page errors {errors}")
    b.close()
print("VSI TESTI v1.24 USPEŠNI")
