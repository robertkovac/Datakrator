"""SQL editor tab: editor with completion + result grids + messages."""
from __future__ import annotations

import html
import os
import re
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSpinBox, QSplitter, QTabBar, QTabWidget, QToolBar, QVBoxLayout, QWidget)

from ..core.completion import CompletionProvider
from ..core.sqlsplit import statement_at
from .code_editor import CodeEditor
from .common import icon
from .grid import GridModel, GridView

DDL_RE = re.compile(r"^\s*(CREATE|ALTER|DROP|RENAME|RECREATE|COMMENT|TRUNCATE)\b", re.I)


def _reads(d) -> str:
    fn = getattr(d, "log_text", None)
    try:
        return fn() if callable(fn) else ""
    except Exception:  # noqa: BLE001
        return ""


class ResultGrid(QWidget):
    """Grid + status line + 'fetch all' button."""

    def __init__(self, main, session, parent=None):
        super().__init__(parent)
        self.main = main
        self.session = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = GridView(self)
        self.model = GridModel(self, dark=main.dark)
        self.model.can_fetch = lambda: not session.busy
        self.view.setModel(self.model)
        lay.addWidget(self.view)
        bar = QHBoxLayout()
        self.info = QLabel()
        self.more = QPushButton("Pridobi vse vrstice")
        self.more.clicked.connect(self.fetch_all)
        bar.addWidget(self.info)
        bar.addStretch()
        bar.addWidget(self.more)
        lay.addLayout(bar)
        self.model.rowsInserted.connect(self._update)
        self.model.modelReset.connect(self._update)

    def set_result(self, rs, driver, fetch_size, editable=False):
        self.close_cursor()
        self.model.set_result(rs, driver, fetch_size, editable)
        self.view.autosize()
        self._update()

    def fetch_all(self):
        if self.session.busy:
            self.main.status("Povezava je zasedena.")
            return
        self.main.set_wait(True)
        try:
            self.model.fetch_all()
        except Exception as e:  # noqa: BLE001
            self.main.show_error("Napaka pri branju", e)
        finally:
            self.main.set_wait(False)

    def _update(self, *_):
        rs = self.model.rs
        n = self.model.rowCount()
        more = bool(rs and rs.more)
        t = f"{n} vrstic" + (" (na voljo jih je še več – drsite navzdol)" if more else "")
        if rs and rs.elapsed:
            t += f"   ·   {rs.elapsed:.3f} s"
        self.info.setText(t)
        self.more.setVisible(more)

    def close_cursor(self):
        rs = self.model.rs
        if rs is not None and rs.cursor is not None:
            try:
                rs.cursor.close()
            except Exception:
                pass
            rs.cursor = None
            rs.more = False


