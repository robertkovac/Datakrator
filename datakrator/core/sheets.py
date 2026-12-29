"""Fast readers of spreadsheet files: .xlsx / .xlsm (own streaming reader), .ods (own reader), .xls (xlrd).

Each reader returns a list of Sheet(name, rows, tables): rows are the cell values by position (row 0 = the first row of
the sheet; empty cells None; numbers int / float, dates datetime, booleans bool, the rest str); tables are the tables
of the workbook defined on the sheet (Excel: Insert ▸ Table) as (name, r0, c0, r1, c1), 0-based and inclusive.

The xlsx reader parses the XML with expat as a stream – about eight times faster than openpyxl and with much less
memory (200,000 rows × 8 columns: ~3 s instead of ~25 s). Values are the ones Excel saved (formulas are not computed).
"""
from __future__ import annotations

import datetime as dt
import posixpath
import re
import xml.parsers.expat
import zipfile
from dataclasses import dataclass, field

_REF = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)$")
_DATE_IDS = set(range(14, 23)) | {45, 46, 47}
_EPOCH = dt.datetime(1899, 12, 30)
_EPOCH_1904 = dt.datetime(1904, 1, 1)


@dataclass
class Sheet:
    name: str
    rows: list = field(default_factory=list)
    tables: list = field(default_factory=list)       # (name, r0, c0, r1, c1)


