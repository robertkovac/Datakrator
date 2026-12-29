"""Minimal fake of the PySide6 API, used only for headless smoke tests of the application logic.
Widgets that hold state the application reads back (text edits, combos, trees, tabs, tables) are
emulated; everything else is a permissive no-op stub."""


class Any_:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return Any_()
    def __getattr__(self, n):
        if n.startswith("__") and n.endswith("__"):
            raise AttributeError(n)
        return Any_()
    def __bool__(self): return False
    def __int__(self): return 0
    def __index__(self): return 0
    def __float__(self): return 0.0
    def __iter__(self): return iter(())
    def __len__(self): return 0
    def __getitem__(self, k): return Any_()
    def __str__(self): return ""
    def __lt__(self, o): return False
    __gt__ = __le__ = __ge__ = __lt__
    def __eq__(self, o): return o is self
    __hash__ = object.__hash__
    def _op(self, *o): return Any_()
    __or__ = __and__ = __xor__ = __add__ = __sub__ = __mul__ = __truediv__ = _op
    __ror__ = __rand__ = __radd__ = __rmul__ = __invert__ = _op


class _Meta(type):
    def __getattr__(cls, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return Any_()


class Base(metaclass=_Meta):
    def __init__(self, *a, **k): pass
    def __getattr__(self, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return Any_()
    def keyPressEvent(self, e): pass
    def resizeEvent(self, e): pass


class _Bound:
    def __init__(self): self.slots = []
    def connect(self, f): self.slots.append(f)
    def disconnect(self, f=None):
        if f is None:
            if not self.slots:
                raise RuntimeError("no connections")
            self.slots.clear()
        else:
            self.slots.remove(f)
    def emit(self, *a):
        for f in list(self.slots):
            f(*a)


class Signal:
    def __init__(self, *types): self.name = None
    def __set_name__(self, owner, name): self.name = name
    def __get__(self, inst, owner):
        if inst is None:
            return self
        return inst.__dict__.setdefault("_sig_" + self.name, _Bound())


# ----------------------------------------------------------------------------- core
class Qt(Base):
    UserRole = 256
    DisplayRole, EditRole, ToolTipRole = 0, 2, 3


class QObject(Base): pass
class QRunnable(Base): pass


class QThreadPool(Base):
    @staticmethod
    def globalInstance(): return QThreadPool()
    def start(self, r): r.run()


class QTimer(Base):
    @staticmethod
    def singleShot(*a): pass


class QSettings(Base):
    def value(self, *a): return None


class QModelIndex:
    def __init__(self, r=-1, c=-1): self._r, self._c = r, c
    def isValid(self): return self._r >= 0
    def row(self): return self._r
    def column(self): return self._c


class QAbstractTableModel(Base):
    def index(self, r, c, parent=None): return QModelIndex(r, c)
    dataChanged = Signal(); layoutChanged = Signal(); rowsInserted = Signal(); modelReset = Signal()
    headerDataChanged = Signal()


# ----------------------------------------------------------------------------- widgets with state
class QWidget(Base):
    pass


class QDialog(QWidget):
    RESULT = 1
    def exec(self): return QDialog.RESULT


class QMessageBox(Base):
    Yes, No, Save, Discard, Cancel = 1, 2, 4, 8, 16
    errors = []
    @staticmethod
    def question(*a, **k): return QMessageBox.Yes
    @staticmethod
    def critical(parent, title, text): QMessageBox.errors.append(f"{title}: {text}")
    @staticmethod
    def information(*a): pass
    @staticmethod
    def warning(*a): pass
    @staticmethod
    def about(*a): pass


class QInputDialog(Base):
    TEXT = ("", False)
    @staticmethod
    def getText(*a, **k): return QInputDialog.TEXT
    @staticmethod
    def getInt(*a, **k): return (500, False)


class QFileDialog(Base):
    @staticmethod
    def getOpenFileName(*a, **k): return ("", "")
    @staticmethod
    def getSaveFileName(*a, **k): return ("", "")
    @staticmethod
    def getExistingDirectory(*a, **k): return ""


class _Doc(Base):
    def __init__(self, ed): self.ed, self.mod = ed, False
    def isModified(self): return self.mod
    def setModified(self, m): self.mod = m
    def characterCount(self): return len(self.ed._text) + 1


class _Block:
    def __init__(self, text): self._t = text
    def text(self): return self._t


class QTextCursor(Base):
    Left, KeepAnchor, Start, WordUnderCursor = 1, 2, 3, 4
    def __init__(self, ed=None):
        self.ed = ed
        self.pos = len(ed._text) if isinstance(ed, QPlainTextEdit) else 0
        self.anchor = self.pos
    def position(self): return self.pos
    def hasSelection(self): return self.anchor != self.pos
    def selectionStart(self): return min(self.anchor, self.pos)
    def selectionEnd(self): return max(self.anchor, self.pos)
    def selectedText(self): return self.ed._text[self.selectionStart():self.selectionEnd()]
    def block(self):
        t = self.ed._text
        s = t.rfind("\n", 0, self.pos) + 1
        e = t.find("\n", self.pos)
        return _Block(t[s:e if e >= 0 else len(t)])
    def positionInBlock(self): return self.pos - (self.ed._text.rfind("\n", 0, self.pos) + 1)
    def movePosition(self, op, mode=None, n=1):
        if op == self.Left:
            self.pos = max(0, self.pos - n)
            if mode != self.KeepAnchor:
                self.anchor = self.pos
    def setPosition(self, p, mode=None):
        self.pos = p
        if mode != self.KeepAnchor:
            self.anchor = p
    def insertText(self, s):
        a, b = self.selectionStart(), self.selectionEnd()
        self.ed._text = self.ed._text[:a] + s + self.ed._text[b:]
        self.pos = self.anchor = a + len(s)
    def clearSelection(self): self.anchor = self.pos


class QPlainTextEdit(QWidget):
    def __init__(self, *a, **k):
        self._text, self._ro = "", False
        self._doc = _Doc(self)
        self._cur = None
    def setPlainText(self, t): self._text = t; self._cur = None
    def toPlainText(self): return self._text
    def appendPlainText(self, t): self._text += ("\n" if self._text else "") + t
    appendHtml = appendPlainText
    def insertPlainText(self, t): self.textCursor().insertText(t)
    def document(self): return self._doc
    def textCursor(self):
        if self._cur is None:
            self._cur = QTextCursor(self)
        return self._cur
    def setTextCursor(self, c): self._cur = c
    def setReadOnly(self, r): self._ro = r
    def isReadOnly(self): return self._ro
    def find(self, t): return False


class QTextEdit(QPlainTextEdit):
    class ExtraSelection(Base):
        pass


class QLineEdit(QWidget):
    Password = 2
    def __init__(self, text="", *a):
        self._t = text if isinstance(text, str) else ""
    def text(self): return self._t
    def setText(self, t): self._t = t


class QLabel(QWidget):
    def __init__(self, text="", *a): self._t = text
    def setText(self, t): self._t = t
    def text(self): return self._t


class QCheckBox(QWidget):
    def __init__(self, *a): self._c = False
    def isChecked(self): return self._c
    def setChecked(self, c): self._c = bool(c)


class QSpinBox(QWidget):
    def __init__(self, *a): self._v = 0
    def value(self): return self._v
    def setValue(self, v): self._v = v


class QComboBox(QWidget):
    def __init__(self, *a): self._items, self._i, self._edit = [], -1, None
    def addItem(self, t, data=None):
        self._items.append((t, data))
        if self._i < 0:
            self._i = 0
    def addItems(self, ts):
        for t in ts:
            self.addItem(t)
    def clear(self): self._items, self._i, self._edit = [], -1, None
    def count(self): return len(self._items)
    def currentText(self):
        if self._edit is not None:
            return self._edit
        return self._items[self._i][0] if 0 <= self._i < len(self._items) else ""
    def setCurrentText(self, t):
        for i, (x, _) in enumerate(self._items):
            if x == t:
                self._i, self._edit = i, None
                return
        self._edit = t
    def currentData(self): return self._items[self._i][1] if 0 <= self._i < len(self._items) else None
    def findData(self, d): return next((i for i, (_, x) in enumerate(self._items) if x == d), -1)
    def setCurrentIndex(self, i): self._i, self._edit = i, None
    def blockSignals(self, b): return False


class QTabWidget(QWidget):
    def __init__(self, *a): self._w = []
    def addTab(self, w, *args):
        self._w.append([w, args[-1]])
        return len(self._w) - 1
    def count(self): return len(self._w)
    def widget(self, i): return self._w[i][0] if 0 <= i < len(self._w) else None
    def indexOf(self, w): return next((i for i, x in enumerate(self._w) if x[0] is w), -1)
    def removeTab(self, i): del self._w[i]
    def tabText(self, i): return self._w[i][1]
    def setTabText(self, i, t): self._w[i][1] = t
    def setCurrentIndex(self, i): self._cur = i
    def currentIndex(self): return getattr(self, "_cur", 0)
    def currentWidget(self): return self.widget(getattr(self, "_cur", len(self._w) - 1))
    def setCurrentWidget(self, w): self._cur = self.indexOf(w)


class QTreeWidgetItem(Base):
    def __init__(self, a=None, b=None):
        self._parent, self._tree, self._children = None, None, []
        self._data, self._exp, self._hidden = {}, False, False
        texts = a if isinstance(a, list) else b if isinstance(b, list) else [""]
        self._text = texts[0]
        if isinstance(a, QTreeWidgetItem):
            a.addChild(self)
    def addChild(self, c): c._parent = self; self._children.append(c)
    def child(self, i): return self._children[i]
    def childCount(self): return len(self._children)
    def takeChildren(self):
        c, self._children = self._children, []
        return c
    def parent(self): return self._parent
    def tree(self):
        it = self
        while it._parent is not None:
            it = it._parent
        return it._tree
    def setData(self, col, role, v): self._data[role] = v
    def data(self, col, role): return self._data.get(role)
    def setText(self, col, t): self._text = t
    def text(self, col): return self._text
    def setExpanded(self, e):
        was, self._exp = self._exp, e
        t = self.tree()
        if e and not was and t is not None:
            t.itemExpanded.emit(self)
    def isExpanded(self): return self._exp
    def setHidden(self, h): self._hidden = h
    def isHidden(self): return self._hidden


class QTreeWidget(QWidget):
    itemExpanded = Signal(); itemDoubleClicked = Signal(); currentItemChanged = Signal()
    customContextMenuRequested = Signal()
    def __init__(self, *a): self._top, self._cur = [], None
    def addTopLevelItem(self, it): it._tree = self; self._top.append(it)
    def topLevelItem(self, i): return self._top[i]
    def topLevelItemCount(self): return len(self._top)
    def indexOfTopLevelItem(self, it): return self._top.index(it)
    def takeTopLevelItem(self, i): return self._top.pop(i)
    def clear(self): self._top = []
    def currentItem(self): return self._cur
    def setCurrentItem(self, it): self._cur = it
    def hasFocus(self): return False


class QTableWidgetItem(Base):
    def __init__(self, t=""): self._t, self._chk = t, 0
    def text(self): return self._t
    def setText(self, t): self._t = t
    def checkState(self): return self._chk
    def setCheckState(self, s): self._chk = s
    def flags(self): return 0
    def setFlags(self, f): pass


class QTableWidget(QWidget):
    def __init__(self, r=0, c=0): self._items, self._rows, self._cols, self._cur, self._cw = {}, r, c, -1, {}
    def clear(self): self._items = {}
    def setRowCount(self, n): self._rows = n
    def setColumnCount(self, n): self._cols = n
    def rowCount(self): return self._rows
    def insertRow(self, r): self._rows += 1
    def removeRow(self, r): self._rows -= 1
    def setItem(self, r, c, it): self._items[(r, c)] = it
    def item(self, r, c): return self._items.get((r, c))
    def setCellWidget(self, r, c, w): self._cw[(r, c)] = w
    def cellWidget(self, r, c): return self._cw.get((r, c))
    def currentRow(self): return self._cur
    def setCurrentCell(self, r, c): self._cur = r


class QTableView(QWidget):
    def setModel(self, m): self._m = m
    def model(self): return getattr(self, "_m", None)
    def selectedIndexes(self): return getattr(self, "_sel", [])


class QAction(Base):
    triggered = Signal()


def Slot(*a, **k):
    return lambda f: f
