"""Files as a database: a folder of CSV / TSV files, or an Excel workbook (.xlsx / .xlsm).

The files are read into an in-memory SQLite database – every file (CSV) or every sheet / Excel table (workbook) is a
table, the first row of names its columns – and queried with SQL like any database (also in a cross-database query:
JOIN xl.Cenik c ON …). The types of the columns are found from the values (INTEGER, REAL, DATE, DATETIME, BOOLEAN,
TEXT); numbers with a decimal comma (12,50 · 1.234,50) and dates like 31.12.2026 are recognised.

When a file changes, its tables are read again before the next statement. By default read only (temporary tables and
views can be made); with "Allow changes" on, INSERT / UPDATE / DELETE (also editing in the grid) and CREATE TABLE are
written back to the files – a CSV file is written again in its own form (delimiter, encoding, 31.12.2026, 12,50 …), an
Excel sheet / table gets the new values, a new table is a new file / sheet. A copy <file>.bak is made before the first
change of a file. Workbooks with charts, pictures or pivot tables, cells with formulas in the data, .ods and .xls are
not written (the program says why).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile

from ..core.model import ParamSpec
from .base import M
from .sqlite import SQLiteDriver

_INT = re.compile(r"^[+-]?\d{1,18}$")
_DOT = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
_COMMA = re.compile(r"^[+-]?\d{1,3}(\.\d{3})*,\d+$|^[+-]?\d+,\d+$")
_ISO_D = re.compile(r"^\d{4}-\d\d-\d\d$")
_ISO_T = re.compile(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d(\.\d+)?)?$")
_EU_D = re.compile(r"^(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})$")
_EU_T = re.compile(r"^(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})\s+(\d{1,2}):(\d\d)(?::(\d\d))?$")


def _fmt(conv, fmt):
    conv.fmt = fmt
    return conv


def _num_text(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def column_type(values) -> tuple[str, callable]:
    """(SQL type, converter) of a column from its values (strings of a CSV file, or the values Excel gives); the
    converter has .fmt – the value written back to a text file in the same form as it was read (31.12.2026, 12,50 …)"""
    vals = [v for v in values if v is not None and v != ""]
    plain = lambda v: "" if v is None else _num_text(v)      # noqa: E731
    if not vals:
        return "TEXT", _fmt(lambda v: None if v == "" else v, plain)
    if all(isinstance(v, bool) for v in vals):
        return "BOOLEAN", _fmt(lambda v: None if v in (None, "") else int(bool(v)),
                               lambda v: "" if v is None else ("TRUE" if v else "FALSE"))
    if all(isinstance(v, dt.datetime) for v in vals):
        if all(v.time() == dt.time(0) for v in vals):
            return "DATE", _fmt(lambda v: v.date().isoformat() if isinstance(v, dt.datetime) else (None if v in (None, "") else str(v)), plain)
        return "DATETIME", _fmt(lambda v: v.isoformat(sep=" ") if isinstance(v, dt.datetime) else (None if v in (None, "") else str(v)), plain)
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        if all(isinstance(v, int) or float(v).is_integer() and abs(v) < 2 ** 53 for v in vals):
            return "INTEGER", _fmt(lambda v: None if v in (None, "") else int(v), plain)
        return "REAL", _fmt(lambda v: None if v in (None, "") else float(v), plain)
    txt = [str(v).strip() for v in vals]
    if all(_INT.match(t) for t in txt) and not any(len(t.lstrip("+-")) > 1 and t.lstrip("+-").startswith("0") for t in txt):
        return "INTEGER", _fmt(lambda v: None if v in (None, "") else int(str(v).strip()), plain)
    if all(_DOT.match(t) for t in txt):
        return "REAL", _fmt(lambda v: None if v in (None, "") else float(str(v).strip()), plain)
    if all(_COMMA.match(t) or _INT.match(t) for t in txt) and any("," in t for t in txt):
        return "REAL", _fmt(lambda v: None if v in (None, "") else float(str(v).strip().replace(".", "").replace(",", ".")),
                            lambda v: "" if v is None else _num_text(v).replace(".", ","))
    if all(_ISO_D.match(t) for t in txt):
        return "DATE", _fmt(lambda v: None if v in (None, "") else str(v).strip(), plain)
    if all(_ISO_T.match(t) for t in txt):
        return "DATETIME", _fmt(lambda v: None if v in (None, "") else str(v).strip().replace("T", " "), plain)
    if all(_EU_D.match(t) for t in txt):
        def eu_date(v):
            if v in (None, ""):
                return None
            d, m, y = _EU_D.match(str(v).strip()).groups()
            return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"

        def eu_date_text(v):
            m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", str(v or ""))
            return f"{int(m.group(3))}.{int(m.group(2))}.{m.group(1)}" if m else ("" if v is None else str(v))
        return "DATE", _fmt(eu_date, eu_date_text)
    if all(_EU_T.match(t) for t in txt):
        def eu_ts(v):
            if v in (None, ""):
                return None
            d, m, y, hh, mm, ss = _EU_T.match(str(v).strip()).groups()
            return f"{int(y):04d}-{int(m):02d}-{int(d):02d} {int(hh):02d}:{mm}:{ss or '00'}"

        def eu_ts_text(v):
            m = re.match(r"^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)(?::(\d\d))?", str(v or ""))
            return f"{int(m.group(3))}.{int(m.group(2))}.{m.group(1)} {int(m.group(4))}:{m.group(5)}:{m.group(6) or '00'}" if m \
                else ("" if v is None else str(v))
        return "DATETIME", _fmt(eu_ts, eu_ts_text)
    words = {t.lower() for t in txt}
    if words <= {"true", "false", "da", "ne", "yes", "no"}:
        yes, no = ("da", "ne") if words & {"da", "ne"} else ("yes", "no") if words & {"yes", "no"} else ("true", "false")
        upper = all(t.isupper() for t in txt)
        return "BOOLEAN", _fmt(lambda v: None if v in (None, "") else int(str(v).strip().lower() in ("true", "da", "yes")),
                               lambda v: "" if v is None else ((yes if v else no).upper() if upper else (yes if v else no)))

    def text(v):
        if v is None or v == "":
            return None
        if isinstance(v, dt.datetime):
            return v.isoformat(sep=" ")
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)
    return "TEXT", _fmt(text, plain)


def column_names(head) -> list:
    out, seen = [], set()
    for i, h in enumerate(head):
        n = re.sub(r"\s+", " ", str(h).strip()) if h not in (None, "") else f"COL{i + 1}"
        base, k = n, 2
        while n.lower() in seen:
            n, k = f"{base}_{k}", k + 1
        seen.add(n.lower())
        out.append(n)
    return out


def _q(n):
    return '"' + n.replace('"', '""') + '"'


_WRITE_ACTIONS = {sqlite3.SQLITE_INSERT: "insert", sqlite3.SQLITE_UPDATE: "update", sqlite3.SQLITE_DELETE: "delete",
                  sqlite3.SQLITE_CREATE_TABLE: "create", sqlite3.SQLITE_DROP_TABLE: "drop",
                  sqlite3.SQLITE_ALTER_TABLE: "alter"}
WRITE_PARAM = ParamSpec("write", "Allow changes", False, "bool",
                        help="INSERT, UPDATE, DELETE, editing in the grid and CREATE TABLE are written back to the files "
                             "(a copy .bak is made before the first change); off = read only")


def workbook_write_block(path):
    """parts of an .xlsx workbook that openpyxl does not keep when it saves – then the workbook is not written (None = ok)"""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (OSError, zipfile.BadZipFile):
        return "the workbook can not be read as a zip file"
    for part, what in (("xl/charts/", "charts"), ("xl/drawings/", "pictures or shapes"), ("xl/pivotTables/", "pivot tables"),
                       ("xl/externalLinks/", "links to other workbooks"), ("xl/slicers/", "slicers")):
        if any(n.startswith(part) for n in names):
            return f"the workbook has {what}, which would be lost when it is saved – it is not written"
    return None


def add_sheet(path, data: bytes, sheet: str, replace: bool = False):
    """adds the first sheet of the workbook `data` (made by the export) as a new sheet of the workbook `path`:
    values, number formats, fonts, column widths, frozen rows and the AutoFilter. A sheet of the same name gets a
    number – or, with replace, is replaced in its place. Returns (the name of the sheet, replaced)."""
    import openpyxl
    from copy import copy
    why = workbook_write_block(path)
    if why:
        raise RuntimeError(why)
    src = openpyxl.load_workbook(io.BytesIO(data)).worksheets[0]
    wb = openpyxl.load_workbook(path, keep_vba=path.lower().endswith(".xlsm"))
    base = (re.sub(r"[\[\]:*?/\\]", "_", sheet or "Sheet").strip() or "Sheet")[:31]
    old = next((n for n in wb.sheetnames if n.lower() == base.lower()), None)
    replaced = bool(replace and old)
    if replaced:
        at = wb.sheetnames.index(old)
        was_active = wb.active.title == old
        wb.remove(wb[old])
        ws = wb.create_sheet(base, at)
        if was_active:
            wb.active = at
        name = base
    else:
        name, k = base, 2
        while name.lower() in (n.lower() for n in wb.sheetnames):
            suffix = f" ({k})"
            name, k = base[:31 - len(suffix)] + suffix, k + 1
        ws = wb.create_sheet(name)
    for row in src.iter_rows():
        for c in row:
            if c.value is None and not c.has_style:
                continue
            t = ws.cell(c.row, c.column, c.value)
            if c.has_style:
                t.number_format = c.number_format
                t.font = copy(c.font)
                t.alignment = copy(c.alignment)
                t.fill = copy(c.fill)
    for key, dim in src.column_dimensions.items():
        if dim.width:
            ws.column_dimensions[key].width = dim.width
    ws.freeze_panes = src.freeze_panes
    if src.auto_filter and src.auto_filter.ref:
        ws.auto_filter.ref = src.auto_filter.ref
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")
    FileDbDriver._replace(path, lambda tmp: wb.save(tmp))
    return name, replaced


class FileDbDriver(SQLiteDriver):
    """the common part: an in-memory SQLite database filled from files, read again when they change, written back
    when changes are allowed"""
    native_autocommit = True
    object_types = [M.TABLE, M.VIEW]
    read_only_text = "read only – the files are not changed"
    can_write = True                     # (the kind of file can be written at all)

    def connect(self, params: dict):
        self.module = sqlite3
        self.params_used = dict(params)
        self.writable = bool(params.get("write")) and self.can_write
        self.conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None, cached_statements=0)
        self._stamp = None
        self.tables_info = {}              # table → {"source": …, "rows": n, …, how to write it back}
        self.load_errors = []
        self._loading = False
        self._dirty = {}                   # table → "insert" / "update" / "delete" / "create"
        self._denied = None
        self._backed_up = set()
        self.conn.set_authorizer(self._authorize)
        self._load()
        self.after_connect()

    # ---- what a statement may change (checked by SQLite when it prepares the statement)
    def _authorize(self, action, arg1, arg2, dbname, trigger):
        kind = _WRITE_ACTIONS.get(action)
        if kind is None or self._loading or dbname == "temp" or (arg1 or "").lower().startswith("sqlite_"):
            return sqlite3.SQLITE_OK
        if not self.writable:
            self._denied = self.read_only_text + " (SELECT, views and temporary tables can be used" + \
                ("; switch on Allow changes in the connection to write to the files)" if self.can_write else ")")
            return sqlite3.SQLITE_DENY
        if kind in ("drop", "alter"):
            self._denied = "the files are not deleted and their columns are not changed (DROP / ALTER TABLE)"
            return sqlite3.SQLITE_DENY
        if kind != "create":
            info = self.tables_info.get(arg1)
            why = info.get("no_write") if info else None
            if why:
                self._denied = f"{arg1}: {why}"
                return sqlite3.SQLITE_DENY
        self._dirty.setdefault(arg1, kind)
        return sqlite3.SQLITE_OK

    def _sql(self, fn, *a, **k):
        self._denied = None
        try:
            return fn(*a, **k)
        except sqlite3.DatabaseError as e:
            if self._denied and "not authorized" in str(e):
                raise RuntimeError(f"{self.display}: {self._denied}") from None
            raise

    # (subclasses) the files and their stamp; read them into self.conn; write a table back
    def _files(self) -> list:
        raise NotImplementedError

    def _read_all(self):
        raise NotImplementedError

    def _write_back(self, tables: dict):
        raise NotImplementedError

    def _stamp_now(self):
        out = []
        for f in self._files():
            try:
                st = os.stat(f)
                out.append((f, st.st_mtime_ns, st.st_size))
            except OSError:
                pass
        return tuple(sorted(out))

    def _load(self):
        self._loading = True
        try:
            for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
                self.conn.execute(f"DROP TABLE IF EXISTS {_q(name)}")
            self.tables_info = {}
            self._stamp = self._stamp_now()
            self._read_all()
        finally:
            self._loading = False
        self._dirty = {}

    def refresh(self, force=False):
        """read the files again when one of them changed (or was added / removed) – not while changes wait"""
        if self._dirty and not force:
            return False
        if force or self._stamp_now() != self._stamp:
            views = self.conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'view'").fetchall()
            if self.conn.in_transaction:
                self.conn.rollback()
            self._load()
            for name, sql in views:            # (views of the user over the tables)
                try:
                    self.conn.execute(sql)
                except sqlite3.Error:
                    pass
            return True
        return False

    def _table(self, name, head, rows):
        """create a table from the names of the columns and the rows (values of a file); the converters (with .fmt)"""
        cols = column_names(head)
        n = len(cols)
        rows = [list(r[:n]) + [None] * (n - len(r)) for r in rows]
        kinds = [column_type([r[i] for r in rows]) for i in range(n)]
        existing = {x[0].lower() for x in self.conn.execute("SELECT name FROM sqlite_master").fetchall()}
        base, k = name, 2
        while name.lower() in existing:
            name, k = f"{base}_{k}", k + 1
        self.conn.execute(f"CREATE TABLE {_q(name)} ({', '.join(f'{_q(c)} {t}' for c, (t, _) in zip(cols, kinds))})")
        conv = [f for _, f in kinds]
        data = []
        for r in rows:
            try:
                data.append(tuple(f(v) for f, v in zip(conv, r)))
            except (ValueError, TypeError, AttributeError):
                data.append(tuple(None if v in (None, "") else str(v) for v in r))
        self.conn.executemany(f"INSERT INTO {_q(name)} VALUES ({', '.join('?' * n)})", data)
        self._last_kinds = kinds
        return name

    def _rows_of(self, table):
        cur = self.conn.execute(f"SELECT * FROM {_q(table)}")
        names = [d[0] for d in cur.description]
        types = {r[1]: (r[2] or "").upper() for r in self.conn.execute(f"PRAGMA table_info({_q(table)})")}
        return names, [types.get(n, "") for n in names], cur.fetchall()

    def _backup(self, path):
        if path in self._backed_up or not os.path.exists(path):
            return
        shutil.copy2(path, path + ".bak")
        self._backed_up.add(path)

    @staticmethod
    def _replace(path, write):
        """write a file safely: a temporary file next to it, then rename"""
        d = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(prefix=".dbw-", dir=d)
        os.close(fd)
        try:
            write(tmp)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _paths_of(self, tables) -> list:
        """the files that writing these tables changes"""
        return self._files()

    def open_elsewhere(self, paths=None) -> list:
        """files that another program has open now: the lock files of Excel (~$name) and LibreOffice (.~lock.name#)"""
        return lock_owners(paths or self._files())

    def flush(self):
        """write the changed tables back to their files – not when another program changed one of them after it was
        read, or has it open (its own copy would overwrite the change)"""
        if not self._dirty:
            return
        if self._stamp_now() != self._stamp:
            self._dirty = {}
            self.refresh(force=True)
            raise RuntimeError(f"{self.display}: a file was changed by another program after it was read – the changes are "
                               "not written; the files are read again, repeat the change")
        busy = self.open_elsewhere(self._paths_of(self._dirty))
        if busy:
            self._dirty = {}
            self.refresh(force=True)
            names = ", ".join(f"{f} in {p}" for f, p in busy)
            raise RuntimeError(f"{self.display}: open in another program ({names}) – close it there first, otherwise that "
                               "program would overwrite the change when it saves; the changes are not written")
        dirty, self._dirty = self._dirty, {}
        try:
            self._write_back(dirty)
        except Exception:
            self.refresh(force=True)           # (the files were not changed: show them as they are)
            raise
        self._stamp = self._stamp_now()

    # ---- statements
    def _check_write(self, sql):
        if self.writable:
            return
        s = re.sub(r"^(\s*(--[^\n]*\n|/\*.*?\*/))*\s*", "", sql, flags=re.S)
        if self.is_select(s) or re.match(r"(CREATE\s+(TEMP|TEMPORARY)\s+(TABLE|VIEW)|CREATE\s+VIEW|DROP\s+VIEW|EXPLAIN|PRAGMA|WITH)\b", s, re.I):
            return
        raise RuntimeError(f"{self.display}: {self.read_only_text} (SELECT, views and temporary tables can be used"
                           + ("; switch on Allow changes in the connection to write to the files)" if self.can_write else ")"))

    def _auto_commit(self):
        if self.autocommit:
            self.flush()

    def execute(self, sql, params=None, max_rows=500):
        self.refresh()
        self._check_write(sql)
        return self._sql(super().execute, sql, params, max_rows)

    def run(self, sql, params=()):
        self.refresh()
        return self._sql(super().run, sql, params)

    def commit(self):
        if self.conn is not None and self.conn.in_transaction:
            self.conn.commit()
        self.flush()

    def rollback(self):
        if self.conn is not None and self.conn.in_transaction:
            self.conn.rollback()
        if self._dirty:
            self._dirty = {}
            self.refresh(force=True)

    def query(self, sql, params=()):
        self.refresh()
        return self._sql(super().query, sql, params)

    def list_objects(self, otype, schema=None):
        self.refresh()
        return super().list_objects(otype, schema)

    def get_ddl(self, obj):
        info = self.tables_info.get(obj.name, {})
        state = ("changes are written back to the file" + (f" – not this one: {info['no_write']}" if info.get("no_write") else "")) \
            if self.writable else self.read_only_text
        head = f"-- {obj.name}: {info.get('source', '')} ({info.get('rows', 0)} rows; {state})\n" if info else ""
        return head + super().get_ddl(obj)

    def row_estimate(self, table, schema=None):
        info = self.tables_info.get(table) or next((v for k, v in self.tables_info.items() if k.lower() == (table or "").lower()), None)
        return info.get("rows") if info else None

    def _ro(self, *a, **k):
        raise RuntimeError(f"{self.display}: {self.read_only_text}")

    def update_row_sql(self, *a, **k):
        return super().update_row_sql(*a, **k) if self.writable else self._ro()

    def insert_row_sql(self, *a, **k):
        return super().insert_row_sql(*a, **k) if self.writable else self._ro()

    def delete_row_sql(self, *a, **k):
        return super().delete_row_sql(*a, **k) if self.writable else self._ro()


# ------------------------------------------------------------------ CSV / TSV folder
class CsvDriver(FileDbDriver):
    key = "csv"
    display = "CSV / TSV folder"
    module_hint = ""
    params = [
        ParamSpec("folder", "Folder with the files", "", "dir"),
        ParamSpec("delimiter", "Delimiter", "auto", "choice", choices=["auto", ",", ";", "tab", "|"], strict=True,
                  help="auto: found from the file (.tsv = tab)"),
        ParamSpec("encoding", "Encoding", "auto", "choice", choices=["auto", "utf-8", "cp1250", "latin-1"], strict=True,
                  help="auto: UTF-8 when the file is valid UTF-8, else Windows-1250"),
        ParamSpec("header", "First row", "auto", "choice", choices=["auto", "names of the columns", "data"], strict=True),
        WRITE_PARAM,
    ]
    EXT = (".csv", ".tsv", ".txt", ".tab")

    def connect(self, params: dict):
        folder = (params.get("folder") or "").strip()
        if not folder or not os.path.isdir(folder):
            raise RuntimeError(f"The folder {folder or '(empty)'} does not exist")
        self.folder = folder
        super().connect(params)
        self.server_version = f"CSV / TSV folder {folder} – {len(self.tables_info)} file(s)" + ("; changes allowed" if self.writable else "")
        busy = self.open_elsewhere()
        if busy:
            self.server_version += "; open in another program: " + ", ".join(f"{f} ({p})" for f, p in busy)

    def _files(self):
        only = self.params_used.get("only")                  # (the import of one file: only it)
        try:
            return [os.path.join(self.folder, f) for f in sorted(os.listdir(self.folder))
                    if f.lower().endswith(self.EXT) and os.path.isfile(os.path.join(self.folder, f)) and (not only or f == only)]
        except OSError:
            return []

    def _decode(self, raw: bytes):
        """(text, encoding used)"""
        enc = self.params_used.get("encoding") or "auto"
        if enc != "auto":
            return raw.decode(enc, errors="replace"), enc
        for e in ("utf-8-sig", "cp1250"):
            try:
                txt = raw.decode(e)
                return txt, ("utf-8-sig" if e == "utf-8-sig" and raw.startswith(b"\xef\xbb\xbf") else "utf-8" if e == "utf-8-sig" else e)
            except UnicodeDecodeError:
                continue
        return raw.decode("latin-1"), "latin-1"

    def _dialect(self, text, path):
        d = self.params_used.get("delimiter") or "auto"
        if d != "auto":
            return "\t" if d == "tab" else d
        if path.lower().endswith((".tsv", ".tab")):
            return "\t"
        sample = "\n".join(text.splitlines()[:50])
        try:
            return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            counts = {c: sample.count(c) for c in (";", ",", "\t", "|")}
            return max(counts, key=counts.get) if any(counts.values()) else ","

    def _read_all(self):
        for path in self._files():
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                text, enc = self._decode(raw)
                delim = self._dialect(text, path)
                rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
                if not rows:
                    continue
                mode = self.params_used.get("header") or "auto"
                header = not (mode == "data" or (mode == "auto" and not self._looks_like_header(rows)))
                if header:
                    head, data = rows[0], rows[1:]
                else:
                    head, data = [f"COL{i + 1}" for i in range(max(len(r) for r in rows))], rows
                name = self._table(os.path.splitext(os.path.basename(path))[0], head, data)
                self.tables_info[name] = {"source": os.path.basename(path), "rows": len(data),
                                          "delimiter": "tab" if delim == "\t" else delim, "path": path, "encoding": enc,
                                          "delim": delim, "header": header, "fmts": [f.fmt for _, f in self._last_kinds],
                                          "crlf": b"\r\n" in raw[:65536]}
            except Exception as e:      # noqa: BLE001
                self.load_errors.append(f"{os.path.basename(path)}: {e}")

    @staticmethod
    def _looks_like_header(rows):
        """the first row is the names of the columns: all of them text, and not like the values below them"""
        first = rows[0]
        if any(c.strip() == "" for c in first) and sum(1 for c in first if c.strip()) < 2:
            return False
        if any(_INT.match(c.strip()) or _DOT.match(c.strip()) or _COMMA.match(c.strip()) or _ISO_D.match(c.strip()) for c in first if c.strip()):
            return False
        return True

    def _paths_of(self, tables):
        return [self.tables_info[t]["path"] for t in tables if t in self.tables_info and self.tables_info[t].get("path")]

    def _default_delim(self):
        d = self.params_used.get("delimiter") or "auto"
        if d != "auto":
            return "\t" if d == "tab" else d
        used = [i.get("delim") for i in self.tables_info.values() if i.get("delim")]
        return max(set(used), key=used.count) if used else ";"

    def _write_back(self, tables: dict):
        for name, kind in tables.items():
            info = self.tables_info.get(name)
            if info is None:                   # a new table: a new file
                if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone():
                    continue
                path = os.path.join(self.folder, name + ".csv")
                if os.path.exists(path):
                    raise RuntimeError(f"The file {os.path.basename(path)} exists already")
                enc = self.params_used.get("encoding") or "auto"
                info = {"source": os.path.basename(path), "path": path, "delim": self._default_delim(),
                        "encoding": "utf-8-sig" if enc == "auto" else enc, "header": True, "fmts": None, "crlf": os.name == "nt"}
                info["delimiter"] = "tab" if info["delim"] == "\t" else info["delim"]
            names, types, rows = self._rows_of(name)
            fmts = info.get("fmts") or []
            if len(fmts) != len(names):
                fmts = [self._fmt_for(t) for t in types]
            buf = io.StringIO()
            w = csv.writer(buf, delimiter=info["delim"], lineterminator="\r\n" if info.get("crlf") else "\n")
            if info.get("header", True):
                w.writerow(names)
            for r in rows:
                w.writerow([f(v) for f, v in zip(fmts, r)])
            data = buf.getvalue().encode(info["encoding"] if info["encoding"] != "utf-8-sig" else "utf-8-sig", errors="replace")
            self._backup(info["path"])

            def write(tmp, data=data):
                with open(tmp, "wb") as f:
                    f.write(data)
            self._replace(info["path"], write)
            info["rows"] = len(rows)
            info["fmts"] = fmts
            self.tables_info[name] = info

    @staticmethod
    def _fmt_for(sql_type):
        if "REAL" in sql_type or "FLOA" in sql_type or "DOUB" in sql_type or "NUM" in sql_type or "DEC" in sql_type:
            return lambda v: "" if v is None else _num_text(v)
        return lambda v: "" if v is None else _num_text(v)


# ------------------------------------------------------------------ spreadsheet workbook (.xlsx / .xlsm / .ods / .xls)
class ExcelDriver(FileDbDriver):
    key = "excel"
    display = "Workbook (.xlsx, .ods, .xls)"
    module_hint = ""
    params = [
        ParamSpec("file", "Workbook", "", "file",
                  file_filter="Workbooks (*.xlsx *.xlsm *.ods *.xls);;Excel (*.xlsx *.xlsm *.xls);;OpenDocument (*.ods);;All files (*)"),
        ParamSpec("header", "Names of the columns", "auto", "choice",
                  choices=["auto", "first row", "none"], strict=True,
                  help="auto: the tables of the workbook (Insert ▸ Table) as they are; on other sheets the first row of "
                       "names, also when the data does not start in A1"),
        WRITE_PARAM,
    ]

    def connect(self, params: dict):
        path = (params.get("file") or "").strip().strip('"')
        if not path or not os.path.isfile(path):
            raise RuntimeError(f"The file {path or '(empty)'} does not exist")
        self.path = path
        low = path.lower()
        self.kind = "ods" if low.endswith(".ods") else "xls" if low.endswith(".xls") else "xlsx"
        self.can_write = self.kind in ("xlsx", "ods")
        self.read_seconds = 0.0
        super().connect(params)
        label = {"ods": "OpenDocument", "xls": "Excel 97–2003"}.get(self.kind, "Excel")
        self.server_version = f"{label} {os.path.basename(path)} – {len(self.tables_info)} table(s)" + \
            ("; changes allowed" if self.writable else "") + \
            ("; read only (.xls is not written)" if params.get("write") and not self.can_write else "")
        busy = self.open_elsewhere()
        if busy:
            self.server_version += f"; open in {busy[0][1]}" + (" – changes are not written while it is open" if self.writable else "")

    def _files(self):
        return [self.path]

    CACHE_ROWS = 20_000                   # workbooks with more rows are kept as SQLite in ~/.datakrator/cache

    def _cache_file(self):
        import hashlib
        from ..core import config
        st = os.stat(self.path)
        key = f"{os.path.abspath(self.path)}|{st.st_mtime_ns}|{st.st_size}|{self.params_used.get('header') or 'auto'}|2"
        return os.path.join(config.CONFIG_DIR, "cache", hashlib.sha1(key.encode()).hexdigest() + ".sqlite")

    def _from_cache(self):
        import json
        try:
            f = self._cache_file()
            if not os.path.exists(f) or not os.path.exists(f + ".json"):
                return False
            src = sqlite3.connect(f)
            try:
                src.backup(self.conn)
            finally:
                src.close()
            info = json.load(open(f + ".json", encoding="utf-8"))
            self.tables_info, self.load_errors = info["tables"], info.get("errors", [])
            block = self._no_write_reason() if self.kind == "xlsx" else None
            for v in self.tables_info.values():
                v["no_write"] = block
            self.from_cache = True
            return True
        except Exception:      # noqa: BLE001
            return False

    def _to_cache(self):
        import glob
        import json
        try:
            f = self._cache_file()
            os.makedirs(os.path.dirname(f), exist_ok=True)
            for old in sorted(glob.glob(os.path.join(os.path.dirname(f), "*.sqlite")), key=os.path.getmtime)[:-20]:
                for x in (old, old + ".json"):     # (the 20 newest are kept)
                    try:
                        os.unlink(x)
                    except OSError:
                        pass
            tmp = f + ".part"
            dst = sqlite3.connect(tmp)
            try:
                self.conn.backup(dst)
            finally:
                dst.close()
            os.replace(tmp, f)
            json.dump({"tables": self.tables_info, "errors": self.load_errors}, open(f + ".json", "w", encoding="utf-8"))
        except Exception:      # noqa: BLE001
            pass

    def _read_all(self):
        import time
        from ..core.sheets import col_letters, read_workbook
        t0 = time.perf_counter()
        self.from_cache = False
        if self._from_cache():
            self.read_seconds = time.perf_counter() - t0
            return
        try:
            sheets = read_workbook(self.path)
        except zipfile.BadZipFile as e:
            raise RuntimeError(f"{os.path.basename(self.path)} is not a workbook (.xlsx / .ods) or it is damaged") from e
        self.read_seconds = time.perf_counter() - t0
        mode = self.params_used.get("header") or "auto"
        block = self._no_write_reason() if self.kind == "xlsx" else None
        for sh in sheets:
            try:
                rows = sh.rows
                tables = sh.tables if mode == "auto" else []
                for tname, r0, c0, r1, c1 in tables:
                    cells = [list((rows[r] if r < len(rows) else []) + [None] * (c1 + 1))[c0:c1 + 1] for r in range(r0, r1 + 1)]
                    if not cells:
                        continue
                    data = [r for r in cells[1:] if any(v not in (None, "") for v in r)]
                    name = self._table(tname, cells[0], data)
                    ref = f"{col_letters(c0)}{r0 + 1}:{col_letters(c1)}{r1 + 1}"
                    self.tables_info[name] = {"source": f"{sh.name}!{ref} (table {tname})", "rows": len(data),
                                              "sheet": sh.name, "head": r0, "c0": c0, "c1": c1 + 1, "xltable": tname,
                                              "end": r1, "no_write": block, "header": True}
                if tables:
                    continue
                head_i, c0, c1 = self._header(rows, mode)
                if head_i is None:
                    continue
                if mode == "none":
                    head = [f"COL{i + 1}" for i in range(c1 - c0)]
                    data = rows[head_i:]
                else:
                    head = (rows[head_i] + [None] * c1)[c0:c1]
                    data = rows[head_i + 1:]
                last = head_i + len(data) - (1 if mode == "none" else 0)
                data = [(r + [None] * c1)[c0:c1] for r in data]
                data = [r for r in data if any(v not in (None, "") for v in r)]
                name = self._table(sh.name, head, data)
                self.tables_info[name] = {"source": f"{sh.name}!{col_letters(c0)}{head_i + 1}", "rows": len(data),
                                          "sheet": sh.name, "head": head_i, "c0": c0, "c1": c1, "end": last,
                                          "header": mode != "none", "no_write": block}
            except Exception as e:      # noqa: BLE001
                self.load_errors.append(f"{sh.name}: {e}")
        if sum(v.get("rows", 0) for v in self.tables_info.values()) >= self.CACHE_ROWS:
            self._to_cache()

    def _no_write_reason(self):
        return workbook_write_block(self.path) if self.kind == "xlsx" else None

    @staticmethod
    def _header(rows, mode):
        """(row of the names, first column, end column) – the names are the first row with at least two texts (or one
        when the sheet has one column) whose next row has values under them; a title above the table is skipped"""
        used = [i for i, r in enumerate(rows) if any(v not in (None, "") for v in r)]
        if not used:
            return None, 0, 0
        if mode in ("first row", "none"):
            i = used[0]
            r = rows[i]
            nz = [k for k, v in enumerate(r) if v not in (None, "")]
            c1 = max(k for j in used for k, v in enumerate(rows[j]) if v not in (None, "")) + 1
            return i, min(nz), c1
        for i in used[:30]:
            r = rows[i]
            nz = [k for k, v in enumerate(r) if v not in (None, "")]
            if not nz or not all(isinstance(r[k], str) for k in nz):
                continue
            c0, c1 = min(nz), max(nz) + 1
            if len(nz) < 2 and not all(len([v for v in rows[j] if v not in (None, "")]) <= 1 for j in used):
                continue
            nxt = next((rows[j] for j in used if j > i), None)
            if nxt is None:
                continue
            under = sum(1 for k in range(c0, c1) if k < len(nxt) and nxt[k] not in (None, ""))
            if under >= max(1, (c1 - c0) // 2):
                return i, c0, c1
        i = used[0]
        nz = [k for k, v in enumerate(rows[i]) if v not in (None, "")]
        return i, min(nz), max(k for j in used for k, v in enumerate(rows[j]) if v not in (None, "")) + 1

    # ---- writing back (openpyxl, formulas and formats of the workbook are kept)
    def _write_back(self, tables: dict):
        if self.kind == "ods":
            return self._write_back_ods(tables)
        try:
            import openpyxl
        except ImportError as e:
            raise RuntimeError("Writing to a workbook needs the Python package openpyxl (pip install openpyxl)") from e
        why = self._no_write_reason()
        if why:
            raise RuntimeError(why)
        keep_vba = self.path.lower().endswith(".xlsm")
        wb = openpyxl.load_workbook(self.path, keep_vba=keep_vba)
        for name in tables:
            info = self.tables_info.get(name)
            exists = self.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
            if not exists:
                continue
            names, types, rows = self._rows_of(name)
            if info is None:                   # a new table: a new sheet
                if name in wb.sheetnames:
                    raise RuntimeError(f"The sheet {name} exists already")
                ws = wb.create_sheet(name[:31])
                ws.append(names)
                for c in ws[1]:
                    c.font = openpyxl.styles.Font(bold=True)
                for r in rows:
                    ws.append([self._cell_value(v, t) for v, t in zip(r, types)])
                for k, t in enumerate(types):
                    if t in ("DATE", "DATETIME"):
                        for row in ws.iter_rows(min_row=2, min_col=k + 1, max_col=k + 1):
                            row[0].number_format = "d.m.yyyy" if t == "DATE" else "d.m.yyyy h:mm:ss"
                self.tables_info[name] = {"source": f"{ws.title}!A1", "rows": len(rows), "sheet": ws.title, "head": 0,
                                          "c0": 0, "c1": len(names), "end": len(rows), "header": True, "no_write": None}
                continue
            ws = wb[info["sheet"]]
            top = info["head"] + (1 if info.get("header", True) else 0)          # 0-based first data row
            c0, c1 = info["c0"], info["c1"]
            old_end = info.get("end", top + info.get("rows", 0) - 1)
            # formulas in the data are not overwritten
            for row in ws.iter_rows(min_row=top + 1, max_row=max(old_end + 1, top + 1), min_col=c0 + 1, max_col=c1):
                for c in row:
                    if c.data_type == "f" or (isinstance(c.value, str) and c.value.startswith("=")):
                        raise RuntimeError(f"{name}: the cell {c.coordinate} has a formula – the sheet is not written "
                                           "(the formulas would be replaced by values)")
            formats = []
            for k in range(c0, c1):
                cell = ws.cell(top + 1, k + 1)
                formats.append(cell.number_format if cell.value is not None else None)
            for i, r in enumerate(rows):
                for k, (v, t) in enumerate(zip(r, types)):
                    cell = ws.cell(top + 1 + i, c0 + k + 1)
                    cell.value = self._cell_value(v, t)
                    if t in ("DATE", "DATETIME") and cell.value is not None and not cell.is_date:
                        cell.number_format = formats[k] if formats[k] and formats[k] != "General" else ("d.m.yyyy" if t == "DATE" else "d.m.yyyy h:mm:ss")
            for rr in range(top + len(rows), old_end + 1):                      # rows deleted: the cells emptied
                for k in range(c0, c1):
                    ws.cell(rr + 1, k + 1).value = None
            new_end = top + len(rows) - 1 if rows else top
            if info.get("xltable") and info["xltable"] in ws.tables:
                from ..core.sheets import col_letters
                ws.tables[info["xltable"]].ref = f"{col_letters(c0)}{info['head'] + 1}:{col_letters(c1 - 1)}{max(new_end, info['head'] + 1) + 1}"
                if ws.tables[info["xltable"]].autoFilter is not None:
                    ws.tables[info["xltable"]].autoFilter.ref = ws.tables[info["xltable"]].ref
            info["end"], info["rows"] = new_end, len(rows)
        self._backup(self.path)
        self._replace(self.path, lambda tmp: wb.save(tmp))
        wb.close()

    def _write_back_ods(self, tables: dict):
        """an OpenDocument workbook: only its content.xml is written (styles, charts and pictures stay)"""
        from ..core.sheets import write_ods
        updates, new, ranges, done = [], [], {}, []
        for name in tables:
            exists = self.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
            if not exists:
                continue
            names, types, rows = self._rows_of(name)
            vals = [[self._cell_value(v, t) for v, t in zip(r, types)] for r in rows]
            info = self.tables_info.get(name)
            if info is None:
                new.append((name, names, vals))
                done.append((name, None, len(rows)))
                continue
            top = info["head"] + (1 if info.get("header", True) else 0)
            old_end = info.get("end", top + info.get("rows", 0) - 1)
            updates.append({"sheet": info["sheet"], "top": top, "c0": info["c0"], "c1": info["c1"], "old_end": old_end, "rows": vals})
            new_end = top + len(rows) - 1 if rows else top
            if info.get("xltable"):
                ranges[info["xltable"]] = max(new_end, info["head"] + 1)
            done.append((name, new_end, len(rows)))
        self._backup(self.path)
        write_ods(self.path, updates, new, ranges)
        for name, end, n in done:
            if end is None:
                cols = len(self._rows_of(name)[0])
                self.tables_info[name] = {"source": f"{name}!A1", "rows": n, "sheet": name, "head": 0, "c0": 0, "c1": cols,
                                          "end": n, "header": True, "no_write": None}
            else:
                self.tables_info[name]["end"], self.tables_info[name]["rows"] = end, n

    @staticmethod
    def _cell_value(v, t):
        if v is None:
            return None
        if t == "BOOLEAN":
            return bool(v)
        if t in ("DATE", "DATETIME") and isinstance(v, str):
            try:
                d = dt.datetime.fromisoformat(v.replace("T", " "))
                return d
            except ValueError:
                return v
        return v


def lock_owners(paths) -> list:
    """[(file name, "Excel" / "LibreOffice (user)")] of the files that another program has open now (its lock file)"""
    out = []
    for f in paths:
        d, b = os.path.split(f)
        ms = os.path.join(d, "~$" + b[2:] if len(b) > 7 else "~$" + b)     # (Excel cuts the first two letters of long names)
        for lock, prog in ((ms, "Excel"), (os.path.join(d, "~$" + b), "Excel"), (os.path.join(d, f".~lock.{b}#"), "LibreOffice")):
            if os.path.exists(lock):
                who = ""
                if prog == "LibreOffice":
                    try:
                        who = open(lock, encoding="utf-8", errors="replace").read().split(",")[1].strip()
                    except (OSError, IndexError):
                        who = ""
                out.append((os.path.basename(f), prog + (f" ({who})" if who else "")))
                break
    return out
