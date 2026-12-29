"""Firebird's own backup format (.fbk) through the Services API of the local Firebird test server:
backup (plain and in a ZIP) with the server's messages, recognising the file, restore into a new database and
replacing an existing one, refusal while another connection uses the database."""
import os
import zipfile

import pytest

from datakrator.core import dbtools as T, fbk
from test_backup import full_source, wipe
from test_tools import SERVERS, server

DATA = "/var/lib/firebird/data"
NEW = [f"{DATA}/dbw_fbk_new.fdb", f"{DATA}/dbw_fbk_zip.fdb"]


def _params():
    return dict(SERVERS["fb"][1])


def _drop_db(path):
    """drop a test database through the server (files of the server belong to the firebird user)"""
    try:
        d = T.open_copy({"driver": "firebird"}, dict(_params(), database=path))
    except Exception:      # noqa: BLE001
        return
    try:
        d.conn.drop_database()
    except Exception:      # noqa: BLE001
        T.close_quietly(d)


@pytest.fixture(scope="module")
def src():
    d = server("fb")
    full_source(d)
    rows = {t: d.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("TT_EMP", "TT_ITEMS", "TT_ORDERS")}
    T.close_quietly(d)
    for p in NEW:
        _drop_db(p)
    yield rows
    for p in NEW:
        _drop_db(p)
    d = server("fb")
    wipe(d)                 # the other tests start from an empty test database
    T.close_quietly(d)


def _count(path, table):
    d = T.open_copy({"driver": "firebird"}, dict(_params(), database=path))
    try:
        return d.scalar(f"SELECT COUNT(*) FROM {table}")
    finally:
        T.close_quietly(d)


