"""Datakrator – the Firebird kit of the Windows program (the folder firebird next to Datakrator.exe, an optional
component of the installer): the client library of Firebird 5 with both engines, so the program opens database files
of every Firebird from 3 on without a server (embedded) and connects to every server from 3 on.

    python tools/packaging/make_fbkit.py Firebird-5.0.4.1812-0-windows-x64.zip Firebird-3.0.14.33856-0-x64.zip dist/firebird \
        [--fb25 Firebird-2.5.9.27139-0_x64_embed.zip Firebird-2.5.9.27139-0_x64.zip]

Why both engines – the version of the engine decides which files it opens (the ODS, On-Disk Structure, in the
header of the file), not the version of fbclient:

    file made by    ODS     opened by the engine of
    Firebird 3      12.0    Firebird 3 (Engine12)
    Firebird 4      13.0    Firebird 4 and 5 (Engine13)
    Firebird 5      13.1    Firebird 5 (Engine13)

Through a server (host given) the server opens the file – any fbclient from 3 on talks to any server from 3 on.
Without a server (embedded, a local file) the engine of the kit opens it: Firebird 5 alone would refuse files of
Firebird 3 ("unsupported on-disk structure … found 12.0, support 13.1"). The Release Notes of Firebird 5 allow the
engine of Firebird 3 next to the one of Firebird 5 (Providers = Remote, Engine13, Engine12, Loopback); Engine12 needs
the Visual C++ 2010 runtime (msvcr100.dll, msvcp100.dll) and ICU 52 of Firebird 3 – they are taken from its ZIP.

Only the official ZIP kits of firebirdsql.org / github.com/FirebirdSQL/firebird/releases are used, unchanged; their
licenses (IPL, IDPL) go along. It writes firebird/kit.json (versions, engines, ODS) – read by Help ▸ About.

With --fb25 also Firebird 2.5 embedded in firebird/fb25 (its embed ZIP and gbak.exe of its full ZIP; fbembed.dll also
as fbclient.dll – the name gbak.exe loads): Tools ▸ Upgrade a Firebird database file backs up the files of Firebird
1.5 – 2.5 (ODS 10, 11) with it and restores them with Firebird 5. Firebird 5 can not open such files at all.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import zipfile

# from the ZIP of Firebird 5: the client, the engine, what they need (no server, no tools, no examples)
FB5_FILES = [
    "fbclient.dll", "gbak.exe", "firebird.msg", "ib_util.dll", "databases.conf", "plugins.conf",
    "icudt63.dll", "icudt63l.dat", "icuin63.dll", "icuuc63.dll", "msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll",
    "IDPLicense.txt", "IPLicense.txt",
    "plugins/engine13.dll", "plugins/chacha.dll", "plugins/srp.dll", "plugins/legacy_auth.dll",
    "plugins/legacy_usermanager.dll", "plugins/udr_engine.dll", "plugins/udr_engine.conf", "plugins/udr/udf_compat.dll",
]
FB5_DIRS = ["intl", "tzdata"]
# from the ZIP of Firebird 3: its engine and what it needs (next to it in plugins: Firebird loads a plugin with its
# own folder in the search path; the ICU of Firebird 3 next to fbclient – the names differ from those of ICU 63)
FB3_FILES = {
    "plugins/engine12.dll": "plugins/engine12.dll",
    "msvcr100.dll": "plugins/msvcr100.dll",
    "msvcp100.dll": "plugins/msvcp100.dll",
    "icudt52.dll": "icudt52.dll", "icudt52l.dat": "icudt52l.dat", "icuin52.dll": "icuin52.dll", "icuuc52.dll": "icuuc52.dll",
}
CONF = """# Datakrator – the Firebird kit (client library of Firebird 5 with the engines of Firebird 5 and 3)
# Through a server: Remote. A local file without a server: Engine13 (ODS 13.0 and 13.1 – Firebird 4 and 5), then
# Engine12 (ODS 12 – Firebird 3). See the Release Notes of Firebird 5, "Engine12 in Firebird 5".
Providers = Remote, Engine13, Engine12, Loopback
"""


def _version(name: str) -> str:
    m = re.search(r"Firebird-(\d+\.\d+\.\d+)\.(\d+)", os.path.basename(name))
    return f"{m.group(1)}.{m.group(2)}" if m else "?"


def _members(z: zipfile.ZipFile) -> dict:
    """the names of the ZIP (the official kits have no top folder), case-insensitive: lower name → real name"""
    return {n.lower(): n for n in z.namelist() if not n.endswith("/")}


def _copy(z, members, src, dst_root, dst=None):
    key = src.lower()
    dst = dst or members.get(key, src)              # (the real name of the file in the ZIP)
    if key not in members:
        raise SystemExit(f"{src} is not in {z.filename} – not an official Windows x64 ZIP kit of Firebird?")
    out = os.path.join(dst_root, *dst.split("/"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with z.open(members[key]) as f, open(out, "wb") as g:
        shutil.copyfileobj(f, g)
    return out


FB25_ODS = ["10.0", "10.1", "11.0", "11.1", "11.2"]


def _fb25(embed_zip: str, full_zip: str, out: str) -> int:
    """Firebird 2.5 embedded with its gbak in out/fb25"""
    dst = os.path.join(out, "fb25")
    n = 0
    with zipfile.ZipFile(embed_zip) as z:
        m = _members(z)
        if "fbembed.dll" not in m:
            raise SystemExit(f"fbembed.dll is not in {embed_zip} – not the embed ZIP of Firebird 2.5?")
        for key in m:
            if key.split("/")[0] in ("doc", "udf", "examples", "include"):
                continue
            _copy(z, m, key, dst)
            n += 1
        _copy(z, m, "fbembed.dll", dst, "fbclient.dll")      # (gbak.exe loads fbclient.dll: the embedded one)
    with zipfile.ZipFile(full_zip) as z:
        _copy(z, _members(z), "bin/gbak.exe", dst, "gbak.exe")
    return n + 2


def build(fb5_zip: str, fb3_zip: str | None, out: str, fb25: tuple | None = None) -> dict:
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    n = 0
    with zipfile.ZipFile(fb5_zip) as z:
        m = _members(z)
        for f in FB5_FILES:
            _copy(z, m, f, out, f)
            n += 1
        for d in FB5_DIRS:
            for key in m:
                if key.startswith(d + "/"):
                    _copy(z, m, key, out)
                    n += 1
        base_conf = z.read(m["firebird.conf"]).decode("utf-8", "replace")
    engines = {"Engine13": _version(fb5_zip)}
    if fb3_zip:
        with zipfile.ZipFile(fb3_zip) as z:
            m = _members(z)
            for src, dst in FB3_FILES.items():
                _copy(z, m, src, out, dst)
                n += 1
        engines["Engine12"] = _version(fb3_zip)
        conf = CONF
    else:
        conf = CONF.replace("Engine13, Engine12,", "Engine13,").replace("then\n# Engine12 (ODS 12 – Firebird 3)", "\n#")
    # the settings of the kit first, then the default (commented) file of Firebird 5 for reference
    with open(os.path.join(out, "firebird.conf"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(conf + "\n" + "\n".join("# " + ln if ln.strip() and not ln.startswith("#") else ln for ln in base_conf.splitlines()))
    ods = ["13.0", "13.1"] + (["12.0"] if fb3_zip else [])
    info = {"client": _version(fb5_zip), "engines": engines, "ods": sorted(ods), "platform": "windows-x64",
            "sources": [os.path.basename(fb5_zip)] + ([os.path.basename(fb3_zip)] if fb3_zip else [])}
    if fb25:
        n += _fb25(fb25[0], fb25[1], out)
        info["legacy"] = {"fb25": _version(fb25[0]), "ods": FB25_ODS, "use": "the upgrade of old files (backup)"}
        info["sources"] += [os.path.basename(f) for f in fb25]
    with open(os.path.join(out, "kit.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    with open(os.path.join(out, "README.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(__doc__.split("Only the official")[0].strip().split("\n", 2)[2] + "\n\nKit: " + json.dumps(info) + "\n")
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    print(f"{out}: {n + 3} files, {size / 1048576:.1f} MB – client {info['client']}, engines {engines}")
    return info


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="the Firebird kit of the Windows program")
    ap.add_argument("fb5_zip")
    ap.add_argument("rest", nargs="+", help="[fb3_zip] out")
    ap.add_argument("--fb25", nargs=2, metavar=("EMBED_ZIP", "FULL_ZIP"), help="Firebird 2.5 for old files")
    a = ap.parse_args()
    if len(a.rest) > 2:
        raise SystemExit(__doc__)
    fb3, out = (a.rest[0], a.rest[1]) if len(a.rest) == 2 else (None, a.rest[0])
    build(a.fb5_zip, fb3, out, tuple(a.fb25) if a.fb25 else None)
