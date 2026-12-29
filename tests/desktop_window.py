# The program in a window of its own (datakrator.desktop) with pywebview – here with its Qt engine, offscreen.
#   phase 1: one copy only; the page knows it is in the program; a tab in a new window of the program; messages
#            between the windows (back to the main window); the title of a window; a download saved by the program;
#            the dialog of the system; the data of the page kept; the main window closes – the open window is
#            remembered with where it was
#   phase 2 (a new process): that window opens again where it was, the data of the page is still there
# HOME=/tmp/dbwtest/home QT_QPA_PLATFORM=offscreen python3 tests/desktop_window.py 1|2
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datakrator import desktop  # noqa: E402

PHASE = sys.argv[1] if len(sys.argv) > 1 else "1"
SAVE_TO = "/tmp/dbwtest/desktop_download.csv"
os.environ["DBW_DESKTOP_DIALOG_ANSWER"] = SAVE_TO
results = []
failed = []


def check(cond, msg):
    (results if cond else failed).append(msg)
    print("OK" if cond else "FAIL", msg, flush=True)


def wait(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)
    return False


def phase1(shell, app):
    try:
        main = shell.windows["main"]
        js = main.run_js
        check(wait(lambda: js("!!document.querySelector('#tree .trow')")), "the page of the program in its window")
        check(js("document.querySelector('meta[name=dbw-shell]').content") == "pywebview", "the page knows it is in the program")
        check(desktop.other_copy_raised(), "a second start finds this copy (and brings its window to the front)")
        js("localStorage.setItem('dbw:desktop-test', JSON.stringify('kept'))")
        # a query tab
        js("document.querySelector('#tree .trow').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
        check(wait(lambda: js("[...document.querySelectorAll('#tree .trow')].some((e) => e.innerText.includes('Tables'))")), "connected")
        js("document.querySelector('#tree .trow').click(); document.querySelector('#tree').focus();"
           "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'n', code: 'KeyN', ctrlKey: true, altKey: true, bubbles: true}))")
        check(wait(lambda: js("!!document.querySelector('.tab-page.active .sqled textarea')")), "a new SQL editor")
        js("{ const t = document.querySelector('.tab-page.active .sqled textarea'); t.value = 'SELECT 42 AS answer';"
           "t.dispatchEvent(new Event('input', {bubbles: true})); }")
        # into a new window of the program (the context menu of the tab)
        def menu(win, label):
            win.run_js("{ const q = document.querySelector('#tabbar .tab.active'); const r = q.getBoundingClientRect();"
                            "q.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: r.left + 5, clientY: r.top + 5})); }")
            wait(lambda: win.run_js("!!document.querySelector('.ctx-menu')"), 5)
            win.run_js(f"[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === {json.dumps(label)}).click()")
        menu(main, "Open in a new window")
        check(wait(lambda: len(shell.windows) == 2), f"a new window of the program, not of a browser ({len(shell.windows)})")
        wid = next(k for k in shell.windows if k != "main")
        solo = shell.windows[wid]
        ok_tab = wait(lambda: solo.run_js("document.querySelector('.tab-page.active .sqled textarea')?.value") == "SELECT 42 AS answer")
        if not ok_tab:
            print("DBG body", repr(solo.run_js("document.body ? document.body.innerText.slice(0, 300) : 'no body'")), flush=True)
        check(ok_tab, "the tab is there with its SQL")
        check(wait(lambda: not js("[...document.querySelectorAll('.tab-page .sqled textarea')].some((t) => t.value === 'SELECT 42 AS answer')")),
              "and no longer in the main window")
        check(wait(lambda: "Query" in (solo.title or "") and "Datakrator" in (solo.title or "")), f"the title of its window: {solo.title!r}")
        # back with ⇤ – the messages between the windows go through the program
        solo.run_js("document.querySelector('#tabbar .tab.active .ret').click()")
        check(wait(lambda: len(shell.windows) == 1), "⇤: the window of the tab closed")
        check(wait(lambda: js("[...document.querySelectorAll('.tab-page .sqled textarea')].some((t) => t.value === 'SELECT 42 AS answer')")),
              "the tab is back in the main window (a message through the program)")
        # a download of the page: the Save dialog of the system, written by the program
        if os.path.exists(SAVE_TO):
            os.unlink(SAVE_TO)
        js("import(location.origin + '/static/js/util.js').then((m) => m.download('izvoz.csv', 'a;b\\n1;2\\n')).catch((e) => { window.__dlErr = String(e); })")
        saved_ok = wait(lambda: os.path.isfile(SAVE_TO))
        if not saved_ok:
            print("DBG toasts", js("[...document.querySelectorAll('.toast')].map((t) => t.textContent).join(' | ')"),
                  js("window.__dlErr || ''"), flush=True)
        check(saved_ok, "a download saved by the program (the Save dialog of the system)")
        check(open(SAVE_TO, encoding="utf-8-sig").read() == "a;b\n1;2\n", "with its content")
        check(wait(lambda: js("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Saved: ' + " + json.dumps(SAVE_TO) + "))")),
              "the page says where")
        # the dialog of the system for the file pickers
        r = app.api_files_native({"mode": "open", "title": "x", "filter": "SQL (*.sql);;All files (*)", "path": ""})
        check(r.get("path") == SAVE_TO, f"files/native: the dialog of the program ({r})")
        # again into a window, moved and made smaller – then the main window closes
        menu(main, "Open in a new window")
        check(wait(lambda: len(shell.windows) == 2), "again in a new window")
        wid = next(k for k in shell.windows if k != "main")
        solo = shell.windows[wid]
        wait(lambda: solo.run_js("!!document.querySelector('.tab-page.active .sqled textarea')"))
        solo.move(70, 80)
        solo.resize(720, 520)
        time.sleep(5)                                 # (its sign of life)
        global GEO
        GEO = [int(solo.x), int(solo.y), int(solo.width), int(solo.height)]
        main.destroy()
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"phase 1: {e}")
        for w in list(shell.windows.values()):
            w.destroy()


