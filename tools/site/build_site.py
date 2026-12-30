"""Datakrator – the presentation page (GitHub Pages): site/index.html (English) and site/sl/index.html (Slovenian).

    python tools/site/build_site.py

The page uses the brand files of the program (datakrator/web/static/brand) and links the user guide; the workflow
.github/workflows/pages.yml puts it together: site/ → /, brand/ and favicon.svg → /brand, /favicon.svg,
the user guide → /docs, and {{REPO}} → the repository (owner/name) for the links to the releases.
"""
from __future__ import annotations

import html
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from datakrator import __author__, __copyright__, __version__  # noqa: E402

DBS = ["Firebird / InterBase", "PostgreSQL", "MySQL / MariaDB", "SQL Server", "Oracle", "SQLite", "MS Access",
       "dBase / FoxPro", "ODBC", "Excel / Calc", "CSV"]

T = {
    "en": {
        "lang": "en", "other": "sl", "other_label": "Slovenščina", "root": "",
        "title": "Datakrator – rule your data",
        "desc": "A database workbench for Firebird, PostgreSQL, MySQL, SQL Server, Oracle, SQLite, Access and ODBC: "
                "data like in Excel, SQL, structure, tools.",
        "lead": "One workbench for all your databases. Data like in Excel, SQL with completion, structure design, "
                "comparison, backup, trace – on Windows, Linux and macOS, or in the browser.",
        "download": "Download", "guide": "User guide", "free": "Version",
        "feat_h": "What it does",
        "feats": [
            ("Data like in Excel", "Filters and sorting in the column headers, editing in the grid, sums of the selection, "
                                   "computed columns with formulas and lookups – for tables, views and your own SQL."),
            ("SQL editor", "Completion by aliases, parameters, several statements, plans, Copy as / Paste from, "
                           "format, and a query designer drawn like in Access."),
            ("Structure", "Columns, keys, indexes, triggers and code; changes the database can not make directly are "
                          "done in steps – with the script to check first."),
            ("Tools", "Schema and data compare, data pump between different databases, backup and restore "
                      "(also .fbk), search in data and in structure, import from Excel and CSV."),
            ("Firebird in depth", "Trace & audit, GTT mirror, statement statistics, files of Firebird 2.5 to 5 – "
                                  "and an upgrade of old database files with one click."),
            ("Across databases", "One SQL over the tables of several connections, even of different kinds of "
                                 "databases – and its visual design."),
        ],
        "db_h": "Databases", "db_note": "The names are trademarks of their owners; Datakrator is not affiliated with them.",
        "shots_h": "A look inside", "shots": [("start", "The start: connections and tools"),
                                               ("grid", "A table: filters, sums, editing"),
                                               ("sql", "SQL editor with the result")],
        "theme_note": "Shown in the theme Datakrator; light and dark themes are there too.",
        "get_h": "Get it",
        "get": [("Windows", "Installer with the Firebird kit, or the portable ZIP – updates itself."),
                ("Linux", "AppImage: one file, chmod +x and start – updates itself."),
                ("macOS", "A .dmg for Apple Silicon."),
                ("From the source", "python -m datakrator.web – in any browser.")],
        "for": "Download for {os}", "files": {"setup": "Installer (.exe)", "portable": "Portable (.zip)",
                                               "appimage": "AppImage", "tgz": ".tar.gz", "dmg": "Disk image (.dmg)"},
        "all": "All files and checksums", "soon": "coming with the build for macOS", "other": "Other systems",
        "icon_h": "The mark", "icon_p": "A sceptre whose head is a stack of database disks, with an emerald on top. "
                                         "From the Byzantine Pantokrator, “the ruler of all”: Datakrator, the ruler of data.",
        "author": "Author",
    },
    "sl": {
        "lang": "sl", "other": "en", "other_label": "English", "root": "../",
        "title": "Datakrator – vladajte svojim podatkom",
        "desc": "Delovno okolje za baze Firebird, PostgreSQL, MySQL, SQL Server, Oracle, SQLite, Access in ODBC: "
                "podatki kot v Excelu, SQL, struktura, orodja.",
        "lead": "Eno delovno okolje za vse vaše baze. Podatki kot v Excelu, SQL z dopolnjevanjem, načrtovanje "
                "strukture, primerjave, varnostne kopije, trace – na Windows, Linuxu in macOS ali v brskalniku.",
        "download": "Prenos", "guide": "Navodila", "free": "Različica",
        "feat_h": "Kaj zna",
        "feats": [
            ("Podatki kot v Excelu", "Filtri in razvrščanje v glavah stolpcev, urejanje v mreži, vsote izbora, "
                                     "izračunani stolpci s formulami in lookupi – za tabele, poglede in lasten SQL."),
            ("SQL urejevalnik", "Dopolnjevanje po aliasih, parametri, več stavkov, plani, Copy as / Paste from, "
                                "oblikovanje in grafični načrt poizvedbe kot v Accessu."),
            ("Struktura", "Stolpci, ključi, indeksi, prožilci in koda; spremembe, ki jih baza ne zna neposredno, "
                          "v korakih – s skripto, ki jo najprej preverite."),
            ("Orodja", "Primerjava strukture in podatkov, prenos podatkov med različnimi bazami, backup in restore "
                       "(tudi .fbk), iskanje v podatkih in strukturi, uvoz iz Excela in CSV."),
            ("Firebird v globino", "Trace & audit, GTT mirror, statistika stavkov, datoteke Firebirda 2.5 do 5 – "
                                   "in nadgradnja starih datotek baz z enim klikom."),
            ("Čez več baz", "En SQL čez tabele več povezav, tudi različnih vrst baz – in njegov grafični načrt."),
        ],
        "db_h": "Baze", "db_note": "Imena so blagovne znamke njihovih lastnikov; Datakrator ni povezan z njimi.",
        "shots_h": "Pogled v program", "shots": [("start", "Začetek: povezave in orodja"),
                                                  ("grid", "Tabela: filtri, vsote, urejanje"),
                                                  ("sql", "SQL urejevalnik z rezultatom")],
        "theme_note": "Prikazano v temi Datakrator; na voljo sta tudi svetla in temna tema.",
        "get_h": "Namestitev",
        "get": [("Windows", "Namestitveni program s Firebird kompletom ali prenosni ZIP – posodablja se sam."),
                ("Linux", "AppImage: ena datoteka, chmod +x in zagon – posodablja se sama."),
                ("macOS", ".dmg za Apple Silicon."),
                ("Iz izvorne kode", "python -m datakrator.web – v katerem koli brskalniku.")],
        "for": "Prenos za {os}", "files": {"setup": "Namestitveni program (.exe)", "portable": "Prenosni (.zip)",
                                            "appimage": "AppImage", "tgz": ".tar.gz", "dmg": "Disk image (.dmg)"},
        "all": "Vse datoteke in kontrolne vsote", "soon": "pride z gradnjo za macOS", "other": "Drugi sistemi",
        "icon_h": "Znak", "icon_p": "Žezlo, katerega glava je sklad podatkovnih diskov, na vrhu smaragd. Iz bizantinskega "
                                    "Pantokratorja, »vladarja vsega«: Datakrator, vladar podatkov.",
        "author": "Avtor",
    },
}


