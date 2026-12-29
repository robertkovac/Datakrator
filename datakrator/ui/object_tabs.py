"""Editors for database objects: table/view editor (data, structure, indexes, ...) and source editor."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QSplitter, QTabWidget, QToolBar, QVBoxLayout, QWidget)

from ..core import model as M
from ..core.model import DbObject
from ..core.values import coerce, is_binary
from .code_editor import CodeEditor
from .common import confirm, fill_table, icon, make_table_widget
from .dialogs import ColumnDialog, IndexDialog, SqlPreviewDialog
from .sql_tab import ResultGrid

NAME_RE = re.compile(
    r"CREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?(?:(?:NON)?EDITIONABLE\s+|DEFINER\s*=\s*\S+\s+|ALGORITHM\s*=\s*\w+\s+|"
    r"SQL\s+SECURITY\s+\w+\s+)*(?:MATERIALIZED\s+VIEW|VIEW|PROCEDURE|PROC|FUNCTION|TRIGGER|PACKAGE\s+BODY|PACKAGE|"
    r"SEQUENCE|GENERATOR|TYPE\s+BODY|TYPE|EVENT|DOMAIN|EXCEPTION|SYNONYM)\s+((?:[\w$#]+|\"[^\"]+\"|`[^`]+`|\[[^\]]+\])"
    r"(?:\s*\.\s*(?:[\w$#]+|\"[^\"]+\"|`[^`]+`|\[[^\]]+\]))?)", re.I)


def parse_object_name(source: str, driver):
    m = NAME_RE.search(source or "")
    if not m:
        return None, None
    parts = re.findall(r'[\w$#]+|"[^"]+"|`[^`]+`|\[[^\]]+\]', m.group(1))
    parts = [driver.normalize_ident(p) if p[0] not in "\"`[" else p[1:-1] for p in parts]
    return parts[-1], (parts[0] if len(parts) > 1 else None)


# ============================================================================ source editor
class ObjectEditorTab(QWidget):
    """Edit and (re)compile views, procedures, functions, triggers, packages ... or plain DDL."""

    def __init__(self, main, session, obj: DbObject, new_type: str = None, embedded=False):
        super().__init__()
        self.main = main
        self.session = session
        self.obj = obj
        self.is_new = obj.name is None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        tb = QToolBar()
        code = obj.type in M.CODE_TYPES
        tb.addAction("✔ Uveljavi" if code else "✔ Izvedi DDL", self.apply).setToolTip("Shrani spremembe v bazo (F9, Ctrl+S)")
        tb.addAction("↻ Osveži", self.reload).setToolTip("Ponovno naloži definicijo iz baze")
        tb.addAction("Odpri v SQL urejevalniku", self.to_sql)
        if not embedded:
            tb.addSeparator()
            tb.addAction("✖ Izbriši objekt", self.drop)
        lay.addWidget(tb)
        split = QSplitter(Qt.Vertical)
        self.editor = CodeEditor(dark=main.dark)
        d = session.driver
        self.editor.set_words(d.keywords(), d.functions)
        from ..core.completion import CompletionProvider
        self.editor.completion_provider = CompletionProvider(session.meta, lambda: obj.schema).complete
        split.addWidget(self.editor)
        self.msg = QPlainTextEdit()
        self.msg.setReadOnly(True)
        self.msg.setMaximumHeight(140)
        split.addWidget(self.msg)
        split.setSizes([500, 80])
        lay.addWidget(split)
        for key in ("F9", "Ctrl+S"):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(self.apply)
        self.editor.executeRequested.connect(self.apply)
        if self.is_new:
            self.editor.setPlainText(d.new_object_template(new_type or obj.type, obj.schema))
            self.editor.document().setModified(False)
        else:
            self.reload()

    def title(self):
        n = self.obj.name or f"nov {self.obj.type}"
        return n + (" *" if self.editor.document().isModified() else "")

    def reload(self):
        if self.is_new:
            return
        try:
            src = self.session.driver.object_source(self.obj)
        except Exception as e:  # noqa: BLE001
            src = f"-- Napaka pri branju definicije:\n-- {e}"
        self.editor.setPlainText(src)
        self.editor.document().setModified(False)

    def to_sql(self):
        self.main.open_sql_editor(self.session, self.editor.toPlainText())

    def apply(self):
        d = self.session.driver
        if self.session.busy:
            self.main.status("Povezava je zasedena.")
            return
        text = self.editor.toPlainText().strip()
        if not text:
            return
        code = self.obj.type in M.CODE_TYPES
        stmts = d.apply_source(self.obj if not self.is_new else DbObject(None, self.obj.type, self.obj.schema), text) \
            if code else [s.text for s in d.split(text)]
        self.main.set_wait(True)
        try:
            for s in stmts:
                self.main.log_sql(self.session, s)
                d.run(s)
        except Exception as e:  # noqa: BLE001
            self.main.set_wait(False)
            self.main.log_sql(self.session, "", e)
            self.msg.setPlainText(f"✖ Napaka:\n{e}")
            if not d.autocommit:
                self.msg.appendPlainText("(transakcija ni potrjena – po potrebi uporabite Rollback)")
            return
        self.main.set_wait(False)
        extra = ""
        try:
            extra = d.after_apply(self.obj, text)
        except Exception:
            pass
        if self.is_new:
            name, schema = parse_object_name(text, d)
            if name:
                self.obj.name = name
                self.obj.schema = schema or self.obj.schema
                self.is_new = False
        self.editor.document().setModified(False)
        self.msg.setPlainText(("⚠ " + extra) if extra else "✔ Uspešno uveljavljeno.")
        self.main.metadata_changed(self.session)
        self.main.refresh_tab_title(self)

    def drop(self):
        if self.is_new:
            return
        if self.main.drop_object(self.session, self.obj):
            self.main.close_tab(self)

    def can_close(self):
        return not self.editor.document().isModified() or confirm(
            self, "Zapri", "Spremembe niso uveljavljene. Zaprem vseeno?")


# ============================================================================ table / view
class TableTab(QWidget):
    def __init__(self, main, session, obj: DbObject):
        super().__init__()
        self.main = main
        self.session = session
        self.obj = obj
        self.driver = session.driver
        self.is_table = obj.type == M.TABLE
        self.columns = []
        self.key_cols = []
        self.indexes = []
        self.triggers = []
        self.def_editor = None
        self._loaded = set()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs)

        self._build_data_tab()
        if obj.type in (M.VIEW, M.MVIEW):
            self.def_editor = ObjectEditorTab(main, session, obj, embedded=True)
            self.tabs.addTab(self.def_editor, icon(obj.type), "Definicija")
        self._build_columns_tab()
        if self.is_table:
            self._build_indexes_tab()
            self.fk_table = make_table_widget()
            self.tabs.addTab(self.fk_table, "Tuji ključi")
            self._build_triggers_tab()
        self._build_ddl_tab()
        self.tabs.currentChanged.connect(self._tab_changed)
        self.load_structure()
        self.reload_data()

    def title(self):
        return self.obj.name + (" *" if self.model.pending() else "")

    # ------------------------------------------------------------------ data tab
    def _build_data_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("WHERE"))
        self.where = QLineEdit()
        self.where.setPlaceholderText("filter, npr.  CENA > 10 AND NAZIV LIKE 'A%'")
        self.where.returnPressed.connect(self.reload_data)
        bar.addWidget(self.where, 3)
        bar.addWidget(QLabel("ORDER BY"))
        self.order = QLineEdit()
        self.order.returnPressed.connect(self.reload_data)
        bar.addWidget(self.order, 1)
        v.addLayout(bar)
        tb = QToolBar()
        tb.addAction("↻ Osveži", self.reload_data).setToolTip("Ponovno naloži podatke (F5)")
        if self.obj.type == M.TABLE:
            tb.addSeparator()
            tb.addAction("+ Vrstica", self.add_row).setToolTip("Dodaj vrstico (Ins)")
            tb.addAction("− Briši", self.delete_rows).setToolTip("Označi izbrane vrstice za brisanje (Ctrl+Del)")
            tb.addAction("∅ NULL", self.set_null).setToolTip("Nastavi izbrane celice na NULL (Ctrl+0)")
            tb.addAction("✔ Shrani", self.save).setToolTip("Zapiši spremembe v bazo (Ctrl+S)")
            tb.addAction("✖ Prekliči", self.cancel_edits).setToolTip("Zavrzi neshranjene spremembe")
        tb.addSeparator()
        tb.addAction("Štej vrstice", self.count_rows)
        tb.addAction("Izvozi CSV…", lambda: self.grid.view.export_csv())
        tb.addAction("SELECT v SQL urejevalnik", self.to_sql)
        v.addWidget(tb)
        self.grid = ResultGrid(self.main, self.session)
        self.model = self.grid.model
        self.model.dataChanged.connect(lambda *_: self.main.refresh_tab_title(self))
        self.model.layoutChanged.connect(lambda *_: self.main.refresh_tab_title(self))
        self.model.rowsInserted.connect(lambda *_: self.main.refresh_tab_title(self))
        if self.obj.type == M.TABLE:
            self.grid.view.extra_menu = lambda m: (m.addAction("Nastavi NULL", self.set_null),
                                                   m.addAction("Briši vrstice", self.delete_rows))
        v.addWidget(self.grid)
        self.key_info = QLabel()
        self.key_info.setStyleSheet("color: gray;")
        v.addWidget(self.key_info)
        self.tabs.addTab(w, icon(self.obj.type), "Podatki")
        for key, fn in (("F5", self.reload_data), ("Ctrl+S", self.save), ("Insert", self.add_row),
                        ("Ctrl+Del", self.delete_rows), ("Ctrl+0", self.set_null)):
            sc = QShortcut(QKeySequence(key), w)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def reload_data(self):
        if self.model.pending() and not confirm(self, "Osveži", "Neshranjene spremembe bodo izgubljene. Nadaljujem?"):
            return
        if self.session.busy:
            self.main.status("Povezava je zasedena.")
            return
        d = self.driver
        sql = d.select_sql(self.obj.name, self.obj.schema, self.where.text(), self.order.text())
        page = self.main.settings.get("page_size", 500)
        self.main.log_sql(self.session, sql)
        self.main.run_async(self.session, lambda: d.execute(sql, max_rows=page)[0],
                            lambda rs: self._data_loaded(rs, page), label=f"Nalagam {self.obj.name}…",
                            on_error=lambda e: self.key_info.setText(f"Napaka: {e}"))

    def _data_loaded(self, rs, page):
        self.grid.set_result(rs, self.driver, page, editable=self.is_table)
        self.main.refresh_tab_title(self)

    def count_rows(self):
        if self.session.busy:
            return
        d = self.driver
        sql = d.count_sql(self.obj.name, self.obj.schema, self.where.text())
        self.main.run_async(self.session, lambda: d.scalar(sql),
                            lambda n: self.grid.info.setText(f"Skupno število vrstic: {n}"), label="Štejem vrstice…")

    def to_sql(self):
        self.main.open_sql_editor(self.session, self.driver.select_sql(self.obj.name, self.obj.schema,
                                                                       self.where.text(), self.order.text()))

    def add_row(self):
        if not self.is_table or not self.model.columns:
            return
        r = self.model.add_row()
        self.grid.view.scrollToBottom()
        self.grid.view.setCurrentIndex(self.model.index(r, 0))
        self.grid.view.edit(self.model.index(r, 0))

    def delete_rows(self):
        rows = {i.row() for i in self.grid.view.selectedIndexes()}
        if rows:
            self.model.delete_rows(rows)

    def set_null(self):
        self.model.set_null(self.grid.view.selectedIndexes())

    def cancel_edits(self):
        self.model.revert_all()
        self.main.refresh_tab_title(self)

    def save(self):
        pend = self.model.pending()
        if not pend:
            return
        d = self.driver
        cols = self.model.columns
        types = {c.name: c.type for c in self.columns}
        key = [k for k in self.key_cols if k in cols]
        if not key:
            key = [c for i, c in enumerate(cols)
                   if not any(is_binary(r.orig[i]) for r in pend if r.orig is not None)]
        kidx = [cols.index(k) for k in key]
        stmts = []
        try:
            for row in pend:
                if row.state == "deleted":
                    stmts.append(d.delete_row_sql(self.obj.name, self.obj.schema, key, [row.orig[i] for i in kidx]))
                elif row.state == "new":
                    vals = {c: coerce(v, types.get(c, "")) for c, v in zip(cols, row.values) if v is not None}
                    if vals:
                        stmts.append(d.insert_row_sql(self.obj.name, self.obj.schema, vals))
                elif row.state == "modified":
                    ch = {cols[i]: coerce(row.values[i], types.get(cols[i], ""), row.orig[i]) for i in sorted(row.changed)}
                    stmts.append(d.update_row_sql(self.obj.name, self.obj.schema, key, [row.orig[i] for i in kidx], ch))
        except ValueError as e:
            self.main.show_error("Neveljavna vrednost", e)
            return
        was_auto = d.autocommit
        self.main.set_wait(True)
        try:
            if was_auto:
                d.set_autocommit(False)
            for sql, params in stmts:
                self.main.log_sql(self.session, sql + "   -- " + repr(params)[:200])
                rc = d.run(sql, params)
                if rc == 0:
                    raise RuntimeError("Vrstica ni bila najdena (morda jo je vmes spremenil drug uporabnik).\n" + sql)
            if was_auto:
                d.commit()
        except Exception as e:  # noqa: BLE001
            if was_auto:
                try:
                    d.rollback()
                except Exception:
                    pass
            self.main.set_wait(False)
            self.main.show_error("Shranjevanje ni uspelo", e)
            return
        finally:
            if was_auto:
                try:
                    d.set_autocommit(True)
                except Exception:
                    pass
            self.main.set_wait(False)
        self.main.status(f"Shranjeno: {len(stmts)} sprememb." + ("" if was_auto else " (ne pozabite na COMMIT)"))
        self.model.accept_changes()
        self.reload_data()

    # ------------------------------------------------------------------ structure
    def _build_columns_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        if self.is_table:
            tb = QToolBar()
            tb.addAction("+ Dodaj stolpec", self.add_column)
            tb.addAction("✎ Uredi stolpec", self.edit_column)
            tb.addAction("− Izbriši stolpec", self.drop_column)
            tb.addSeparator()
            tb.addAction("Preimenuj tabelo…", self.rename_table)
            v.addWidget(tb)
        self.col_table = make_table_widget()
        if self.is_table:
            self.col_table.doubleClicked.connect(lambda *_: self.edit_column())
        v.addWidget(self.col_table)
        self.tabs.addTab(w, icon("column"), "Stolpci")

    def load_structure(self):
        d = self.driver
        try:
            self.columns = d.get_columns(self.obj.name, self.obj.schema)
        except Exception as e:  # noqa: BLE001
            self.columns = []
            self.main.status(f"Napaka pri branju stolpcev: {e}")
        try:
            self.key_cols = d.get_primary_key(self.obj.name, self.obj.schema) if self.is_table else []
        except Exception:
            self.key_cols = [c.name for c in self.columns if c.pk]
        fill_table(self.col_table, ["#", "Ime", "Tip", "NOT NULL", "Privzeto", "PK", "Auto", "Komentar"],
                   [(c.position or i + 1, c.name, c.type, not c.nullable, c.default, c.pk, c.autoinc, c.comment)
                    for i, c in enumerate(self.columns)])
        if self.is_table:
            if self.key_cols:
                self.key_info.setText("Primarni ključ: " + ", ".join(self.key_cols))
            else:
                self.key_info.setText("⚠ Tabela nima primarnega ključa – vrstice se pri urejanju identificirajo "
                                      "po vseh vrednostih.")
        self._loaded = set()

    def _tab_changed(self, i):
        name = self.tabs.tabText(i)
        if name in self._loaded:
            return
        self._loaded.add(name)
        d = self.driver
        try:
            if name == "Indeksi":
                self._load_indexes()
            elif name == "Tuji ključi":
                fks = d.get_foreign_keys(self.obj.name, self.obj.schema)
                fill_table(self.fk_table, ["Ime", "Stolpci", "Referenčna tabela", "Ref. stolpci", "ON DELETE", "ON UPDATE"],
                           [(f.name, ", ".join(f.columns), f.ref_table, ", ".join(f.ref_columns), f.on_delete, f.on_update)
                            for f in fks])
            elif name == "Prožilci":
                self._load_triggers()
            elif name == "DDL":
                self.ddl.setPlainText(d.get_ddl(self.obj))
        except Exception as e:  # noqa: BLE001
            self.main.status(f"Napaka: {e}")

    def _selected_column(self):
        r = self.col_table.currentRow()
        return self.columns[r] if 0 <= r < len(self.columns) else None

    def _run_ddl(self, statements, title):
        if not statements:
            return False
        d = self.driver
        dlg = SqlPreviewDialog(self, statements, title, sep="\nGO\n" if d.dialect == "mssql" else ";\n\n")
        if not dlg.exec():
            return False
        related = self.related_tables()
        ok = self.main.execute_script(self.session, dlg.sql())
        if ok:
            self.main.metadata_changed(self.session)
            self.load_structure()
            self.grid.close_cursor()
            self.model.revert_all()
            self.reload_data()
            self.refresh_related(related | self.related_tables())
        return ok

    def related_tables(self) -> set:
        """tables linked to this one by a foreign key (in either direction) – their structure shows this table"""
        out = set()
        if not self.is_table:
            return out
        try:
            out |= {fk.ref_table.upper() for fk in self.driver.get_foreign_keys(self.obj.name, self.obj.schema)}
        except Exception:      # noqa: BLE001
            pass
        try:
            out |= {r["table"].upper() for r in self.driver.get_referencing(self.obj.name, self.obj.schema)}
        except Exception:      # noqa: BLE001
            pass
        out.discard(self.obj.name.upper())
        return out

    def refresh_related(self, names: set):
        """show the new structure in the open tabs of related tables (their unsaved data changes are kept)"""
        done = []
        for w in self.main._tabs_of(self.session):
            if w is self or not isinstance(w, TableTab) or w.obj.name.upper() not in names:
                continue
            w.load_structure()
            if not w.model.pending():
                w.grid.close_cursor()
                w.reload_data()
            done.append(w.obj.name)
        if done:
            self.main.status("Osveženi odprti povezani zavihki: " + ", ".join(done))

    def add_column(self):
        dlg = ColumnDialog(self, self.driver)
        if dlg.exec():
            try:
                self._run_ddl(self.driver.add_column_sql(self.obj.name, self.obj.schema, dlg.column()), "Dodaj stolpec")
            except NotImplementedError as e:
                QMessageBox.information(self, "Ni podprto", str(e))

    def edit_column(self):
        c = self._selected_column()
        if not c:
            return
        dlg = ColumnDialog(self, self.driver, c)
        if dlg.exec():
            try:
                stmts = self.driver.alter_column_sql(self.obj.name, self.obj.schema, c, dlg.column())
            except NotImplementedError as e:
                QMessageBox.information(self, "Ni podprto", str(e))
                return
            if not stmts:
                self.main.status("Ni sprememb.")
                return
            self._run_ddl(stmts, "Spremeni stolpec")

    def drop_column(self):
        c = self._selected_column()
        if c and confirm(self, "Izbriši stolpec", f"Res izbrišem stolpec {c.name}? Podatki bodo izgubljeni."):
            self._run_ddl(self.driver.drop_column_sql(self.obj.name, self.obj.schema, c.name), "Izbriši stolpec")

    def rename_table(self):
        from PySide6.QtWidgets import QInputDialog
        new, ok = QInputDialog.getText(self, "Preimenuj tabelo", "Novo ime:", text=self.obj.name)
        if not ok or not new.strip() or new == self.obj.name:
            return
        try:
            stmts = self.driver.rename_table_sql(self.obj.name, self.obj.schema, new.strip())
        except NotImplementedError as e:
            QMessageBox.information(self, "Ni podprto", str(e))
            return
        if self._run_ddl(stmts, "Preimenuj tabelo"):
            self.main.close_tab(self)

    def _build_indexes_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        tb = QToolBar()
        tb.addAction("+ Nov indeks", self.new_index)
        tb.addAction("− Izbriši indeks", self.drop_index)
        v.addWidget(tb)
        self.idx_table = make_table_widget()
        v.addWidget(self.idx_table)
        self.tabs.addTab(w, icon(M.INDEX), "Indeksi")

    def _load_indexes(self):
        self.indexes = self.driver.get_indexes(self.obj.name, self.obj.schema)
        fill_table(self.idx_table, ["Ime", "Stolpci", "Unikaten", "Primarni"],
                   [(i.name, ", ".join(i.columns), i.unique, i.primary) for i in self.indexes])

    def new_index(self):
        dlg = IndexDialog(self, self.obj.name, [c.name for c in self.columns])
        if dlg.exec():
            idx = dlg.index()
            if not idx.columns:
                return
            if self._run_ddl(self.driver.create_index_sql(self.obj.name, self.obj.schema, idx), "Nov indeks"):
                self._load_indexes()

    def drop_index(self):
        r = self.idx_table.currentRow()
        idx = self.indexes
        if 0 <= r < len(idx) and confirm(self, "Izbriši indeks", f"Izbrišem indeks {idx[r].name}?"):
            if self._run_ddl(self.driver.drop_index_sql(self.obj.name, self.obj.schema, idx[r].name), "Izbriši indeks"):
                self._load_indexes()

    def _build_triggers_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        tb = QToolBar()
        tb.addAction("+ Nov prožilec", lambda: self.main.new_object(self.session, M.TRIGGER, self.obj.schema))
        tb.addAction("Odpri", self._open_trigger)
        v.addWidget(tb)
        self.trg_table = make_table_widget()
        self.trg_table.doubleClicked.connect(lambda *_: self._open_trigger())
        v.addWidget(self.trg_table)
        self.tabs.addTab(w, icon(M.TRIGGER), "Prožilci")

    def _load_triggers(self):
        self.triggers = self.driver.get_table_triggers(self.obj.name, self.obj.schema)
        fill_table(self.trg_table, ["Ime"], [(t.name,) for t in self.triggers])

    def _open_trigger(self):
        r = self.trg_table.currentRow()
        if 0 <= r < len(self.triggers):
            self.main.open_object(self.session, self.triggers[r])

    def _build_ddl_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        tb = QToolBar()
        tb.addAction("Kopiraj", lambda: QGuiApplication.clipboard().setText(self.ddl.toPlainText()))
        tb.addAction("Odpri v SQL urejevalniku", lambda: self.main.open_sql_editor(self.session, self.ddl.toPlainText()))
        tb.addAction("↻ Osveži", lambda: self.ddl.setPlainText(self.driver.get_ddl(self.obj)))
        v.addWidget(tb)
        self.ddl = CodeEditor(dark=self.main.dark)
        self.ddl.set_words(self.driver.keywords(), self.driver.functions)
        self.ddl.setReadOnly(True)
        v.addWidget(self.ddl)
        self.tabs.addTab(w, icon("sql"), "DDL")

    def can_close(self):
        if self.model.pending():
            return confirm(self, "Zapri", "V tabeli so neshranjene spremembe. Zaprem vseeno?")
        if self.def_editor is not None:
            return self.def_editor.can_close()
        return True

    def closing(self):
        self.grid.close_cursor()