class SqlEditorTab(QWidget):
    titleChanged = Signal(object, str)

    def __init__(self, main, session, text: str = "", path: str = None):
        super().__init__()
        self.main = main
        self.session = session
        self.path = path
        self._stop = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)

        tb = QToolBar()
        self.a_exec = tb.addAction("▶ Izvedi", self.execute_current)
        self.a_exec.setToolTip("Izvedi trenutni stavek ali izbor (F9, Ctrl+Enter)")
        a = tb.addAction("▶▶ Skripta", self.execute_script)
        a.setToolTip("Izvedi celotno skripto (F5, Ctrl+Shift+Enter)")
        a = tb.addAction("Načrt", self.explain)
        a.setToolTip("Prikaži načrt izvajanja (Ctrl+L)")
        a = tb.addAction("■ Ustavi", self.stop)
        a.setToolTip("Prekini izvajanje")
        tb.addSeparator()
        tb.addAction("Commit", self.commit).setToolTip("Potrdi transakcijo")
        tb.addAction("Rollback", self.rollback).setToolTip("Razveljavi transakcijo")
        self.autocommit = QCheckBox("Autocommit")
        self.autocommit.setChecked(session.driver.autocommit if session.driver else True)
        self.autocommit.toggled.connect(self._set_autocommit)
        tb.addWidget(self.autocommit)
        self.cont = QCheckBox("Nadaljuj ob napaki")
        tb.addWidget(self.cont)
        tb.addSeparator()
        tb.addWidget(QLabel(" Shema: "))
        self.schema = QComboBox()
        self.schema.setMinimumWidth(140)
        tb.addWidget(self.schema)
        tb.addWidget(QLabel("  Max vrstic/stran: "))
        self.page = QSpinBox()
        self.page.setRange(10, 100000)
        self.page.setValue(main.settings.get("page_size", 500))
        tb.addWidget(self.page)
        tb.addSeparator()
        tb.addAction("Odpri…", self.open_file)
        tb.addAction("Shrani", self.save_file)
        lay.addWidget(tb)

        split = QSplitter(Qt.Vertical)
        self.editor = CodeEditor(dark=main.dark)
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.editor.executeRequested.connect(self.execute_current)
        self.editor.executeScriptRequested.connect(self.execute_script)
        self.editor.document().modificationChanged.connect(lambda _m: self.titleChanged.emit(self, self.title()))
        split.addWidget(self.editor)
        self.results = QTabWidget()
        self.results.setTabsClosable(True)
        self.results.tabCloseRequested.connect(self._close_result)
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setMaximumBlockCount(5000)
        self.results.addTab(self.messages, "Sporočila")
        self.results.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        split.addWidget(self.results)
        split.setSizes([350, 300])
        lay.addWidget(split)

        for key, fn in (("F9", self.execute_current), ("F5", self.execute_script), ("Ctrl+L", self.explain),
                        ("Ctrl+S", self.save_file)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

        self.setup_connection()

    # ------------------------------------------------------------------ connection related
    def setup_connection(self):
        s = self.session
        d = s.driver
        self.schema.blockSignals(True)
        self.schema.clear()
        if d and d.supports_schemas:
            try:
                self.schema.addItems(s.meta.schemas())
                self.schema.setCurrentText(d.default_schema() or "")
            except Exception:
                pass
            self.schema.setEnabled(True)
        else:
            self.schema.setEnabled(False)
        self.schema.blockSignals(False)
        if not getattr(self, "_schema_hooked", False):      # (connected once: a disconnect of nothing warns)
            self.schema.currentTextChanged.connect(self._schema_changed)
            self._schema_hooked = True
        if d:
            self.editor.set_words(d.keywords(), d.functions)
            provider = CompletionProvider(s.meta, lambda: self.schema.currentText() or None)
            self.editor.completion_provider = provider.complete
            self.autocommit.blockSignals(True)
            self.autocommit.setChecked(d.autocommit)
            self.autocommit.blockSignals(False)

    def _schema_changed(self, name):
        d = self.session.driver
        if not name or not d or self.session.busy:
            return
        try:
            d.set_current_schema(name)
            self.log(f"Privzeta shema: {name}")
        except Exception as e:  # noqa: BLE001
            self.log(f"Shemo ni mogoče spremeniti: {e}", error=True)

    def _set_autocommit(self, on):
        d = self.session.driver
        if d:
            try:
                d.set_autocommit(on)
                self.main.on_autocommit_changed(self.session)
                self.log("Autocommit " + ("vklopljen" if on else "izklopljen – ne pozabite na Commit"))
            except Exception as e:  # noqa: BLE001
                self.log(str(e), error=True)

    def title(self) -> str:
        base = os.path.basename(self.path) if self.path else f"SQL – {self.session.name}"
        return base + (" *" if self.editor.document().isModified() else "")

    # ------------------------------------------------------------------ messages
    def log(self, text, error=False, sql=None):
        ts = time.strftime("%H:%M:%S")
        color = "#d04040" if error else ("#9a9a9a" if sql else None)
        t = html.escape(text).replace("\n", "<br>")
        if color:
            t = f'<span style="color:{color}">{t}</span>'
        self.messages.appendHtml(f'<span style="color:#888">[{ts}]</span> {t}')

    def _close_result(self, i):
        if i == 0:
            return
        w = self.results.widget(i)
        if isinstance(w, ResultGrid):
            w.close_cursor()
        self.results.removeTab(i)

    def _clear_results(self):
        while self.results.count() > 1:
            self._close_result(1)

    # ------------------------------------------------------------------ execution
    def _check(self):
        if not self.session.connected:
            self.main.status("Ni povezave z bazo.")
            return False
        if self.session.busy:
            self.main.status("Povezava je zasedena – počakajte, da se prejšnji ukaz zaključi.")
            return False
        return True

    def _statements(self, script: bool):
        d = self.session.driver
        c = self.editor.textCursor()
        if c.hasSelection():
            text, off = self.editor.selected_or_all()
            return [(s.text, s.start + off, s.end + off) for s in d.split(text)]
        text = self.editor.toPlainText()
        stmts = d.split(text)
        if script:
            return [(s.text, s.start, s.end) for s in stmts]
        s = statement_at(stmts, c.position())
        return [(s.text, s.start, s.end)] if s else []

    def execute_current(self):
        self._run(self._statements(False))

    def execute_script(self):
        self._run(self._statements(True))

    def _run(self, stmts):
        if not stmts or not self._check():
            return
        d = self.session.driver
        page = self.page.value()
        cont = self.cont.isChecked()
        self._stop = False
        if len(stmts) == 1:
            self.editor.mark_range(stmts[0][1], stmts[0][2])

        def job():
            out = []
            for text, a, b in stmts:
                if self._stop:
                    break
                t0 = time.perf_counter()
                try:
                    res = d.execute(text, max_rows=page)
                    out.append((text, a, b, res, None, time.perf_counter() - t0, _reads(d)))
                except Exception as e:  # noqa: BLE001
                    out.append((text, a, b, None, e, time.perf_counter() - t0, _reads(d)))
                    if not cont:
                        break
            return out

        self._clear_results()
        self.main.run_async(self.session, job, self._done, label=f"Izvajam {len(stmts)} stavek(ov)…")

    def _done(self, out):
        d = self.session.driver
        grids = 0
        ddl = False
        err_range = None
        for text, a, b, res, err, elapsed, reads in out:
            short = " ".join(text.split())[:150]
            self.main.log_sql(self.session, text, err)
            if reads:                                   # (a cross-database connection: what each database was asked)
                for line in reads.splitlines():
                    self.main.logview.appendPlainText(f"      {line}")
            if err is not None:
                self.log(f"{short}\n✖ {err}", error=True)
                err_range = (a, b)
                continue
            if DDL_RE.match(text):
                ddl = True
            for rs in res:
                if rs.columns:
                    grids += 1
                    if grids <= 30:
                        g = ResultGrid(self.main, self.session)
                        g.set_result(rs, d, self.page.value())
                        self.results.addTab(g, icon("sql"), f"Rezultat {grids}")
                    self.log(f"{short}\n✔ {len(rs.rows)}{'+' if rs.more else ''} vrstic  ({elapsed:.3f} s)", sql=True)
                else:
                    self.log(f"{short}\n✔ {rs.message}  ({elapsed:.3f} s)", sql=True)
        if err_range:
            self.editor.mark_range(err_range[0], err_range[1], "#5a2020" if self.main.dark else "#ffd6d6")
            self.results.setCurrentIndex(0)
        elif grids:
            self.results.setCurrentIndex(1)
        else:
            self.results.setCurrentIndex(0)
        if ddl:
            self.main.metadata_changed(self.session)

    def explain(self):
        if not self._check():
            return
        st = self._statements(False)
        if not st:
            return
        d = self.session.driver
        text = st[0][0]
        self.main.run_async(self.session, lambda: d.explain(text), self._explain_done,
                            label="Pripravljam načrt izvajanja…")

    def _explain_done(self, res):
        for rs in res:
            if rs.columns:
                g = ResultGrid(self.main, self.session)
                g.set_result(rs, self.session.driver, 10000)
                g.view.horizontalHeader().setStretchLastSection(True)
                i = self.results.addTab(g, "Načrt izvajanja")
                self.results.setCurrentIndex(i)
        self.log("Načrt izvajanja pripravljen.")

    def stop(self):
        self._stop = True
        if self.session.busy and self.session.driver:
            ok = self.session.driver.cancel()
            self.log("Zahteva za prekinitev poslana." if ok else "Ta gonilnik ne podpira prekinitve.")

    def commit(self):
        if self._check():
            try:
                self.session.driver.commit()
                self.log("COMMIT izveden.")
            except Exception as e:  # noqa: BLE001
                self.log(str(e), error=True)

    def rollback(self):
        if self._check():
            try:
                self.session.driver.rollback()
                self.log("ROLLBACK izveden.")
            except Exception as e:  # noqa: BLE001
                self.log(str(e), error=True)

    # ------------------------------------------------------------------ files
    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Odpri SQL", "", "SQL (*.sql);;Vse (*)")
        if path:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.editor.setPlainText(f.read())
            self.path = path
            self.editor.document().setModified(False)
            self.titleChanged.emit(self, self.title())

    def save_file(self):
        path = self.path
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Shrani SQL", "skripta.sql", "SQL (*.sql);;Vse (*)")
            if not path:
                return False
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.editor.toPlainText())
        self.path = path
        self.editor.document().setModified(False)
        self.titleChanged.emit(self, self.title())
        return True

    def can_close(self) -> bool:
        return not self.editor.document().isModified() or self.main.ask_save(self)

    def closing(self):
        for i in range(1, self.results.count()):
            w = self.results.widget(i)
            if isinstance(w, ResultGrid):
                w.close_cursor()