# the files of a release (as tools/ci/check_release_files.py knows them): key, system, name of the file of version v
FILES = [("setup", "Windows", "Datakrator-Setup-{v}.exe"), ("portable", "Windows", "Datakrator-{v}-portable.zip"),
         ("appimage", "Linux", "Datakrator-{v}-x86_64.AppImage"), ("tgz", "Linux", "Datakrator-{v}-linux-x86_64.tar.gz"),
         ("dmg", "macOS", "Datakrator-{v}-macos-arm64.dmg")]


def file_url(name: str, version: str) -> str:
    return f"https://github.com/{{{{REPO}}}}/releases/download/v{version}/{name.format(v=version)}"


# The links point at the files of this version; in the browser, the script asks GitHub for the latest release
# and takes its files (a newer version, a file not there yet – the .dmg comes later) – without it the links stay.
SCRIPT = r"""<script>
(function () {
  var repo = "{{REPO}}";
  var os = /Win/i.test(navigator.platform || navigator.userAgent) ? "Windows"
         : /Mac/i.test(navigator.platform || navigator.userAgent) ? "macOS"
         : /Linux|X11/i.test(navigator.platform || navigator.userAgent) ? "Linux" : "";
  var main = document.getElementById("dl-main");
  if (main && os && !/Android|iPhone|iPad/i.test(navigator.userAgent)) {
    var first = document.querySelector('a.dl[data-os="' + os + '"]');
    if (first) { main.href = first.href; main.textContent = main.dataset.for.replace("{os}", os); main.dataset.key = first.dataset.key; }
    var card = document.querySelector('.get[data-os="' + os + '"]');
    if (card) card.classList.add("mine");
  }
  if (repo.indexOf("{{") === 0) return;                         // (a page not from the workflow: the links stay)
  fetch("https://api.github.com/repos/" + repo + "/releases/latest", { headers: { Accept: "application/vnd.github+json" } })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (rel) {
      if (!rel || !rel.assets) return;
      var pat = { setup: /^Datakrator-Setup-.*\.exe$/, portable: /-portable\.zip$/, appimage: /\.AppImage$/,
                  tgz: /-linux-.*\.tar\.gz$/, dmg: /\.dmg$/ };
      document.querySelectorAll("[data-key]").forEach(function (a) {
        var key = a.dataset.key, asset = rel.assets.filter(function (x) { return pat[key] && pat[key].test(x.name); })[0];
        if (asset) { a.href = asset.browser_download_url; a.classList.remove("off"); a.removeAttribute("aria-disabled"); }
        else if (a.id !== "dl-main") { a.href = rel.html_url; a.classList.add("off"); a.title = a.dataset.soon || ""; }
        else { a.href = rel.html_url; }
      });
      var v = (rel.tag_name || "").replace(/^v/, "");
      document.querySelectorAll(".ver-n").forEach(function (el) { if (v) el.textContent = v; });
    })
    .catch(function () { /* (no answer: the links of this version stay) */ });
})();
</script>"""


