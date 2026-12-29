"""The cross-database connection in the desktop program (real PySide6, offscreen).

dBase folder + CSV folder joined in one query; the members editor of the connection dialog.
Run:  QT_QPA_PLATFORM=offscreen python tests/qt_gui_xdb.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from datakrator.core import config  # noqa: E402

TMP = tempfile.mkdtemp()
config.CONFIG_DIR = TMP
config.CONN_FILE = os.path.join(TMP, "connections.json")
config.SETTINGS_FILE = os.path.join(TMP, "settings.json")
config.WORKSPACE_FILE = os.path.join(TMP, "workspaces.json")

from datakrator.core.dbf import DbfField, write_dbf  # noqa: E402
from datakrator.ui.dialogs import ConnectionDialog, MembersEditor  # noqa: E402
from datakrator.ui.main_window import MainWindow, Session  # noqa: E402
from datakrator.ui.sql_tab import ResultGrid  # noqa: E402

ERRORS = []


def check(cond, msg):
    if not cond:
        raise AssertionError(msg + (f"\nErrors: {ERRORS}" if ERRORS else ""))
    print("OK", msg)


def wait(pred, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if pred():
            return True
        time.sleep(0.02)
    return False


def main():
    app = QApplication.instance() or QApplication([])
    QMessageBox.critical = staticmethod(lambda *a, **k: ERRORS.append(a[2] if len(a) > 2 else a))
    QMessageBox.warning = staticmethod(lambda *a, **k: ERRORS.append(a[2] if len(a) > 2 else a))
    mw = MainWindow()
    mw.show_error = lambda title, e: ERRORS.append(f"{title}: {e}")

    folder = os.path.join(TMP, "dbf")
    os.makedirs(folder)
    write_dbf(os.path.join(folder, "ARTIKLI.DBF"), [DbfField("SIFRA", "C", 10), DbfField("CENA", "N", 10, 2)],
              [["A1", 1.5], ["B2", 3]], "cp1250")
    csvdir = os.path.join(TMP, "csv")
    os.makedirs(csvdir)
    with open(os.path.join(csvdir, "cene.csv"), "w", encoding="utf-8") as f:
        f.write("sifra;cena;velja\nA1;1,75;1.2.2026\nB2;3,20;15.3.2026\n")

    sessions = []
    for key, name, params in (("dbase", "DBF", {"folder": folder, "encoding": "cp1250"}), ("csv", "CSV", {"folder": csvdir})):
        cfg = config.new_connection(key, name)
        cfg["params"] = params
        s = Session(cfg)
        mw.sessions.append(s)
        mw.nav.add_session(s)
        sessions.append(s)
    s_dbf, s_csv = sessions

    dlg = ConnectionDialog(mw, config.new_connection("xdb", "Vse baze"))
    check(dlg.driver.findData("xdb") >= 0, "the desktop connection dialog offers Cross-database")
    check(dlg.driver.findData("csv") >= 0 and dlg.driver.findData("excel") >= 0, "… and CSV / Excel")
    ed = dlg.widgets["members"][1]
    check(isinstance(ed, MembersEditor) and ed.table.rowCount() == 2, "the members editor (two empty rows)")
    for row, sess in ((0, s_dbf), (1, s_csv)):
        combo = ed.table.cellWidget(row, 1)
        combo.setCurrentIndex(combo.findData(sess.cfg["id"]))
    check(ed.value() == [{"alias": "dbf", "conn": s_dbf.cfg["id"]}, {"alias": "csv", "conn": s_csv.cfg["id"]}],
          f"aliases suggested from the kind of the database {ed.value()}")
    xcfg = dlg.result_config()
    sx = Session(xcfg)
    mw.sessions.append(sx)
    mw.nav.add_session(sx)
    mw.connect_session(sx, expand=True)
    check(wait(lambda: sx.connected), f"the cross-database connection is connected {ERRORS}")
    check(s_dbf.connected and s_csv.connected, "its databases were connected first")

    sql = ("SELECT a.SIFRA, a.CENA, c.cena AS nova, c.velja FROM dbf.ARTIKLI a "
           "JOIN csv.cene c ON c.sifra = a.SIFRA ORDER BY a.SIFRA")
    tab = mw.open_sql_editor(sx, sql)
    tab.execute_current()
    check(wait(lambda: tab.results.count() > 1), f"the query ran {tab.messages.toPlainText()} {ERRORS}")
    g = tab.results.widget(1)
    rows = [list(r.values) for r in g.model.rows] if isinstance(g, ResultGrid) else None
    check(rows == [["A1", 1.5, 1.75, "2026-02-01"], ["B2", 3, 3.2, "2026-03-15"]], f"dBase JOIN CSV {rows}")
    log = mw.logview.toPlainText()
    check("Read from the databases" in log and "dbf:" in log and "csv:" in log, "the log shows what each database was asked")

    it = mw.nav.find_session_item(sx)
    names = []

    def walk(item):
        for i in range(item.childCount()):
            ch = item.child(i)
            names.append(ch.text(0))
            walk(ch)
    it.setExpanded(True)
    wait(lambda: it.childCount() > 0, 5)
    walk(it)
    check(any("dbf" in n for n in names) and any("csv" in n for n in names), f"the navigator shows the databases {names[:6]}")

    guide = mw.guide_page()
    check(guide.endswith("cross-database.html") and os.path.exists(guide), f"Pomoč ▸ Navodila: the guide of a cross-database query {guide}")

    config.save_connections([x.cfg for x in mw.sessions])
    saved = [c for c in config.load_connections() if c["driver"] == "xdb"]
    check(saved and saved[0]["params"]["members"] == ed.value(), "the connection is saved with its members")
    check(not ERRORS, f"no error messages {ERRORS}")
    if os.environ.get("DBW_SHOT"):                      # a picture of the window (for the notes of a release)
        mw.resize(1300, 820)
        mw.ensurePolished()
        mw.centralWidget().updateGeometry() if mw.centralWidget() else None
        mw.grab().save(os.environ["DBW_SHOT"])
    for t in list(mw._tabs_of(sx)):
        if hasattr(t, "closing"):
            t.closing()
    print("\nALL OK")


if __name__ == "__main__":
    main()
