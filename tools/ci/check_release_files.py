"""Datakrator – before a release is published: are the files there and are they what their names say?

    python tools/ci/check_release_files.py out 1.60.0 [--only dmg]

Checks each file of the release (the names of the version, nothing missing, nothing extra), and in each its kind
and its content: the installer and the program are Windows programs with the version in them, the portable ZIP has
the program, portable.txt and the Firebird kit, the AppImage is an AppImage, the tar.gz has the program, the .dmg
is a disk image. The self-tests ran in the jobs that made them; this one sees the files as the users will get them.
Exit 1 with the list of what is wrong.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import tarfile
import zipfile

MB = 1024 * 1024


def expected(v: str) -> dict:
    return {
        "setup": f"Datakrator-Setup-{v}.exe",
        "portable": f"Datakrator-{v}-portable.zip",
        "appimage": f"Datakrator-{v}-x86_64.AppImage",
        "tgz": f"Datakrator-{v}-linux-x86_64.tar.gz",
        "dmg": f"Datakrator-{v}-macos-arm64.dmg",
    }


def _pe_version(data: bytes) -> str | None:
    """the FileVersion string of a Windows program (VS_VERSION_INFO, UTF-16) – enough to find it in the bytes"""
    key = "ProductVersion".encode("utf-16-le")
    i = data.find(key)
    if i < 0:
        return None
    j = i + len(key)
    while j < len(data) and data[j] == 0:                         # (the padding after the key)
        j += 1
    end = data.find(b"\x00\x00", j)
    try:
        return data[j:end + 1].decode("utf-16-le").strip("\x00").strip()
    except UnicodeDecodeError:
        return None


def check_exe(path: str, v: str, errs: list, min_mb: int):
    data = open(path, "rb").read()
    if data[:2] != b"MZ":
        errs.append(f"{os.path.basename(path)}: not a Windows program")
        return
    if len(data) < min_mb * MB:
        errs.append(f"{os.path.basename(path)}: only {len(data) // MB} MB")
    ver = _pe_version(data)
    if ver is not None and not ver.startswith(v):
        errs.append(f"{os.path.basename(path)}: its version is {ver}, not {v}")


def check_portable(path: str, v: str, errs: list):
    n = os.path.basename(path)
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            errs.append(f"{n}: damaged ({bad})")
        names = set(z.namelist())
        for need in ("Datakrator/Datakrator.exe", "Datakrator/portable.txt", "Datakrator/firebird/fbclient.dll",
                     "Datakrator/firebird/fb25/gbak.exe"):
            if need not in names:
                errs.append(f"{n}: {need} is missing")
        if "Datakrator/Datakrator.exe" in names:
            exe = z.read("Datakrator/Datakrator.exe")
            ver = _pe_version(exe)
            if ver is not None and not ver.startswith(v):
                errs.append(f"{n}: Datakrator.exe is {ver}, not {v}")
        if any(x.startswith("Datakrator/data/") for x in names):
            errs.append(f"{n}: it has data of someone (Datakrator/data)")


def check_appimage(path: str, errs: list):
    n = os.path.basename(path)
    head = open(path, "rb").read(16)
    if head[:4] != b"\x7fELF":
        errs.append(f"{n}: not an ELF program")
    elif head[8:11] != b"AI\x02":
        errs.append(f"{n}: not an AppImage (type 2)")
    if os.path.getsize(path) < 40 * MB:                           # (with Qt WebEngine about 200 MB)
        errs.append(f"{n}: only {os.path.getsize(path) // MB} MB")


def check_tgz(path: str, errs: list):
    n = os.path.basename(path)
    try:
        with tarfile.open(path, "r:gz") as t:
            names = t.getnames()
    except (tarfile.TarError, OSError) as e:
        errs.append(f"{n}: damaged ({e})")
        return
    if not any(x.rstrip("/").endswith("Datakrator/Datakrator") for x in names):
        errs.append(f"{n}: the program Datakrator/Datakrator is missing")
    if any(os.path.isabs(x) or ".." in x.split("/") for x in names):
        errs.append(f"{n}: a path out of its folder")


def check_dmg(path: str, errs: list):
    n = os.path.basename(path)
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(size - 512)
        trailer = f.read(512)
    if trailer[:4] != b"koly":                                     # (the UDIF trailer of a disk image)
        errs.append(f"{n}: not a disk image (.dmg)")
    elif struct.unpack(">I", trailer[4:8])[0] != 4:
        errs.append(f"{n}: an unknown kind of disk image")
    if size < 15 * MB:                                             # (compressed: 30–40 MB; a broken one is far less)
        errs.append(f"{n}: only {size // MB} MB")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("version")
    ap.add_argument("--only", help="only these (comma separated): setup, portable, appimage, tgz, dmg")
    ap.add_argument("--without", default="", help="these are not in this release (comma separated)")
    a = ap.parse_args(argv)
    want = expected(a.version)
    if a.only:
        want = {k: n for k, n in want.items() if k in a.only.split(",")}
    for k in filter(None, a.without.split(",")):
        want.pop(k, None)
    errs: list = []
    have = {f for f in os.listdir(a.folder) if f.startswith("Datakrator")}
    for k, name in want.items():
        path = os.path.join(a.folder, name)
        if not os.path.isfile(path):
            errs.append(f"missing: {name}")
            continue
        {"setup": lambda: check_exe(path, a.version, errs, 15),   # (only an empty or a broken one: the sizes vary)
         "portable": lambda: check_portable(path, a.version, errs),
         "appimage": lambda: check_appimage(path, errs),
         "tgz": lambda: check_tgz(path, errs),
         "dmg": lambda: check_dmg(path, errs)}[k]()
        print(f"  {name}: {os.path.getsize(path) / MB:.1f} MB")
    if not a.only:
        extra = sorted(have - set(want.values()) - set(expected(a.version).values()))
        if extra:
            errs.append("not of this version: " + ", ".join(extra))
    if errs:
        print("The files of the release are not right:", *errs, sep="\n  ")
        return 1
    print(f"The files of Datakrator {a.version}: all there and right")
    return 0


if __name__ == "__main__":
    sys.exit(main())