def col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def col_letters(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_range(ref: str):
    """'B4:D10' → (3, 1, 9, 3) – 0-based, inclusive"""
    a, _, b = ref.replace("$", "").partition(":")
    ma, mb = _REF.match(a), _REF.match(b or a)
    if not ma or not mb:
        raise ValueError(f"not a range: {ref}")
    return int(ma.group(2)) - 1, col_index(ma.group(1)), int(mb.group(2)) - 1, col_index(mb.group(1))


def _is_date_format(code: str) -> bool:
    c = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", code or "").lower()      # (quoted text, escapes, colours / locales)
    return bool(re.search(r"[dmyhs]", c)) and not re.fullmatch(r"[#0.,%e+\- ]*", c)


def _excel_date(v: float, d1904=False):
    try:
        d = (_EPOCH_1904 if d1904 else _EPOCH) + dt.timedelta(days=v)
    except (OverflowError, ValueError):
        return v
    return d.replace(microsecond=round(d.microsecond / 1000) * 1000 % 1_000_000) if d.microsecond else d


def _num(v: str):
    if v.isdigit() and len(v) < 16:
        return int(v)
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() and abs(f) < 2 ** 53 and "e" not in v.lower() and "." not in v else f


def _parse(stream, start, end, chars):
    p = xml.parsers.expat.ParserCreate(namespace_separator=None)
    p.buffer_text = True
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    p.ParseFile(stream)


def _local(name: str) -> str:
    return name.rsplit(":", 1)[-1]


# ------------------------------------------------------------------ xlsx
def read_xlsx(path: str, max_rows: int | None = None) -> list:
    z = zipfile.ZipFile(path)
    names = set(z.namelist())

    def rels(part):
        d, b = posixpath.split(part)
        rp = posixpath.join(d, "_rels", b + ".rels")
        out = {}
        if rp in names:
            def s(n, a):
                if _local(n) == "Relationship":
                    t = a.get("Target", "")
                    out[a.get("Id")] = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(d, t))
            _parse(z.open(rp), s, lambda n: None, lambda d_: None)
        return out

    # the workbook: sheets in order, the 1904 date system
    sheets, d1904 = [], False

    def wb_start(n, a):
        nonlocal d1904
        ln = _local(n)
        if ln == "sheet":
            rid = next((v for k, v in a.items() if _local(k) == "id"), None)
            sheets.append((a.get("name"), rid, a.get("state")))
        elif ln == "workbookPr" and a.get("date1904") in ("1", "true"):
            d1904 = True
    _parse(z.open("xl/workbook.xml"), wb_start, lambda n: None, lambda d_: None)
    wb_rels = rels("xl/workbook.xml")

    # styles: which cell formats are dates
    date_xf = []
    if "xl/styles.xml" in names:
        custom, xfs, state = {}, [], {"xfs": False}

        def st_start(n, a):
            ln = _local(n)
            if ln == "numFmt":
                custom[int(a.get("numFmtId", "0"))] = a.get("formatCode", "")
            elif ln == "cellXfs":
                state["xfs"] = True
            elif ln == "xf" and state["xfs"]:
                xfs.append(int(a.get("numFmtId", "0")))

        def st_end(n):
            if _local(n) == "cellXfs":
                state["xfs"] = False
        _parse(z.open("xl/styles.xml"), st_start, st_end, lambda d_: None)
        date_xf = [(i in _DATE_IDS) or (i in custom and _is_date_format(custom[i])) for i in xfs]

    # shared strings (rich text: all runs, without the phonetic part)
    shared = []
    if "xl/sharedStrings.xml" in names:
        cur, st = [], {"t": False, "ph": 0}

        def ss_start(n, a):
            ln = _local(n)
            if ln == "si":
                cur.clear()
            elif ln == "t":
                st["t"] = True
            elif ln == "rPh":
                st["ph"] += 1

        def ss_end(n):
            ln = _local(n)
            if ln == "si":
                shared.append("".join(cur))
            elif ln == "t":
                st["t"] = False
            elif ln == "rPh":
                st["ph"] -= 1

        def ss_chars(d_):
            if st["t"] and not st["ph"]:
                cur.append(d_)
        _parse(z.open("xl/sharedStrings.xml"), ss_start, ss_end, ss_chars)

    out = []
    for name, rid, state in sheets:
        part = wb_rels.get(rid)
        if not part or part not in names:
            continue
        sh = Sheet(name)
        rows = sh.rows
        # (the hot loop: plain locals, no namespaces – a sheet may have millions of cells)
        st_row = [None]
        st = [-1, -1, None, 0, False]          # row index, column index, type, style, in value
        vbuf = []
        nd = len(date_xf)

        class _Stop(Exception):
            pass

        def c_start(n, a, rows=rows, vbuf=vbuf, st=st):
            if n[-1] == "c" and (n == "c" or n.endswith(":c")):
                r = a.get("r")
                if r:
                    k = 0
                    while k < len(r) and r[k] > "9":
                        k += 1
                    letters = r[:k]
                    ci = 0
                    for ch in letters:
                        ci = ci * 26 + ord(ch) - 64
                    st[1] = ci - 1
                else:
                    st[1] += 1
                st[2] = a.get("t")
                sv = a.get("s")
                st[3] = int(sv) if sv else 0
                vbuf.clear()
            elif n == "v" or n.endswith(":v") or ((n == "t" or n.endswith(":t")) and st[2] == "inlineStr"):
                st[4] = True
            elif n == "row" or n.endswith(":row"):
                r = a.get("r")
                ri = int(r) - 1 if r else st[0] + 1
                if max_rows is not None and ri >= max_rows:
                    raise _Stop
                while len(rows) < ri:
                    rows.append([])
                st[0], st[1] = ri, -1
                row = []
                st_row[0] = row
                rows.append(row)

        def c_end(n, vbuf=vbuf, st=st):
            if n[-1] == "c" and (n == "c" or n.endswith(":c")):
                raw = "".join(vbuf) if len(vbuf) != 1 else vbuf[0]
                t = st[2]
                if raw == "" and t != "inlineStr":
                    return
                if t is None or t == "n":
                    v = _num(raw)
                    if nd and st[3] < nd and date_xf[st[3]] and not isinstance(v, str):
                        v = _excel_date(float(v), d1904)
                elif t == "s":
                    k = int(raw)
                    v = shared[k] if k < len(shared) else raw
                elif t in ("str", "inlineStr", "e"):
                    v = raw
                elif t == "b":
                    v = raw in ("1", "true")
                elif t == "d":
                    try:
                        v = dt.datetime.fromisoformat(raw.replace("Z", ""))
                    except ValueError:
                        v = raw
                else:
                    v = raw
                row = st_row[0]
                ci = st[1]
                ln = len(row)
                if ln == ci:
                    row.append(v)
                elif ln < ci:
                    row.extend([None] * (ci - ln))
                    row.append(v)
                else:
                    row[ci] = v
            elif st[4] and (n[-1] == "v" or n[-1] == "t"):
                st[4] = False

        def c_chars(d_, vbuf=vbuf, st=st):
            if st[4]:
                vbuf.append(d_)
        try:
            _parse(z.open(part), c_start, c_end, c_chars)
        except _Stop:
            pass
        # the tables of the sheet
        for target in rels(part).values():
            if "/tables/" in target and target in names:
                info = {}

                def t_start(n, a):
                    if _local(n) == "table" and not info:
                        info.update(a)
                _parse(z.open(target), t_start, lambda n: None, lambda d_: None)
                try:
                    r0, c0, r1, c1 = parse_range(info.get("ref", ""))
                    sh.tables.append((info.get("displayName") or info.get("name") or "Table", r0, c0, r1, c1))
                except ValueError:
                    pass
        out.append(sh)
    z.close()
    return out


