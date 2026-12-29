"""Build the user guide (web pages) from docs-src/<lang>/<page>.html.

    python tools/build_docs.py

A source page is the content only (h1, p.lead, h2 with id, …). Every page gets the same header (the pages of the
guide, the other language), a table of contents from its h2 headings and a footer – written to
datakrator/web/static/docs/<lang>/<page>.html, where the program serves it (Help ▸ User guide, F1) and from where it
can be copied to any web server as it is (plain HTML + docs.css + img/)."""
import html
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "docs-src")
OUT = os.path.join(ROOT, "datakrator", "web", "static", "docs")
sys.path.insert(0, ROOT)
from datakrator import __version__, __copyright__  # noqa: E402

PAGES = ["index", "desktop", "connections", "sql-editor", "design-view", "grid", "structure", "tools", "files", "import",
         "trace-audit", "gtt-mirror", "cross-database"]
TITLES = {
    "en": {"index": "Overview", "desktop": "A program of its own", "connections": "Connections", "sql-editor": "SQL editor", "design-view": "Design view",
           "grid": "Grid & export", "structure": "Structure", "tools": "Tools", "files": "Files as databases", "import": "Import", "trace-audit": "Firebird trace & audit", "gtt-mirror": "Firebird GTT mirror",
           "cross-database": "Cross-database queries", "_guide": "User guide", "_toc": "On this page", "_other": "Slovenščina"},
    "sl": {"index": "Pregled", "desktop": "Samostojen program", "connections": "Povezave", "sql-editor": "SQL urejevalnik", "design-view": "Grafični načrt",
           "grid": "Mreža in izvoz", "structure": "Struktura", "tools": "Orodja", "files": "Datoteke kot baze", "import": "Uvoz", "trace-audit": "Firebird trace & audit", "gtt-mirror": "Firebird GTT mirror",
           "cross-database": "Poizvedbe čez več baz", "_guide": "Navodila", "_toc": "Na tej strani", "_other": "English"},
}
OTHER = {"en": "sl", "sl": "en"}


def build():
    n = 0
    for lang, t in TITLES.items():
        os.makedirs(os.path.join(OUT, lang), exist_ok=True)
        for page in PAGES:
            src = os.path.join(SRC, lang, page + ".html")
            if not os.path.exists(src):
                continue
            body = open(src, encoding="utf-8").read()
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
            title = re.sub(r"<[^>]+>", "", h1.group(1)).strip() if h1 else t[page]
            toc = "".join(f'<a href="#{i}">{re.sub(r"<[^>]+>", "", txt)}</a>' for i, txt in re.findall(r'<h2 id="([^"]+)"[^>]*>(.*?)</h2>', body, re.S))
            nav = "".join(f'<a href="{p}.html"{" class=on" if p == page else ""}>{html.escape(t[p])}</a>' for p in PAGES
                          if os.path.exists(os.path.join(SRC, lang, p + ".html")))
            doc = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} – Datakrator</title>
<link rel="stylesheet" href="../docs.css">
<link rel="icon" type="image/svg+xml" href="../../favicon.svg">
</head>
<body>
<header class="top"><div class="in">
<a class="brand" href="index.html"><img src="../../brand/logo.svg" width="22" height="22" alt=""> Datakrator · {html.escape(t["_guide"])}</a>
<nav>{nav}</nav>
<a class="lang" href="../{OTHER[lang]}/{page}.html" hreflang="{OTHER[lang]}">{t["_other"]}</a>
</div></header>
<div class="wrap">
<aside class="toc">{f"<b>{t['_toc']}</b>" + toc if toc else ""}</aside>
<main>
{body.strip()}
<footer>Datakrator {__version__} · {__copyright__}</footer>
</main>
</div>
<script>if (location.search.includes("in-app")) document.documentElement.classList.add("in-app");</script>
</body>
</html>
"""
            with open(os.path.join(OUT, lang, page + ".html"), "w", encoding="utf-8") as f:
                f.write(doc)
            n += 1
    return n


if __name__ == "__main__":
    print(f"{build()} pages written to {OUT}")
