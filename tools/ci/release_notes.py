"""Datakrator – the text of a release on GitHub: the section "Novo v <version>" of README.md, with the files and
how to check them.

    python tools/ci/release_notes.py 1.60.0 > notes.md
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def section(readme: str, version: str) -> str:
    """the lines from "**Novo v <version>" to the next "**Novo v" (or the next heading)"""
    lines = readme.splitlines()
    short = re.sub(r"(\.0)+$", "", version) if version.count(".") > 1 else version    # (1.60.0 → 1.60)
    head = re.compile(r"^\*\*Novo v (" + "|".join(map(re.escape, {version, short})) + r")(?![\d.])")
    start = next((i for i, ln in enumerate(lines) if head.match(ln)), None)
    if start is None:
        return ""
    out = []
    for ln in lines[start:]:
        if out and (ln.startswith("**Novo v") or ln.startswith("#")):
            break
        out.append(ln)
    return "\n".join(out).strip()


def notes(version: str, readme: str) -> str:
    new = section(readme, version) or f"Datakrator {version}."
    new = re.sub(r"^\*\*Novo v ([^*]+)\*\*", lambda m: "### Novo v " + m.group(1).replace(m.group(1).split()[0], version, 1), new, count=1)
    return f"""{new}

### Datoteke / Files

| | |
|---|---|
| Windows – namestitveni program / installer | `Datakrator-Setup-{version}.exe` |
| Windows – prenosni / portable | `Datakrator-{version}-portable.zip` |
| Linux | `Datakrator-{version}-x86_64.AppImage` (`chmod +x`), `Datakrator-{version}-linux-x86_64.tar.gz` |
| macOS (Apple Silicon) | `Datakrator-{version}-macos-arm64.dmg` – doda se, ko je gradnja za macOS končana / added when the macOS build is done |

Preverjanje / checking: `sha256sum -c SHA256SUMS.txt --ignore-missing`. Program se posodablja sam (*Help ▸ Check for updates*).
"""


def main(argv=None) -> int:
    version = (argv or sys.argv[1:])[0]
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        sys.stdout.write(notes(version, f.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
