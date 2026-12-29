"""Context aware SQL code completion (UI independent)."""
from __future__ import annotations

import re

from . import model as M
from .sqlsplit import split_sql, statement_at

IDENT = r'(?:"[^"]+"|`[^`]+`|\[[^\]]+\]|[\w$#]+)'
TABLE_REF_RE = re.compile(
    rf"\b(FROM|JOIN|UPDATE|INTO|TABLE)\s+({IDENT}(?:\.{IDENT}){{0,2}})(?:\s+(?:AS\s+)?({IDENT}))?", re.I)
FROM_LIST_RE = re.compile(
    r"\bFROM\b(.*?)(?=\bWHERE\b|\bGROUP\b|\bORDER\b|\bHAVING\b|\bUNION\b|\bLIMIT\b|\bJOIN\b|\bINNER\b"
    r"|\bLEFT\b|\bRIGHT\b|\bFULL\b|\bCROSS\b|\bWINDOW\b|\bFETCH\b|\)|;|$)", re.I | re.S)
NOT_ALIAS = {"WHERE", "JOIN", "ON", "LEFT", "RIGHT", "INNER", "OUTER", "FULL", "CROSS", "SET", "VALUES",
             "GROUP", "ORDER", "HAVING", "UNION", "LIMIT", "USING", "NATURAL", "WITH", "SELECT", "AS",
             "FETCH", "OFFSET", "FOR", "INTO", "DEFAULT", "WINDOW", "PLAN", "ROWS", "RETURNING"}


def unquote(name: str) -> str:
    if len(name) >= 2 and name[0] in '"`[' and name[-1] in '"`]':
        return name[1:-1]
    return name


def find_table_refs(statement: str) -> dict:
    """Return {alias_lower: table_ref} for the statement; table names map to themselves."""
    refs: dict = {}

    def add(ref, alias):
        refs[unquote(ref.split(".")[-1]).lower()] = ref
        if alias and alias.upper() not in NOT_ALIAS:
            refs[unquote(alias).lower()] = ref

    for m in TABLE_REF_RE.finditer(statement):
        add(m.group(2), m.group(3))
    for m in FROM_LIST_RE.finditer(statement):
        for part in m.group(1).split(","):
            toks = part.split()
            toks = [t for t in toks if t.upper() != "AS"]
            if toks and re.fullmatch(rf"{IDENT}(?:\.{IDENT}){{0,2}}", toks[0]) and not toks[0].startswith("("):
                add(toks[0], toks[1] if len(toks) > 1 else None)
    return refs


def analyze(before: str):
    """Return (qualifier, prefix) for text before the cursor."""
    m = re.search(rf"({IDENT}(?:\.{IDENT})?)\.([\w$#]*)$", before)
    if m:
        return m.group(1), m.group(2)
    m = re.search(r"[\w$#]*$", before)
    return None, m.group(0) if m else ""


_CLAUSE_TOK = re.compile(r"""'(?:[^']|'')*'?|"[^"]*"?|`[^`]*`?|\[[^\]]*\]?|--[^\n]*|/\*.*?(?:\*/|$)|[()]|[A-Za-z_][\w$#]*""", re.S)
_CLAUSES = {"SELECT": "select", "FROM": "from", "WHERE": "where", "ON": "on", "JOIN": "join", "HAVING": "having",
            "SET": "set", "VALUES": "values", "USING": "using", "RETURNING": "select", "INTO": "into", "UPDATE": "from"}


def clause_at(before: str) -> str:
    """SQL clause the cursor is in (at its own parenthesis level): select, from, join, on, where, group, order, …"""
    stack = [""]
    prev = ""
    for m in _CLAUSE_TOK.finditer(before):
        t = m.group(0)
        if t == "(":
            stack.append("")
        elif t == ")":
            if len(stack) > 1:
                stack.pop()
        elif t[0].isalpha() or t[0] == "_":
            u = t.upper()
            if u == "BY" and prev in ("GROUP", "ORDER", "PARTITION"):
                stack[-1] = prev.lower()
            elif u in _CLAUSES and not (u == "FROM" and prev in ("DISTINCT", "IS")):
                stack[-1] = _CLAUSES[u]
            prev = u
    return stack[-1]


