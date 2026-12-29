"""Named query parameters (:name) – found outside strings, quoted identifiers and comments, and bound as ?."""
from __future__ import annotations

import re

_NAME = re.compile(r"[A-Za-z_][\w$]*")


def find_params(sql: str) -> list:
    """[(name, start, end)] of :name parameters (not PostgreSQL :: casts, not := assignments)"""
    out, i, n = [], 0, len(sql or "")
    while i < n:
        ch = sql[i]
        if ch == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        if ch == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch in "'\"`[":
            close = "]" if ch == "[" else ch
            j = i + 1
            while j < n:
                if sql[j] == close:
                    if close != "]" and j + 1 < n and sql[j + 1] == close:   # doubled quote
                        j += 2
                        continue
                    break
                j += 1
            i = j + 1
            continue
        if ch == ":" and (i == 0 or sql[i - 1] not in ":\\") and not sql.startswith("::", i) and not sql.startswith(":=", i):
            m = _NAME.match(sql, i + 1)
            if m and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")):
                out.append((m.group(0), i, m.end()))
                i = m.end()
                continue
        i += 1
    return out


def param_names(sql: str) -> list:
    seen = []
    for name, _, _ in find_params(sql):
        if name.upper() not in [s.upper() for s in seen]:
            seen.append(name)
    return seen


def bind_named(sql: str, values: dict):
    """sql with ? for each :name, and the values in order (names are case-insensitive)"""
    found = find_params(sql)
    if not found:
        return sql, None
    lookup = {k.upper(): v for k, v in (values or {}).items()}
    parts, vals, pos = [], [], 0
    for name, s, e in found:
        if name.upper() not in lookup:
            raise KeyError(f"The parameter :{name} has no value.")
        parts.append(sql[pos:s])
        parts.append("?")
        vals.append(lookup[name.upper()])
        pos = e
    parts.append(sql[pos:])
    return "".join(parts), vals


def replace_params(sql: str, fn) -> tuple:
    """sql with every :name replaced by fn(index, name); returns (sql, count)"""
    found = find_params(sql)
    parts, pos = [], 0
    for i, (name, s, e) in enumerate(found):
        parts.append(sql[pos:s])
        parts.append(fn(i, name))
        pos = e
    parts.append(sql[pos:])
    return "".join(parts), len(found)


# ---------------------------------------------------------------- type inference
# Where a parameter stands tells what it is compared with: "col = :p", ":p < t.col", "col LIKE :p",
# "col BETWEEN :a AND :b", "col IN (:a, :b)", "CAST(:p AS INTEGER)", "FIRST :n", "INSERT INTO t (a, b) VALUES (:a, :b)",
# "UPDATE t SET col = :p", "FROM proc(:a, :b)". The caller resolves the columns / procedure arguments to data types.

_TOK = re.compile(r"""\s+|--[^\n]*|/\*.*?(?:\*/|$)|'(?:[^']|'')*'?|"(?:[^"]|"")*"?|`[^`]*`?|\[[^\]]*\]?|
    (?P<param>(?<![\w:]):[A-Za-z_][\w$]*)|(?P<num>\d+(?:\.\d+)?)|(?P<word>[A-Za-z_][\w$#]*)|(?P<op><=|>=|<>|!=|\|\||::|:=|.)""",
                  re.S | re.X)
_CMP = {"=", "<>", "!=", "<", ">", "<=", ">=", "LIKE", "ILIKE", "CONTAINING", "STARTING", "SIMILAR"}
_TEXT_OPS = {"LIKE", "ILIKE", "CONTAINING", "STARTING", "SIMILAR"}
_INT_KW = {"FIRST", "SKIP", "LIMIT", "OFFSET", "ROWS", "TOP", "FETCH", "NEXT"}
_TABLE_KW = {"FROM", "JOIN", "UPDATE", "INTO"}
_NOT_ALIAS = {"WHERE", "ON", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS", "GROUP", "ORDER", "HAVING",
              "SET", "VALUES", "UNION", "LIMIT", "PLAN", "ROWS", "FETCH", "OFFSET", "NATURAL", "USING", "RETURNING",
              "FOR", "WITH", "WINDOW", "SELECT", "DEFAULT", "AS"}


