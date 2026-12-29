"""Main application window."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QLocale, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QDockWidget, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QTabWidget, QToolBar)

from .. import __version__, __author__, __copyright__, drivers
from ..core import config
from ..core import model as M
from ..core.completion import MetadataCache
from ..core.model import DbObject
from .common import Worker, confirm, error_box, icon
from .dialogs import ConnectionDialog, SqlPreviewDialog, TableDesignerDialog
from .navigator import Navigator
from .object_tabs import ObjectEditorTab, TableTab
from .sql_tab import SqlEditorTab


class Session:
    """A saved connection and (when connected) its live driver."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.driver = None
        self.meta = None
        self.busy = False
        self.lock = threading.RLock()        # (a cross-database connection reads this connection from its thread)

    @property
    def name(self):
        return self.cfg.get("name") or "Povezava"

    @property
    def connected(self):
        return self.driver is not None and self.driver.connected

    def description(self):
        cls = drivers.BY_KEY.get(self.cfg.get("driver"))
        p = self.cfg.get("params", {})
        where = p.get("database") or p.get("folder") or p.get("file") or p.get("dsn") or ""
        host = p.get("host")
        return f"{cls.display if cls else '?'}\n{host + ': ' if host else ''}{where}"


class XdbHost:
    """What a cross-database connection needs of the program: its connections by id (the web server has the same)."""

    def __init__(self, window):
        self.window = window

    @property
    def sessions(self):
        return {x.cfg.get("id"): x for x in self.window.sessions}

    def api_connect(self, args):
        s = self.sessions.get(args.get("id"))
        if s is None:
            raise RuntimeError("Unknown connection")
        if not s.connected:
            raise RuntimeError(f"Connect to '{s.name}' first")
        return {}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = config.load_settings()
        self.dark = bool(self.settings.get("dark", False))
        self.setWindowTitle(f"Datakrator {__version__}")
        self.resize(1400, 900)
        self.sessions = [Session(c) for c in config.load_connections()]
        self._wait = 0

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(lambda i: self.close_tab(self.tabs.widget(i)))
        self.setCentralWidget(self.tabs)

        self.nav = Navigator(self)
        dock = QDockWidget("Navigator baz", self)
        dock.setObjectName("navigator")
        dock.setWidget(self.nav)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.nav_dock = dock

        self.logview = QPlainTextEdit()
        self.logview.setReadOnly(True)
        self.logview.setMaximumBlockCount(20000)
        dock2 = QDockWidget("Dnevnik SQL", self)
        dock2.setObjectName("log")
        dock2.setWidget(self.logview)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock2)
        self.log_dock = dock2

        self.busy_label = QLabel()
        self.conn_label = QLabel()
        self.statusBar().addPermanentWidget(self.busy_label)
        self.statusBar().addPermanentWidget(self.conn_label)
        self._busy_since = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

        self._build_actions()
        self.nav.rebuild(self.sessions)
        qs = QSettings("datakrator", "Datakrator")
        if qs.value("geometry"):
            self.restoreGeometry(qs.value("geometry"))
            self.restoreState(qs.value("state"))
        else:
            self.resizeDocks([dock], [320], Qt.Horizontal)
            self.resizeDocks([dock2], [120], Qt.Vertical)
        if not self.sessions:
            QTimer.singleShot(300, self.new_connection)

    # ================================================================== actions / menus
    def _act(self, menu, text, slot, shortcut=None, tip=None, toolbar=None):
        a = QAction(text, self)
        a.triggered.connect(lambda _checked=False: slot())
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setStatusTip(tip)
        menu.addAction(a)
        if toolbar is not None:
            toolbar.addAction(a)
        return a

    def _build_actions(self):
        mb = self.menuBar()
        tb = QToolBar("Glavna orodna vrstica")
        tb.setObjectName("main_toolbar")
        self.addToolBar(tb)

        m = mb.addMenu("&Datoteka")
        self._act(m, "Nova povezava…", self.new_connection, "Ctrl+N", toolbar=tb)
        self._act(m, "Nov SQL urejevalnik", lambda: self.open_sql_editor(), "Ctrl+T", toolbar=tb)
        self._act(m, "Odpri SQL datoteko…", self.open_sql_file, "Ctrl+O")
        m.addSeparator()
        self._act(m, "Zapri zavihek", lambda: self.close_tab(self.tabs.currentWidget()), "Ctrl+W")
        m.addSeparator()
        self._act(m, "Izhod", self.close, "Ctrl+Q")

        m = mb.addMenu("&Baza")
        tb.addSeparator()
        self._act(m, "Poveži", lambda: self._with_session(lambda s: self.connect_session(s, True)), toolbar=tb)
        self._act(m, "Prekini povezavo", lambda: self._with_session(self.disconnect_session), toolbar=tb)
        self._act(m, "Osveži metapodatke", lambda: self._with_session(self.metadata_changed), "Ctrl+R", toolbar=tb)
        m.addSeparator()
        self._act(m, "Uredi povezavo…", lambda: self._with_session(self.edit_connection))
        self._act(m, "Nova tabela…", lambda: self._with_session(lambda s: self.new_object(s, M.TABLE, None)))
        m.addSeparator()
        tb.addSeparator()
        self._act(m, "Commit", lambda: self._with_session(lambda s: self._txn(s, True)), toolbar=tb)
        self._act(m, "Rollback", lambda: self._with_session(lambda s: self._txn(s, False)), toolbar=tb)

        m = mb.addMenu("&Pogled")
        m.addAction(self.nav_dock.toggleViewAction())
        m.addAction(self.log_dock.toggleViewAction())
        m.addSeparator()
        a = QAction("Temna tema", self, checkable=True)
        a.setChecked(self.dark)
        a.toggled.connect(self.set_dark)
        m.addAction(a)
        a = QAction("Samodejno dopolnjevanje kode", self, checkable=True)
        a.setChecked(self.settings.get("auto_complete", True))
        a.toggled.connect(self._set_autocomplete)
        m.addAction(a)
        self._act(m, "Velikost strani pri branju…", self._set_page_size)

        m = mb.addMenu("Po&moč")
        self._act(m, "Bližnjice", self.show_shortcuts, "F1")
        self._act(m, "Navodila (v brskalniku)", self.open_guide, "Shift+F1")
        self._act(m, "Gonilniki", self.show_drivers)
        self._act(m, "O programu", self.about)

    def _with_session(self, fn):
        s = self.current_session()
        if s is None:
            self.status("Najprej izberite povezavo v navigatorju.")
            return
        fn(s)

    def current_session(self):
        w = self.tabs.currentWidget()
        if w is not None and hasattr(w, "session") and self.nav.tree.hasFocus() is False:
            return w.session
        return self.nav.current_session() or (w.session if w is not None and hasattr(w, "session") else None)

    def on_current_session(self, s):
        if s is None:
            self.conn_label.setText("")
            return
        if s.connected:
            ac = "autocommit" if s.driver.autocommit else "ROČNA TRANSAKCIJA"
            self.conn_label.setText(f"  {s.name} · {s.driver.server_version} · {ac}  ")
        else:
            self.conn_label.setText(f"  {s.name} (ni povezave)  ")

    def on_autocommit_changed(self, s):
        self.on_current_session(s)

    # ================================================================== status / async
    def status(self, msg, ms=6000):
        self.statusBar().showMessage(msg, ms)

    def set_wait(self, on):
        if on:
            self._wait += 1
            QApplication.setOverrideCursor(Qt.WaitCursor)
        elif self._wait > 0:
            self._wait -= 1
            QApplication.restoreOverrideCursor()

    def show_error(self, title, err):
        error_box(self, title, err)

    def _tick(self):
        if self._busy_since:
            self.busy_label.setText(f"  ⏳ {self._busy_label}  {time.time() - self._busy_since:.1f} s  ")

    def run_async(self, session, fn, on_done, label="Izvajam…", on_error=None):
        if session.busy:
            self.status("Povezava je zasedena.")
            return
        session.busy = True
        self._busy_since = time.time()
        self._busy_label = label
        self._timer.start(200)
        self._tick()

        def finish():
            session.busy = False
            self._busy_since = None
            self._timer.stop()
            self.busy_label.setText("")

        def done(result):
            finish()
            on_done(result)

        def failed(exc, tb):
            finish()
            self.log_sql(session, "", exc)
            if on_error:
                on_error(exc)
            self.show_error("Napaka", exc)

        Worker(fn, done, failed).start()

    def log_sql(self, session, sql, err=None):
        ts = time.strftime("%H:%M:%S")
        if sql:
            one = " ".join(sql.split())
            self.logview.appendPlainText(f"[{ts}] [{session.name}] {one[:2000]}")
        if err is not None:
            self.logview.appendPlainText(f"[{ts}] [{session.name}] ✖ {err}")

    # ================================================================== connections
    def save_connections(self):
        config.save_connections([s.cfg for s in self.sessions])

    def new_connection(self):
        dlg = ConnectionDialog(self, config.new_connection("firebird"))
        if dlg.exec():
            s = Session(dlg.result_config())
            self.sessions.append(s)
            self.save_connections()
            it = self.nav.add_session(s)
            self.nav.tree.setCurrentItem(it)
            self.connect_session(s, expand=True)

    def edit_connection(self, s):
        dlg = ConnectionDialog(self, s.cfg)
        if dlg.exec():
            s.cfg = dlg.result_config()
            self.save_connections()
            if s.connected and confirm(self, "Povezava", "Ponovno povežem z novimi nastavitvami?"):
                self.disconnect_session(s)
                self.connect_session(s, True)
            self.nav.refresh_session(s)

    def duplicate_connection(self, s):
        import copy
        import uuid
        c = copy.deepcopy(s.cfg)
        c["id"] = str(uuid.uuid4())
        c["name"] = s.name + " (kopija)"
        ns = Session(c)
        self.sessions.append(ns)
        self.save_connections()
        self.nav.add_session(ns)

    def delete_connection(self, s):
        if not confirm(self, "Izbriši povezavo", f"Izbrišem shranjeno povezavo '{s.name}'?"):
            return
        self.disconnect_session(s)
        self.sessions.remove(s)
        self.save_connections()
        it = self.nav.find_session_item(s)
        if it is not None:
            self.nav.tree.takeTopLevelItem(self.nav.tree.indexOfTopLevelItem(it))

    def connect_session(self, s, expand=False):
        if s.connected or s.busy:
            return
        params = dict(s.cfg.get("params", {}))
        cls = drivers.BY_KEY[s.cfg["driver"]]
        if any(p.kind == "password" for p in cls.params) and not s.cfg.get("save_password") \
                and not params.get("password") and s.cfg["driver"] not in ("dbase", "sqlite", "access") \
                and params.get("auth") != "Windows":
            pw, ok = QInputDialog.getText(self, "Geslo", f"Geslo za '{s.name}':", QLineEdit.Password)
            if not ok:
                return
            params["password"] = pw
        drv = cls()
        drv.autocommit = s.cfg.get("autocommit", True)
        if s.cfg["driver"] == "xdb":
            # the databases of the query are connected first, here (passwords asked as usual)
            for m in params.get("members") or []:
                ms = next((x for x in self.sessions if x.cfg.get("id") == m.get("conn")), None)
                if ms is not None and not ms.connected and ms.cfg.get("driver") != "xdb":
                    if not self.connect_now(ms):
                        return
            drv.bind_server(XdbHost(self))

        def job():
            drv.connect(params)
            return drv

        def done(d):
            s.driver = d
            s.meta = MetadataCache(d)
            self.log_sql(s, f"-- povezan: {d.server_version}")
            self.nav.refresh_session(s)
            it = self.nav.find_session_item(s)
            if expand and it is not None:
                it.setExpanded(True)
            self.on_current_session(s)
            for w in self._tabs_of(s):
                if isinstance(w, SqlEditorTab):
                    w.setup_connection()
            self.status(f"Povezan: {s.name}")

        self.run_async(s, job, done, label=f"Povezujem {s.name}…")

    def connect_now(self, s) -> bool:
        """Connects a session at once (for the members of a cross-database connection)."""
        params = dict(s.cfg.get("params", {}))
        cls = drivers.BY_KEY[s.cfg["driver"]]
        if any(p.kind == "password" for p in cls.params) and not s.cfg.get("save_password") \
                and not params.get("password") and s.cfg["driver"] not in ("dbase", "sqlite", "access") \
                and params.get("auth") != "Windows":
            pw, ok = QInputDialog.getText(self, "Geslo", f"Geslo za '{s.name}':", QLineEdit.Password)
            if not ok:
                return False
            params["password"] = pw
        d = cls()
        d.autocommit = s.cfg.get("autocommit", True)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            d.connect(params)
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self.show_error(f"Povezava {s.name}", e)
            return False
        QApplication.restoreOverrideCursor()
        s.driver = d
        s.meta = MetadataCache(d)
        self.log_sql(s, f"-- povezan: {d.server_version}")
        self.nav.refresh_session(s)
        return True

    def disconnect_session(self, s):
        if not s.connected:
            return
        if s.busy:
            self.status("Povezava je zasedena.")
            return
        for w in list(self._tabs_of(s)):
            if not isinstance(w, SqlEditorTab):
                if not self.close_tab(w):
                    return
            elif hasattr(w, "closing"):
                w.closing()
        if not s.driver.autocommit and confirm(self, "Transakcija", "Potrdim (COMMIT) odprto transakcijo pred prekinitvijo?"):
            try:
                s.driver.commit()
            except Exception as e:  # noqa: BLE001
                self.show_error("Commit", e)
        s.driver.close()
        s.driver = None
        s.meta = None
        self.nav.refresh_session(s)
        self.on_current_session(s)
        self.log_sql(s, "-- povezava prekinjena")

    def _txn(self, s, commit):
        if not s.connected:
            return
        try:
            s.driver.commit() if commit else s.driver.rollback()
            self.log_sql(s, "COMMIT" if commit else "ROLLBACK")
            self.status("Transakcija potrjena." if commit else "Transakcija razveljavljena.")
        except Exception as e:  # noqa: BLE001
            self.show_error("Transakcija", e)

    def metadata_changed(self, s):
        if s is None or not s.connected:
            return
        s.meta.clear()
        self.nav.refresh_session(s)

    # ================================================================== tabs
    def _tabs_of(self, s):
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if getattr(w, "session", None) is s:
                yield w

    def _add_tab(self, w, ic, title):
        i = self.tabs.addTab(w, ic, title)
        self.tabs.setCurrentIndex(i)
        self.tabs.setTabToolTip(i, f"{w.session.name}: {title}")
        return w

    def refresh_tab_title(self, w):
        i = self.tabs.indexOf(w)
        if i >= 0 and hasattr(w, "title"):
            self.tabs.setTabText(i, w.title())

    def close_tab(self, w):
        if w is None:
            return True
        if hasattr(w, "can_close") and not w.can_close():
            return False
        if hasattr(w, "closing"):
            w.closing()
        i = self.tabs.indexOf(w)
        if i >= 0:
            self.tabs.removeTab(i)
        w.deleteLater()
        return True

    def ask_save(self, tab):
        r = QMessageBox.question(self, "Shrani", f"Shranim spremembe v '{tab.title().rstrip(' *')}'?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return tab.save_file()
        return r == QMessageBox.Discard

    def _need(self, s):
        if s is None:
            self.status("Najprej izberite povezavo.")
            return False
        if not s.connected:
            self.status(f"Povezava '{s.name}' ni vzpostavljena – dvokliknite jo v navigatorju.")
            return False
        return True

    def open_sql_editor(self, s=None, text="", schema=None, path=None):
        s = s or self.current_session()
        if not self._need(s):
            return None
        tab = SqlEditorTab(self, s, text, path)
        tab.editor.auto_complete = self.settings.get("auto_complete", True)
        tab.titleChanged.connect(lambda w, _t: self.refresh_tab_title(w))
        if schema:
            tab.schema.setCurrentText(schema)
        self._add_tab(tab, icon("sql"), tab.title())
        tab.editor.setFocus()
        return tab

    def open_sql_file(self):
        from PySide6.QtWidgets import QFileDialog
        s = self.current_session()
        if not self._need(s):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Odpri SQL", "", "SQL (*.sql);;Vse (*)")
        if path:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.open_sql_editor(s, f.read(), path=path)

    def insert_text_in_editor(self, text):
        w = self.tabs.currentWidget()
        if isinstance(w, SqlEditorTab):
            w.editor.insertPlainText(text)
            w.editor.setFocus()

    def _find_tab(self, s, obj, cls):
        for w in self._tabs_of(s):
            if isinstance(w, cls) and w.obj.name == obj.name and w.obj.type == obj.type and w.obj.schema == obj.schema:
                return w
        return None

    def open_object(self, s, obj: DbObject, source=False):
        if not self._need(s):
            return
        cls = TableTab if obj.type in M.DATA_TYPES else ObjectEditorTab
        w = self._find_tab(s, obj, cls)
        if w is None:
            self.set_wait(True)
            try:
                w = cls(self, s, obj)
            except Exception as e:  # noqa: BLE001
                self.set_wait(False)
                self.show_error("Napaka pri odpiranju", e)
                return
            self.set_wait(False)
            self._add_tab(w, icon(obj.type), w.title())
        else:
            self.tabs.setCurrentWidget(w)
        if source and isinstance(w, TableTab):
            for i in range(w.tabs.count()):
                if w.tabs.tabText(i) in ("Definicija", "DDL"):
                    w.tabs.setCurrentIndex(i)
                    break

    def new_object(self, s, otype, schema=None):
        if not self._need(s):
            return
        schema = schema or (s.driver.default_schema() if s.driver.supports_schemas else None)
        if otype == M.TABLE:
            dlg = TableDesignerDialog(self, s.driver, schema)
            if not dlg.exec():
                return
            prev = SqlPreviewDialog(self, dlg.statements(), "Nova tabela")
            if prev.exec() and self.execute_script(s, prev.sql()):
                self.metadata_changed(s)
                name = dlg.name.text().strip()
                self.open_object(s, DbObject(s.driver.normalize_ident(name) if '"' not in name else name.strip('"'),
                                             M.TABLE, schema))
            return
        w = ObjectEditorTab(self, s, DbObject(None, otype, schema), new_type=otype)
        self._add_tab(w, icon(otype), w.title())

    def drop_object(self, s, obj):
        if not self._need(s):
            return False
        try:
            stmts = s.driver.drop_sql(obj)
        except Exception as e:  # noqa: BLE001
            self.show_error("Izbriši", e)
            return False
        dlg = SqlPreviewDialog(self, stmts, f"Izbriši {obj.type} {obj.name}",
                               sep="\nGO\n" if s.driver.dialect == "mssql" else ";\n\n")
        if not dlg.exec():
            return False
        if self.execute_script(s, dlg.sql()):
            for w in list(self._tabs_of(s)):
                o = getattr(w, "obj", None)
                if o is not None and o is not obj and o.name == obj.name and o.type == obj.type:
                    self.close_tab(w)
            self.metadata_changed(s)
            return True
        return False

    def execute_script(self, s, text) -> bool:
        """Run a (DDL) script synchronously; returns True on success."""
        if s.busy:
            self.status("Povezava je zasedena.")
            return False
        d = s.driver
        self.set_wait(True)
        try:
            for st in d.split(text):
                self.log_sql(s, st.text)
                d.run(st.text)
        except Exception as e:  # noqa: BLE001
            self.set_wait(False)
            self.log_sql(s, "", e)
            self.show_error("Napaka pri izvajanju", e)
            return False
        self.set_wait(False)
        return True

    def generate_sql(self, s, obj, kind):
        if not self._need(s):
            return
        d = s.driver
        q = d.qname(obj.name, obj.schema)
        try:
            if kind == "DDL":
                text = d.get_ddl(obj)
            elif kind == "CALL":
                text = {"mssql": f"EXEC {q}", "mysql": f"CALL {q}()", "postgres": f"CALL {q}()",
                        "oracle": f"BEGIN\n  {q};\nEND;", "firebird": f"EXECUTE PROCEDURE {q}"}.get(d.dialect, f"CALL {q}")
                if obj.type == M.FUNCTION:
                    text = f"SELECT {q}()" + (" FROM DUAL" if d.dialect == "oracle" else
                                              " FROM RDB$DATABASE" if d.dialect == "firebird" else "")
                elif d.dialect == "firebird":
                    text = f"SELECT * FROM {q}\n-- ali: EXECUTE PROCEDURE {q}"
            else:
                cols = d.get_columns(obj.name, obj.schema)
                names = [d.quote(c.name) for c in cols]
                pk = [d.quote(c.name) for c in cols if c.pk] or names[:1]
                if kind == "SELECT":
                    text = "SELECT " + ",\n       ".join(names) + f"\nFROM {q}"
                elif kind == "INSERT":
                    text = (f"INSERT INTO {q} (\n  " + ",\n  ".join(names) + "\n) VALUES (\n  " +
                            ",\n  ".join(f"/* {c.name} {c.type} */ NULL" for c in cols) + "\n)")
                elif kind == "UPDATE":
                    text = (f"UPDATE {q} SET\n  " + ",\n  ".join(f"{n} = NULL" for n in names if n not in pk) +
                            "\nWHERE " + " AND ".join(f"{p} = NULL" for p in pk))
                else:
                    text = f"DELETE FROM {q}\nWHERE " + " AND ".join(f"{p} = NULL" for p in pk)
        except Exception as e:  # noqa: BLE001
            self.show_error("Generiranje SQL", e)
            return
        self.open_sql_editor(s, text)

    # ================================================================== view / help
    def set_dark(self, on):
        self.dark = on
        self.settings["dark"] = on
        config.save_settings(self.settings)
        apply_theme(QApplication.instance(), on)
        self.status("Tema spremenjena – barve urejevalnika veljajo za novo odprte zavihke.")

    def _set_autocomplete(self, on):
        self.settings["auto_complete"] = on
        config.save_settings(self.settings)
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, SqlEditorTab):
                w.editor.auto_complete = on

    def _set_page_size(self):
        n, ok = QInputDialog.getInt(self, "Velikost strani", "Število vrstic, ki se naložijo naenkrat:",
                                    self.settings.get("page_size", 500), 10, 1000000)
        if ok:
            self.settings["page_size"] = n
            config.save_settings(self.settings)

    def guide_page(self) -> str:
        """the page of the user guide for the current work (the same pages as in the web interface)"""
        import os
        w = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        s = getattr(w, "session", None)
        drv = (s.cfg.get("driver") if s is not None else "") or ""
        page = "index"
        if isinstance(w, SqlEditorTab):
            page = {"xdb": "cross-database", "csv": "files", "excel": "files"}.get(drv, "sql-editor")
        elif isinstance(w, TableTab):
            page = "grid"
        elif isinstance(w, ObjectEditorTab):
            page = "structure"
        lang = "sl" if (QLocale.system().name() or "").lower().startswith("sl") else "en"
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "static", "docs")
        return os.path.join(root, lang, page + ".html")

    def open_guide(self):
        path = self.guide_page()
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.information(self, "Navodila", f"Navodila so v datoteki:\n{path}")

    def show_shortcuts(self):
        QMessageBox.information(self, "Bližnjice", (
            "SQL urejevalnik\n"
            "  F9 / Ctrl+Enter\tizvedi trenutni stavek ali izbor\n"
            "  F5 / Ctrl+Shift+Enter\tizvedi celotno skripto\n"
            "  Ctrl+L\t\tnačrt izvajanja\n"
            "  Ctrl+Space\t\tdopolnjevanje kode\n"
            "  Ctrl+/\t\tzakomentiraj / odkomentiraj\n"
            "  Ctrl+F, F3\t\tiskanje\n"
            "  Ctrl+U / Ctrl+Shift+U\tmale / velike črke\n"
            "  Ctrl+S\t\tshrani datoteko\n\n"
            "Urejanje podatkov\n"
            "  Insert\t\tnova vrstica\n"
            "  Ctrl+Del\t\tbriši vrstice\n"
            "  Ctrl+0\t\tnastavi NULL\n"
            "  Ctrl+S\t\tshrani spremembe\n"
            "  F5\t\tosveži\n\n"
            "Splošno\n"
            "  Ctrl+N nova povezava · Ctrl+T nov SQL urejevalnik · Ctrl+W zapri zavihek · Ctrl+R osveži"))

    def show_drivers(self):
        import importlib.util
        lines = []
        mods = {"firebird": ["firebird.driver", "fdb"], "mssql": ["pyodbc", "pymssql"], "mysql": ["pymysql", "mysql.connector"],
                "postgres": ["psycopg2", "psycopg"], "oracle": ["oracledb", "cx_Oracle"], "access": ["pyodbc"],
                "odbc": ["pyodbc"], "dbase": [], "sqlite": [], "xdb": ["apsw"]}
        for cls in drivers.DRIVERS:
            found = [m for m in mods.get(cls.key, []) if _has_module(importlib.util, m)]
            ok = not mods.get(cls.key) or found
            lines.append(f"{'✔' if ok else '✖'}  {cls.display}: " +
                         (", ".join(found) if found else ("vgrajeno" if not mods.get(cls.key) else cls.module_hint)))
        QMessageBox.information(self, "Gonilniki", "\n".join(lines))

    def about(self):
        QMessageBox.about(self, "O programu", (
            f"<h3>Datakrator {__version__}</h3>"
            "<p><i>Vladajte svojim podatkom.</i> Orodje za delo z bazami podatkov.</p>"
            "<p>Podprte baze: Firebird/InterBase, MS SQL Server, MySQL/MariaDB, PostgreSQL, Oracle, "
            "MS Access, dBase/FoxPro (DBF), SQLite in poljubna ODBC povezava.</p>"
            "<p>Python + PySide6 (Qt).</p>"
            f"<p>Avtor: <b>{__author__}</b><br>{__copyright__}</p>"))

    # ================================================================== closing
    def closeEvent(self, e):
        for i in reversed(range(self.tabs.count())):
            w = self.tabs.widget(i)
            if hasattr(w, "can_close") and not w.can_close():
                e.ignore()
                return
        for s in self.sessions:
            if s.connected:
                if not s.driver.autocommit:
                    r = QMessageBox.question(self, "Transakcija", f"'{s.name}': potrdim odprto transakcijo (COMMIT)?",
                                             QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                    if r == QMessageBox.Cancel:
                        e.ignore()
                        return
                    try:
                        s.driver.commit() if r == QMessageBox.Yes else s.driver.rollback()
                    except Exception:
                        pass
                for w in self._tabs_of(s):
                    if hasattr(w, "closing"):
                        w.closing()
                s.driver.close()
        qs = QSettings("datakrator", "Datakrator")
        qs.setValue("geometry", self.saveGeometry())
        qs.setValue("state", self.saveState())
        e.accept()


def _has_module(util, name):
    try:
        return util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def apply_theme(app, dark):
    app.setStyle("Fusion")
    if not dark:
        app.setPalette(app.style().standardPalette())
        return
    p = QPalette()
    base, alt, text = QColor(37, 37, 38), QColor(45, 45, 48), QColor(220, 220, 220)
    p.setColor(QPalette.Window, alt)
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, base)
    p.setColor(QPalette.AlternateBase, QColor(42, 42, 44))
    p.setColor(QPalette.ToolTipBase, alt)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, alt)
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.Highlight, QColor(38, 79, 120))
    p.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.Link, QColor(86, 156, 214))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(120, 120, 120))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(120, 120, 120))
    app.setPalette(p)
