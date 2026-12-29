"""Pure Python dBase (DBF) reader / writer.

Reading supports dBase III, IV, V, 7, FoxPro and Visual FoxPro files including memo
files (.dbt / .fpt).  Writing produces dBase III compatible files and is supported for
tables that consist only of C, N, F, D and L fields (the classic dBase field set).
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import struct
from dataclasses import dataclass

WRITABLE_TYPES = set("CNFDL")
_JD_EPOCH = 2440588  # julian day of 1970-01-01


@dataclass
class DbfField:
    name: str
    type: str
    length: int
    decimals: int = 0

    @property
    def sql_type(self) -> str:
        t = self.type
        if t in "CV":
            return f"VARCHAR({self.length})"
        if t in "NF":
            if t == "N" and self.decimals == 0 and self.length <= 18:
                return f"NUMERIC({self.length})"
            return f"NUMERIC({self.length},{self.decimals})"
        return {
            "D": "DATE", "L": "BOOLEAN", "I": "INTEGER", "+": "INTEGER", "M": "MEMO",
            "T": "DATETIME", "@": "TIMESTAMP", "Y": "CURRENCY", "O": "DOUBLE",
            "B": "DOUBLE" if self.length == 8 else "BLOB", "G": "BLOB", "P": "BLOB",
        }.get(t, "TEXT")

    @property
    def sqlite_type(self) -> str:
        t = self.type
        if t in "CVM":
            return "TEXT" if t == "M" else f"VARCHAR({self.length})"
        if t == "N" and self.decimals == 0 and self.length <= 18:
            return "INTEGER"
        if t in "NFOY" or (t == "B" and self.length == 8):
            return "REAL"
        if t in "I+":
            return "INTEGER"
        if t == "D":
            return "DATE"
        if t in "T@":
            return "DATETIME"
        if t == "L":
            return "BOOLEAN"
        return "BLOB"


def _julian_to_date(jd: int) -> _dt.date:
    return _dt.date(1970, 1, 1) + _dt.timedelta(days=jd - _JD_EPOCH)


def _d7double(b: bytes) -> float:
    v = int.from_bytes(b, "big")
    if v & (1 << 63):
        v ^= 1 << 63
    else:
        v = ~v & ((1 << 64) - 1)
    return struct.unpack(">d", v.to_bytes(8, "big"))[0]


class _Memo:
    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        self.fox = path.lower().endswith(".fpt")
        if self.fox:
            self.block = struct.unpack(">H", self.data[6:8])[0] or 64
            self.dbase4 = False
        else:
            bs = struct.unpack("<H", self.data[20:22])[0] if len(self.data) >= 22 else 0
            self.dbase4 = bs not in (0, 512) or self.data[16:17] not in (b"\x03", b"")
            self.block = bs if bs else 512

    def get(self, n: int) -> bytes:
        if n <= 0:
            return b""
        off = n * self.block
        d = self.data
        if off >= len(d):
            return b""
        if self.fox:
            _typ, ln = struct.unpack(">II", d[off:off + 8])
            return d[off + 8: off + 8 + ln]
        if d[off:off + 4] == b"\xff\xff\x08\x00":
            ln = struct.unpack("<I", d[off + 4: off + 8])[0]
            return d[off + 8: off + ln]
        end = d.find(b"\x1a\x1a", off)
        if end < 0:
            end = d.find(b"\x1a", off)
        return d[off: end if end >= 0 else len(d)]


class DbfTable:
    def __init__(self, path: str, encoding: str = "cp1252"):
        self.path = path
        self.encoding = encoding
        self.fields: list[DbfField] = []      # visible fields
        self._all_fields: list[DbfField] = []  # including system fields
        self.records: list[list] = []
        self.deleted_count = 0
        self.version = 3
        self.lang = 0
        self.level7 = False
        self._read()

    # ------------------------------------------------------------------ read
    @property
    def name(self) -> str:
        return os.path.splitext(os.path.basename(self.path))[0].upper()

    def _read(self):
        with open(self.path, "rb") as f:
            data = f.read()
        if len(data) < 32:
            raise ValueError(f"{self.path}: not a valid DBF file")
        self.version = data[0]
        nrec, hlen, rlen = struct.unpack("<IHH", data[4:12])
        self.lang = data[29]
        self.level7 = (self.version & 0x07) == 4
        pos, size = (68, 48) if self.level7 else (32, 32)
        while pos < hlen and data[pos] != 0x0D and pos + size <= len(data):
            d = data[pos:pos + size]
            if self.level7:
                name = d[:32].split(b"\0")[0]
                typ, ln, dec = chr(d[32]), d[33], d[34]
            else:
                name = d[:11].split(b"\0")[0]
                typ, ln, dec = chr(d[11]), d[16], d[17]
                if typ == "C":
                    ln += dec * 256
                    dec = 0
            fld = DbfField(name.decode("ascii", "replace").strip().upper(), typ.upper(), ln, dec)
            self._all_fields.append(fld)
            if fld.type != "0":
                self.fields.append(fld)
            pos += size

        memo = None
        if any(f.type in "MGPB" and not (f.type == "B" and f.length == 8) for f in self._all_fields):
            base = os.path.splitext(self.path)[0]
            for ext in (".fpt", ".FPT", ".dbt", ".DBT", ".Fpt", ".Dbt"):
                if os.path.exists(base + ext):
                    memo = _Memo(base + ext)
                    break

        enc = self.encoding
        for k in range(nrec):
            off = hlen + k * rlen
            rec = data[off:off + rlen]
            if len(rec) < rlen:
                break
            if rec[0:1] == b"*":
                self.deleted_count += 1
                continue
            p = 1
            row = []
            for fld in self._all_fields:
                raw = rec[p:p + fld.length]
                p += fld.length
                if fld.type == "0":
                    continue
                row.append(self._value(fld, raw, memo, enc))
            self.records.append(row)

    @staticmethod
    def _value(fld: DbfField, raw: bytes, memo, enc):
        t = fld.type
        try:
            if t in "CV":
                return raw.decode(enc, "replace").rstrip(" \0")
            if t in "NF":
                s = raw.decode("ascii", "replace").strip().strip("\0")
                if not s or s.startswith("*"):
                    return None
                s = s.replace(",", ".")
                if fld.decimals == 0 and "." not in s:
                    return int(s)
                return float(s)
            if t == "D":
                s = raw.decode("ascii", "replace").strip()
                if not s.strip("0") or len(s) != 8:
                    return None
                return f"{s[:4]}-{s[4:6]}-{s[6:]}"
            if t == "L":
                ch = raw[:1].decode("ascii", "replace")
                return True if ch in "TtYy" else False if ch in "FfNn" else None
            if t == "I":
                return struct.unpack("<i", raw[:4])[0]
            if t == "+":
                return struct.unpack(">I", raw[:4])[0] ^ 0x80000000 if len(raw) >= 4 else None
            if t == "O":
                return _d7double(raw[:8])
            if t == "@":
                ms = _d7double(raw[:8])
                if ms == 0:
                    return None
                d = _dt.datetime(1970, 1, 1) + _dt.timedelta(milliseconds=ms - _JD_EPOCH * 86400000.0)
                return d.isoformat(sep=" ", timespec="seconds")
            if t == "T":
                jd, ms = struct.unpack("<ii", raw[:8])
                if jd == 0:
                    return None
                d = _dt.datetime.combine(_julian_to_date(jd), _dt.time()) + _dt.timedelta(milliseconds=ms)
                return d.isoformat(sep=" ", timespec="seconds")
            if t == "Y":
                return struct.unpack("<q", raw[:8])[0] / 10000.0
            if t == "B" and fld.length == 8:
                return struct.unpack("<d", raw[:8])[0]
            if t in "MGPB":
                if fld.length == 4:
                    n = struct.unpack("<i", raw[:4])[0]
                else:
                    s = raw.decode("ascii", "replace").strip().strip("\0")
                    n = int(s) if s.isdigit() else 0
                if memo is None or n <= 0:
                    return None
                b = memo.get(n)
                return b.decode(enc, "replace").rstrip("\0\x1a") if t == "M" else b
        except Exception:  # corrupt value -> show raw
            return raw.decode(enc, "replace")
        return raw.decode(enc, "replace").strip()

    # ------------------------------------------------------------- write info
    def writable(self) -> tuple[bool, str]:
        if self.level7:
            return False, "dBase 7 files are read-only"
        bad = sorted({f.type for f in self._all_fields if f.type not in WRITABLE_TYPES})
        if bad:
            return False, "the table contains fields of type " + ", ".join(bad) + " (read-only)"
        return True, ""


# ---------------------------------------------------------------------- write
def field_from_sql_type(name: str, decl: str) -> DbfField:
    """Map a (SQLite) declared column type to a dBase field definition."""
    if len(name) > 10:
        raise ValueError(f"Field name '{name}' is too long (dBase allows at most 10 characters)")
    d = (decl or "").upper()
    m = re.search(r"\((\d+)\s*(?:,\s*(\d+))?\)", d)
    p = int(m.group(1)) if m else None
    s = int(m.group(2)) if m and m.group(2) else 0
    if "CHAR" in d or "TEXT" in d or "CLOB" in d or "STRING" in d:
        return DbfField(name.upper(), "C", min(p or 254, 254))
    if "BOOL" in d or d == "LOGICAL":
        return DbfField(name.upper(), "L", 1)
    if "DATE" in d and "TIME" not in d:
        return DbfField(name.upper(), "D", 8)
    if "INT" in d:
        return DbfField(name.upper(), "N", 20 if "BIG" in d else 11, 0)
    if "NUM" in d or "DEC" in d:
        if p:
            width = min(p + (2 if s else 1), 20)
            return DbfField(name.upper(), "N", width, min(s, max(width - 2, 0)))
        return DbfField(name.upper(), "N", 20, 4)
    if "REAL" in d or "FLOA" in d or "DOUB" in d:
        return DbfField(name.upper(), "F", 20, 6)
    return DbfField(name.upper(), "C", min(p or 254, 254))


def _encode(fld: DbfField, v, enc: str) -> bytes:
    ln = fld.length
    if fld.type == "C":
        s = "" if v is None else str(v)
        b = s.encode(enc, "replace")[:ln]
        return b.ljust(ln, b" ")
    if fld.type in "NF":
        if v is None or v == "":
            return b" " * ln
        num = float(v)
        s = f"{num:.{fld.decimals}f}" if fld.decimals else str(int(round(num)))
        if len(s) > ln:
            raise ValueError(f"Value {v} does not fit into field {fld.name} N({ln},{fld.decimals})")
        return s.rjust(ln).encode("ascii")
    if fld.type == "D":
        if v is None or v == "":
            return b" " * 8
        if isinstance(v, (_dt.date, _dt.datetime)):
            return v.strftime("%Y%m%d").encode("ascii")
        s = str(v).strip()[:10].replace("-", "").replace(".", "").replace("/", "")
        if not re.fullmatch(r"\d{8}", s):
            raise ValueError(f"Invalid date '{v}' for field {fld.name}")
        return s.encode("ascii")
    if fld.type == "L":
        if v is None or v == "":
            return b"?"
        if isinstance(v, str):
            return b"T" if v.strip().upper() in ("T", "Y", "1", "TRUE", "DA", "D") else b"F"
        return b"T" if v else b"F"
    raise ValueError(f"Field type {fld.type} cannot be written")


def write_dbf(path: str, fields: list[DbfField], rows, encoding: str = "cp1252", lang: int = 0):
    rows = list(rows)
    today = _dt.date.today()
    hlen = 32 + 32 * len(fields) + 1
    rlen = 1 + sum(f.length for f in fields)
    hdr = struct.pack("<BBBBIHH", 0x03, today.year - 1900, today.month, today.day,
                      len(rows), hlen, rlen)
    hdr += b"\0" * 17 + bytes([lang & 0xFF]) + b"\0\0"
    out = bytearray(hdr)
    for f in fields:
        nm = f.name.encode("ascii", "replace")[:10].ljust(11, b"\0")
        out += nm + f.type.encode("ascii") + b"\0" * 4 + bytes([f.length & 0xFF, f.decimals]) + b"\0" * 14
    out += b"\x0d"
    for r in rows:
        out += b" "
        for f, v in zip(fields, r):
            out += _encode(f, v, encoding)
    out += b"\x1a"
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(out)
    os.replace(tmp, path)