# ------------------------------------------------------------------ ods (OpenDocument / LibreOffice Calc)
def read_ods(path: str, max_rows: int | None = None) -> list:
    z = zipfile.ZipFile(path)
    out = []
    st = {"sheet": None, "row": None, "rrep": 1, "cell": None, "crep": 1, "text": [], "p": 0, "inann": 0}
    ranges = []                                   # (name, sheet, range) of named database ranges

    def value(a, txt):
        t = a.get("office:value-type")
        if t in ("float", "percentage", "currency"):
            return _num(a.get("office:value", "0"))
        if t == "date":
            s = a.get("office:date-value", "")
            try:
                return dt.datetime.fromisoformat(s) if "T" in s else dt.datetime.fromisoformat(s + "T00:00:00")
            except ValueError:
                return s
        if t == "time":
            return txt
        if t == "boolean":
            return a.get("office:boolean-value") == "true"
        return txt if txt != "" else None

    def start(n, a):
        if n == "table:table":
            st["sheet"] = Sheet(a.get("table:name", f"Sheet{len(out) + 1}"))
        elif n == "table:table-row" and st["sheet"] is not None:
            st["row"] = []
            st["rrep"] = min(int(a.get("table:number-rows-repeated", "1")), 100_000)
        elif n in ("table:table-cell", "table:covered-table-cell") and st["row"] is not None:
            st["cell"] = a
            st["crep"] = min(int(a.get("table:number-columns-repeated", "1")), 16_384)
            st["text"] = []
        elif n == "text:p" and st["cell"] is not None and not st["inann"]:
            if st["p"]:
                st["text"].append("\n")
            st["p"] += 1
        elif n == "office:annotation":
            st["inann"] += 1
        elif n == "text:s" and st["cell"] is not None:
            st["text"].append(" " * int(a.get("text:c", "1")))
        elif n == "table:database-range":
            ranges.append((a.get("table:name"), a.get("table:target-range-address", "")))

    def end(n):
        sh = st["sheet"]
        if n in ("table:table-cell", "table:covered-table-cell") and st["cell"] is not None:
            v = value(st["cell"], "".join(st["text"]))
            st["row"].extend([v] * st["crep"])
            st["cell"], st["p"] = None, 0
        elif n == "table:table-row" and st["row"] is not None:
            row = st["row"]
            while row and row[-1] is None:
                row.pop()
            reps = st["rrep"] if row else min(st["rrep"], 1000)    # (thousands of empty rows at the end of a sheet)
            for _ in range(reps):
                if max_rows is None or len(sh.rows) < max_rows:
                    sh.rows.append(list(row))
            st["row"] = None
        elif n == "table:table" and sh is not None:
            while sh.rows and not sh.rows[-1]:
                sh.rows.pop()
            out.append(sh)
            st["sheet"] = None
        elif n == "office:annotation":
            st["inann"] -= 1

    def chars(d_):
        if st["cell"] is not None and st["p"] and not st["inann"]:
            st["text"].append(d_)
    _parse(z.open("content.xml"), start, end, chars)
    z.close()
    by_name = {s.name: s for s in out}
    for name, addr in ranges:                      # Data ▸ Define Range: 'Sheet1'.A1:'Sheet1'.C10
        m = re.match(r"^'?([^'.]+)'?\.\$?([A-Z]+)\$?(\d+):'?[^'.]*'?\.\$?([A-Z]+)\$?(\d+)$", addr or "")
        if name and m and m.group(1) in by_name and not name.startswith("__"):
            by_name[m.group(1)].tables.append((name, int(m.group(3)) - 1, col_index(m.group(2)), int(m.group(5)) - 1, col_index(m.group(4))))
    return out


