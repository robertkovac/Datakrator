"""Formatting of database values for display and conversion of edited text back to values."""
from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal, InvalidOperation

NULL_TEXT = "<NULL>"


def is_binary(v) -> bool:
    return isinstance(v, (bytes, bytearray, memoryview))


def display(v, max_len: int = 1000) -> str:
    if v is None:
        return NULL_TEXT
    if is_binary(v):
        return f"(BLOB {len(bytes(v))} B)"
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ", timespec="microseconds" if v.microsecond else "seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:.15g}"
    if isinstance(v, bool):
        return "true" if v else "false"
    if hasattr(v, "read"):  # LOB
        try:
            v = v.read()
        except Exception:
            return "(LOB)"
    s = str(v)
    if len(s) > max_len:
        s = s[:max_len] + "…"
    return s


def edit_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return display(v, 10 ** 9)


_DATE_FORMATS = ["%Y-%m-%d", "%d.%m.%Y", "%d. %m. %Y", "%Y/%m/%d", "%d/%m/%Y", "%Y%m%d"]
_TS_FORMATS = ["%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S",
               "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d. %m. %Y %H:%M"]


def _parse(s: str, formats):
    for f in formats:
        try:
            return dt.datetime.strptime(s, f)
        except ValueError:
            pass
    raise ValueError(f"Invalid date/time: '{s}'")


def coerce(value, coltype: str, sample=None):
    """Convert user entered text to a Python value matching the column type."""
    if not isinstance(value, str):
        return value
    t = (coltype or "").upper()
    s = value.strip()
    textual = any(k in t for k in ("CHAR", "TEXT", "CLOB", "MEMO", "STRING", "XML", "JSON")) or t == ""
    if s == "" and not textual:
        return None
    if isinstance(sample, bool) or re.search(r"\b(BOOL|BOOLEAN|BIT|YESNO|LOGICAL)\b", t):
        return s.lower() in ("1", "true", "t", "da", "d", "yes", "y", "-1")
    if textual:
        return value
    if "UUID" in t or "UNIQUEIDENTIFIER" in t:
        return str(uuid.UUID(s))
    if isinstance(sample, int) or re.search(r"INT|COUNTER|SERIAL|\bLONG\b|\bSHORT\b|\bBYTE\b", t):
        try:
            return int(s)
        except ValueError:
            return int(Decimal(s.replace(",", ".")))
    if isinstance(sample, float) or any(k in t for k in ("FLOAT", "DOUBLE", "REAL", "SINGLE")):
        return float(s.replace(",", "."))
    if isinstance(sample, Decimal) or any(k in t for k in ("NUMERIC", "DECIMAL", "NUMBER", "MONEY", "CURRENCY")):
        try:
            return Decimal(s.replace(",", "."))
        except InvalidOperation:
            raise ValueError(f"Invalid number: '{s}'")
    if isinstance(sample, dt.datetime) or "TIMESTAMP" in t or "DATETIME" in t:
        return _parse(s, _TS_FORMATS + _DATE_FORMATS)
    if isinstance(sample, dt.date) or t.startswith("DATE"):
        return _parse(s, _DATE_FORMATS + _TS_FORMATS).date()
    if isinstance(sample, dt.time) or t.startswith("TIME"):
        for f in ("%H:%M:%S", "%H:%M", "%H:%M:%S.%f"):
            try:
                return dt.datetime.strptime(s, f).time()
            except ValueError:
                pass
        raise ValueError(f"Invalid time: '{s}'")
    return value
