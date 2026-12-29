# Browser UI test v1.54 – the export to a file on disk: the notice opens the folder or the file; the date and time in
# the name; the recent folders (in the card and in the folder picker); CSV rows appended at the end of a file; the
# quick export (Ctrl+Alt+Shift+E) of the results of a query, also from the SQL editor; a tab moved from one window of
# single tabs into another one.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home, DBW_OPEN_COMMAND=/tmp/dbw_open.sh).
import datetime
import os
import re
import shutil

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
R = ".tab-page.active .vs-bottom .subpage.active"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v154"
OUT = f"{WORK}/out"
OPENED = "/tmp/dbw_opened.txt"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(OUT)
os.makedirs(f"{WORK}/other")
if os.path.exists(OPENED):
    os.unlink(OPENED)


def tabs(pg):
    return pg.evaluate("[...document.querySelectorAll('#tabbar .tab .lbl')].map((x) => x.innerText.replace(' •', ''))")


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

    def export_now():
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")

    def move(pg):
        pg.locator(".tab.active").click(button="right")
        pg.wait_for_selector(".ctx-menu")
        with ctx.expect_page() as info:
            pg.click(".ctx-menu .lbl:text-is('Open in a new window')")
        s = info.value
        s.on("pageerror", lambda e: errors.append(f"solo pageerror: {e}"))
        return s
    try:
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        # ---- 1. quick export before a folder is chosen: the dialog, on the options, says what to do
        page.keyboard.press("Control+Alt+n")
        page.wait_for_selector(f"{A} .sqled textarea")
        page.locator(f"{A} .sqled textarea").fill("SELECT id, naziv, mesto FROM kupci ORDER BY id")
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(f"{R} .grid-rows .row", timeout=20000)
        page.locator(f"{A} .sqled textarea").click()
        page.keyboard.press("Control+Alt+Shift+E")
        page.wait_for_selector(f"{D} .ex-dest", timeout=10000)
        page.wait_for_selector(".toast:has-text('Quick export saves the file to a folder')")
        ok(True, "1. quick export without a folder: the dialog opens on the options and says what to do")
        page.keyboard.press("Escape")
        page.wait_for_selector(D, state="detached")
        # ---- 2. a table: to a folder, with the date and time in the name; the notice opens the folder and the file
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        open_export()
        page.select_option(f"{D} .ex-dest", "disk")
        page.fill(f"{D} .ex-folder", f"{WORK}/other")             # (a folder used before …)
        page.wait_for_timeout(300)
        export_now()
        page.wait_for_selector(".toast:has-text('Exported 60 rows to')", timeout=20000)
        page.wait_for_selector(D, state="detached")
        open_export()
        page.fill(f"{D} .ex-folder", OUT)                          # (… and the one now)
        page.check(f"{D} .ex-stamp input")
        page.wait_for_selector(f"{D} .ex-stampname")
        ok(re.search(r"kupci_\d{4}-\d\d-\d\d_\d{4}\.csv", page.inner_text(f"{D} .ex-stampname")), f"2. the name with the date and time: {page.inner_text(f'{D} .ex-stampname')!r}")
        shot(page, "v154_export_options")
        export_now()
        page.wait_for_selector(f".toast:has(.toast-acts):has-text('{OUT}/kupci_')", timeout=20000)
        files = os.listdir(OUT)
        today = datetime.date.today().isoformat()
        ok(len(files) == 1 and files[0].startswith(f"kupci_{today}_"), f"2. saved with the date and time: {files}")
        shot(page, "v154_notice_open")
        page.click(f".toast:has-text('{OUT}/kupci_') .toast-acts button:has-text('Open the folder')")
        page.wait_for_timeout(800)
        ok(open(OPENED).read().strip().splitlines()[-1] == OUT, "2. 'Open the folder' opens the folder")
        page.wait_for_selector(D, state="detached")
        # ---- 3. the recent folders: in the card and in the folder picker
        open_export()
        chips = page.evaluate("[...document.querySelectorAll('.export-dlg .ex-recentf')].map((c) => c.title)")
        ok(chips[:2] == [OUT, f"{WORK}/other"], f"3. recent folders in the card, the last one first: {chips}")
        page.click(f"{D} .ex-recentf[title='{WORK}/other']")
        ok(page.input_value(f"{D} .ex-folder") == f"{WORK}/other", "3. a click sets the folder")
        page.click(f"{D} .ex-bookrow button:has-text('Browse…')")
        page.wait_for_selector(".file-dlg .fd-recdir", timeout=10000)
        dirs = page.evaluate("[...document.querySelectorAll('.file-dlg .fd-recdir')].map((d) => d.title)")
        ok(OUT in dirs and f"{WORK}/other" in dirs, f"3. and in the folder picker: {dirs}")
        page.locator(f".file-dlg .fd-recdir[title='{OUT}']").dblclick()
        page.wait_for_selector(".file-dlg", state="detached")
        ok(page.input_value(f"{D} .ex-folder") == OUT, "3. a double click there chooses it")
        # ---- 4. CSV: rows appended at the end of a file that is there
        page.uncheck(f"{D} .ex-stamp input")
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('File name')) input").fill("vsi.csv")
        page.wait_for_timeout(300)
        export_now()
        page.wait_for_selector(".toast:has-text('Exported 60 rows to')", timeout=20000)
        page.wait_for_selector(D, state="detached")
        first = open(f"{OUT}/vsi.csv", encoding="utf-8-sig").read()
        open_export()
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('File name')) input").fill("vsi.csv")
        page.select_option(f"{D} .ex-append", "append")
        page.wait_for_selector(f"{D} .ex-diskinfo:has-text('the rows are added at its end')", timeout=10000)
        ok(page.locator(f"{D} .ex-stamp").count() == 0, "4. appending: no date and time in the name")
        export_now()
        page.wait_for_selector(".toast:has-text('Appended 60 rows at the end of')", timeout=20000)
        both = open(f"{OUT}/vsi.csv", encoding="utf-8-sig").read()
        head = first.splitlines()[0]
        ok(both.count(head) == 1 and len(both.splitlines()) == 2 * len(first.splitlines()) - 1,
           f"4. appended: the column names once, {len(both.splitlines())} lines (was {len(first.splitlines())})")
        ok("\ufeff" not in both[1:], "4. no second BOM in the middle")
        page.wait_for_selector(D, state="detached")
        open_export()
        page.select_option(f"{D} .ex-append", "replace")
        page.check(f"{D} .ex-stamp input")
        page.keyboard.press("Escape")
        page.wait_for_selector(D, state="detached")
        # ---- 5. quick export of the results of a query, from the SQL editor
        page.locator(".tab:has-text('Query 1')").click()
        page.locator(f"{A} .sqled textarea").click()
        n_before = len(os.listdir(OUT))
        page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")
        page.keyboard.press("Control+Alt+Shift+E")
        for _ in range(60):
            if len(os.listdir(OUT)) > n_before:
                break
            page.wait_for_timeout(250)
        page.wait_for_selector(".toast:has-text('Exported 60 rows to')", timeout=10000)
        ok(page.locator(f"{D}").count() == 0 or not page.locator(D).is_visible(), "5. quick export: no dialog")
        new = sorted(set(os.listdir(OUT)) - set(files) - {"vsi.csv"})
        ok(len(os.listdir(OUT)) == n_before + 1 and new and new[-1].endswith(".csv"), f"5. saved to the folder, as CSV with the date and time: {new}")
        page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")
        page.locator(f"{R} .grid-rows .c[data-r='0'][data-c='0']").click()
        page.keyboard.press("Control+Alt+Shift+E")              # (from the grid too – a minute later or not: replace is asked)
        page.wait_for_selector(".toast:has-text('Exported 60 rows to')", timeout=20000)
        ok(page.locator(".modal:has-text('Replace the file?')").count() == 0 and len(os.listdir(OUT)) == n_before + 2,
           f"5. Ctrl+Alt+Shift+E in the grid too – the same minute: with the seconds, nothing replaced ({sorted(os.listdir(OUT))})")
        page.wait_for_function("() => !document.querySelector('.export-dlg')", timeout=10000)
        # ---- 6. from one window of single tabs into another one
        page.locator(".tab:has-text('Query 1')").click()
        win_a = move(page)
        win_a.wait_for_selector(f"{A} .sqled textarea", timeout=20000)
        page.locator(".tab:has-text('kupci')").click()
        win_b = move(page)
        win_b.wait_for_selector(f"{A} .grid-rows .row", timeout=20000)
        win_a.wait_for_timeout(4500)                    # (signs of life: each window knows the others)
        win_a.locator(".tab.active").click(button="right")
        win_a.wait_for_selector(".ctx-menu")
        item = win_a.locator(".ctx-menu .lbl:has-text('Move to the window: kupci – Demo SQLite')")
        ok(item.count() == 1, "6. the window offers the other window of single tabs")
        with win_a.expect_event("close", timeout=15000):
            item.click()
        win_b.wait_for_function("() => document.querySelectorAll('#tabbar .tab').length === 2", timeout=15000)
        ok(tabs(win_b) == ["kupci", "Query 1"] and len(ctx.pages) == 2, f"6. moved there, the first window closed: {tabs(win_b)}")
        ok(win_b.evaluate("[...document.querySelectorAll('.tab-page')].some((p) => p.querySelector('.sqled textarea')?.value.startsWith('SELECT id, naziv'))"),
           "6. with its SQL")
    finally:
        pass
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
