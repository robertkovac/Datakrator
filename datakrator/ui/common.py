"""Shared UI helpers: icons, background worker, small widgets."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QHeaderView, QMessageBox, QTableWidget, QTableWidgetItem,
                               QToolButton)

from ..core import model as M

# ----------------------------------------------------------------------------- icons
_ICON_SPEC = {
    "conn": ("DB", "#3b6ea5"), "conn_on": ("DB", "#2e8b57"), "schema": ("S", "#7a5ea8"),
    "folder": ("", "#c9a227"),
    M.TABLE: ("T", "#2f7fc1"), M.VIEW: ("V", "#3aa17e"), M.MVIEW: ("MV", "#2c8a6a"),
    M.PROCEDURE: ("P", "#c0632b"), M.FUNCTION: ("F", "#b8860b"), M.TRIGGER: ("TR", "#a23b72"),
    M.SEQUENCE: ("G", "#5d7d9a"), M.INDEX: ("I", "#6b8e23"), M.PACKAGE: ("PK", "#8b4513"),
    M.PACKAGE_BODY: ("PB", "#8b4513"), M.DOMAIN: ("D", "#708090"), M.EXCEPTION: ("E", "#b22222"),
    M.SYNONYM: ("SY", "#4682b4"), M.TYPE: ("TY", "#556b2f"), M.EVENT: ("EV", "#9932cc"),
    "column": ("c", "#888888"), "pk": ("K", "#d4a017"), "keyword": ("k", "#1f4e99"),
    "alias": ("a", "#666666"), "function_builtin": ("f", "#996600"), "sql": ("SQL", "#444444"),
    "invalid": ("!", "#cc0000"),
}
_icon_cache: dict = {}


def icon(kind: str) -> QIcon:
    if kind in _icon_cache:
        return _icon_cache[kind]
    text, color = _ICON_SPEC.get(kind, ("?", "#999999"))
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if kind == "folder":
        p.setBrush(QColor(color))
        p.setPen(QColor(color).darker(130))
        p.drawRoundedRect(QRectF(2, 8, 28, 20), 3, 3)
        p.drawRoundedRect(QRectF(2, 5, 12, 6), 2, 2)
    else:
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(1, 1, 30, 30), 6, 6)
        p.setPen(QColor("white"))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(17 if len(text) == 1 else 13 if len(text) == 2 else 10)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 32, 32), Qt.AlignCenter, text)
    p.end()
    ic = QIcon(pm)
    _icon_cache[kind] = ic
    return ic


# ----------------------------------------------------------------------------- worker
class _Signals(QObject):
    done = Signal(object)
    error = Signal(object, str)


class _Relay(QObject):
    """Lives in the GUI thread, so queued signal delivery runs the callbacks there."""

    def __init__(self, on_done, on_error):
        super().__init__()
        self.on_done, self.on_error = on_done, on_error

    @Slot(object)
    def done(self, r):
        if self.on_done:
            self.on_done(r)

    @Slot(object, str)
    def error(self, e, tb):
        if self.on_error:
            self.on_error(e, tb)


class Worker(QRunnable):
    """Run a callable in the global thread pool; results come back through Qt signals."""
    _alive: set = set()

    def __init__(self, fn, on_done=None, on_error=None):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.relay = _Relay(on_done, on_error)
        self.signals.done.connect(self.relay.done)
        self.signals.error.connect(self.relay.error)
        self.setAutoDelete(False)

    def run(self):
        try:
            r = self.fn()
        except Exception as e:  # noqa: BLE001
            self.signals.error.emit(e, traceback.format_exc())
        else:
            self.signals.done.emit(r)

    def start(self):
        Worker._alive.add(self)
        # release our reference once the result has been delivered in the GUI thread
        self.signals.done.connect(lambda *_: Worker._alive.discard(self))
        self.signals.error.connect(lambda *_: Worker._alive.discard(self))
        QThreadPool.globalInstance().start(self)


# ----------------------------------------------------------------------------- helpers
def error_box(parent, title: str, err) -> None:
    msg = str(err) if not isinstance(err, str) else err
    QMessageBox.critical(parent, title, msg[:4000])


def confirm(parent, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


def fill_table(widget: QTableWidget, headers: list, rows: list, stretch_last: bool = True):
    widget.clear()
    widget.setColumnCount(len(headers))
    widget.setRowCount(len(rows))
    widget.setHorizontalHeaderLabels(headers)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if isinstance(v, bool):
                it = QTableWidgetItem("✔" if v else "")
                it.setTextAlignment(Qt.AlignCenter)
            else:
                it = QTableWidgetItem("" if v is None else str(v))
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            widget.setItem(r, c, it)
    widget.resizeColumnsToContents()
    widget.horizontalHeader().setStretchLastSection(stretch_last)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)


def make_table_widget() -> QTableWidget:
    t = QTableWidget()
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setSelectionMode(QTableWidget.SingleSelection)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setDefaultSectionSize(22)
    t.verticalHeader().setVisible(False)
    return t


def tool_button(text: str, tip: str, slot, shortcut=None) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip + (f" ({shortcut})" if shortcut else ""))
    b.setToolButtonStyle(Qt.ToolButtonTextOnly)
    b.clicked.connect(slot)
    if shortcut:
        b.setShortcut(shortcut)
    return b


def wait_cursor(on: bool = True):
    if on:
        QApplication.setOverrideCursor(Qt.WaitCursor)
    else:
        QApplication.restoreOverrideCursor()
