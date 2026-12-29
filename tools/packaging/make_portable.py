"""Datakrator – the portable program: the folder made by PyInstaller (dist/Datakrator) with portable.txt in a ZIP.

    python tools/packaging/make_portable.py [dist/Datakrator] [dist/Datakrator-1.57.0-portable.zip] [--kit dist/firebird]

Unpacked anywhere (a USB stick, Documents) it keeps its data in the folder data next to Datakrator.exe – nothing
in the home folder, nothing in the registry, no installation. It writes SHA256SUMS-portable.txt next to the ZIP.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MARK = """Datakrator – portable
=======================

This file makes the program portable: its data (connections, workspace, settings, logs, the profile of its
window) are kept in the folder "data" next to Datakrator.exe, not in your home folder. Passwords are kept with
the connections (not in the safe of Windows), so keep the folder where only you can read it.

Another folder for the data (relative to the program, or a full path):
data=data

Remove this file and the program keeps its data in %USERPROFILE%\\.datakrator like the installed one.
A new version: unpack it over this folder (the folder data stays) – Help > Check for updates downloads it.
The folder "firebird" (when there) is the Firebird kit: the client of Firebird 5 with the engines of Firebird 5 and 3,
so the program opens Firebird 3, 4 and 5 databases also without a server.

Prenosna različica: podatki programa so v mapi "data" poleg Datakrator.exe. Brez te datoteke so v
%USERPROFILE%\\.datakrator. Novo različico razpakirajte čez to mapo (mapa data ostane).
"""


def version() -> str:
    with open(os.path.join(ROOT, "datakrator", "__init__.py"), encoding="utf-8") as f:
        return re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)


def build(src: str, out: str, kit: str | None = None) -> str:
    if not os.path.isdir(src):
        raise SystemExit(f"{src} does not exist – build the program first (pyinstaller)")
    top = "Datakrator"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for d, dirs, files in os.walk(src):
            dirs.sort()
            rel = os.path.relpath(d, src)
            if rel.split(os.sep)[0] == "data":            # (the data of a test run are not packed)
                continue
            for f in sorted(files):
                if f == "portable.txt":
                    continue
                arc = os.path.normpath(os.path.join(top, rel, f)).replace(os.sep, "/")
                z.write(os.path.join(d, f), arc)
                n += 1
        if kit:                                            # the Firebird kit (make_fbkit.py) as Datakrator/firebird
            for d, dirs, files in os.walk(kit):
                dirs.sort()
                for f in sorted(files):
                    rel = os.path.relpath(os.path.join(d, f), kit)
                    z.write(os.path.join(d, f), f"{top}/firebird/" + rel.replace(os.sep, "/"))
                    n += 1
        z.writestr(f"{top}/portable.txt", MARK.replace("\n", "\r\n"))
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sums = os.path.join(os.path.dirname(os.path.abspath(out)), "SHA256SUMS-portable.txt")
    with open(sums, "w", encoding="utf-8") as f:
        f.write(f"{h.hexdigest()}  {os.path.basename(out)}\n")
    print(f"{out}: {n + 1} files, {os.path.getsize(out) / 1048576:.1f} MB")
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=os.path.join(ROOT, "dist", "Datakrator"))
    ap.add_argument("out", nargs="?", default="")
    ap.add_argument("--kit", default="", help="the Firebird kit (default: dist/firebird when it is there)")
    ap.add_argument("--name", default="portable", help="the end of the name: Datakrator-<version>-<name>.zip")
    a = ap.parse_args()
    kit = a.kit or os.path.join(ROOT, "dist", "firebird")
    build(a.src, a.out or os.path.join(ROOT, "dist", f"Datakrator-{version()}-{a.name}.zip"), kit if os.path.isdir(kit) else None)