def phase2(shell, app):
    try:
        main = shell.windows["main"]
        js = main.run_js
        check(wait(lambda: js("!!document.querySelector('#tree .trow')")), "started again")
        check(js("JSON.parse(localStorage.getItem('dbw:desktop-test'))") == "kept", "the data of the page is kept (not a private mode)")
        check(wait(lambda: len(shell.windows) == 2, 40), f"the window open at the close opens again ({list(shell.windows)})")
        wid = next(k for k in shell.windows if k != "main")
        solo = shell.windows[wid]
        check(wait(lambda: solo.run_js("document.querySelector('.tab-page.active .sqled textarea')?.value") == "SELECT 42 AS answer"),
              "with its tab and its SQL")
        want = json.load(open("/tmp/dbwtest/desktop_geo.json"))
        g = [int(solo.x), int(solo.y), int(solo.width), int(solo.height)]
        check(g[2:] == want[2:], f"as big as it was: {g} (was {want})")
        js("localStorage.removeItem('dbw:desktop-test')")
        # Window ▸ Merge all windows: the tab back, the window closes
        js("document.querySelector(\"#menubar .mb-item[data-menu='Window']\").dispatchEvent(new MouseEvent('mousedown', {bubbles: true, button: 0}))")
        wait(lambda: js("[...document.querySelectorAll('.ctx-menu .lbl')].some((l) => l.textContent === 'Merge all windows into this one')"), 8)
        js("[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === 'Merge all windows into this one').click()")
        check(wait(lambda: len(shell.windows) == 1), "Window ▸ Merge all windows: the other window closed")
        check(wait(lambda: js("[...document.querySelectorAll('.tab-page .sqled textarea')].some((t) => t.value === 'SELECT 42 AS answer')")),
              "its tab is in the main window")
        # close that tab: the workspace saved without it
        main.destroy()
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(False, f"phase 2: {e}")
        for w in list(shell.windows.values()):
            w.destroy()


GEO = None
rc = desktop.main(["--shell", "pywebview", "--gui", "qt", "--new-copy"], on_started=phase1 if PHASE == "1" else phase2)
if PHASE == "1":
    check(rc == 0, "the program ended when its main window closed")
    check(not os.path.exists(desktop.LOCK_FILE), "its lock file is gone")
    saved = json.load(open(os.path.join(desktop.HOME, "workspaces.json"), encoding="utf-8")).get("windows") or []
    check(len(saved) == 1 and saved[0]["state"].get("geo") == GEO, f"the open window remembered with where it was ({saved[0]['state'].get('geo') if saved else None}, {GEO})")
    json.dump(GEO, open("/tmp/dbwtest/desktop_geo.json", "w"))
print(("DESKTOP OK" if not failed else f"DESKTOP FAILED: {failed}"), flush=True)
sys.exit(1 if failed else 0)
