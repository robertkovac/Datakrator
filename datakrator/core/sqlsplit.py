"""Dialect aware SQL script splitter.

Understands:
  * '...' strings, "..." identifiers, `...` (MySQL), [...] (MS SQL / Access)
  * -- and /* */ comments, # comments (MySQL)
  * PostgreSQL dollar quoting  $$ ... $$ / $tag$ ... $tag$
  * Firebird / InterBase   SET TERM ^ ;
  * MySQL                  DELIMITER //
  * MS SQL                 GO batch separator (no ';' splitting inside a batch)
  * Oracle                 PL/SQL blocks terminated by a line containing only '/'
  * SQLite                 CREATE TRIGGER ... BEGIN ... END;
"""
from __future__ import annotations

import re
from dataclasses import dataclass

GO_RE = re.compile(r"^\s*GO\s*(\d+)?\s*;?\s*$", re.I)
PLSQL_RE = re.compile(
    r"(CREATE\s+(OR\s+REPLACE\s+)?((NON)?EDITIONABLE\s+)?"
    r"(PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE|LIBRARY|JAVA)\b|DECLARE\b|BEGIN\b)",
    re.I,
)
SQLITE_TRIGGER_RE = re.compile(r"CREATE\s+(TEMP\s+|TEMPORARY\s+)?TRIGGER\b", re.I)
SET_TERM_RE = re.compile(r"SET\s+TERM\s+(\S+)", re.I)
DELIMITER_RE = re.compile(r"DELIMITER[ \t]+(\S+)", re.I)
END_RE = re.compile(r"\bEND\s*$", re.I)


@dataclass
class Statement:
    text: str
    start: int      # offset of first character in the source text
    end: int        # offset just after last character (delimiter excluded)


def _skip_quoted(text: str, i: int, quote: str, backslash: bool = False) -> int:
    """Return index just after the closing quote (doubled quote = escape)."""
    n = len(text)
    close = "]" if quote == "[" else quote
    j = i + 1
    while j < n:
        ch = text[j]
        if backslash and ch == "\\":
            j += 2
            continue
        if ch == close:
            if j + 1 < n and text[j + 1] == close and quote != "[":
                j += 2
                continue
            if quote == "[" and j + 1 < n and text[j + 1] == "]":
                j += 2
                continue
            return j + 1
        j += 1
    return n


def split_sql(text: str, dialect: str = "generic") -> list[Statement]:
    stmts: list[Statement] = []
    n = len(text)
    i = 0
    delim = None if dialect == "mssql" else ";"
    start = None
    mode = None
    bol = True  # at beginning of line (only whitespace so far)

    def emit(end: int):
        if start is None:
            return
        raw = text[start:end]
        stripped = raw.rstrip()
        if stripped.strip():
            stmts.append(Statement(stripped, start, start + len(stripped)))

    while i < n:
        c = text[i]
        if c == "\n":
            bol = True
            i += 1
            continue
        if c in " \t\r\f\v":
            i += 1
            continue

        # ---------------- line oriented commands ----------------
        if bol:
            bol = False
            le = text.find("\n", i)
            if le < 0:
                le = n
            line = text[i:le]
            if dialect == "mssql" and GO_RE.match(line):
                emit(i)
                start, mode = None, None
                i = le
                continue
            if line.strip() == "/" and dialect == "oracle":
                emit(i)
                start, mode = None, None
                i = le
                continue
            if start is None:
                m = SET_TERM_RE.match(line) if dialect in ("firebird", "generic") else None
                if m and delim:
                    new = m.group(1)
                    old = delim
                    if new.endswith(old) and len(new) > len(old):
                        new = new[: -len(old)]
                        j = i + m.end()
                    else:
                        j = text.find(old, i + m.end())
                        j = n if j < 0 else j + len(old)
                    delim = new
                    i = j
                    continue
                m = DELIMITER_RE.match(line) if dialect == "mysql" else None
                if m:
                    delim = m.group(1)
                    i = le
                    continue

        # ---------------- comments ----------------
        if text.startswith("--", i) or (c == "#" and dialect == "mysql"):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue

        if start is None:
            start = i
            head = text[i:i + 300]
            if dialect == "oracle" and PLSQL_RE.match(head):
                mode = "plsql"
            elif dialect == "sqlite" and SQLITE_TRIGGER_RE.match(head):
                mode = "trigger"

        # ---------------- quoted text ----------------
        if c == "'":
            i = _skip_quoted(text, i, "'", backslash=(dialect == "mysql"))
            continue
        if c == '"':
            i = _skip_quoted(text, i, '"', backslash=(dialect == "mysql"))
            continue
        if c == "`" and dialect == "mysql":
            i = _skip_quoted(text, i, "`")
            continue
        if c == "[" and dialect in ("mssql", "access"):
            i = _skip_quoted(text, i, "[")
            continue
        if c == "$" and dialect == "postgres":
            m = re.match(r"\$([A-Za-z_]\w*)?\$", text[i:i + 64])
            if m:
                tag = m.group(0)
                j = text.find(tag, i + len(tag))
                i = n if j < 0 else j + len(tag)
                continue

        if mode == "plsql":
            i += 1
            continue

        if delim and text.startswith(delim, i):
            if mode == "trigger" and not END_RE.search(text[start:i]):
                i += len(delim)
                continue
            emit(i)
            start, mode = None, None
            i += len(delim)
            continue
        i += 1

    emit(n)
    return stmts


def statement_at(stmts: list[Statement], pos: int) -> Statement | None:
    """Statement containing the cursor position (or the closest one before it)."""
    best = None
    for s in stmts:
        if s.start <= pos <= s.end + 1:
            return s
        if s.start <= pos:
            best = s
    if best is None and stmts:
        return stmts[0]
    return best
