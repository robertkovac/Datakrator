"""Datakrator in its own window (datakrator/window.py): the web interface in Qt WebEngine, offscreen.

The server runs in this process on a free port; the page loads, shows the navigator with the connections, runs a
query, and a download (a file made by the page) is saved without a dialog (DBW_WINDOW_DOWNLOADS).
Run:  HOME=/tmp/dbwtest/home QT_QPA_PLATFORM=offscreen python tests/qt_window.py [screenshot.png]
"""
import json
import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --no-sandbox --disable-gpu"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DL = tempfile.mkdtemp()
os.environ["DBW_WINDOW_DOWNLOADS"] = DL

from PySide6.QtWidgets import QApplication  # noqa: E402

from datakrator.web.server import start_server  # noqa: E402
import datakrator.window as win  # noqa: E402
from datakrator.window import build  # noqa: E402

SHORT = tempfile.mkdtemp()
os.environ["XDG_DATA_HOME"] = os.path.join(SHORT, "share")
win._desktop_dir = lambda: os.path.join(SHORT, "Desktop")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("OK", msg)


def main():
    app_qt = QApplication(sys.argv[:1])
    app, httpd, url = start_server("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    win.connect_hooks(app)
    w = build(url)
    w.resize(1400, 860)
    w.show()
    loaded = []
    w.page.loadFinished.connect(lambda ok: loaded.append(ok))

    def wait(pred, timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            app_qt.processEvents()
            if pred():
                return True
            time.sleep(0.03)
        return False

    def js(code, timeout=20):
        box = []
        w.page.runJavaScript(code, 0, lambda r: box.append(r))
        wait(lambda: box, timeout)
        return box[0] if box else None

    check(wait(lambda: loaded) and loaded[0], f"the page of the web interface loaded in the window ({url})")
    check(wait(lambda: js("!!document.querySelector('#tree .trow')")), "the navigator with the connections")
    names = js("[...document.querySelectorAll('#tree .trow')].map((r) => r.innerText).join('|')")
    check("Demo SQLite" in (names or ""), f"the saved connections: {names!r}")
    check("Datakrator" in (w.windowTitle() or ""), f"the title of the window: {w.windowTitle()!r}")
    # a query: the connection, a new SQL editor, Ctrl+Enter
    js("document.querySelector('#tree .trow').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    check(wait(lambda: js("[...document.querySelectorAll('#tree .tdrv, #tree .trow')].some((e) => e.innerText.includes('Tables'))")), "connected (the tables of the database)")
    js("document.querySelector('#tree .trow').click(); document.querySelector('#tree').focus();"
       "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'n', code: 'KeyN', ctrlKey: true, altKey: true, bubbles: true}))")
    check(wait(lambda: js("!!document.querySelector('.tab-page.active .sqled textarea')")), "a new SQL editor")
    js("const t = document.querySelector('.tab-page.active .sqled textarea'); t.value = 'SELECT COUNT(*) AS n FROM kupci';"
       "t.dispatchEvent(new Event('input', {bubbles: true})); t.focus();"
       "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', ctrlKey: true, bubbles: true}))")
    check(wait(lambda: js("!!document.querySelector('.tab-page.active .vs-bottom .grid-rows .row')")), "the query ran, its result is shown")
    n = js("document.querySelector('.tab-page.active .vs-bottom .grid-rows .row').innerText")
    check("60" in (n or ""), f"the number of rows of kupci: {n!r}")
    # a download made by the page (as the export does): saved where the window says
    js("const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['a;b\\n1;2\\n'], {type: 'text/csv'}));"
       "a.download = 'izvoz.csv'; document.body.append(a); a.click();")
    check(wait(lambda: os.path.exists(os.path.join(DL, "izvoz.csv")) and os.path.getsize(os.path.join(DL, "izvoz.csv")) > 0, 15),
          "a download of the page is saved as a file")
    # …not over a file that is open in another program (LibreOffice: its lock file)
    target = os.path.join(DL, "izvoz.csv")
    open(target, "w").write("old\n")
    lock = os.path.join(DL, ".~lock.izvoz.csv#")
    open(lock, "w").write(",Ana Kovač,PC,26.12.2026 16:00,file:///x;\n")
    js("{ const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['new\\n'], {type: 'text/csv'}));"
       "a.download = 'izvoz.csv'; document.body.append(a); a.click(); }")
    check(wait(lambda: w.refused, 15), "a file open in another program: not saved over it")
    check(open(target).read() == "old\n" and "LibreOffice (Ana Kovač)" in w.refused[0], f"the file stays as it was ({w.refused[0][:60]!r})")
    check(wait(lambda: js("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Not saved'))"), 10), "the page says it was not saved")
    os.unlink(lock)
    # a tab in a new window of the program (not in the browser)
    editors = js("document.querySelectorAll('.tab-page .sqled textarea').length")     # (a saved workspace may bring more)
    js("const b = document.querySelector('.tab.active'); const r = b.getBoundingClientRect();"
       "b.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: r.left + 5, clientY: r.top + 5}));")
    check(wait(lambda: js("!!document.querySelector('.ctx-menu')")), "the menu of the tab")
    js("[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === 'Open in a new window').click()")
    check(wait(lambda: len(win.OPEN) == 2), f"Open in a new window: a second window of the program ({len(win.OPEN)})")
    w2 = win.OPEN[1]
    box = []

    def js2(code):
        box.clear()
        w2.page.runJavaScript(code, 0, lambda r: box.append(r))
        wait(lambda: box, 10)
        return box[0] if box else None
    check(wait(lambda: js2("!!document.querySelector('.tab-page.active .sqled textarea')"), 30), "the tab is shown in the new window")
    check("?tab=" in w2.page.url().toString() and js2("document.querySelectorAll('.tab').length") == 1, "only that tab")
    check(js2("document.querySelector('.tab-page.active .sqled textarea').value").startswith("SELECT COUNT(*)"), "with its SQL")
    check(wait(lambda: len(w2.windowTitle().split(" – ")) == 3, 10), f"the title of the window: the tab and its connection ({w2.windowTitle()!r})")
    gone = wait(lambda: js("document.querySelectorAll('.tab-page .sqled textarea').length === " + str(editors - 1)), 30)
    check(gone, f"the first window no longer has it {'' if gone else js('[...document.querySelectorAll(\'.tab\')].map((t) => t.innerText).join(\'|\')')}")
    if len(sys.argv) > 1:
        w2.grab().save(sys.argv[1].replace(".png", "_tab.png"))
    # back to the main window: the tab comes back there, the second window closes by itself
    js2("document.querySelector('.tab.active').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: 40, clientY: 60}))")
    wait(lambda: js2("!!document.querySelector('.ctx-menu')"), 5)
    js2("[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === 'Return to the main window').click()")
    check(wait(lambda: js("document.querySelectorAll('.tab-page .sqled textarea').length === " + str(editors)), 15), "Return to the main window: the tab is back")
    check(wait(lambda: len(win.OPEN) == 1, 10), f"the second window closed by itself ({len(win.OPEN)})")
    if len(win.OPEN) > 1:
        w2.close()
    # the menu of the window: zoom, the desktop shortcut, the icon
    menus = [a.text() for a in w.menuBar().actions()]
    check(menus == ["&File", "&View", "&Help"], f"the menu of the window {menus}")
    z = w.view.zoomFactor()
    next(a for m in w.menuBar().actions() for a in m.menu().actions() if a.text() == "Zoom in").trigger()
    check(abs(w.view.zoomFactor() - (z + 0.1)) < 0.01, f"View ▸ Zoom in: {w.view.zoomFactor():.2f}")
    w.zoom(0)
    check(not w.windowIcon().isNull(), "the window has its own icon")
    next(a for m in w.menuBar().actions() for a in m.menu().actions() if a.text() == "Create a desktop shortcut").trigger()
    made = getattr(w, "made_shortcuts", [])
    check(len(made) == 2 and all(os.path.exists(p) for p in made), f"File ▸ Create a desktop shortcut: {made}")
    entry = open(made[0], encoding="utf-8").read()
    check("Exec=" in entry and "-m datakrator.window" in entry and "icon.png" in entry, "the launcher starts this window, with the icon")
    if len(sys.argv) > 1:
        wait(lambda: False, 1)
        w.grab().save(sys.argv[1])
    # windows of single tabs open when the program closes are opened again at the next start
    # (the tab of the SQL SELECT COUNT(*) …: the one that came back – a saved workspace may bring other query tabs)
    js("{ const i = [...document.querySelectorAll('.tab-page')].findIndex((p) => p.querySelector('.sqled textarea')?.value.startsWith('SELECT COUNT(*)'));"
       "  document.querySelectorAll('#tabbar .tab')[i].dispatchEvent(new MouseEvent('mousedown', {bubbles: true, button: 0}));"
       "  document.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }")
    js("{ const q = document.querySelector('#tabbar .tab.active'); const r = q.getBoundingClientRect();"
       "q.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: r.left + 5, clientY: r.top + 5})); }")
    wait(lambda: js("!!document.querySelector('.ctx-menu')"), 5)
    js("[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === 'Open in a new window').click()")
    again = wait(lambda: len(win.OPEN) == 2, 15)
    check(again, f"again in a new window {'' if again else js('[...document.querySelectorAll(\'.tab, .ctx-menu .lbl, .modal, .toast\')].map((t) => t.className + \':\' + t.innerText).join(\' | \')')}")
    w3 = win.OPEN[1]
    wait(lambda: False, 5)                                  # (its sign of life)
    scr = app_qt.primaryScreen().availableGeometry()
    want = [scr.x() + 30, scr.y() + 40, min(700, scr.width() - 60), min(480, scr.height() - 60)]
    w3.setGeometry(*want)
    wait(lambda: False, 0.5)
    g3 = w3.geometry()
    want = [g3.x(), g3.y(), g3.width(), g3.height()]
    w.close()
    check(wait(lambda: len(win.OPEN) == 0, 10), "closing the main window closes the other one too")
    saved = json.load(open(os.path.expanduser("~/.datakrator/workspaces.json"), encoding="utf-8")).get("windows") or []
    check(len(saved) == 1 and saved[0]["state"]["tabs"][0]["type"] == "query", f"the open window is remembered ({len(saved)})")
    w = build(url)
    w.show()
    check(wait(lambda: len(win.OPEN) == 2, 40), f"the next start opens it again ({len(win.OPEN)})")
    w4 = win.OPEN[1]
    box4 = []
    def js4(code):
        box4.clear()
        w4.page.runJavaScript(code, 0, lambda r: box4.append(r))
        wait(lambda: box4, 10)
        return box4[0] if box4 else None
    shown = wait(lambda: (js4("document.querySelector('.tab-page.active .sqled textarea')?.value || ''") or "").startswith("SELECT COUNT(*)"), 30)
    check(shown, "with its tab and its SQL" + ("" if shown else f" {w4.page.url().toString()} {js4('document.body.innerText.slice(0, 300)')!r} {[x.page.url().toString() for x in win.OPEN]}"))
    g4 = w4.geometry()
    check([g4.x(), g4.y(), g4.width(), g4.height()] == want, f"where it was: {[g4.x(), g4.y(), g4.width(), g4.height()]} (was {want})")
    # Window ▸ Merge all windows into this one
    wait(lambda: False, 5)                                  # (the main window learns of it)
    js("document.querySelector(\"#menubar .mb-item[data-menu='Window']\").dispatchEvent(new MouseEvent('mousedown', {bubbles: true, button: 0}))")
    wait(lambda: js("[...document.querySelectorAll('.ctx-menu .lbl')].some((l) => l.textContent === 'Merge all windows into this one')"), 5)
    js("[...document.querySelectorAll('.ctx-menu .lbl')].find((l) => l.textContent === 'Merge all windows into this one').click()")
    merged = wait(lambda: len(win.OPEN) == 1, 20)
    check(merged, f"Merge all windows: the other window closed ({len(win.OPEN)})" + ("" if merged else " " + str(js("[...document.querySelectorAll('.ctx-menu .lbl, .toast')].map((l) => l.textContent).join(' | ')")) + " / " + str(js4("[...document.querySelectorAll('.toast, #tabbar .tab')].map((l) => l.textContent).join(' | ')"))))
    back = wait(lambda: js("[...document.querySelectorAll('.tab-page .sqled textarea')].some((t) => t.value.startsWith('SELECT COUNT(*)'))"), 15)
    check(back, "its tab is in the main window" + ("" if back else " " + str(js("[...document.querySelectorAll('#tabbar .tab')].map((t) => t.textContent).join('|') + ' :: ' + [...document.querySelectorAll('.tab-page .sqled textarea')].map((t) => t.value.slice(0, 30)).join('|') + ' :: ' + [...document.querySelectorAll('.toast')].map((t) => t.textContent).join('|')"))))
    w.close()
    del w3
    httpd.shutdown()
    for s in list(app.sessions.values()):
        s.close()
    print("\nALL OK")


if __name__ == "__main__":
    main()
