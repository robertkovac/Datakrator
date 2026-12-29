# Datakrator – znamka / brand

**Datakrator** = *data* + grško *krátor* (vladar), po zgledu *Pantokrator* (vladar vsega): **vladar podatkov**.
Piše se z **k** (Datakrator, ne Datacrator) – angleško branje »data crate« se s tem izogne in ime ostane unikatno.

## Znak / The mark

Žezlo, narisano s svetlečimi črtami: njegova glava je sklad podatkovnih diskov, na vrhu smaragd, po držalu teče
vezje. Po predlogi `reference/template.png` (29. 12. 2026).
*A sceptre drawn in glowing lines: its head a stack of database disks, an emerald on top, a circuit along its rod.*

| Datoteka / File | Za / For |
|---|---|
| `datakrator-icon.svg` | glavna risba (256 px in več, s sijem) / the master drawing (256 px and up, with the glow) |
| `datakrator-icon-medium.svg` | 40 – 128 px: debelejše črte, dve črti diskov / thicker lines, two disk lines |
| `datakrator-icon-small.svg`, `favicon.svg` | 16 – 32 px: nekaj debelih potez, svetlejša vijolična / a few thick strokes, a lighter purple |
| `datakrator-mark.svg` | samo žezlo, prosojno ozadje (splet, tisk) / the sceptre alone, transparent |
| `png/datakrator-<size>.png` | 16, 20, 24, 32, 40, 48, 64, 128, 256, 512, 1024 – vsaka iz svoje risbe / each from its drawing |
| `datakrator.ico` | Windows (16 – 256) |
| `datakrator.icns` | macOS (16@2x – 512@2x) |
| `png/datakrator-256.png` | Linux (AppImage, `.desktop`) |
| `datakrator-wordmark-dark.svg/.png` | logotip na temni podlagi, RULE YOUR DATA / on dark backgrounds |
| `datakrator-wordmark-light.svg/.png` | logotip na svetli podlagi / on light backgrounds |
| `datakrator-wordmark-*-sl.svg/.png` | isto s VLADAJTE SVOJIM PODATKOM / the same with the Slovenian line |
| `brand-board.png` | vse na enem listu / all of it on one sheet |
| `mockups/in-context.png` | znak v okolju: opravilna vrstica, Dock, zavihek, naslovna vrstica / the mark where it is seen |
| `datakrator/web/static/brand/` | v programu: `logo.svg` (glava), `icon.svg`, `splash.svg` (animiran uvodni zaslon), `wordmark-*.svg` (About) |
| `variants/` | prvi predlogi (krona, žezlo, jabolko …) za primerjavo / the first proposals, for comparison |

Vse nastane iz `tools/branding/make_brand.py` (ikone programa in `site/og.png` tudi; `mockups.py` riše `mockups/`) – spremembe barv ali oblike se naredijo tam, ne v datotekah.
*All of it is made by `tools/branding/make_brand.py` – change colours or shapes there, not in the files.*

Pisava / fonts: ime **Inter Display Bold**, slogan **Inter Medium** v razprtih velikih črkah (SIL Open Font
License); v SVG so črke pretvorjene v poti (datoteka ne potrebuje pisave). Na svetli podlagi žezlo nima sija.

## Barve / Colours

| Ime / Name | HEX | Za / For |
|---|---|---|
| Electric Purple | `#7C3AED` | črte žezla, rob ikone, sij / the lines, the edge of the icon, the glow |
| Emerald Green | `#10B981` | smaragd, lučke vezja / the emerald, the lights of the circuit |
| Dark Slate | `#0F172A` | podlaga, ime na svetli podlagi / the background, the name on light |
| Crisp White | `#FFFFFF` | ime na temni podlagi, fine črte / the name on dark, the fine lines |
| Slate 400 | `#94A3B8` | slogan na temni podlagi / the line on dark |
| Lavender 400 | `#A78BFA` | žezlo v 16 – 32 px (kontrast na temni ploščici) / the sceptre at 16 – 32 px |

## Slogani / Slogans

Glavni / main:

- **SL:** *Vladajte svojim podatkom.* (v logotipu / in the logo: VLADAJTE SVOJIM PODATKOM)
- **EN:** *Rule your data.* (v logotipu / in the logo: RULE YOUR DATA)

