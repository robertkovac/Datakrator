"""The client library of Firebird chosen in the connection (client_library): loaded by the first Firebird connection
of the program, a warning for another one later, an error for a file that does not exist. Each case runs in a new
Python process (the library is loaded once per process)."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB5 = "/opt/fb5/lib/libfbclient.so"
LIB4 = "/opt/fb4/lib/libfbclient.so"
P = {"host": "localhost", "port": 3055, "database": "/var/lib/fb5/dbw.fdb", "user": "SYSDBA", "password": "masterkey", "charset": "UTF8"}


def run(code):
    r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {ROOT!r})\nfrom datakrator.core import dbtools as T\nP = {P!r}\n" + code],
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip().splitlines()[-1]


@pytest.mark.skipif(not (os.path.exists(LIB5) and os.path.exists(LIB4)), reason="no Firebird 4 / 5 client libraries")
def test_client_library():
    out = run("d = T.open_copy({'driver': 'firebird'}, dict(P, client_library=%r))\n"
              "print(d.legacy_types, d.load_errors, type(d.query('select cast(5 as int128) from rdb$database')[0][0]).__name__)" % LIB5)
    if "Unable to complete network request" in out:
        pytest.skip("no Firebird 5 test server")
    assert out == "False [] Decimal"                    # the client of Firebird 5: INT128 as it is
    out = run("d = T.open_copy({'driver': 'firebird'}, dict(P, client_library=%r))\n"
              "d2 = T.open_copy({'driver': 'firebird'}, dict(P, client_library=%r))\nprint(d2.load_errors)" % (LIB5, LIB4))
    assert "is not used: the program already uses /opt/fb5/lib/libfbclient.so" in out
    out = run("T.open_copy({'driver': 'firebird'}, dict(P, client_library='/nope/fbclient.dll'))")
    assert "The client library /nope/fbclient.dll does not exist" in out
