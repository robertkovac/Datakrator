"""Firebird: the main transaction is READ COMMITTED by default (firebird-driver itself would start it as SNAPSHOT,
and then changes committed by other programs are never seen during a session), configurable per connection."""
import sys
import types

import pytest

from datakrator.drivers import firebird as fbm


def _driver_class():
    return [c for c in vars(fbm).values() if isinstance(c, type) and issubclass(c, fbm.Driver) and c.dialect == "firebird"][0]


class FakeTra:
    def __init__(self, tpb):
        self.default_tpb = tpb
        self.active = False

    def is_active(self):
        return self.active

    def commit(self):
        self.active = False


class FakeConn:
    def __init__(self, default_tpb):
        self.default_tpb = default_tpb
        self.main_transaction = FakeTra(default_tpb)
        self.info = types.SimpleNamespace(server_version="5.0")

    def commit(self, retaining=False):
        pass


def fake_new_api():
    m = types.ModuleType("firebird.driver")
    m.Isolation = types.SimpleNamespace(SNAPSHOT="SNAPSHOT", SERIALIZABLE="SERIALIZABLE",
                                        READ_COMMITTED_RECORD_VERSION="RC_REC_VERSION")
    m.tpb = lambda iso: f"tpb:{iso}"
    m.connect = lambda dsn, **kw: FakeConn("tpb:SNAPSHOT")      # what firebird-driver does by default
    return m


def fake_fdb():
    m = types.ModuleType("fdb")
    m.ISOLATION_LEVEL_READ_COMMITED = "fdb:RC"
    m.ISOLATION_LEVEL_SNAPSHOT = "fdb:SNAP"
    m.ISOLATION_LEVEL_SERIALIZABLE = "fdb:SER"
    m.connect = lambda **kw: FakeConn("fdb:RC")
    return m


@pytest.mark.parametrize("iso, want", [(None, "tpb:RC_REC_VERSION"), ("read committed", "tpb:RC_REC_VERSION"),
                                       ("snapshot", "tpb:SNAPSHOT"), ("snapshot table stability", "tpb:SERIALIZABLE")])
def test_new_driver_isolation(monkeypatch, iso, want):
    mod = fake_new_api()
    monkeypatch.setattr(fbm, "require", lambda name, *a: mod if name == "firebird.driver" else pytest.fail(name))
    d = _driver_class()()
    params = {"database": "x.fdb", "host": "localhost"}
    if iso:
        params["isolation"] = iso
    d.connect(params)
    assert d.conn.default_tpb == want and d.conn.main_transaction.default_tpb == want


def test_old_fdb_isolation(monkeypatch):
    mod = fake_fdb()

    def req(name, *a):
        if name == "firebird.driver":
            raise ImportError(name)
        return mod
    monkeypatch.setattr(fbm, "require", req)
    d = _driver_class()()
    d.connect({"database": "x.fdb", "isolation": "snapshot"})
    assert d.conn.default_tpb == "fdb:SNAP" and d.conn.main_transaction.default_tpb == "fdb:SNAP"
    d.connect({"database": "x.fdb"})
    assert d.conn.main_transaction.default_tpb == "fdb:RC"


def test_isolation_is_a_connection_parameter():
    p = [x for x in _driver_class().params if x.key == "isolation"][0]
    assert p.default == "read committed" and p.kind == "choice"
