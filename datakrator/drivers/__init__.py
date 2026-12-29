"""Driver registry."""
from .base import Driver, DriverNotInstalled  # noqa: F401
from .dbase import DBaseDriver
from .firebird import FirebirdDriver
from .mssql import MSSQLDriver
from .mysql import MySQLDriver
from .odbc import AccessDriver, OdbcDriver
from .oracle import OracleDriver
from .postgres import PostgresDriver
from .sqlite import SQLiteDriver
from .xdb import XdbDriver
from .filedb import CsvDriver, ExcelDriver

DRIVERS = [FirebirdDriver, MSSQLDriver, MySQLDriver, PostgresDriver, OracleDriver, AccessDriver,
           DBaseDriver, SQLiteDriver, CsvDriver, ExcelDriver, OdbcDriver, XdbDriver]
BY_KEY = {d.key: d for d in DRIVERS}


def create(key: str) -> Driver:
    return BY_KEY[key]()
