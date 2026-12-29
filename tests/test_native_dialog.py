"""System file dialog for Browse… (separate process; PySide6 or tkinter; not offered without a desktop)."""
import os
import sys

import pytest

from datakrator.web import nativedlg


def test_filters_for_tkinter():
    assert nativedlg.tk_filetypes("Firebird (*.fdb *.gdb *.ib);;All files (*)") == [("Firebird", "*.fdb *.gdb *.ib"), ("All files", "*")]
    assert nativedlg.tk_filetypes("") == [("All files", "*")]


def test_no_desktop_means_unsupported(monkeypatch):
    if sys.platform.startswith("win") or sys.platform == "darwin":
        pytest.skip("always a desktop")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert nativedlg.ask({"mode": "open"}) == {"unsupported": True}


def test_qt_dialog_paths(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QFileDialog
    seen = {}
    f = tmp_path / "firma.fdb"
    f.write_text("x")

    def open_name(parent, title, start, flt):
        seen.update(title=title, start=start, filter=flt)
        return str(f), flt

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(open_name))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda parent, title, start: str(tmp_path)))
    r = nativedlg.run_dialog({"mode": "open", "title": "Database", "filter": "Firebird (*.fdb)", "path": str(f)})
    assert r == {"path": os.path.normpath(str(f))}
    assert seen == {"title": "Database", "start": str(f), "filter": "Firebird (*.fdb)"}
    assert nativedlg.run_dialog({"mode": "folder", "path": "/does/not/exist"}) == {"path": os.path.normpath(str(tmp_path))}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a: ("", "")))
    assert nativedlg.run_dialog({"mode": "open"}) == {"path": None}      # cancelled


def test_api_endpoint_without_desktop(monkeypatch):
    from datakrator.web.server import App
    monkeypatch.setattr(nativedlg, "available", lambda: False)
    app = App.__new__(App)
    assert app.api_files_native({"mode": "open", "title": "x"}) == {"unsupported": True}


def test_next_toolkit_when_one_can_not_start(monkeypatch):
    """Qt aborts (no platform plugin) → tkinter is tried in a new process; all fail → unsupported (built-in dialog)"""
    import subprocess
    calls = []

    def fake_run(args, timeout):
        calls.append(args["backends"][0])
        if args["backends"] == ["qt"]:
            return subprocess.CompletedProcess([], -6, stdout="", stderr="qt.qpa.plugin: Could not load the Qt platform plugin")
        return subprocess.CompletedProcess([], 0, stdout='{"path": "/data/a.fdb"}\n', stderr="")
    monkeypatch.setattr(nativedlg, "available", lambda: True)
    monkeypatch.setattr(nativedlg, "backends", lambda: ["qt", "tk"])
    monkeypatch.setattr(nativedlg, "_run", fake_run)
    assert nativedlg.ask({"mode": "open"}) == {"path": "/data/a.fdb"} and calls == ["qt", "tk"]
    monkeypatch.setattr(nativedlg, "_run", lambda args, timeout: subprocess.CompletedProcess([], 0, stdout='{"error": "No module named tkinter"}', stderr=""))
    r = nativedlg.ask({"mode": "open"})
    assert r["unsupported"] and "tkinter" in r["error"]