def _tokens(sql: str) -> list:
    """[(kind, text, upper)] – kind: param, num, word, id (quoted identifier), str, op"""
    out = []
    for m in _TOK.finditer(sql or ""):
        t = m.group(0)
        if m.lastgroup:
            out.append((m.lastgroup, t, t.upper()))
        elif t[:1] in "\"`[":
            out.append(("id", t[1:-1] if len(t) > 1 else t, None))
        elif t[:1] == "'":
            out.append(("str", t, None))
    return out


def _ident(tok):
    return tok and tok[0] in ("word", "id")


def _name(tok):
    return tok[1] if tok[0] == "id" else tok[1]


def _colref_before(toks, j):
    """column reference ending at index j: (qualifier|None, column) or None"""
    if j < 0 or not _ident(toks[j]):
        return None
    if j >= 2 and toks[j - 1][1] == "." and _ident(toks[j - 2]):
        return (_name(toks[j - 2]), _name(toks[j]))
    return (None, _name(toks[j]))


def _colref_after(toks, j):
    if j >= len(toks) or not _ident(toks[j]):
        return None
    if j + 2 < len(toks) and toks[j + 1][1] == "." and _ident(toks[j + 2]):
        return (_name(toks[j]), _name(toks[j + 2]))
    return (None, _name(toks[j]))


def statement_tables(sql: str) -> list:
    """[(name, alias|None)] of the tables / procedures named after FROM, JOIN, UPDATE, INTO (and commas in FROM)"""
    toks = _tokens(sql)
    out, i, in_from = [], 0, False
    while i < len(toks):
        k, t, u = toks[i]
        if k == "word" and u in _TABLE_KW or (in_from and t == "," and toks[i - 1][1] != "("):
            in_from = u in ("FROM", "JOIN") or (in_from and t == ",")
            j = i + 1
            if j < len(toks) and _ident(toks[j]) and (toks[j][0] == "id" or toks[j][2] not in _NOT_ALIAS):
                name = _name(toks[j])
                while j + 2 < len(toks) and toks[j + 1][1] == "." and _ident(toks[j + 2]):   # schema.table → table
                    j += 2
                    name = _name(toks[j])
                j += 1
                if j < len(toks) and toks[j][1] == "(":                 # procedure arguments
                    depth = 0
                    while j < len(toks):
                        depth += toks[j][1] == "("
                        depth -= toks[j][1] == ")"
                        j += 1
                        if depth == 0:
                            break
                alias = None
                if j < len(toks) and toks[j][2] == "AS":
                    j += 1
                if j < len(toks) and _ident(toks[j]) and (toks[j][0] == "id" or toks[j][2] not in _NOT_ALIAS):
                    alias = _name(toks[j])
                out.append((name, alias))
        elif k == "word" and u in ("WHERE", "GROUP", "ORDER", "HAVING", "SET", "ON", "UNION", "VALUES"):
            in_from = False
        i += 1
    return out


