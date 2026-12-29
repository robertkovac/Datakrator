# Browser UI test v1.57 – Help ▸ About (version, paths of the data and the log, drivers found / missing with links,
# Copy the report) and Help ▸ Check for updates (a GitHub of our own on :8799: a new version, its notes, Download and
# install → the installer is "started" (DBW_UPDATE_RUN records it); the newest version; the check at the start, once a
# day, Skip this version); Settings ▸ General ▸ Updates.
# Needs a running server on :8765 with DBW_UPDATE_URL=http://127.0.0.1:8799/latest DBW_UPDATE_RUN=/tmp/dbw_update_run.sh
import hashlib
import json
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

import re as _re
VER = _re.search(r'__version__\s*=\s*"([^"]+)"', open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "datakrator", "__init__.py")).read()).group(1)

errors = []
HOME = "/tmp/dbwtest/home/.datakrator"
RAN = "/tmp/dbw_update_ran.txt"
os.makedirs("/tmp/dbwtest/shots", exist_ok=True)
def shot(page, name): page.screenshot(path=f"/tmp/dbwtest/shots/{name}.png")
def ok(cond, msg):
    assert cond, msg
    print("OK", msg)


STATE = {"tag": "v99.0.0"}
PAYLOAD = b"MZ fake installer " * 4000


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        base = "http://127.0.0.1:8799"
        if self.path == "/latest":
            body = json.dumps({"tag_name": STATE["tag"], "html_url": base + "/page", "published_at": "2027-01-15T10:00:00Z",
                               "body": "## What's new\n- Faster exports\n- The About window lists the drivers",
                               "assets": [{"name": "Datakrator-Setup-99.0.0.exe", "browser_download_url": base + "/setup", "size": len(PAYLOAD)},
                                          {"name": "Datakrator-99.0.0-portable.zip", "browser_download_url": base + "/zip", "size": 3},
                                          {"name": "SHA256SUMS.txt", "browser_download_url": base + "/sums", "size": 99}]}).encode()
        elif self.path == "/setup":
            body = PAYLOAD
        elif self.path == "/sums":
            body = f"{hashlib.sha256(PAYLOAD).hexdigest()}  Datakrator-Setup-99.0.0.exe\n".encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


