"""A database file made by a given Firebird without a server (embedded) – for the test of the Firebird kit: the kit
must open what an older Firebird made (the workflow makes one with the ZIP of Firebird 3 on Windows).

    python tools/ci/make_fdb.py <the folder of that Firebird> <the file to make>
"""
import os
import sys

root, path = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.environ["FIREBIRD"] = root
if sys.platform.startswith("win"):
    os.environ["PATH"] = root + os.pathsep + os.environ.get("PATH", "")
    lib = os.path.join(root, "fbclient.dll")
else:
    lib = os.path.join(root, "lib", "libfbclient.so")
from firebird.driver import create_database, fbapi  # noqa: E402

fbapi.load_api(lib)
if os.path.exists(path):
    os.remove(path)
with create_database(path, user="SYSDBA") as c:
    print(f"{path}: ODS {c.info.ods_version}.{c.info.ods_minor_version}, engine {c.info.engine_version}")