def param_targets(sql: str) -> dict:
    """{NAME (upper): [target, ...]} – target is one of
    ("col", qualifier|None, column), ("insert", table, column), ("routine", name, arg index), ("type", "INTEGER"),
    ("text",) for LIKE / CONTAINING / ||"""
    toks = _tokens(sql)
    out = {}

    def add(name, tgt):
        out.setdefault(name.upper(), [])
        if tgt not in out[name.upper()]:
            out[name.upper()].append(tgt)

    for i, (k, t, u) in enumerate(toks):
        if k != "param":
            continue
        name = t[1:]
        prev = toks[i - 1] if i else ("", "", "")
        nxt = toks[i + 1] if i + 1 < len(toks) else ("", "", "")
        pu = (prev[2] or prev[1]).upper()
        # CAST(:p AS type)
        if pu == "(" and i >= 2 and toks[i - 2][2] == "CAST" and nxt[2] == "AS":
            j, parts = i + 2, []
            depth = 0
            while j < len(toks) and not (depth == 0 and toks[j][1] == ")"):
                depth += toks[j][1] == "("
                depth -= toks[j][1] == ")"
                parts.append(toks[j][1])
                j += 1
            txt = re.sub(r"\s*([(),.])\s*", r"\1", " ".join(parts)).replace(",", ", ")
            add(name, ("type", txt))
            continue
        if pu in _INT_KW:
            add(name, ("type", "INTEGER"))
            continue
        if pu == "||" or nxt[1] == "||":
            add(name, ("text",))
            continue
        # col <op> :p   (NOT LIKE, STARTING WITH, SIMILAR TO)
        j = i - 1
        if j >= 0 and toks[j][2] in ("WITH", "TO"):
            j -= 1
        if j >= 0 and (toks[j][2] or toks[j][1]).upper() in _CMP:
            op = (toks[j][2] or toks[j][1]).upper()
            if op in _TEXT_OPS:
                add(name, ("text",))
            jj = j - 1
            if jj >= 0 and toks[jj][2] == "NOT":
                jj -= 1
            ref = _colref_before(toks, jj)
            if ref and (toks[jj][0] == "id" or toks[jj][2] not in _NOT_ALIAS):
                add(name, ("col",) + ref)
            continue
        # col BETWEEN :a AND :b
        if pu == "BETWEEN" or (pu == "AND" and i >= 3 and toks[i - 3][2] == "BETWEEN"):
            b = i - 1 if pu == "BETWEEN" else i - 3
            ref = _colref_before(toks, b - 1 - (toks[b - 1][2] == "NOT"))
            if ref:
                add(name, ("col",) + ref)
            continue
        # :p <op> col
        if (nxt[2] or nxt[1]).upper() in _CMP - _TEXT_OPS:
            ref = _colref_after(toks, i + 2)
            if ref:
                add(name, ("col",) + ref)
                continue
        # inside parentheses: IN list, VALUES list, procedure call
        depth, j, idx = 0, i - 1, 0
        while j >= 0:
            tt = toks[j][1]
            if tt == ")":
                depth += 1
            elif tt == "(":
                if depth == 0:
                    break
                depth -= 1
            elif tt == "," and depth == 0:
                idx += 1
            j -= 1
        if j < 0:
            continue
        before = toks[j - 1] if j else ("", "", "")
        if before[2] == "IN":
            jj = j - 2 - (j >= 3 and toks[j - 2][2] == "NOT")
            ref = _colref_before(toks, jj)
            if ref:
                add(name, ("col",) + ref)
        elif before[2] == "VALUES":
            # INSERT INTO t (c1, c2, ...) VALUES (...)
            m = j - 2
            if m >= 0 and toks[m][1] == ")":
                cols, q = [], m - 1
                while q >= 0 and toks[q][1] != "(":
                    if _ident(toks[q]):
                        cols.insert(0, _name(toks[q]))
                    q -= 1
                tbl = toks[q - 1] if q >= 1 else None
                if tbl and _ident(tbl) and idx < len(cols):
                    add(name, ("insert", _name(tbl), cols[idx]))
        elif _ident(before) and j >= 2 and (toks[j - 2][2] in ("FROM", "JOIN") or toks[j - 2][1] in (",", ".")):
            add(name, ("routine", _name(before), idx))
    return out


def ui_type(sql_type: str) -> str:
    """type of the parameter dialog for a database type: int, dec, date, ts, bool, text"""
    u = (sql_type or "").upper().strip()
    if not u:
        return "auto"
    if re.match(r"^(BOOL|BOOLEAN|BIT)\b", u):
        return "bool"
    if re.match(r"^(TIMESTAMP|DATETIME|SMALLDATETIME|DATETIME2|DATETIMEOFFSET)\b", u):
        return "ts"
    if re.match(r"^DATE\b", u):
        return "date"
    if re.match(r"^(NUMERIC|DECIMAL|NUMBER|REAL|FLOAT|DOUBLE|MONEY|SMALLMONEY|DEC)\b", u):
        if re.match(r"^(NUMERIC|DECIMAL|NUMBER|DEC)\s*\(\s*\d+\s*(,\s*0\s*)?\)", u):
            return "int"
        return "dec"
    if re.match(r"^(INT|INTEGER|SMALLINT|BIGINT|TINYINT|MEDIUMINT|INT64|SERIAL|BIGSERIAL|SMALLSERIAL|INT2|INT4|INT8)\b", u):
        return "int"
    return "text"