gh = ThreadingHTTPServer(("127.0.0.1", 8799), H)
threading.Thread(target=gh.serve_forever, daemon=True).start()
shutil.rmtree(os.path.join(HOME, "updates"), ignore_errors=True)
if os.path.exists(RAN):
    os.remove(RAN)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="http://localhost:8765")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    # (the first start: the check at the start is not due yet – the test starts it later)
    page.add_init_script("if (!sessionStorage.getItem('v157')) { localStorage.setItem('dbw:updateLastCheck', String(Date.now())); sessionStorage.setItem('v157', '1'); }")
    page.goto("http://localhost:8765/")
    page.wait_for_selector("#tree .trow")
    page.wait_for_timeout(800)
    ok(page.locator(".update-dlg").count() == 0, "no update notice at the start when the check is not due")

    def menu(item):
        page.click("#menubar .mb-item[data-menu='Help']")
        page.wait_for_selector(".ctx-menu .item")
        page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")
    try:
        # ---------------------------------------------------------- About
        menu("About Datakrator")
        page.wait_for_selector(".about-dlg .about-info")
        info = page.locator(".about-dlg .about-info").inner_text()
        ok(VER in info, "About: the version")
        ok(HOME in info and f"{HOME}/logs" in info, "About: the paths of the data and of the log")
        ok("from the source code" in info and "in the browser" in info, "About: the kind of the program and its window")
        rows = page.locator(".about-dlg .about-comp")
        ok(rows.count() >= 10, f"About: {rows.count()} drivers and components")
        fb = page.locator(".about-dlg .about-comp[data-name='Firebird / InterBase']")
        ok("ok" in fb.get_attribute("class") and "firebird.driver" in fb.inner_text(), "About: the Firebird driver is found, with its version")
        ora = page.locator(".about-dlg .about-comp[data-name='Oracle']")
        ok("missing" in ora.get_attribute("class") and "pip install oracledb" in ora.inner_text(), "About: a missing Python driver says what to install")
        fbc = page.locator(".about-dlg .about-comp[data-name='Firebird client library (fbclient)']")
        ok("ok" in fbc.get_attribute("class"), "About: the client library of Firebird is found on this computer")
        ok(page.locator(".about-dlg .about-types .about-type").count() >= 10, "About: the icons of the databases stay")
        ok("trademarks" in page.locator(".about-dlg .about-tm").inner_text().lower(), "About: the trademark notice stays")
        ok("null" not in page.locator(".about-dlg .about-host").inner_text(), "About: no stray text")
        page.wait_for_timeout(400)
        shot(page, "v157_about")
        page.click(".about-dlg .modal-foot button:text-is('Copy the report')")
        page.wait_for_selector(".toast:has-text('Copied')")
        clip = page.evaluate("navigator.clipboard.readText()")
        ok(clip.startswith(f"Datakrator {VER} (source, browser)") and f"Data: {HOME}" in clip and "--  Oracle: pip install oracledb" in clip,
           "Copy the report: the report as text in the clipboard")
        ok(page.locator(".about-dlg").count() == 1, "the dialog stays open after copying")

        # ---------------------------------------------------------- Check for updates (from the About window)
        page.click(".about-dlg .modal-foot button:text-is('Check for updates…')")
        page.wait_for_selector(".update-dlg")
        t = page.locator(".update-dlg").inner_text()
        ok("99.0.0" in t and f"you have {VER}" in t, "a new version: which one and the one we have")
        ok("Faster exports" in page.locator(".update-dlg .update-notes").inner_text(), "its notes")
        ok("Datakrator-Setup-99.0.0.exe" in t and "MB" in t, "the file of the release and its size")
        foot = page.locator(".update-dlg .modal-foot").inner_text()
        ok("Skip this version" not in foot and "Release page" in foot and "Later" in foot, "checked by hand: no Skip, a Release page, Later")
        page.wait_for_timeout(500)
        shot(page, "v157_update")
        page.click(".update-dlg .modal-foot button:text-is('Download and install')")
        page.wait_for_selector(".update-dlg .update-status:has-text('The installer runs')", timeout=20000)
        exe = os.path.join(HOME, "updates", "Datakrator-Setup-99.0.0.exe")
        ok(open(exe, "rb").read() == PAYLOAD, "Download and install: the installer is in the data folder (updates), whole")
        for _ in range(30):
            if os.path.exists(RAN):
                break
            page.wait_for_timeout(100)
        ran = open(RAN).read().split()
        ok(ran[0] == exe and "/SILENT" in ran and "/CLOSEAPPLICATIONS" in ran and "/RESTARTAPPLICATIONS" in ran,
           "the installer is started quietly, it closes the program and starts it again")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        page.evaluate("document.querySelectorAll('.modal-back').forEach((m) => m.remove())")

        # ---------------------------------------------------------- the newest version
        STATE["tag"] = "v" + VER
        menu("Check for updates…")
        page.wait_for_selector(f".toast:has-text('This is the newest version ({VER})')")
        ok(page.locator(".update-dlg").count() == 0, "the newest version: a notice, no dialog")

        # ---------------------------------------------------------- Settings ▸ General ▸ Updates
        page.click("#menubar .mb-item[data-menu='File']")
        page.wait_for_selector(".ctx-menu .item")
        page.click(".ctx-menu .item:has(.lbl:text-is('Settings…'))")
        page.wait_for_selector(".set-general")
        g = page.locator(".set-general")
        ok(g.locator("h3:text-is('Updates')").count() == 1, "Settings ▸ General has Updates")
        cb = g.locator("label.set-row:has-text('Check for a new version when the program starts') input")
        ok(cb.is_checked(), "the check at the start is on by default")
        g.locator(".set-update-repo").fill("firma/db-workbench")
        g.locator(".set-update-repo").dispatch_event("change")
        shot(page, "v157_settings")
        page.click(".modal-foot button:text-is('Save')")
        page.wait_for_timeout(300)
        s = page.evaluate("JSON.parse(localStorage.getItem('dbw:settings'))")
        ok(s["updateRepo"] == "firma/db-workbench" and s["checkUpdates"] is True, "the repository is saved in the settings")

        # ---------------------------------------------------------- at the start: once a day, Skip this version
        STATE["tag"] = "v99.0.0"
        page.evaluate("localStorage.setItem('dbw:updateLastCheck', '0')")
        page.reload()
        page.wait_for_selector(".update-dlg", timeout=15000)
        ok("Skip this version" in page.locator(".update-dlg .modal-foot").inner_text(), "at the start: the new version is shown, with Skip this version")
        last = page.evaluate("Number(localStorage.getItem('dbw:updateLastCheck'))")
        ok(last > 0, "the time of the check is kept (the next one in a day)")
        page.click(".update-dlg .modal-foot button:text-is('Skip this version')")
        ok(page.evaluate("JSON.parse(localStorage.getItem('dbw:updateSkip'))") == "99.0.0", "Skip this version remembers it")
        page.evaluate("localStorage.setItem('dbw:updateLastCheck', '0')")
        page.reload()
        page.wait_for_selector("#tree .trow")
        page.wait_for_timeout(6000)
        ok(page.locator(".update-dlg").count() == 0, "the skipped version is not offered again at the start")
        page.reload()
        page.wait_for_selector("#tree .trow")
        page.wait_for_timeout(5500)
        ok(page.locator(".update-dlg").count() == 0, "checked less than a day ago: no check at the start")
        menu("Check for updates…")
        page.wait_for_selector(".update-dlg")
        ok(True, "checked by hand: the skipped version is still offered")
        # (off: no check at all)
        page.evaluate("const s = JSON.parse(localStorage.getItem('dbw:settings')); s.checkUpdates = false; localStorage.setItem('dbw:settings', JSON.stringify(s)); localStorage.setItem('dbw:updateLastCheck', '0'); localStorage.removeItem('dbw:updateSkip')")
        page.reload()
        page.wait_for_selector("#tree .trow")
        page.wait_for_timeout(5500)
        ok(page.locator(".update-dlg").count() == 0, "the check at the start switched off: nothing")
        ok(not errors, f"no page errors: {errors}")
    except Exception:
        shot(page, "v157_fail")
        raise
    finally:
        page.evaluate("localStorage.removeItem('dbw:updateSkip'); localStorage.removeItem('dbw:updateLastCheck')")
        b.close()
        gh.shutdown()
        shutil.rmtree(os.path.join(HOME, "updates"), ignore_errors=True)

print("ERRORS:", errors)
print("ALL OK")
