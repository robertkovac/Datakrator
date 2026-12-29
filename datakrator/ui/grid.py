"""Result / data grid: lazy fetching model with optional in-place editing."""
from __future__ import annotations

import csv
import datetime as dt
from decimal import Decimal

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QMenu, QTableView

from ..core.values import NULL_TEXT, display, edit_text, is_binary


class RowItem:
    __slots__ = ("values", "orig", "state", "changed")

    def __init__(self, values, orig=None, state="clean"):
        self.values = list(values)
        self.orig = orig
        self.state = state          # clean | modified | new | deleted
        self.changed = set()


class GridModel(QAbstractTableModel):
    def __init__(self, parent=None, dark=False):
        super().__init__(parent)
        self.columns: list = []
        self.rows: list = []
        self.rs = None
        self.driver = None
        self.fetch_size = 500
        self.editable = False
        self.can_fetch = lambda: True
        self.dark = dark

    # ---------------------------------------------------------------- loading
    def set_result(self, rs, driver=None, fetch_size=500, editable=False):
        self.beginResetModel()
        self.rs = rs
        self.driver = driver
        self.fetch_size = fetch_size
        self.editable = editable
        self.columns = list(rs.columns) if rs else []
        self.rows = [RowItem(r, tuple(r)) for r in (rs.rows if rs else [])]
        self.endResetModel()

    def clear(self):
        self.set_result(None)

    def canFetchMore(self, parent=QModelIndex()):
        return bool(self.rs and self.rs.more and self.driver and self.can_fetch())

    def fetchMore(self, parent=QModelIndex()):
        if not self.canFetchMore():
            return
        try:
            new = self.driver.fetch_more(self.rs, self.fetch_size)
        except Exception:
            self.rs.more = False
            return
        if new:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(new) - 1)
            self.rows.extend(RowItem(r, tuple(r)) for r in new)
            self.endInsertRows()

    def fetch_all(self):
        if not (self.rs and self.rs.more and self.driver):
            return
        new = self.driver.fetch_more(self.rs, None)
        if new:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(new) - 1)
            self.rows.extend(RowItem(r, tuple(r)) for r in new)
            self.endInsertRows()

    # ---------------------------------------------------------------- Qt model API
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return self.columns[section] if section < len(self.columns) else None
        if section < len(self.rows):
            st = self.rows[section].state
            return {"new": "+", "deleted": "✖", "modified": "✎"}.get(st, str(section + 1))
        return str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        v = row.values[index.column()]
        if role == Qt.DisplayRole:
            if isinstance(v, str):
                s = v.replace("\n", "↵ ") if len(v) < 2000 else v[:2000].replace("\n", "↵ ") + "…"
                return s
            return display(v)
        if role == Qt.EditRole:
            return edit_text(v)
        if role == Qt.ToolTipRole:
            if isinstance(v, str) and (len(v) > 60 or "\n" in v):
                return v[:3000]
            return None
        if role == Qt.TextAlignmentRole:
            if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
                return Qt.AlignRight | Qt.AlignVCenter
            return Qt.AlignLeft | Qt.AlignVCenter
        if role == Qt.ForegroundRole:
            if v is None or is_binary(v):
                return QColor("#7f7f7f")
            return None
        if role == Qt.FontRole:
            if v is None:
                f = QFont()
                f.setItalic(True)
                return f
            if row.state == "deleted":
                f = QFont()
                f.setStrikeOut(True)
                return f
            return None
        if role == Qt.BackgroundRole:
            d = self.dark
            if row.state == "deleted":
                return QColor("#5a2a2a" if d else "#f8d0d0")
            if row.state == "new":
                return QColor("#2a4a2a" if d else "#dcf5d4")
            if index.column() in row.changed:
                return QColor("#5a5020" if d else "#fff3b0")
            return None
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if self.editable and index.isValid():
            row = self.rows[index.row()]
            if row.state != "deleted" and not is_binary(row.values[index.column()]):
                f |= Qt.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        row = self.rows[index.row()]
        c = index.column()
        old = row.values[c]
        if value == edit_text(old) and c not in row.changed:
            return False
        if value == "" and old is None:
            return False
        self._set(row, c, value)
        self.dataChanged.emit(index, index)
        self.headerDataChanged.emit(Qt.Vertical, index.row(), index.row())
        return True

    def _set(self, row, c, value):
        row.values[c] = value
        if row.state != "new":
            if row.orig is not None and value == row.orig[c] and not isinstance(value, str):
                row.changed.discard(c)
            else:
                row.changed.add(c)
            row.state = "modified" if row.changed else "clean"
        else:
            row.changed.add(c)

    # ---------------------------------------------------------------- editing API
    def set_null(self, indexes):
        for ix in indexes:
            row = self.rows[ix.row()]
            if row.state != "deleted":
                row.values[ix.column()] = None
                if row.state != "new":
                    row.changed.add(ix.column())
                    row.state = "modified"
                self.dataChanged.emit(ix, ix)

    def add_row(self, at=None):
        at = len(self.rows) if at is None else at
        self.beginInsertRows(QModelIndex(), at, at)
        self.rows.insert(at, RowItem([None] * len(self.columns), None, "new"))
        self.endInsertRows()
        return at

    def delete_rows(self, row_numbers):
        for r in sorted(set(row_numbers), reverse=True):
            item = self.rows[r]
            if item.state == "new":
                self.beginRemoveRows(QModelIndex(), r, r)
                del self.rows[r]
                self.endRemoveRows()
            else:
                item.state = "deleted"
        self.layoutChanged.emit()

    def revert_all(self):
        self.beginResetModel()
        kept = []
        for r in self.rows:
            if r.state == "new":
                continue
            if r.orig is not None:
                r.values = list(r.orig)
            r.state, r.changed = "clean", set()
            kept.append(r)
        self.rows = kept
        self.endResetModel()

    def pending(self):
        return [r for r in self.rows if r.state != "clean"]

    def accept_changes(self):
        self.beginResetModel()
        self.rows = [r for r in self.rows if r.state != "deleted"]
        for r in self.rows:
            r.orig = tuple(r.values)
            r.state, r.changed = "clean", set()
        self.endResetModel()


