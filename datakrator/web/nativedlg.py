"""System file / folder dialog for the browser UI.

The browser can not give the full path of a chosen file, so the server (which runs on the user's own computer) shows
the dialog of the operating system. It runs in a separate process – a GUI toolkit wants its own main thread – with
PySide6 (Qt uses the native dialogs on Windows and macOS) or else tkinter.

    python -m datakrator.web.nativedlg '{"mode": "open", "title": "...", "filter": "Firebird (*.fdb);;All files (*)", "path": "..."}'

prints {"path": "..."} ({"path": null} when cancelled) or {"error": "..."}.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys


def available() -> bool:
    """A desktop to show a dialog on (Windows and macOS always; Linux and others need X11 or Wayland)."""
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _start_dir(path: str) -> str:
    path = os.path.expanduser(path or "")
    if path and os.path.isfile(path):
        return path
    if path and os.path.isdir(path):
        return path
    parent = os.path.dirname(path)
    if parent and os.path.isdir(parent):
        return path if os.path.basename(path) else parent      # a new file in an existing folder (save)
    if path and not parent:
        return os.path.join(os.path.expanduser("~"), path)     # only a file name: in the home folder
    return os.path.expanduser("~")


def tk_filetypes(qt_filter: str) -> list:
    """Qt filter "Firebird (*.fdb *.gdb);;All files (*)" → tkinter filetypes [("Firebird", "*.fdb *.gdb"), ...]"""
    out = []
    for part in (qt_filter or "").split(";;"):
        m = re.match(r"\s*(.*?)\s*\(([^)]*)\)\s*$", part)
        if m:
            out.append((m.group(1) or m.group(2), m.group(2).strip() or "*"))
    return out or [("All files", "*")]


def _qt(opts) -> dict:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QFileDialog, QWidget
    app = QApplication.instance() or QApplication([])
    start = _start_dir(opts.get("path", ""))
    title = opts.get("title") or ""
    parent = QWidget()                                   # invisible owner that keeps the dialog in front of the browser
    parent.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
    mode = opts.get("mode")
    if mode == "folder":
        path = QFileDialog.getExistingDirectory(parent, title, start)
    elif mode == "save":
        path, _ = QFileDialog.getSaveFileName(parent, title, start, opts.get("filter") or "All files (*)")
    else:
        path, _ = QFileDialog.getOpenFileName(parent, title, start, opts.get("filter") or "All files (*)")
    parent.deleteLater()
    app.processEvents()
    return {"path": os.path.normpath(path) if path else None}


def _tk(opts) -> dict:
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)     # in front of the browser window
    except Exception:
        pass
    start = _start_dir(opts.get("path", ""))
    kw = {"parent": root, "title": opts.get("title") or None,
          "initialdir": start if os.path.isdir(start) else os.path.dirname(start)}
    mode = opts.get("mode")
    if mode == "folder":
        path = filedialog.askdirectory(mustexist=True, **kw)
    elif mode == "save":
        path = filedialog.asksaveasfilename(filetypes=tk_filetypes(opts.get("filter")), **kw)
    else:
        path = filedialog.askopenfilename(filetypes=tk_filetypes(opts.get("filter")), **kw)
    root.destroy()
    return {"path": os.path.normpath(path) if path else None}


def backends() -> list:
    """order of the toolkits: tkinter shows the native dialog on Windows / macOS and starts faster; on Linux Qt
    (GTK / portal dialogs) looks like the rest of the desktop"""
    return ["tk", "qt"] if sys.platform.startswith("win") or sys.platform == "darwin" else ["qt", "tk"]


def run_dialog(opts) -> dict:
    errors = []
    fns = {"qt": _qt, "tk": _tk}
    for fn in [fns[b] for b in (opts.get("backends") or ["qt", "tk"]) if b in fns]:
        try:
            return fn(opts)
        except ImportError as e:
            errors.append(str(e))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{fn.__name__}: {e}")
    return {"error": "No toolkit for the system dialog (PySide6 or tkinter): " + "; ".join(errors)}


def _run(args: dict, timeout: int):
    return subprocess.run([sys.executable, "-m", "datakrator.web.nativedlg", json.dumps(args)],
                          capture_output=True, text=True, timeout=timeout,
                          cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ask(opts: dict, timeout: int = 3600) -> dict:
    """Show the dialog in a separate process; {"path": ...} / {"path": None} / {"unsupported": True, "error": ...}.
    Every toolkit gets its own process: one that can not start (e.g. a Qt platform plugin without its system
    libraries aborts the process) does not prevent the next one."""
    if not available():
        return {"unsupported": True}
    base = {k: opts.get(k) for k in ("mode", "title", "filter", "path")}
    errors = []
    for b in backends():
        try:
            p = _run({**base, "backends": [b]}, timeout)
        except subprocess.TimeoutExpired:
            return {"path": None}
        lines = [ln for ln in p.stdout.splitlines() if ln.startswith("{")]
        if not lines:
            errors.append(f"{b}: " + ((p.stderr or "").strip().splitlines() or ["the dialog could not be shown"])[-1][:200])
            continue
        r = json.loads(lines[-1])
        if r.get("error"):
            errors.append(f"{b}: {r['error'][:200]}")
            continue
        return r
    return {"unsupported": True, "error": "; ".join(errors)}


if __name__ == "__main__":
    print(json.dumps(run_dialog(json.loads(sys.argv[1]) if len(sys.argv) > 1 else {})), flush=True)
