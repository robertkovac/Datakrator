"""Dialogs: connection editor, column editor, index editor, table designer, SQL preview."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QAbstractItemView, QHeaderView)

from .. import drivers
from ..core.model import Column, Index
from .code_editor import CodeEditor
from .common import error_box, wait_cursor


# ============================================================================ connection
class ConnectionDialog(QDialog):
    def __init__(self, parent, cfg: dict):
        super().__init__(parent)
        self.setWindowTitle("Povezava z bazo podatkov")
        self.cfg = copy.deepcopy(cfg)
        self.resize(560, 480)
        lay = QVBoxLayout(self)

        top = QFormLayout()
        self.name = QLineEdit(self.cfg.get("name", ""))
        self.driver = QComboBox()
        self.others = [x.cfg for x in getattr(parent, "sessions", [])
                       if x.cfg.get("driver") != "xdb" and x.cfg.get("id") != self.cfg.get("id")]
        for d in drivers.DRIVERS:
            self.driver.addItem(d.display, d.key)
        idx = self.driver.findData(self.cfg.get("driver"))
        self.driver.setCurrentIndex(max(idx, 0))
        top.addRow("Ime povezave:", self.name)
        top.addRow("Vrsta baze:", self.driver)
        lay.addLayout(top)

        self.group = QGroupBox("Parametri")
        self.form = QFormLayout(self.group)
        lay.addWidget(self.group)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray;")
        lay.addWidget(self.hint)

        opts = QHBoxLayout()
        self.save_pw = QCheckBox("Shrani geslo")
        self.save_pw.setChecked(bool(self.cfg.get("save_password")))
        self.autocommit = QCheckBox("Samodejna potrditev (autocommit)")
        self.autocommit.setChecked(self.cfg.get("autocommit", True))
        opts.addWidget(self.save_pw)
        opts.addWidget(self.autocommit)
        opts.addStretch()
        lay.addLayout(opts)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        test = bb.addButton("Preizkusi povezavo", QDialogButtonBox.ActionRole)
        test.clicked.connect(self.test)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.widgets: dict = {}
        self.driver.currentIndexChanged.connect(self._build_form)
        self._build_form()

    def _driver_cls(self):
        return drivers.BY_KEY[self.driver.currentData()]

    def _build_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.widgets.clear()
        cls = self._driver_cls()
        same = self.cfg.get("driver") == cls.key
        params = self.cfg.get("params", {}) if same else {}
        for p in cls.params:
            val = params.get(p.key, p.default)
            if p.kind == "password":
                w = QLineEdit(str(val or ""))
                w.setEchoMode(QLineEdit.Password)
            elif p.kind == "int":
                w = QSpinBox()
                w.setRange(0, 65535)
                w.setValue(int(val or 0))
            elif p.kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(val))
            elif p.kind == "choice":
                w = QComboBox()
                w.setEditable(not getattr(p, "strict", False))
                w.addItems([str(c) for c in p.choices])
                w.setCurrentText(str(val))
            elif p.kind == "members":
                w = MembersEditor(self.others, val)
            elif p.kind in ("file", "dir"):
                w = QWidget()
                h = QHBoxLayout(w)
                h.setContentsMargins(0, 0, 0, 0)
                le = QLineEdit(str(val or ""))
                btn = QPushButton("…")
                btn.setFixedWidth(30)
                btn.clicked.connect(lambda _=False, le=le, p=p: self._browse(le, p))
                h.addWidget(le)
                h.addWidget(btn)
                w.line = le
            else:
                w = QLineEdit(str(val or ""))
            self.widgets[p.key] = (p, w)
            self.form.addRow(p.label + ":", w)
        self.hint.setText(("Potreben Python paket: " + cls.module_hint) if cls.module_hint else "")
        if not self.name.text():
            self.name.setPlaceholderText(cls.display)

    def _browse(self, le, p):
        if p.kind == "dir":
            path = QFileDialog.getExistingDirectory(self, p.label, le.text())
        else:
            path, _ = QFileDialog.getOpenFileName(self, p.label, le.text(), p.file_filter or "Vse (*)")
            if not path and self._driver_cls().key == "sqlite":
                path, _ = QFileDialog.getSaveFileName(self, "Nova SQLite baza", le.text(), p.file_filter)
        if path:
            le.setText(path)

    def values(self) -> dict:
        out = {}
        for key, (p, w) in self.widgets.items():
            if p.kind == "int":
                out[key] = w.value()
            elif p.kind == "bool":
                out[key] = w.isChecked()
            elif p.kind == "choice":
                out[key] = w.currentText()
            elif p.kind == "members":
                out[key] = w.value()
            elif p.kind in ("file", "dir"):
                out[key] = w.line.text().strip()
            else:
                out[key] = w.text()
        return out

    def result_config(self) -> dict:
        c = self.cfg
        c["driver"] = self.driver.currentData()
        c["name"] = self.name.text().strip() or self._driver_cls().display
        c["params"] = self.values()
        c["save_password"] = self.save_pw.isChecked()
        c["autocommit"] = self.autocommit.isChecked()
        return c

    def test(self):
        d = drivers.create(self.driver.currentData())
        if d.key == "xdb":
            from ..ui.main_window import XdbHost
            if self.parent() is None or not hasattr(self.parent(), "sessions"):
                return
            for m in self.values().get("members") or []:
                ms = next((x for x in self.parent().sessions if x.cfg.get("id") == m.get("conn")), None)
                if ms is not None and not ms.connected and not self.parent().connect_now(ms):
                    return
            d.bind_server(XdbHost(self.parent()))
        wait_cursor()
        try:
            d.connect(self.values())
            ver = d.server_version
            d.close()
        except Exception as e:  # noqa: BLE001
            wait_cursor(False)
            error_box(self, "Povezava ni uspela", e)
            return
        wait_cursor(False)
        QMessageBox.information(self, "Povezava", f"Povezava uspešna.\n\n{ver}")


XDB_ALIAS = {"firebird": "fb", "postgres": "pg", "mysql": "my", "sqlite": "sq", "mssql": "ms", "oracle": "ora",
             "access": "acc", "dbase": "dbf", "odbc": "odbc", "csv": "csv", "excel": "xl"}


class MembersEditor(QWidget):
    """The databases of a cross-database connection: alias = connection (as in the web interface)."""

    def __init__(self, others: list, value):
        super().__init__()
        self.others = others
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Alias", "Povezava"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table)
        h = QHBoxLayout()
        add = QPushButton("+ Dodaj bazo")
        rem = QPushButton("Odstrani")
        add.clicked.connect(lambda: self.add_row())
        rem.clicked.connect(self.remove_row)
        h.addWidget(add)
        h.addWidget(rem)
        h.addStretch()
        lay.addLayout(h)
        hint = QLabel("V SQL: alias.TABELA – npr. SELECT … FROM fb.ARTIKLI a JOIN pg.prodaja p ON p.artikel_id = a.ID")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        lay.addWidget(hint)
        rows = value if isinstance(value, list) else []
        for m in rows:
            self.add_row(m.get("alias", ""), m.get("conn", ""))
        if not rows:
            self.add_row()
            self.add_row()

    def _suggest(self, cfg):
        base = XDB_ALIAS.get((cfg or {}).get("driver"), "db")
        used = {(self.table.item(r, 0).text() if self.table.item(r, 0) else "") for r in range(self.table.rowCount())}
        a, i = base, 2
        while a in used:
            a = f"{base}{i}"
            i += 1
        return a

    def add_row(self, alias="", conn=""):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(alias))
        combo = QComboBox()
        combo.addItem("— povezava —", "")
        for c in self.others:
            combo.addItem(f"{c.get('name')}  ({getattr(drivers.BY_KEY.get(c.get('driver')), 'display', c.get('driver'))})", c.get("id"))
        combo.setCurrentIndex(max(combo.findData(conn), 0))

        def changed(_i, combo=combo):
            row = next((i for i in range(self.table.rowCount()) if self.table.cellWidget(i, 1) is combo), None)
            if row is None:
                return
            it = self.table.item(row, 0)
            old = it.text().strip() if it else ""
            if not old or old.rstrip("0123456789") in XDB_ALIAS.values():
                it.setText("")
                cfg = next((c for c in self.others if c.get("id") == combo.currentData()), None)
                it.setText(self._suggest(cfg))
        combo.currentIndexChanged.connect(changed)
        self.table.setCellWidget(r, 1, combo)

    def remove_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def value(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            alias = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            conn = self.table.cellWidget(r, 1).currentData()
            if alias and conn:
                out.append({"alias": alias, "conn": conn})
        return out


# ============================================================================ SQL preview
class SqlPreviewDialog(QDialog):
    """Shows generated DDL; the user can edit it before execution."""

    def __init__(self, parent, statements: list, title="Predogled SQL", sep=";\n\n"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 400)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Naslednji stavki bodo izvedeni (lahko jih uredite):"))
        self.editor = CodeEditor(self)
        self.sep = sep
        self.editor.setPlainText(sep.join(statements) + (sep.rstrip() if sep.strip() else ""))
        lay.addWidget(self.editor)
        bb = QDialogButtonBox()
        bb.addButton("Izvedi", QDialogButtonBox.AcceptRole)
        bb.addButton("Prekliči", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def sql(self) -> str:
        return self.editor.toPlainText()


# ============================================================================ column
class ColumnDialog(QDialog):
    def __init__(self, parent, driver, col: Column = None, new_table=False):
        super().__init__(parent)
        self.setWindowTitle("Stolpec" if col else "Nov stolpec")
        self.driver = driver
        lay = QFormLayout(self)
        c = col or Column("", driver.data_types[0] if driver.data_types else "VARCHAR(100)")
        self.name = QLineEdit(c.name)
        self.type = QComboBox()
        self.type.setEditable(True)
        self.type.addItems(driver.data_types)
        self.type.setCurrentText(c.type)
        self.notnull = QCheckBox("NOT NULL")
        self.notnull.setChecked(not c.nullable)
        self.default = QLineEdit(c.default or "")
        self.default.setPlaceholderText("SQL izraz, npr. 0, 'tekst', CURRENT_TIMESTAMP")
        self.pk = QCheckBox("Primarni ključ")
        self.pk.setChecked(c.pk)
        self.pk.setEnabled(new_table)
        self.autoinc = QCheckBox("Samoštevilčenje (identity / auto increment)")
        self.autoinc.setChecked(c.autoinc)
        self.autoinc.setEnabled(new_table or col is None)
        self.comment = QLineEdit(c.comment or "")
        lay.addRow("Ime:", self.name)
        lay.addRow("Tip:", self.type)
        lay.addRow("", self.notnull)
        lay.addRow("Privzeta vrednost:", self.default)
        lay.addRow("", self.pk)
        lay.addRow("", self.autoinc)
        lay.addRow("Komentar:", self.comment)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)
        self.base = c

    def _ok(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Stolpec", "Vnesite ime stolpca.")
            return
        self.accept()

    def column(self) -> Column:
        c = self.base.copy()
        c.name = self.name.text().strip()
        c.type = self.type.currentText().strip()
        c.nullable = not self.notnull.isChecked()
        c.default = self.default.text().strip() or None
        c.pk = self.pk.isChecked()
        c.autoinc = self.autoinc.isChecked()
        c.comment = self.comment.text().strip() or None
        return c


# ============================================================================ index
class IndexDialog(QDialog):
    def __init__(self, parent, table: str, columns: list):
        super().__init__(parent)
        self.setWindowTitle("Nov indeks")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(f"IX_{table}_")
        self.unique = QCheckBox("Unikaten (UNIQUE)")
        f.addRow("Ime:", self.name)
        f.addRow("", self.unique)
        lay.addLayout(f)
        lay.addWidget(QLabel("Stolpci (označite in uredite vrstni red s povleci-spusti):"))
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for c in columns:
            it = QListWidgetItem(c)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def index(self) -> Index:
        cols = [self.list.item(i).text() for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]
        return Index(self.name.text().strip(), cols, self.unique.isChecked())


# ============================================================================ new table
class TableDesignerDialog(QDialog):
    """Designer for a new table."""
    HEAD = ["Ime", "Tip", "NOT NULL", "PK", "Auto", "Privzeto"]

    def __init__(self, parent, driver, schema=None):
        super().__init__(parent)
        self.driver = driver
        self.schema = schema
        self.setWindowTitle("Nova tabela")
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit("NOVA_TABELA" if driver.identifier_case == "upper" else "nova_tabela")
        f.addRow("Ime tabele:", self.name)
        if schema:
            f.addRow("Shema:", QLabel(schema))
        lay.addLayout(f)
        self.table = QTableWidget(0, len(self.HEAD))
        self.table.setHorizontalHeaderLabels(self.HEAD)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 160)
        self.table.setColumnWidth(1, 180)
        lay.addWidget(self.table)
        h = QHBoxLayout()
        for text, fn in (("+ Stolpec", self.add_row), ("− Odstrani", self.remove_row),
                         ("▲", lambda: self.move(-1)), ("▼", lambda: self.move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch()
        lay.addLayout(h)
        bb = QDialogButtonBox()
        bb.addButton("Ustvari…", QDialogButtonBox.AcceptRole)
        bb.addButton("Prekliči", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        idname = "ID" if driver.identifier_case == "upper" else "id"
        int_t = next((t for t in driver.data_types if t.upper() in ("INTEGER", "INT", "NUMBER(10)", "LONG")),
                     driver.data_types[0])
        self.add_row(Column(idname, int_t, False, pk=True))
        self.add_row(Column("NAZIV" if driver.identifier_case == "upper" else "naziv",
                            next((t for t in driver.data_types if "CHAR" in t.upper()), "VARCHAR(100)")))

    def add_row(self, col: Column = None):
        col = col if isinstance(col, Column) else Column("", next((t for t in self.driver.data_types
                                                                   if "CHAR" in t.upper()), "VARCHAR(100)"))
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(col.name))
        cb = QComboBox()
        cb.setEditable(True)
        cb.addItems(self.driver.data_types)
        cb.setCurrentText(col.type)
        self.table.setCellWidget(r, 1, cb)
        for c, val in ((2, not col.nullable), (3, col.pk), (4, col.autoinc)):
            it = QTableWidgetItem()
            it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if val else Qt.Unchecked)
            self.table.setItem(r, c, it)
        self.table.setItem(r, 5, QTableWidgetItem(col.default or ""))

    def remove_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def move(self, d):
        r = self.table.currentRow()
        t = r + d
        if r < 0 or t < 0 or t >= self.table.rowCount():
            return
        cols = self.columns()
        cols[r], cols[t] = cols[t], cols[r]
        self.table.setRowCount(0)
        for c in cols:
            self.add_row(c)
        self.table.setCurrentCell(t, 0)

    def columns(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            name = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip()
            typ = self.table.cellWidget(r, 1).currentText().strip()
            chk = lambda c: self.table.item(r, c).checkState() == Qt.Checked  # noqa: E731
            dflt = (self.table.item(r, 5).text() if self.table.item(r, 5) else "").strip() or None
            out.append(Column(name, typ, not (chk(2) or chk(3)), dflt, chk(3), chk(4)))
        return out

    def _ok(self):
        cols = [c for c in self.columns() if c.name]
        if not self.name.text().strip() or not cols:
            QMessageBox.warning(self, "Nova tabela", "Vnesite ime tabele in vsaj en stolpec.")
            return
        self.accept()

    def statements(self) -> list:
        return self.driver.create_table_sql(self.name.text().strip(), self.schema,
                                            [c for c in self.columns() if c.name])