def ordered_table_refs(text: str) -> list:
    """[(keyword, table_ref, alias|None)] in the order they appear (FROM list, JOINs, UPDATE, INTO)"""
    out = []
    for m in TABLE_REF_RE.finditer(text):
        alias = m.group(3) if m.group(3) and m.group(3).upper() not in NOT_ALIAS else None
        out.append((m.start(), m.group(1).upper(), m.group(2), alias))
    for m in FROM_LIST_RE.finditer(text):
        off = m.start(1)
        for part in m.group(1).split(",")[1:]:
            off_part = text.find(part, off)
            toks = [t for t in part.split() if t.upper() != "AS"]
            if toks and re.fullmatch(rf"{IDENT}(?:\.{IDENT}){{0,2}}", toks[0]):
                al = toks[1] if len(toks) > 1 and toks[1].upper() not in NOT_ALIAS else None
                out.append((off_part, "FROM", toks[0], al))
    out.sort(key=lambda x: x[0])
    return [x[1:] for x in out]


class CompletionProvider:
    """Gathers candidates from a MetadataCache-like object.

    ``meta`` must provide ``objects(schema=None) -> [(name, kind)]``, ``columns(ref) -> [names]``,
    ``schemas() -> [names]`` and attribute ``driver``.
    """

    def __init__(self, meta, schema_getter=lambda: None):
        self.meta = meta
        self.schema_getter = schema_getter

    def _q(self, name: str) -> str:
        return self.meta.driver.quote(name) if self.meta and self.meta.driver else name

    def complete(self, text: str, pos: int, limit: int = 400):
        """Return (prefix, [(insert_text, kind)])."""
        return self.complete_ex(text, pos, limit)[:2]

    def complete_ex(self, text: str, pos: int, limit: int = 400):
        """Return (prefix, [(insert_text, kind)], clause)."""
        before = text[:pos]
        qualifier, prefix = analyze(before)
        drv = self.meta.driver if self.meta else None
        dialect = drv.dialect if drv else "generic"
        st = statement_at(split_sql(text, dialect), pos)
        stmt = st.text if st else text
        pl = prefix.lower()
        out: list = []
        seen = set()

        def add(name, kind, quote=True):
            ins = self._q(name) if quote else name
            key = ins.lower()
            if key in seen:
                return
            if pl and not (name.lower().startswith(pl) or ins.lower().startswith(pl)):
                return
            seen.add(key)
            out.append((ins, kind))

        if qualifier:
            refs = find_table_refs(stmt)
            target = refs.get(unquote(qualifier.split(".")[-1]).lower(), qualifier)
            if self.meta:
                for c in self.meta.columns(target):
                    add(c, "column")
                if not out:  # maybe a schema name
                    sch = unquote(qualifier)
                    if any(s.lower() == sch.lower() for s in self.meta.schemas()):
                        for name, kind in self.meta.objects(sch):
                            add(name, kind)
            return prefix, out[:limit], clause_at(stmt[:max(0, pos - st.start)] if st else before)

        clause = clause_at(stmt[:max(0, pos - st.start)] if st else before)
        if self.meta and clause == "on" and hasattr(self.meta, "join_conditions"):
            # JOIN … ON |: whole conditions of the foreign keys between the joined table and the tables before it
            for cond in self.meta.join_conditions(ordered_table_refs(stmt[:max(0, pos - st.start)] if st else before), self._q):
                add(cond, "join_condition", quote=False)

        if self.meta:
            refs = find_table_refs(stmt)
            # columns of tables used in this statement first
            for ref in set(refs.values()):
                for c in self.meta.columns(ref):
                    add(c, "column")
            for alias, ref in refs.items():
                if alias != unquote(ref.split(".")[-1]).lower():
                    add(alias, "alias", quote=False)
            for name, kind in self.meta.objects(self.schema_getter()):
                add(name, kind)
            for s in self.meta.schemas():
                add(s, "schema")
        if drv:
            for f in drv.functions:
                add(f, "function_builtin", quote=False)
            for k in drv.keywords():
                add(k, "keyword", quote=False)
        return prefix, out[:limit], clause


