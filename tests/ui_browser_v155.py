# Browser UI test v1.55 – the export to a file on disk: CSV rows appended to a file with other columns – said before
# anything is written; compressed as .zip or .gz; Settings ▸ General ▸ Export: how many recent folders are kept.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import gzip
import os
import shutil
import zipfile

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v155"
OUT = f"{WORK}/out"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
for d in (OUT, f"{WORK}/a", f"{WORK}/b", f"{WORK}/c"):
    os.makedirs(d)
with open(f"{OUT}/drugo.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\r\nA1;1,50\r\n")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    page.wait_for_timeout(600)

    def open_export(fmt="Delimited text"):
        page.click(f"{A} .grid-toolbar button[title^='Export data']")
        page.wait_for_selector(f"{D} .ex-stepper")
        page.click(f"{D} .ex-step[data-i='0']")
        page.click(f"{D} .ex-fmt:has(b:text-is('{fmt}'))")
        page.click(f"{D} .ex-step[data-i='2']")
        page.wait_for_selector(f"{D} .ex-dest")

    def name(n):
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('File name')) input").fill(n)
        page.wait_for_timeout(500)

    def export_now(expect=None):
        page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        if expect:
            page.wait_for_selector(f".toast:has-text('{expect}')", timeout=20000)
            page.wait_for_selector(D, state="detached")
    try:
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        # ---- 1. appending to a CSV file with other columns: said before anything is written
        open_export()
        page.select_option(f"{D} .ex-dest", "disk")
        page.fill(f"{D} .ex-folder", OUT)
        page.select_option(f"{D} .ex-append", "append")
        name("drugo.csv")
        page.wait_for_selector(f"{D} .ex-filecols:has-text('Its columns: sifra;cena')", timeout=10000)
        ok(True, "1. the card shows the columns of the file")
        export_now()
        page.wait_for_selector(".modal:has-text('The columns are not the same')", timeout=15000)
        msg = page.inner_text(".modal:has-text('The columns are not the same') .confirm-text")
        ok("The file has: sifra;cena" in msg and "The export has: id;naziv" in msg, f"1. the question says both: {msg.splitlines()[:2]}")
        page.wait_for_timeout(500)
        shot(page, "v155_columns_differ")
        page.click(".modal:has-text('The columns are not the same') button:has-text('Cancel')")
        page.wait_for_timeout(500)
        ok(open(f"{OUT}/drugo.csv", "rb").read() == b"sifra;cena\r\nA1;1,50\r\n", "1. Cancel: nothing written")
        # the same columns: appended without a question
        name("vsi.csv")
        page.select_option(f"{D} .ex-append", "replace")
        export_now("Exported 60 rows to")
        open_export()
        name("vsi.csv")
        page.select_option(f"{D} .ex-append", "append")
        export_now("Appended 60 rows at the end of")
        ok(page.locator(".modal:has-text('The columns are not the same')").count() == 0 and
           len(open(f"{OUT}/vsi.csv", encoding="utf-8-sig").read().splitlines()) == 121, "1. the same columns: appended, no question")
        # ---- 2. compressed: .zip and .gz
        open_export()
        page.select_option(f"{D} .ex-append", "replace")
        ok(page.locator(f"{D} .ex-compress").count() == 1, "2. Compress is offered when the file is replaced or new")
        page.select_option(f"{D} .ex-compress", "zip")
        name("kupci.csv")
        ok("saved as kupci.csv.zip" in page.inner_text(f"{D} .ex-options"), "2. it says the name: kupci.csv.zip")
        shot(page, "v155_compress")
        export_now("Exported 60 rows to")
        with zipfile.ZipFile(f"{OUT}/kupci.csv.zip") as z:
            names = z.namelist()
            text = z.read("kupci.csv").decode("utf-8-sig")
        ok(names == ["kupci.csv"] and len(text.splitlines()) == 61, f"2. a ZIP with kupci.csv inside ({names}, {len(text.splitlines())} lines)")
        open_export()
        page.select_option(f"{D} .ex-compress", "gz")
        name("kupci.csv")
        export_now("Exported 60 rows to")
        text = gzip.decompress(open(f"{OUT}/kupci.csv.gz", "rb").read()).decode("utf-8-sig")
        ok(len(text.splitlines()) == 61 and "Podjetje 1 d.o.o." in text, "2. a .gz that unpacks to the CSV")
        open_export()
        page.select_option(f"{D} .ex-append", "append")
        ok(page.locator(f"{D} .ex-compress").count() == 0, "2. appending: no compression offered")
        page.select_option(f"{D} .ex-append", "replace")
        page.select_option(f"{D} .ex-compress", "")
        page.keyboard.press("Escape")
        page.wait_for_selector(D, state="detached")
        # ---- 3. Settings ▸ General ▸ Export: how many recent folders
        page.click("#menubar .mb-item[data-menu='File']")
        page.click(".ctx-menu .item:has(.lbl:text-is('Settings…'))")
        page.wait_for_selector(".settings-dlg .set-recent")
        ok(page.input_value(".settings-dlg .set-recent") == "5", "3. the default: 5 recent folders")
        page.fill(".settings-dlg .set-recent", "2")
        page.press(".settings-dlg .set-recent", "Tab")
        shot(page, "v155_settings_recent")
        page.click(".settings-dlg .modal-foot button.primary")
        page.wait_for_selector(".settings-dlg", state="detached")
        for d in ("a", "b", "c"):
            open_export()
            page.fill(f"{D} .ex-folder", f"{WORK}/{d}")
            name("k.csv")
            export_now("Exported 60 rows to")
        open_export()
        chips = page.evaluate("[...document.querySelectorAll('.export-dlg .ex-recentf')].map((c) => c.title)")
        ok(chips == [f"{WORK}/c", f"{WORK}/b"], f"3. only 2 kept, the last first: {chips}")
        page.keyboard.press("Escape")
    finally:
        pass
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
