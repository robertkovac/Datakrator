"""Datakrator – which glibc do the programs of a build need? Lists the newest GLIBC_x.y that any ELF file asks for
(objdump -T) and fails when it is newer than --max: the AppImage then would not start on older distributions.

    python tools/ci/check_glibc.py dist/Datakrator --max 2.35
    python tools/ci/check_glibc.py build/AppDir --max 2.35 --top 10      (which files need the newest)
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys


def _ver(s: str) -> tuple:
    return tuple(int(x) for x in s.split("."))


def is_elf(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def needs(path: str) -> str | None:
    """the newest GLIBC_x.y the file asks for (None: none)"""
    r = subprocess.run(["objdump", "-T", path], capture_output=True, text=True)
    vers = set(re.findall(r"\bGLIBC_(\d+\.\d+(?:\.\d+)?)\b", r.stdout))
    return max(vers, key=_ver) if vers else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--max", required=True, help="the newest glibc allowed, e.g. 2.35 (Ubuntu 22.04)")
    ap.add_argument("--top", type=int, default=5, help="how many of the most demanding files to show")
    a = ap.parse_args(argv)
    found = []
    for root, _, files in os.walk(a.folder):
        for f in files:
            p = os.path.join(root, f)
            if not os.path.islink(p) and is_elf(p):
                v = needs(p)
                if v:
                    found.append((v, os.path.relpath(p, a.folder)))
    if not found:
        print(f"No ELF files that need glibc in {a.folder}")
        return 1
    found.sort(key=lambda t: _ver(t[0]), reverse=True)
    newest = found[0][0]
    print(f"{len(found)} ELF files; the newest glibc they need: {newest} (allowed: {a.max})")
    for v, p in found[:a.top]:
        print(f"  GLIBC_{v}  {p}")
    too_new = [(v, p) for v, p in found if _ver(v) > _ver(a.max)]
    if too_new:
        print(f"ERROR: {len(too_new)} files need a glibc newer than {a.max} – they would not start on older systems:")
        for v, p in too_new[:20]:
            print(f"  GLIBC_{v}  {p}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