def test_backup_and_restore(src, tmp_path):
    os.chmod(tmp_path, 0o755)
    # ---- backup: the server's messages arrive while it runs, per table with its rows
    p = T.Progress("b")
    r = fbk.backup(p, _params(), {"path": str(tmp_path / "a.fbk"), "counts": {"TT_EMP": src["TT_EMP"]}}, "dbw")
    assert r["mode"] == "server" and r["messages"] > 50 and os.path.getsize(r["path"]) > 10000
    snap = p.snapshot()
    assert any("writing data for table" in l[2] for l in snap["log"])
    assert r["per_table"]["TT_EMP"] == src["TT_EMP"] and r["per_table"]["TT_ITEMS"] == src["TT_ITEMS"]
    assert p.total == src["TT_EMP"]
    assert fbk.fbk_in(r["path"]) == (True, None)
    # ---- compressed
    rz = fbk.backup(T.Progress("b"), _params(), {"path": str(tmp_path / "b.fbk"), "zip": True}, "dbw")
    assert rz["path"].endswith(".fbk.zip") and rz["size"] < r["size"]
    with zipfile.ZipFile(rz["path"]) as z:
        assert z.namelist() == ["b.fbk"]
    info = fbk.info(rz["path"])
    assert info["zip"] and info["inner"] == "b.fbk" and info["fbk_size"] == r["size"]
    # ---- restore into new databases (messages, rows per table)
    p = T.Progress("r")
    rr = fbk.restore(p, _params(), {"target": "new", "database": NEW[0]}, r["path"])
    assert rr["mode"] == "server" and rr["messages"] > 50
    assert {t["name"]: t["rows"] for t in rr["tables"]}["TT_ITEMS"] == src["TT_ITEMS"]
    assert _count(NEW[0], "TT_ORDERS") == src["TT_ORDERS"]
    fbk.restore(T.Progress("r"), _params(), {"target": "new", "database": NEW[1]}, rz["path"])
    assert _count(NEW[1], "TT_EMP") == src["TT_EMP"]
    # ---- an existing database is not overwritten as "new"
    with pytest.raises(RuntimeError, match="already exists"):
        fbk.restore(T.Progress("r"), _params(), {"target": "new", "database": NEW[0]}, r["path"])
    # ---- replace: refused while another connection uses it, done when nobody does
    other = T.open_copy({"driver": "firebird"}, dict(_params(), database=NEW[0]))
    other.scalar("SELECT COUNT(*) FROM TT_EMP")
    with pytest.raises(RuntimeError, match="in use"):
        fbk.restore(T.Progress("r"), dict(_params(), database=NEW[0]), {"target": "replace", "metadata_only": True}, r["path"])
    T.close_quietly(other)
    fbk.restore(T.Progress("r"), dict(_params(), database=NEW[0]), {"target": "replace", "metadata_only": True}, r["path"])
    assert _count(NEW[0], "TT_EMP") == 0          # structure only
    # ---- the restored database is checked: what it contains is in the result
    rr = fbk.restore(T.Progress("r"), dict(_params(), database=NEW[0]), {"target": "replace"}, r["path"])
    assert rr["objects"]["tables"] >= 4 and rr["objects"]["procedures"] >= 1 and rr["objects"]["triggers"] >= 1
    # ---- an incomplete backup file: the server's messages just stop (no error from the driver) – reported as an error
    part = tmp_path / "part.fbk"
    data = open(r["path"], "rb").read()
    part.write_bytes(data[: len(data) // 2])
    os.chmod(part, 0o644)
    p = T.Progress("r")
    with pytest.raises(RuntimeError, match="did not finish"):
        fbk.restore(p, dict(_params(), database=NEW[0]), {"target": "replace"}, str(part))
    assert p.snapshot()["log"], "the messages of the server up to the break are kept"


def test_not_a_backup(tmp_path):
    f = tmp_path / "x.sql"
    f.write_text("-- nothing\n")
    assert fbk.fbk_in(str(f))[0] is False
    with pytest.raises(ValueError):
        fbk.info(str(f))
    with pytest.raises(ValueError):
        fbk.backup(T.Progress("b"), _params(), {"path": ""})


def test_error_without_text_is_still_an_error():
    """an exception without a message (some driver errors) used to end a tool with neither result nor error"""
    def boom(progress):
        raise RuntimeError()
    p = T.Progress("x")
    T.run_in_thread(p, boom).join(5)
    assert p.done and p.result is None and p.error.startswith("RuntimeError")


def test_where_the_server_writes(src, monkeypatch):
    """a plain .fbk is written by the server right where it belongs; a folder the server may not write into → the
    temporary folder; a file this program may not read (Windows: written by the service's user) → through the connection"""
    import pathlib
    import shutil
    import tempfile
    tmp_path = pathlib.Path(tempfile.mkdtemp(prefix="dbw-fbk-test-"))      # pytest's folder: the server can not reach it
    os.chmod(tmp_path, 0o755)
    open_dir = tmp_path / "open"
    open_dir.mkdir()
    os.chmod(open_dir, 0o777)
    closed = tmp_path / "closed"
    closed.mkdir()
    os.chmod(closed, 0o755)
    p = T.Progress("b")
    r = fbk.backup(p, _params(), {"path": str(open_dir / "x.fbk")}, "dbw")
    assert r["mode"] == "server" and not [l for l in p.snapshot()["log"] if l[1] == "warn"]
    r = fbk.backup(T.Progress("b"), _params(), {"path": str(open_dir / "y.fbk"), "zip": True}, "dbw")
    assert r["mode"] == "server" and sorted(os.listdir(open_dir)) == ["x.fbk", "y.fbk.zip"]       # no part files left
    if os.geteuid() == 0 or os.access(closed, os.W_OK):
        p = T.Progress("b")
        r = fbk.backup(p, _params(), {"path": str(closed / "z.fbk")}, "dbw")
        assert r["mode"] == "server" and any("can not write" in l[2] for l in p.snapshot()["log"])
    monkeypatch.setattr(fbk, "_readable", lambda path: False)
    p = T.Progress("b")
    r = fbk.backup(p, _params(), {"path": str(closed / "w.fbk.zip"), "zip": True}, "dbw")
    assert r["mode"] == "stream" and fbk.info(r["path"])["zip"]
    assert any("may not read" in l[2] for l in p.snapshot()["log"])
    shutil.rmtree(tmp_path, ignore_errors=True)


def test_many_messages():
    """a large database: more messages than are kept – the closing message is still found (it was not, after 50 000)"""
    p = T.Progress("b")
    lines = fbk._Lines(p)
    for i in range(120000):
        lines(f"writing privilege for user PUBLIC {i}\n")
    lines("closing file, committing, and finishing. 123 bytes written\n")
    fbk._unfinished(lines, fbk.BACKUP_DONE, "backup")          # no error
    assert lines.count == 120001 and len(lines.text) <= 6000 and lines.text[-1].startswith("closing file")
