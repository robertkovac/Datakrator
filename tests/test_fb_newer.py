"""Firebird 4 / 5 servers (installed for the tests in /opt/fb4, /opt/fb5 – ports 3054, 3055): with the client library of
Firebird 3 the new data types are read as the older ones (SET BIND … TO LEGACY after connecting)."""
import datetime
import decimal

import pytest

from datakrator.core import dbtools as T


@pytest.mark.parametrize("v", [4, 5])
def test_new_types_with_an_older_client(v):
    try:
        d = T.open_copy({"driver": "firebird"}, {"host": "localhost", "port": 3050 + v, "database": f"/var/lib/fb{v}/dbw.fdb",
                                                  "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"})
    except Exception as e:      # noqa: BLE001
        pytest.skip(f"no Firebird {v} test server: {e}")
    try:
        row = d.query("SELECT CAST(5 AS INT128), CAST(2.5 AS DECFLOAT(34)), "
                      "CAST('2026-01-01 10:00 Europe/Ljubljana' AS TIMESTAMP WITH TIME ZONE) FROM RDB$DATABASE")[0]
        if d.legacy_types:
            assert f"Firebird {v}.0" in d.server_version and "client library of Firebird 3" in d.server_version
            assert row[0] == 5 and float(row[1]) == 2.5 and isinstance(row[2], datetime.datetime)
        else:                            # (run with the client library of Firebird 4 / 5)
            assert row[0] == 5 and row[1] == decimal.Decimal("2.5")
    finally:
        d.close()
