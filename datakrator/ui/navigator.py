"""Database navigator tree (connections → schemas → object types → objects → columns)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import QLineEdit, QMenu, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..core import model as M
from .common import icon

ROLE = Qt.UserRole + 1


class _Holder:
    """Wraps the node dict so Qt does not convert it to a QVariantMap."""
    __slots__ = ("d",)

    def __init__(self, d):
        self.d = d


def node(item):
    if item is None:
        return None
    h = item.data(0, ROLE)
    return h.d if isinstance(h, _Holder) else None


def set_node(item, d):
    item.setData(0, ROLE, _Holder(d))


class Navigator(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter objektov…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.apply_filter)
        lay.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self.main.on_current_session(self.session_of(cur)))
        lay.addWidget(self.tree)

    # ------------------------------------------------------------------ building
    def _item(self, parent, text, kind_icon, data, expandable=False):
        it = QTreeWidgetItem([text])
        it.setIcon(0, icon(kind_icon))
        set_node(it, data)
        if expandable:
            set_node(QTreeWidgetItem(it, ["…"]), {"kind": "dummy"})
        if isinstance(parent, QTreeWidget):
            parent.addTopLevelItem(it)
        else:
            parent.addChild(it)
        return it

    def rebuild(self, sessions):
        self.tree.clear()
        for s in sessions:
            self.add_session(s)

    def add_session(self, s):
        it = self._item(self.tree, s.name, "conn_on" if s.connected else "conn", {"kind": "conn", "session": s},
                        expandable=True)
        it.setToolTip(0, s.description())
        self._style_conn(it, s)
        return it

    def _style_conn(self, it, s):
        f = it.font(0)
        f.setBold(s.connected)
        it.setFont(0, f)
        it.setIcon(0, icon("conn_on" if s.connected else "conn"))
        it.setText(0, s.name + (f"   [{s.driver.server_version}]" if s.connected and s.driver.server_version else ""))
        if s.cfg.get("color"):
            it.setForeground(0, QBrush(QColor(s.cfg["color"])))

    def find_session_item(self, s):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if node(it)["session"] is s:
                return it
        return None

    def session_of(self, item):
        while item is not None and item.parent() is not None:
            item = item.parent()
        n = node(item)
        return n["session"] if n else None

    def _clear_children(self, it, dummy=True):
        it.takeChildren()
        if dummy:
            set_node(QTreeWidgetItem(it, ["…"]), {"kind": "dummy"})

    def _expand(self, it):
        n = node(it)
        if not n or it.childCount() != 1 or node(it.child(0)).get("kind") != "dummy":
            return
        s = self.session_of(it)
        if n["kind"] == "conn" and not s.connected:
            it.setExpanded(False)
            self.main.connect_session(s, expand=True)
            return
        if s.busy:
            it.setExpanded(False)
            self.main.status("Povezava je zasedena – poskusite znova, ko se ukaz zaključi.")
            return
        it.takeChildren()
        self.main.set_wait(True)
        try:
            self._populate(it, n, s)
        except Exception as e:  # noqa: BLE001
            self._item(it, f"Napaka: {e}", "invalid", {"kind": "error"})
        finally:
            self.main.set_wait(False)
        self.apply_filter(self.filter.text())

    def _populate(self, it, n, s):
        d = s.driver
        kind = n["kind"]
        if kind == "conn":
            if d.supports_schemas:
                default = d.default_schema()
                schemas = s.meta.schemas()
                if s.cfg.get("only_default_schema") and default:
                    schemas = [default]
                for name in sorted(schemas, key=lambda x: (x != default, x.lower())):
                    si = self._item(it, name, "schema", {"kind": "schema", "session": s, "schema": name}, True)
                    if name == default:
                        f = si.font(0)
                        f.setBold(True)
                        si.setFont(0, f)
                        si.setExpanded(True)
            else:
                self._folders(it, s, None)
            if getattr(d, "load_errors", None):
                for e in d.load_errors:
                    self._item(it, e, "invalid", {"kind": "error"})
        elif kind == "schema":
            self._folders(it, s, n["schema"])
        elif kind == "folder":
            objs = d.list_objects(n["otype"], n["schema"])
            for o in objs:
                expandable = o.type in (M.TABLE, M.VIEW, M.MVIEW)
                status = o.extra.get("status") if isinstance(o.extra, dict) else None
                ci = self._item(it, o.name, "invalid" if status == "INVALID" else o.type,
                                {"kind": "object", "session": s, "obj": o}, expandable)
                if o.parent:
                    ci.setToolTip(0, f"{o.name}  (tabela: {o.parent})")
                if status == "INVALID":
                    ci.setToolTip(0, "Neveljaven objekt (INVALID) – preverite napake pri prevajanju")
            it.setText(0, f"{M.TYPE_LABELS.get(n['otype'], n['otype'])} ({len(objs)})")
        elif kind == "object":
            o = n["obj"]
            for c in d.get_columns(o.name, o.schema):
                ci = self._item(it, f"{c.name}  : {c.type}{'' if c.nullable else '  NOT NULL'}",
                                "pk" if c.pk else "column", {"kind": "column", "session": s, "obj": o, "column": c})
                if c.comment:
                    ci.setToolTip(0, c.comment)

    def _folders(self, it, s, schema):
        for t in s.driver.object_types:
            self._item(it, M.TYPE_LABELS.get(t, t), "folder",
                       {"kind": "folder", "session": s, "schema": schema, "otype": t}, True)

    # ------------------------------------------------------------------ refresh
    def _expanded_keys(self, it, path=()):
        out = set()
        for i in range(it.childCount()):
            c = it.child(i)
            n = node(c) or {}
            key = path + (n.get("kind"), n.get("schema"), n.get("otype"), getattr(n.get("obj"), "name", None))
            if c.isExpanded():
                out.add(key)
                out |= self._expanded_keys(c, key)
        return out

    def _restore(self, it, keys, path=()):
        for i in range(it.childCount()):
            c = it.child(i)
            n = node(c) or {}
            key = path + (n.get("kind"), n.get("schema"), n.get("otype"), getattr(n.get("obj"), "name", None))
            if key in keys:
                c.setExpanded(True)
                self._restore(c, keys, key)

    def refresh_session(self, s):
        it = self.find_session_item(s)
        if it is None:
            return
        keys = self._expanded_keys(it)
        was = it.isExpanded()
        self._style_conn(it, s)
        self._clear_children(it)
        it.setToolTip(0, s.description())
        if s.connected and was:
            it.setExpanded(True)
            self._restore(it, keys)

    def refresh_item(self, it):
        n = node(it)
        if not n:
            return
        if n["kind"] == "conn":
            return self.refresh_session(n["session"])
        keys = self._expanded_keys(it)
        self._clear_children(it)
        it.setExpanded(False)
        it.setExpanded(True)
        self._restore(it, keys)

    def apply_filter(self, text):
        t = (text or "").lower()

        def walk(item):
            for i in range(item.childCount()):
                c = item.child(i)
                n = node(c) or {}
                if n.get("kind") == "object":
                    c.setHidden(bool(t) and t not in n["obj"].name.lower())
                else:
                    walk(c)
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    # ------------------------------------------------------------------ interaction
    def _double(self, it, _col):
        n = node(it)
        if not n:
            return
        if n["kind"] == "conn" and not n["session"].connected:
            self.main.connect_session(n["session"], expand=True)
        elif n["kind"] == "object":
            self.main.open_object(n["session"], n["obj"])
        elif n["kind"] == "column":
            self.main.insert_text_in_editor(n["session"].driver.quote(n["column"].name))

    def current_session(self):
        return self.session_of(self.tree.currentItem())

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        n = node(it)
        if not n or n.get("kind") in ("dummy", "error"):
            return
        s = self.session_of(it)
        m = QMenu(self)
        mw = self.main
        kind = n["kind"]
        if kind == "conn":
            if s.connected:
                m.addAction("Nov SQL urejevalnik", lambda: mw.open_sql_editor(s))
                m.addAction("Osveži", lambda: mw.metadata_changed(s))
                m.addAction("Prekini povezavo", lambda: mw.disconnect_session(s))
            else:
                m.addAction("Poveži", lambda: mw.connect_session(s, expand=True))
            m.addSeparator()
            m.addAction("Uredi povezavo…", lambda: mw.edit_connection(s))
            m.addAction("Podvoji povezavo", lambda: mw.duplicate_connection(s))
            m.addAction("Izbriši povezavo", lambda: mw.delete_connection(s))
        elif kind == "schema":
            m.addAction("Nov SQL urejevalnik", lambda: mw.open_sql_editor(s, schema=n["schema"]))
            m.addAction("Nova tabela…", lambda: mw.new_object(s, M.TABLE, n["schema"]))
            m.addAction("Osveži", lambda: self.refresh_item(it))
        elif kind == "folder":
            ot = n["otype"]
            if ot not in (M.INDEX,):
                m.addAction(f"Nov objekt: {ot}…", lambda: mw.new_object(s, ot, n["schema"]))
            m.addAction("Osveži", lambda: self.refresh_item(it))
        elif kind in ("object", "column"):
            o = n["obj"]
            if o.type in M.DATA_TYPES:
                m.addAction("Odpri (podatki in struktura)", lambda: mw.open_object(s, o))
            if o.type in M.CODE_TYPES or o.type not in M.DATA_TYPES:
                m.addAction("Uredi definicijo", lambda: mw.open_object(s, o, source=True))
            gen = m.addMenu("Generiraj SQL")
            for label in (["SELECT", "INSERT", "UPDATE", "DELETE"] if o.type in M.DATA_TYPES else []) + ["DDL"]:
                gen.addAction(label, lambda lb=label: mw.generate_sql(s, o, lb))
            if o.type in (M.PROCEDURE, M.FUNCTION):
                gen.addAction("Klic (EXECUTE)", lambda: mw.generate_sql(s, o, "CALL"))
            m.addAction("Kopiraj ime", lambda: QGuiApplication.clipboard().setText(o.name))
            m.addSeparator()
            m.addAction("Izbriši…", lambda: mw.drop_object(s, o))
            if kind == "object":
                m.addAction("Osveži", lambda: self.refresh_item(it.parent()))
        m.exec(self.tree.viewport().mapToGlobal(pos))