def page(t: dict) -> str:
    r = t["root"]
    e = html.escape
    rel = "https://github.com/{{REPO}}/releases/latest"
    v = __version__
    first = {}
    for key, osname, name in FILES:
        first.setdefault(osname, (key, name))
    feats = "".join(f'<div class="feat"><h3>{e(a)}</h3><p>{e(b)}</p></div>' for a, b in t["feats"])
    dbs = "".join(f"<span>{e(d)}</span>" for d in DBS)
    shots = "".join(f'<figure><img src="{r}img/{n}.webp" alt="{e(c)}" loading="lazy"><figcaption>{e(c)}</figcaption></figure>'
                    for n, c in t["shots"])
    def card(osname, text):
        links = "".join(f'<a class="dl" data-key="{k}" data-os="{o}" data-soon="{e(t["soon"])}" href="{file_url(n, v)}">'
                        f'{e(t["files"][k])}</a>' for k, o, n in FILES if o == osname)
        return (f'<div class="get" data-os="{e(osname)}"><b>{e(osname)}</b><span>{e(text)}</span>'
                + (f'<span class="dls">{links}</span>' if links else "") + "</div>")
    gets = "".join(card(a, b) for a, b in t["get"])
    return f"""<!DOCTYPE html>
<html lang="{t['lang']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(t['title'])}</title>
<meta name="description" content="{e(t['desc'])}">
<meta name="author" content="{e(__author__)}">
<meta property="og:title" content="{e(t['title'])}">
<meta property="og:description" content="{e(t['desc'])}">
<meta property="og:image" content="{r}og.png">
<link rel="icon" type="image/svg+xml" href="{r}favicon.svg">
<link rel="alternate" hreflang="{t['other']}" href="{r}{'sl/' if t['other'] == 'sl' else ''}index.html">
<link rel="stylesheet" href="{r}site.css">
</head>
<body>
<header class="nav"><div class="in">
  <a class="brand" href="{r}{'' if t['lang'] == 'en' else 'sl/'}index.html"><img src="{r}brand/logo.svg" width="26" height="26" alt=""> Datakrator</a>
  <nav><a href="#features">{e(t['feat_h'])}</a><a href="#get">{e(t['download'])}</a>
  <a href="{r}docs/{t['lang']}/index.html">{e(t['guide'])}</a>
  <a class="lang" href="{r}{'sl/' if t['other'] == 'sl' else ''}index.html" hreflang="{t['other']}">{t['other_label']}</a></nav>
</div></header>

<section class="hero"><div class="in">
  <img class="splash" src="{r}brand/splash.svg" alt="Datakrator – {e(t['title'].split(' – ')[1])}">
  <p class="lead">{e(t['lead'])}</p>
  <p class="cta"><a class="btn primary" id="dl-main" href="#get" data-for="{e(t['for'])}">{e(t['download'])}</a>
  <a class="btn" href="{r}docs/{t['lang']}/index.html">{e(t['guide'])}</a></p>
  <p class="ver">{e(t['free'])} <span class="ver-n">{v}</span> · <a href="#get">{e(t['other'])}</a> · <a href="{rel}">{e(t['all'])}</a></p>
</div></section>

<section id="features"><div class="in">
  <h2>{e(t['feat_h'])}</h2>
  <div class="feats">{feats}</div>
</div></section>

<section class="dbs"><div class="in">
  <h2>{e(t['db_h'])}</h2>
  <div class="chips">{dbs}</div>
  <p class="note">{e(t['db_note'])}</p>
</div></section>

<section><div class="in">
  <h2>{e(t['shots_h'])}</h2>
  <div class="shots">{shots}</div>
  <p class="note">{e(t['theme_note'])}</p>
</div></section>

<section id="get"><div class="in">
  <h2>{e(t['get_h'])}</h2>
  <div class="gets">{gets}</div>
  <p class="cta"><a class="btn" href="{rel}">{e(t['all'])} – GitHub Releases</a></p>
</div></section>

<section class="mark"><div class="in">
  <img src="{r}brand/icon.svg" width="120" height="120" alt="">
  <div><h2>{e(t['icon_h'])}</h2><p>{e(t['icon_p'])}</p></div>
</div></section>

<footer><div class="in">
  <span>Datakrator {__version__} · {e(t['author'])}: <b>{e(__author__)}</b></span>
  <span>{e(__copyright__)}</span>
</div></footer>
{SCRIPT}
</body>
</html>
"""


def main():
    out = os.path.join(ROOT, "site")
    for lang, t in T.items():
        path = os.path.join(out, "index.html" if lang == "en" else os.path.join("sl", "index.html"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(page(t))
    print(out)


if __name__ == "__main__":
    main()