# ------------------------------------------------------------------ xls (the old binary Excel format)
def read_xls(path: str, max_rows: int | None = None) -> list:
    try:
        import xlrd
    except ImportError as e:
        from ..drivers.base import DriverNotInstalled
        raise DriverNotInstalled("The old Excel format (.xls) needs the Python package xlrd (pip install xlrd) – "
                                 "or save the workbook as .xlsx") from e
    book = xlrd.open_workbook(path, on_demand=True)
    out = []
    for sx in range(book.nsheets):
        ws = book.sheet_by_index(sx)
        sh = Sheet(ws.name)
        for r in range(ws.nrows if max_rows is None else min(ws.nrows, max_rows)):
            row = []
            for c in range(ws.ncols):
                cell = ws.cell(r, c)
                t = cell.ctype
                if t in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    v = None
                elif t == xlrd.XL_CELL_NUMBER:
                    v = _num(repr(cell.value)) if not float(cell.value).is_integer() else int(cell.value)
                elif t == xlrd.XL_CELL_DATE:
                    try:
                        v = xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
                    except Exception:      # noqa: BLE001
                        v = cell.value
                elif t == xlrd.XL_CELL_BOOLEAN:
                    v = bool(cell.value)
                elif t == xlrd.XL_CELL_ERROR:
                    v = xlrd.error_text_from_code.get(cell.value, "#ERR")
                else:
                    v = cell.value
                row.append(v)
            while row and row[-1] is None:
                row.pop()
            sh.rows.append(row)
        out.append(sh)
        book.unload_sheet(sx)
    return out


def read_workbook(path: str, max_rows: int | None = None) -> list:
    low = path.lower()
    if low.endswith(".ods"):
        return read_ods(path, max_rows)
    if low.endswith(".xls"):
        return read_xls(path, max_rows)
    return read_xlsx(path, max_rows)


# ------------------------------------------------------------------ writing to .ods (only content.xml is changed)
_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "calcext": "urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0",
}


def _q(prefix, local):
    return f"{{{_NS[prefix]}}}{local}"


_ROW, _CELL, _COVERED = _q("table", "table-row"), _q("table", "table-cell"), _q("table", "covered-table-cell")
_RREP, _CREP = _q("table", "number-rows-repeated"), _q("table", "number-columns-repeated")
_ROW_WRAP = {_q("table", "table-header-rows"), _q("table", "table-rows"), _q("table", "table-row-group")}
_VALUE_ATTRS = [_q("office", a) for a in ("value-type", "value", "date-value", "time-value", "boolean-value", "string-value", "currency")] + \
    [_q("calcext", "value-type"), _q("table", "formula")]


def _rows_of(parent):
    """the row elements of a table in order, with their parent (rows may be in groups / header rows)"""
    for el in list(parent):
        if el.tag == _ROW:
            yield parent, el
        elif el.tag in _ROW_WRAP:
            yield from _rows_of(el)


