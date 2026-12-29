"""Embed pictures of the database types (e.g. the official vendor logos) into the program itself.

    python tools/embed_db_icons.py <folder>

The folder holds files named after the database type – firebird.svg, mssql.png, mysql.png, postgres.svg, oracle.png,
access.png, sqlite.png, dbase.png, odbc.png (svg, png, webp, jpg, gif or ico, at most 256 KB each). They are written
as data URLs into datakrator/web/static/js/dbicons.js, so no separate image files are distributed.
"""
import base64
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "datakrator", "web", "static", "js", "dbicons.js")
TYPES = ["firebird", "mssql", "mysql", "postgres", "oracle", "access", "sqlite", "dbase", "odbc"]
MIME = {".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".gif": "image/gif", ".ico": "image/x-icon"}
HEAD = """// Pictures of the database types built into the program (data URLs) – written by tools/embed_db_icons.py.
// The logos are trademarks of their owners and are used only to identify the supported databases
// (see the trademark notice in Help ▸ About and in README.md).
"""


def build(folder):
    icons = {}
    for name in sorted(os.listdir(folder)):
        key, ext = os.path.splitext(name)
        key, mime = key.lower(), MIME.get(ext.lower())
        if key not in TYPES or not mime or key in icons:
            continue
        data = open(os.path.join(folder, name), "rb").read()
        if len(data) > 256 * 1024:
            print(f"skipped {name}: larger than 256 KB")
            continue
        icons[key] = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
        print(f"{key:9} ← {name} ({len(data) // 1024 or 1} KB)")
    return icons


def write(icons):
    body = ",\n".join(f"  {k}: {json.dumps(v)}" for k, v in icons.items())
    with open(TARGET, "w", encoding="utf-8") as f:
        f.write(HEAD + "export const BUILTIN_DB_ICONS = {" + (f"\n{body},\n" if icons else "") + "};\n")
    missing = [t for t in TYPES if t not in icons]
    print(f"{len(icons)} pictures written to {os.path.relpath(TARGET, ROOT)}" + (f"; without a picture: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        sys.exit(__doc__)
    write(build(sys.argv[1]))