COMPLETION_TYPES = [M.TABLE, M.VIEW, M.MVIEW, M.PROCEDURE, M.FUNCTION, M.SEQUENCE, M.SYNONYM, M.PACKAGE]


class MetadataCache:
    """Caches object and column names of one connection for completion."""

    def __init__(self, driver):
        self.driver = driver
        self._objects: dict = {}
        self._columns: dict = {}
        self._schemas = None

    def clear(self):
        self._fks = {}
        self._objects.clear()
        self._columns.clear()
        self._schemas = None

    def schemas(self):
        if self._schemas is None:
            try:
                self._schemas = self.driver.list_schemas() if self.driver.supports_schemas else []
            except Exception:
                self._schemas = []
        return self._schemas

    def objects(self, schema=None):
        key = schema or ""
        if key not in self._objects:
            items = []
            for t in COMPLETION_TYPES:
                if t in self.driver.object_types:
                    try:
                        items += [(o.extra["name"] if isinstance(o.extra, dict) and "name" in o.extra else o.name, t)
                                  for o in self.driver.list_objects(t, schema)]
                    except Exception:
                        pass
            self._objects[key] = items
        return self._objects[key]

    def _resolve(self, ref: str):
        parts = [unquote(p) for p in re.findall(IDENT, ref)]
        table = parts[-1] if parts else ref
        schema = parts[-2] if len(parts) > 1 else None
        for name, _kind in self.objects(schema):
            if name.lower() == table.lower():
                return name, schema
        return self.driver.normalize_ident(table), schema

    def foreign_keys(self, ref: str):
        """[(columns, ref_table, ref_columns)] of a table (cached)"""
        if not hasattr(self, "_fks"):
            self._fks = {}
        key = ref.lower()
        if key not in self._fks:
            table, schema = self._resolve(ref)
            try:
                self._fks[key] = [(list(f.columns), f.ref_table, list(f.ref_columns)) for f in self.driver.get_foreign_keys(table, schema)]
            except Exception:
                self._fks[key] = []
        return self._fks[key]

    def join_conditions(self, refs: list, quote) -> list:
        """conditions for the last JOIN in refs [(keyword, ref, alias)] with every table before it, both FK directions"""
        if len(refs) < 2 or refs[-1][0] != "JOIN":
            return []
        _, jref, jalias = refs[-1]
        jname = unquote(jref.split(".")[-1])
        jq = jalias or jref
        out = []
        for _, oref, oalias in refs[:-1]:
            oname = unquote(oref.split(".")[-1])
            oq = oalias or oref
            for cols, rt, rcols in self.foreign_keys(jref):          # joined table refers to the other one
                if rt.lower() == oname.lower() and len(cols) == len(rcols):
                    out.append(" AND ".join(f"{jq}.{quote(c)} = {oq}.{quote(r)}" for c, r in zip(cols, rcols)))
            for cols, rt, rcols in self.foreign_keys(oref):          # the other table refers to the joined one
                if rt.lower() == jname.lower() and len(cols) == len(rcols):
                    out.append(" AND ".join(f"{jq}.{quote(r)} = {oq}.{quote(c)}" for c, r in zip(cols, rcols)))
        return list(dict.fromkeys(out))

    def columns(self, ref: str):
        key = ref.lower()
        if key in self._columns:
            return self._columns[key]
        parts = [unquote(p) for p in re.findall(IDENT, ref)]
        table = parts[-1] if parts else ref
        schema = parts[-2] if len(parts) > 1 else None
        cols = []
        candidates = [table, self.driver.normalize_ident(table)]
        # case insensitive lookup in known objects
        for name, _kind in self.objects(schema):
            if name.lower() == table.lower():
                candidates.insert(0, name)
        for cand in dict.fromkeys(candidates):
            try:
                cols = [c.name for c in self.driver.get_columns(cand, schema)]
            except Exception:
                cols = []
            if cols:
                break
        self._columns[key] = cols
        return cols