def _explode(table, first, last, make_row):
    """rows first..last (0-based) of the table as single elements (repeated rows split); missing rows added"""
    import copy
    out = {}
    idx = 0
    last_parent = table
    for parent, row in list(_rows_of(table)):
        last_parent = parent
        rep = int(row.get(_RREP, "1"))
        a, b = idx, idx + rep - 1
        idx += rep
        if b < first or a > last:
            continue
        pos = list(parent).index(row)
        parent.remove(row)
        parts = []
        if a < first:
            r = copy.deepcopy(row)
            r.set(_RREP, str(first - a))
            parts.append(r)
        for i in range(max(a, first), min(b, last) + 1):
            r = copy.deepcopy(row)
            r.attrib.pop(_RREP, None)
            parts.append(r)
            out[i] = r
        if b > last:
            r = copy.deepcopy(row)
            r.set(_RREP, str(b - last))
            parts.append(r)
        for k, r in enumerate(parts):
            parent.insert(pos + k, r)
    for i in range(idx, last + 1):            # (the sheet ends before: new rows)
        r = make_row()
        last_parent.append(r)
        if i >= first:
            out[i] = r
    return out


def _explode_cells(row, c0, c1):
    """cells c0..c1 (0-based, inclusive) of a row as single elements; missing cells added"""
    import copy
    import xml.etree.ElementTree as ET
    out = {}
    idx = 0
    for cell in [c for c in list(row) if c.tag in (_CELL, _COVERED)]:
        rep = int(cell.get(_CREP, "1"))
        a, b = idx, idx + rep - 1
        idx += rep
        if b < c0 or a > c1:
            continue
        pos = list(row).index(cell)
        row.remove(cell)
        parts = []
        if a < c0:
            x = copy.deepcopy(cell)
            x.set(_CREP, str(c0 - a))
            parts.append(x)
        for i in range(max(a, c0), min(b, c1) + 1):
            x = copy.deepcopy(cell)
            x.attrib.pop(_CREP, None)
            parts.append(x)
            out[i] = x
        if b > c1:
            x = copy.deepcopy(cell)
            x.set(_CREP, str(b - c1))
            parts.append(x)
        for k, x in enumerate(parts):
            row.insert(pos + k, x)
    for i in range(idx, c1 + 1):
        x = ET.SubElement(row, _CELL)
        if i >= c0:
            out[i] = x
    return out


def _set_cell(cell, v, calcext=True):
    import xml.etree.ElementTree as ET
    for a in _VALUE_ATTRS:
        cell.attrib.pop(a, None)
    for ch in list(cell):
        if ch.tag == _q("text", "p"):
            cell.remove(ch)
    if v is None or v == "":
        return
    if isinstance(v, bool):
        t, attrs, shown = "boolean", {_q("office", "boolean-value"): "true" if v else "false"}, "TRUE" if v else "FALSE"
    elif isinstance(v, (int, float)):
        t, attrs = "float", {_q("office", "value"): repr(v) if isinstance(v, float) else str(v)}
        shown = (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)).replace(".", ",")
    elif isinstance(v, (dt.datetime, dt.date)):
        if isinstance(v, dt.datetime) and v.time() != dt.time(0):
            iso, shown = v.isoformat(timespec="seconds"), f"{v.day}.{v.month}.{v.year} {v:%H:%M:%S}"
        else:
            d = v.date() if isinstance(v, dt.datetime) else v
            iso, shown = d.isoformat(), f"{d.day}.{d.month}.{d.year}"
        t, attrs = "date", {_q("office", "date-value"): iso}
    else:
        t, attrs, shown = "string", {}, str(v)
    cell.set(_q("office", "value-type"), t)
    if calcext:
        cell.set(_q("calcext", "value-type"), t)
    for k, x in attrs.items():
        cell.set(k, x)
    p = ET.SubElement(cell, _q("text", "p"))
    p.text = shown


