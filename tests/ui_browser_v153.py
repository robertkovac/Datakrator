# Browser UI test v1.53 – the export saved to a file on disk (also the web version): a folder you choose, an existing
# file replaced only after a question, a file open in another program said before (the bar goes away by itself, with a
# short notice) and not written then; a short notice when the bar of a CSV table goes away by itself.
# Needs a running server on :8765 (HOME=/tmp/dbwtest/home).
import json
import os
import shutil
import stat
import urllib.request

from playwright.sync_api import sync_playwright

errors = []
A = ".tab-page.active"
D = ".export-dlg"
WORK = "/tmp/dbwtest/v153"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(f"{WORK}/out")
os.makedirs(f"{WORK}/csv")
with open(f"{WORK}/csv/cene.csv", "w", encoding="utf-8") as f:
    f.write("sifra;cena\nA1;1,50\n")
OUT = f"{WORK}/out/kupci.csv"
LOCK = f"{WORK}/out/.~lock.kupci.csv#"
CSV_LOCK = f"{WORK}/csv/.~lock.cene.csv#"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    page.wait_for_timeout(600)
    token = page.evaluate("document.querySelector('meta[name=dbw-token]').content")

    def api(path, body):
        req = urllib.request.Request(f"http://localhost:8765/api/{path}", data=json.dumps(body).encode(),
                                     headers={"X-DBW-Token": token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    made = []
    try:
        # ---- 1. the export to a file on disk
        page.locator("#tree .trow:has-text('Demo SQLite')").first.dblclick()
        page.wait_for_selector("#tree .trow:has-text('Tables')")
        page.locator("#tree .trow:has-text('Tables')").first.click()
        page.keyboard.press("ArrowRight")
        page.dblclick("#tree .trow:has-text('kupci')")
        page.wait_for_selector(f"{A} .grid-rows .row")
        def open_export():
            page.click(f"{A} .grid-toolbar button[title^='Export data']")
            page.wait_for_selector(f"{D} .ex-stepper")
            page.click(f"{D} .ex-step[data-i='0']")
            page.click(f"{D} .ex-fmt:has(b:text-is('Delimited text'))")
            page.click(f"{D} .ex-step[data-i='2']")
            page.wait_for_selector(f"{D} .ex-dest")
        open_export()
        page.select_option(f"{D} .ex-dest", "disk")
        page.wait_for_selector(f"{D} .ex-folder")
        ok(page.locator(f"{D} .modal-foot button:text-is('⇩ Export')").is_disabled(), "1. without a folder the export waits")
        page.fill(f"{D} .ex-folder", f"{WORK}/out")
        page.locator(f"{D} .ex-options label.field:has(> span:text-is('File name')) input").fill("kupci.csv")
        page.wait_for_timeout(600)
        shot(page, "v153_export_disk")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(f".toast:has-text('to {OUT}')", timeout=20000)
        text = open(OUT, encoding="utf-8").read()
        ok(text.count("\n") >= 61 and "Podjetje" in text, f"1. saved on disk: {OUT} ({len(text)} chars)")
        ok(stat.S_IMODE(os.stat(OUT).st_mode) & 0o044 == 0o044, f"1. with the usual permissions ({oct(stat.S_IMODE(os.stat(OUT).st_mode))})")
        ok(not [f for f in os.listdir(f"{WORK}/out") if f.startswith(".dbw-")], "1. no temporary file left")
        page.wait_for_selector(D, state="detached")
        open_export()                                  # (the dialog remembers: CSV, a file on disk, the folder)
        ok(page.input_value(f"{D} .ex-folder") == f"{WORK}/out", "1. the dialog remembers the folder")
        page.wait_for_selector(f"{D} .ex-diskinfo:has-text('is there already')", timeout=10000)
        ok(True, "1. now it says the file is there already")
        # ---- 2. an existing file: replaced only after a question
        open(OUT, "w").write("old\n")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".modal:has-text('Replace the file?')", timeout=10000)
        page.click(".modal:has-text('Replace the file?') button:has-text('Cancel')")
        page.wait_for_timeout(500)
        ok(open(OUT).read() == "old\n", "2. Cancel: the file stays as it was")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".modal:has-text('Replace the file?')", timeout=10000)
        page.click(".modal:has-text('Replace the file?') button:has-text('Replace')")
        page.wait_for_selector(f".toast:has-text('to {OUT}')", timeout=20000)
        page.wait_for_timeout(300)
        ok("Podjetje" in open(OUT, encoding="utf-8").read(), "2. Replace: the export is in the file")
        page.wait_for_selector(D, state="detached")
        # ---- 3. the file open in another program
        open(LOCK, "w").write(",Ana Kovač,PC,26.12.2026 17:00,file:///x;\n")
        open_export()
        page.wait_for_selector(f"{D} .ex-disklock", timeout=10000)
        warn = page.inner_text(f"{D} .ex-disklock")
        ok("kupci.csv is open in LibreOffice (Ana Kovač)" in warn, f"3. said before the export: {warn[:70]!r}")
        shot(page, "v153_export_disk_lock")
        before = open(OUT, encoding="utf-8").read()
        open(OUT, "w").write("mine\n")
        page.click(f"{D} .modal-foot button:text-is('⇩ Export')")
        page.wait_for_selector(".toast:has-text('close it there first')", timeout=15000)
        ok(open(OUT).read() == "mine\n", "3. and not written")
        os.unlink(LOCK)
        page.wait_for_selector(f"{D} .ex-disklock", state="detached", timeout=12000)
        page.wait_for_selector(".toast:has-text('kupci.csv is closed – it can be saved now')", timeout=5000)
        ok(True, "3. closed there: the bar goes away by itself, with a short notice")
        page.keyboard.press("Escape")
        # ---- 4. the bar of a CSV table goes away with a short notice
        made.append(api("connections/save", {"cfg": {"name": "V153 CSV", "driver": "csv", "params": {"folder": f"{WORK}/csv", "write": True}}})["id"])
        api("connect", {"id": made[0]})
        open(CSV_LOCK, "w").write(",Ana Kovač,PC,26.12.2026 17:00,file:///x;\n")
        page.reload()
        page.wait_for_selector("#tree .trow:has-text('V153 CSV')")
        page.wait_for_timeout(600)
        page.locator("#tree .trow:has-text('V153 CSV')").first.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .tnode:has-text('V153 CSV') .trow:has-text('Tables')")
        page.locator("#tree .tnode:has-text('V153 CSV') .trow:has-text('Tables')").last.click()
        page.keyboard.press("ArrowRight")
        page.wait_for_selector("#tree .trow:has-text('cene')")
        page.dblclick("#tree .trow:has-text('cene')")
        page.wait_for_selector(f"{A} .lock-bar:not([hidden])", timeout=15000)
        os.unlink(CSV_LOCK)
        page.wait_for_selector(".toast:has-text('cene.csv is closed – changes made here can be written now')", timeout=12000)
        ok(page.locator(f"{A} .lock-bar:not([hidden])").count() == 0, "4. the grid: the bar gone, with a short notice")
        shot(page, "v153_closed_notice")
    finally:
        for f in (LOCK, CSV_LOCK):
            try:
                os.unlink(f)
            except OSError:
                pass
        for cid in made:
            try:
                api("connections/delete", {"id": cid})
            except Exception as e:  # noqa: BLE001
                print("cleanup:", e)
    b.close()
print("ERRORS:", errors)
assert not errors
print("ALL OK")