class GridView(QTableView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.verticalHeader().setDefaultSectionSize(22)
        self.horizontalHeader().setDefaultSectionSize(120)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                             QAbstractItemView.AnyKeyPressed)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.extra_menu = None   # callable(menu) to add actions

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Copy):
            self.copy_selection()
            return
        super().keyPressEvent(e)

    def copy_selection(self, headers=False):
        idx = sorted(self.selectedIndexes(), key=lambda i: (i.row(), i.column()))
        if not idx:
            return
        m = self.model()
        rows = sorted({i.row() for i in idx})
        cols = sorted({i.column() for i in idx})
        sel = {(i.row(), i.column()) for i in idx}
        lines = []
        if headers:
            lines.append("\t".join(str(m.headerData(c, Qt.Horizontal)) for c in cols))
        for r in rows:
            vals = []
            for c in cols:
                if (r, c) in sel:
                    v = m.data(m.index(r, c), Qt.EditRole)
                    vals.append("" if v is None else str(v).replace("\t", " ").replace("\n", " "))
                else:
                    vals.append("")
            lines.append("\t".join(vals))
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Kopiraj", self.copy_selection)
        menu.addAction("Kopiraj z glavo", lambda: self.copy_selection(True))
        if self.extra_menu:
            self.extra_menu(menu)
        menu.addSeparator()
        menu.addAction("Izvozi v CSV…", self.export_csv)
        menu.addAction("Prilagodi širino stolpcev", self.resizeColumnsToContents)
        menu.exec(self.viewport().mapToGlobal(pos))

    def export_csv(self):
        m = self.model()
        if m is None or not m.columnCount():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Izvoz v CSV", "rezultat.csv", "CSV (*.csv);;Vse (*)")
        if not path:
            return
        if hasattr(m, "fetch_all"):
            m.fetch_all()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow([m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())])
            for r in range(m.rowCount()):
                row = []
                for c in range(m.columnCount()):
                    v = m.rows[r].values[c] if hasattr(m, "rows") else m.data(m.index(r, c))
                    if v is None:
                        row.append("")
                    elif isinstance(v, (dt.date, dt.datetime, dt.time)):
                        row.append(v.isoformat())
                    elif is_binary(v):
                        row.append(display(v))
                    else:
                        row.append(str(v))
                w.writerow(row)

    def autosize(self, max_width=350):
        self.resizeColumnsToContents()
        for c in range(self.model().columnCount() if self.model() else 0):
            if self.columnWidth(c) > max_width:
                self.setColumnWidth(c, max_width)


__all__ = ["GridModel", "GridView", "RowItem", "NULL_TEXT"]