def write_ods(path: str, updates: list, new_tables: list, ranges: dict | None = None):
    """writes changed tables into an .ods file: updates = [{sheet, top, c0, c1 (exclusive), old_end, rows}], rows of
    values (None, bool, int, float, datetime, str) for the data area starting at row `top`; new_tables =
    [(name, names, rows)] as new sheets; ranges = {database range name: new end row (0-based)}. Only content.xml
    changes – styles, charts, pictures and the other sheets stay as they are."""
    import copy
    import os
    import tempfile
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        data = {i.filename: z.read(i.filename) for i in infos}
    content = data["content.xml"].decode("utf-8")
    m = re.search(r"<office:document-content\b[^>]*>", content)
    root_tag = m.group(0) if m else None
    for prefix, uri in re.findall(r'xmlns:([\w.-]+)="([^"]+)"', root_tag or ""):
        ET.register_namespace(prefix, uri)
    calcext = "calcext" in (root_tag or "")
    root = ET.fromstring(content.encode("utf-8"))
    sheet_el = root.find(f"{_q('office', 'body')}/{_q('office', 'spreadsheet')}")
    tables = {t.get(_q("table", "name")): t for t in sheet_el.findall(_q("table", "table"))}
    for u in updates:
        t = tables.get(u["sheet"])
        if t is None:
            raise RuntimeError(f"The sheet {u['sheet']} is not in the file any more")
        top, c0, c1, rows = u["top"], u["c0"], u["c1"], u["rows"]
        last = max(u["old_end"], top + len(rows) - 1, top)
        cells_by_row = {}
        model_row = None
        exploded = _explode(t, top, last, lambda: ET.Element(_ROW))
        for i in range(top, last + 1):
            cells_by_row[i] = _explode_cells(exploded[i], c0, c1 - 1)
        for i in range(top, min(last, u["old_end"]) + 1):           # formulas in the data are not overwritten
            for k, cell in cells_by_row[i].items():
                f = cell.get(_q("table", "formula"))
                if f and not re.fullmatch(r"(?:of:)?=(TRUE|FALSE)\(\)", f.strip(), re.I):       # (Calc writes TRUE / FALSE as formulas)
                    raise RuntimeError(f"{u['sheet']}: the cell {col_letters(k)}{i + 1} has a formula – the sheet is not written "
                                       "(the formulas would be replaced by values)")
        if top in cells_by_row:
            model_row = cells_by_row[top]
        for n, i in enumerate(range(top, last + 1)):
            vals = rows[n] if n < len(rows) else None
            for k in range(c0, c1):
                cell = cells_by_row[i][k]
                if vals is not None and model_row is not None and not cell.get(_q("table", "style-name")) and model_row[k].get(_q("table", "style-name")):
                    cell.set(_q("table", "style-name"), model_row[k].get(_q("table", "style-name")))
                _set_cell(cell, None if vals is None else vals[k - c0], calcext)
    for name, names, rows in new_tables:
        if name in tables:
            raise RuntimeError(f"The sheet {name} exists already")
        t = ET.Element(_q("table", "table"), {_q("table", "name"): name})
        ET.SubElement(t, _q("table", "table-column"), {_CREP: str(max(1, len(names)))})
        for r in [list(names)] + [list(x) for x in rows]:
            row = ET.SubElement(t, _ROW)
            for v in r:
                _set_cell(ET.SubElement(row, _CELL), v, calcext)
        after = [i for i, el in enumerate(list(sheet_el)) if el.tag == _q("table", "table")]
        sheet_el.insert(after[-1] + 1 if after else len(sheet_el), t)
        tables[name] = t
    for rname, end in (ranges or {}).items():
        for dr in root.iter(_q("table", "database-range")):
            if dr.get(_q("table", "name")) == rname:
                addr = dr.get(_q("table", "target-range-address"), "")
                dr.set(_q("table", "target-range-address"), re.sub(r"(\$?)(\d+)$", lambda mm: f"{mm.group(1)}{end + 1}", addr))
    out = ET.tostring(root, encoding="unicode")
    if root_tag:                          # (all namespace declarations as they were – formulas use prefixes in values)
        out = re.sub(r"^<office:document-content\b[^>]*>", lambda _: root_tag, out, count=1)
    data["content.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n' + out).encode("utf-8")
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".dbw-", suffix=".ods", dir=d)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w") as zo:
            for i in sorted(infos, key=lambda i: i.filename != "mimetype"):       # (mimetype first, not compressed)
                zi = copy.copy(i)
                zi.compress_type = zipfile.ZIP_STORED if i.filename == "mimetype" else zipfile.ZIP_DEFLATED
                zo.writestr(zi, data[i.filename])
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
