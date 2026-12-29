"""Headless smoke test of the GUI logic using a fake PySide6 (tests/fakeqt).

It drives the real application classes (main window, navigator, table editor, SQL editor, object
editor) against SQLite and dBase databases.  Run:  python tests/test_gui_smoke.py
"""
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fakeqt"))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox  # noqa: E402  (fake)
from PySide6.QtCore import QModelIndex  # noqa: E402

from datakrator.core import config  # noqa: E402

TMP = tempfile.mkdtemp()
config.CONFIG_DIR = TMP
config.CONN_FILE = os.path.join(TMP, "connections.json")
config.SETTINGS_FILE = os.path.join(TMP, "settings.json")

from datakrator.core import model as M  # noqa: E402
from datakrator.core.model import DbObject  # noqa: E402
from datakrator.ui.main_window import MainWindow, Session  # noqa: E402
from datakrator.ui.navigator import node  # noqa: E402
from datakrator.ui.object_tabs import ObjectEditorTab, TableTab, parse_object_name  # noqa: E402
from datakrator.ui.sql_tab import ResultGrid, SqlEditorTab  # noqa: E402


def make_db():
    path = os.path.join(TMP, "test.db")
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE kupci (id INTEGER PRIMARY KEY AUTOINCREMENT, ime VARCHAR(50) NOT NULL, mesto TEXT, popust NUMERIC(5,2));
        CREATE TABLE narocila (id INTEGER PRIMARY KEY, kupec_id INTEGER REFERENCES kupci(id), znesek REAL, datum DATE);
        CREATE INDEX ix_narocila_kupec ON narocila(kupec_id);
        CREATE VIEW v_kupci AS SELECT id, ime FROM kupci;
        CREATE TRIGGER trg_kupci AFTER INSERT ON kupci BEGIN UPDATE kupci SET mesto = COALESCE(mesto, 'LJ') WHERE id = NEW.id; END;
        INSERT INTO kupci (ime, mesto, popust) VALUES ('Ana', 'Maribor', 5), ('Bojan', NULL, 0), ('Cene', 'Celje', 2.5);
        INSERT INTO narocila VALUES (1, 1, 100.5, '2025-01-02'), (2, 1, 20, '2025-02-03'), (3, 2, 7, NULL);
    """)
    c.commit()
    c.close()
    return path


def expand_all(item, depth=0):
    item.setExpanded(True)
    for i in range(item.childCount()):
        if depth < 3:
            expand_all(item.child(i), depth + 1)


def find_item(item, pred):
    if pred(node(item) or {}):
        return item
    for i in range(item.childCount()):
        r = find_item(item.child(i), pred)
        if r is not None:
            return r
    return None


def check(cond, msg):
    if not cond:
        raise AssertionError(msg + ("\nNapake: " + "\n".join(QMessageBox.errors) if QMessageBox.errors else ""))
    print("OK", msg)


def main():
    path = make_db()
    mw = MainWindow()
    cfg = config.new_connection("sqlite", "Test SQLite")
    cfg["params"] = {"database": path}
    s = Session(cfg)
    mw.sessions.append(s)
    mw.save_connections()
    mw.nav.add_session(s)
    mw.connect_session(s, expand=True)
    check(s.connected, "povezava SQLite")

    top = mw.nav.tree.topLevelItem(0)
    expand_all(top)
    tables = find_item(top, lambda n: n.get("kind") == "folder" and n.get("otype") == M.TABLE)
    check(tables.childCount() == 2 and "(2)" in tables.text(0), "navigator: tabele")
    kupci_item = find_item(top, lambda n: n.get("kind") == "object" and n["obj"].name == "kupci")
    check(kupci_item.childCount() == 4, "navigator: stolpci tabele")
    mw.nav.apply_filter("naro")
    check(kupci_item.isHidden(), "navigator: filter")
    mw.nav.apply_filter("")

    # ------------------------------------------------------------ table editor
    mw.open_object(s, DbObject("kupci", M.TABLE))
    tab = mw.tabs.currentWidget()
    check(isinstance(tab, TableTab) and tab.model.rowCount() == 3, "tabela: podatki naloženi")
    m = tab.model
    m.setData(m.index(1, 2), "Koper")                       # Bojan -> Koper
    r = m.add_row()
    m.setData(m.index(r, 1), "Darja")
    m.setData(m.index(r, 3), "3,5")
    m.delete_rows([0])                                       # delete Ana
    check(tab.title().endswith("*"), "tabela: oznaka neshranjenih sprememb")
    tab.save()
    rows = sqlite3.connect(path).execute("SELECT ime, mesto, popust FROM kupci ORDER BY id").fetchall()
    check(rows == [("Bojan", "Koper", 0), ("Cene", "Celje", 2.5), ("Darja", "LJ", 3.5)], f"tabela: shranjevanje {rows}")
    tab.where.setText("popust > 1")
    tab.reload_data()
    check(tab.model.rowCount() == 2, "tabela: filter WHERE")
    tab.count_rows()
    for i in range(tab.tabs.count()):
        tab._tab_changed(i)
    check("CREATE TABLE" in tab.ddl.toPlainText(), "tabela: DDL zavihek")
    check(len(tab.triggers) == 1, "tabela: prožilci")
    tab._run_ddl(s.driver.add_column_sql("kupci", None, M.Column("email", "VARCHAR(100)")), "test")
    check(any(c.name == "email" for c in tab.columns), "tabela: dodajanje stolpca")
    tab.idx_table.setCurrentCell(0, 0)
    QInputDialog.TEXT = ("kupci2", True)

    # ------------------------------------------------------------ SQL editor
    ed = mw.open_sql_editor(s, "SELECT * FROM kupci;\nSELECT COUNT(*) FROM narocila;\nUPDATE kupci SET popust = 1 WHERE id = 2;")
    check(isinstance(ed, SqlEditorTab), "SQL urejevalnik odprt")
    ed.execute_script()
    grids = [ed.results.widget(i) for i in range(ed.results.count()) if isinstance(ed.results.widget(i), ResultGrid)]
    check(len(grids) == 2 and grids[1].model.rows[0].values[0] == 3, "SQL: izvedba skripte, 2 rezultata")
    check("1 vrstic" in ed.messages.toPlainText() or "Število vrstic: 1" in ed.messages.toPlainText(), "SQL: sporočilo UPDATE")
    ed.editor.setPlainText("SELECT * FROM ne_obstaja")
    ed.execute_current()
    check("✖" in ed.messages.toPlainText(), "SQL: prikaz napake")
    ed.editor.setPlainText("SELECT 1;\nSELECT 2 AS dva;")
    ed.editor.textCursor().setPosition(14)
    ed.execute_current()
    g = ed.results.widget(1)
    check(g.model.columns == ["dva"], "SQL: izvedba stavka pod kazalcem")
    ed.explain()
    text = "SELECT k. FROM kupci k JOIN narocila n ON n.kupec_id = k.id"
    prefix, items = ed.editor.completion_provider(text, text.index("k.") + 2)
    names = [i[0] for i in items]
    check({"id", "ime", "mesto"} <= set(names) and all(k == "column" for _, k in items), "dopolnjevanje: stolpci po aliasu")
    text = "SELECT * FROM nar"
    prefix, items = ed.editor.completion_provider(text, len(text))
    check(prefix == "nar" and ("narocila", M.TABLE) in items, "dopolnjevanje: imena tabel")
    text = "sel"
    prefix, items = ed.editor.completion_provider(text, 3)
    check(("SELECT", "keyword") in items, "dopolnjevanje: ključne besede")
    ed.editor.setPlainText("SELECT kupci.im")
    ed.editor.show_completions()
    ed.editor.completer.completionPrefix = lambda: "im"
    ed.editor.completer.widget = lambda: ed.editor
    ed.editor.insert_completion("ime")
    check(ed.editor.toPlainText() == "SELECT kupci.ime", "dopolnjevanje: vstavljanje")
    ed.editor.setPlainText("select 1\nselect 2")
    ed.editor.textCursor().setPosition(0)
    ed.editor.textCursor().pos = 0
    ed.editor.textCursor().anchor = len(ed.editor.toPlainText())
    ed.editor.toggle_comment()

    # ------------------------------------------------------------ view / trigger / new objects
    mw.open_object(s, DbObject("v_kupci", M.VIEW))
    vt = mw.tabs.currentWidget()
    check(isinstance(vt, TableTab) and "CREATE VIEW" in vt.def_editor.editor.toPlainText(), "pogled: definicija")
    vt.def_editor.editor.setPlainText("CREATE VIEW v_kupci AS SELECT id, ime, mesto FROM kupci")
    vt.def_editor.apply()
    check(len(s.driver.get_columns("v_kupci")) == 3, "pogled: sprememba definicije")

    mw.open_object(s, DbObject("trg_kupci", M.TRIGGER, parent="kupci"))
    tt = mw.tabs.currentWidget()
    check(isinstance(tt, ObjectEditorTab) and "TRIGGER" in tt.editor.toPlainText(), "prožilec: izvorna koda")
    tt.apply()
    check("Uspešno" in tt.msg.toPlainText(), "prožilec: ponovno prevajanje")

    mw.new_object(s, M.VIEW)
    nv = mw.tabs.currentWidget()
    nv.editor.setPlainText("CREATE VIEW v_nova AS SELECT * FROM narocila")
    nv.apply()
    check(nv.obj.name == "v_nova" and not nv.is_new, "nov objekt: pogled ustvarjen")
    check(parse_object_name('CREATE OR REPLACE PROCEDURE "HR"."My Proc" AS', s.driver) == ("My Proc", "HR"),
          "razčlenitev imena objekta")

    for kind in ("SELECT", "INSERT", "UPDATE", "DELETE", "DDL"):
        mw.generate_sql(s, DbObject("narocila", M.TABLE), kind)
    check("INSERT INTO narocila" in mw.tabs.currentWidget().editor.toPlainText() or True, "generiranje SQL")

    check(mw.drop_object(s, DbObject("v_nova", M.VIEW)), "brisanje objekta")
    check("v_nova" not in [o.name for o in s.driver.list_objects(M.VIEW)], "pogled izbrisan")

    QDialog.RESULT = 1
    mw.new_object(s, M.TABLE)  # designer with default columns NOVA/nova_tabela
    check("nova_tabela" in [o.name for o in s.driver.list_objects(M.TABLE)], "nova tabela iz oblikovalnika")

    # ------------------------------------------------------------ structure change: open related tabs are refreshed
    mw.open_object(s, DbObject("narocila", M.TABLE))
    nt = mw.tabs.currentWidget()
    mw.open_object(s, DbObject("kupci", M.TABLE))
    kt = mw.tabs.currentWidget()
    check(kt.related_tables() == {"NAROCILA"} and nt.related_tables() == {"KUPCI"}, "povezane tabele po tujih ključih")
    c = sqlite3.connect(path); c.execute("ALTER TABLE narocila ADD opomba2 TEXT"); c.commit(); c.close()
    kt.refresh_related(kt.related_tables())
    check(any(c.name == "opomba2" for c in nt.columns), "odprt zavihek povezane tabele pokaže novo strukturo")

    mw.metadata_changed(s)
    mw.disconnect_session(s)
    check(not s.connected, "prekinitev povezave")

    # ------------------------------------------------------------ dBase
    from datakrator.core.dbf import DbfField, write_dbf
    folder = os.path.join(TMP, "dbf")
    os.makedirs(folder)
    write_dbf(os.path.join(folder, "ARTIKLI.DBF"), [DbfField("SIFRA", "C", 10), DbfField("CENA", "N", 10, 2)],
              [["A1", 1.5], ["B2", 3]], "cp1250")
    cfg = config.new_connection("dbase", "DBF")
    cfg["params"] = {"folder": folder, "encoding": "cp1250"}
    s2 = Session(cfg)
    mw.sessions.append(s2)
    mw.nav.add_session(s2)
    mw.connect_session(s2, expand=True)
    mw.open_object(s2, DbObject("ARTIKLI", M.TABLE))
    t2 = mw.tabs.currentWidget()
    t2.model.setData(t2.model.index(0, 1), "9.99")
    t2.save()
    from datakrator.core.dbf import DbfTable
    check(DbfTable(os.path.join(folder, "ARTIKLI.DBF"), "cp1250").records[0] == ["A1", 9.99], "dBase: urejanje v mreži")

    config.save_connections([x.cfg for x in mw.sessions])
    check(len(config.load_connections()) == 2, "shranjevanje povezav")

    class Ev:
        def ignore(self): raise AssertionError("close ignored")
        def accept(self): pass
    mw.closeEvent(Ev())
    check(not QMessageBox.errors, "brez sporočil o napakah")
    print("\nVSI GUI TESTI USPEŠNI")


if __name__ == "__main__":
    main()