Drugi / others:

- *En vladar za vse vaše baze.* – *One ruler for all your databases.*
- *Vse baze. Ena krona.* – *Every database. One crown.*
- *Datakrator – vladar vaših podatkov.* – *Datakrator – the ruler of your data.*
- hudomušno / playful: *Datakrator Pantokrator.*

## Opisi / Descriptions

**Ena vrstica / one line** (npr. GitHub *About*, do 350 znakov):

- **SL:** Datakrator je delovna miza za baze podatkov – Firebird, MS SQL, MySQL/MariaDB, PostgreSQL, Oracle, SQLite,
  Access in ODBC v enem programu: urejanje, SQL, primerjava, prenos in varnostne kopije.
- **EN:** Datakrator is a database workbench – Firebird, MS SQL, MySQL/MariaDB, PostgreSQL, Oracle, SQLite, Access and
  ODBC in one program: browse, edit, query, compare, migrate and back up.

**Kratek opis / short description:**

> **SL:** Datakrator je delovna miza za vse vaše baze podatkov. Tabele in poizvedbe pokaže v mreži, ki dela kot
> filtri v Excelu, piše SQL z dopolnjevanjem in oblikovanjem, primerja strukturo in podatke dveh baz, prečrpa
> podatke iz ene vrste baze v drugo, uvaža iz Excela in CSV ter izvaža nazaj. Za Firebird ima še sledenje,
> revizijo in nadgradnjo starih datotek baz od Firebirda 1.5 naprej. Teče kot samostojen program na Windows,
> Linuxu in macOS, prenosno brez namestitve ali v brskalniku – in se posodablja sam.

> **EN:** Datakrator is a workbench for all your databases. It shows tables and queries in a grid that filters like
> Excel, writes SQL with completion and formatting, compares the structure and the data of two databases, pumps
> data from one kind of database into another, imports from Excel and CSV and exports back. For Firebird it adds
> trace, audit and the upgrade of old database files from Firebird 1.5 on. It runs as a program of its own on
> Windows, Linux and macOS, portable without installation, or in the browser – and it updates itself.

**Lastnosti / features** (za README ali spletno stran / for a README or a web page):

| SL | EN |
|---|---|
| Firebird / InterBase, MS SQL Server, MySQL / MariaDB, PostgreSQL, Oracle, SQLite, MS Access, dBase, ODBC, Excel | Firebird / InterBase, MS SQL Server, MySQL / MariaDB, PostgreSQL, Oracle, SQLite, MS Access, dBase, ODBC, Excel |
| mreža s filtri kot v Excelu, urejanje na mestu | a grid with Excel-like filters, editing in place |
| urejevalnik SQL z dopolnjevanjem in oblikovanjem | an SQL editor with completion and formatting |
| primerjava strukture in podatkov, prenos med vrstami baz | schema and data compare, data pump between kinds of databases |
| poizvedbe čez več baz hkrati | queries across several databases at once |
| uvoz iz Excela / CSV, izvoz v datoteke | import from Excel / CSV, export to files |
| varnostne kopije, obnova, iskanje po bazi in strukturi | backup, restore, search in the data and in the structure |
| Firebird: sledenje in revizija, nadgradnja datotek 1.5 – 5, komplet brez namestitve | Firebird: trace and audit, upgrade of files 1.5 – 5, a kit with nothing to install |
| samostojen program (Windows, Linux, macOS), prenosna različica, samodejne posodobitve | a program of its own (Windows, Linux, macOS), a portable version, automatic updates |
| navodila v slovenščini in angleščini | a user guide in Slovenian and English |

## Ime je še prosto? / Is the name free? (preverjeno / checked 29. 12. 2026)

| | |
|---|---|
| `datakrator.com` | **zasedena** – registrirana 21. 11. 2024 (Cloudflare), vsebine na spletu ni najti |
| `datakrator.app`, `datakrator.dev`, `datacrator.com` | proste (register: ni zapisa) |
| `datakrator.io`, `.org`, `.si` | ni preverjeno |
| PyPI `datakrator`, npm `datakrator` | prosto |
| GitHub `datakrator` | ni preverjeno |
| blagovna znamka (EUIPO / TMview) | iskanje na spletu ni našlo ničesar – preverite v TMview |
