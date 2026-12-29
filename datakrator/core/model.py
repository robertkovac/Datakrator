"""Shared data structures used by drivers and the UI."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Optional


# Object type keys used everywhere (tree, editors, drivers)
TABLE = "table"
VIEW = "view"
MVIEW = "materialized view"
PROCEDURE = "procedure"
FUNCTION = "function"
TRIGGER = "trigger"
SEQUENCE = "sequence"
INDEX = "index"
PACKAGE = "package"
PACKAGE_BODY = "package body"
DOMAIN = "domain"
EXCEPTION = "exception"
SYNONYM = "synonym"
TYPE = "type"
EVENT = "event"

# Display names
TYPE_LABELS = {
    TABLE: "Tables",
    VIEW: "Views",
    MVIEW: "Materialized views",
    PROCEDURE: "Stored procedures",
    FUNCTION: "Functions",
    TRIGGER: "Triggers",
    SEQUENCE: "Sequences / Generators",
    INDEX: "Indexes",
    PACKAGE: "Packages",
    PACKAGE_BODY: "Package bodies",
    DOMAIN: "Domains",
    EXCEPTION: "Exceptions",
    SYNONYM: "Synonyms",
    TYPE: "Types",
    EVENT: "Events",
}

# Object types whose source is edited as a whole and re-applied
CODE_TYPES = {VIEW, MVIEW, PROCEDURE, FUNCTION, TRIGGER, PACKAGE, PACKAGE_BODY, TYPE, EVENT}
DATA_TYPES = {TABLE, VIEW, MVIEW}


@dataclass
class DbObject:
    name: str
    type: str
    schema: Optional[str] = None
    extra: Any = None          # driver specific (oid, parent table, ...)
    parent: Optional[str] = None  # e.g. table of a trigger / index

    @property
    def label(self) -> str:
        return self.name


@dataclass
class Column:
    name: str
    type: str = "VARCHAR(50)"         # full type text, e.g. VARCHAR(50), NUMERIC(10,2)
    nullable: bool = True
    default: Optional[str] = None     # SQL expression text (without DEFAULT keyword)
    pk: bool = False
    autoinc: bool = False
    comment: Optional[str] = None
    position: int = 0
    computed: Optional[str] = None    # computed / generated column expression (None = ordinary column)
    charset: Optional[str] = None     # character set (Firebird; None = database default)
    collation: Optional[str] = None   # collation (Firebird; None = default of the character set)

    def copy(self) -> "Column":
        c = replace(self)
        c.__dict__.update({k: v for k, v in self.__dict__.items() if k not in c.__dict__})
        return c


@dataclass
class Index:
    name: str
    columns: list = field(default_factory=list)
    unique: bool = False
    primary: bool = False


@dataclass
class ForeignKey:
    name: str
    columns: list
    ref_table: str
    ref_columns: list
    ref_schema: Optional[str] = None
    on_delete: Optional[str] = None
    on_update: Optional[str] = None


@dataclass
class ResultSet:
    columns: list                 # column names
    rows: list                    # list of tuples (first fetched page)
    cursor: Any = None            # open cursor for fetching more rows (or None)
    more: bool = False            # True if more rows may be fetched
    rowcount: int = -1
    message: str = ""
    statement: str = ""
    elapsed: float = 0.0
    params: Any = None            # bound parameters of the statement (for re-reading)


@dataclass
class ParamSpec:
    """Connection parameter description used to build the connection dialog."""
    key: str
    label: str
    default: Any = ""
    kind: str = "text"   # text | password | int | file | dir | bool | choice
    choices: list = field(default_factory=list)
    file_filter: str = ""
    strict: bool = False  # choice: only the listed values (a drop-down list); else the list is a suggestion
    help: str = ""        # short explanation shown under the field
