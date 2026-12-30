# Datakrator – ročni preizkusi pred izdajo / manual tests before a release

GitHub Actions preizkusi vse, kar zna sam: teste, samopreizkus programov, namestitev, odstranitev, prenosni ZIP,
AppImage, okno Qt, nadgradnjo starih datotek Firebird kot uporabnik brez skrbniških pravic in datoteke izdaje
(`tools/ci/check_release_files.py`). Tu je tisto, kar potrebuje človeka in pravi računalnik.

*GitHub Actions tests what it can by itself (see above). Here is what needs a person and a real computer.*

## 1. Nadgradnja DB Workbench 1.59 → Datakrator 1.60 (Windows)

Enkrat, za izdajo 1.60 (prva z novim imenom). Na računalniku ali virtualnem stroju z Windows 10/11.

1. Namestite **DB Workbench 1.59** (`DBWorkbench-Setup-1.59.0.exe`) v privzeto mapo – enkrat »samo zame« in enkrat
   »za vse uporabnike« (preizkus ponovite za oba načina).
2. Zaženite ga in pripravite:
   * povezavo s **shranjenim geslom** (sistemska shramba – *keyring*) in eno brez,
   * delovno okolje z nekaj odprtimi zavihki,
   * v *Settings* temno temo in še eno spremenjeno nastavitev,
   * okno premaknite in mu spremenite velikost.
3. Zaprite ga. Zapišite si vsebino `%USERPROFILE%\.dbworkbench`.
4. Odprite novo različico s **Help ▸ Check for updates** (posodobitev iz programa, tiha) **ali** zaženite
   `Datakrator-Setup-1.60.0.exe`.

Preverite:

| | Pričakovano |
|---|---|
| Program se po tihi posodobitvi sam odpre | da – kot **Datakrator** (ime okna, ikona) |
| `DBWorkbench.exe` v mapi namestitve (`%LOCALAPPDATA%\Programs\DB Workbench` ali za vse uporabnike `C:\Program Files\DB Workbench`) | ni ga več; `Datakrator.exe` je v isti mapi |
| Meni Start, namizje | samo bližnjice **Datakrator**, nobene *DB Workbench* |
| *Nastavitve ▸ Aplikacije* | en vnos: **Datakrator 1.60.0**, izdajatelj Robert Kovač |
| `%USERPROFILE%\.datakrator` | je, z `MIGRATED.txt`; `connections.json` enak kot v `.dbworkbench` |
| `%USERPROFILE%\.dbworkbench` | je še, nespremenjen |
| Povezava s shranjenim geslom | se poveže brez vpisa gesla |
| Delovno okolje, tema, nastavitve | kot prej |
| *Help ▸ About* | logotip, »Author: Robert Kovač«, različica 1.60.0 |
| *Lastnosti* `Datakrator.exe` ▸ *Podrobnosti* | Robert Kovač, © 2026 Robert Kovač, 1.60.0 |

5. Zaženite Datakrator še enkrat: nič se ne kopira znova (`.datakrator` ostane, kot je).
6. Odstranite Datakrator: mapa namestitve in bližnjice gredo, `.datakrator` in `.dbworkbench` ostaneta.

## 2. Prenosni program (Windows)

1. Razpakirajte `Datakrator-1.60.0-portable.zip` na USB ključek.
2. Zaženite `Datakrator\Datakrator.exe`: podatki so v `Datakrator\data`, v `%USERPROFILE%` ne nastane nič.
3. Iz stare mape `DBWorkbench\data` (če ste uporabljali prenosno 1.59) skopirajte vsebino v `Datakrator\data`.

## 3. macOS

1. Odprite `Datakrator-1.60.0-macos-arm64.dmg`, povlecite **Datakrator** v *Applications*, zaženite.
2. Brez podpisa: *System Settings ▸ Privacy & Security ▸ Open Anyway*. S podpisom in notarizacijo: odpre se brez vprašanj.
3. Ikona v Docku, *Datakrator ▸ About*, povezava na datoteko `.fdb` (komplet Firebird).

## 4. Linux (AppImage) na namizju

1. `chmod +x Datakrator-1.60.0-x86_64.AppImage` in zagon na namizju (GNOME ali KDE).
2. Ikona v opravilni vrstici, okno Qt, posodobitev iz programa (*Help ▸ Check for updates*) zamenja datoteko.
3. Na starejši distribuciji (npr. Ubuntu 22.04 ali Debian 12): AppImage se zažene. Gradnja teče v vsebniku Ubuntu 22.04
   in `tools/ci/check_glibc.py` preveri, da noben del ne potrebuje glibc, novejšega od 2.35 (`GLIBC_MAX` v `build.yml`);
   RHEL 9 / Rocky 9 imajo glibc 2.34 – zanje bi bilo treba gradnjo prestaviti v starejši vsebnik.

## 5. Videz (vse)

* Uvodni zaslon se pokaže enkrat, tipka ga zapre; *Settings ▸ Show the start screen* ga izklopi.
* Gumb teme: svetla → temna → Datakrator; izbira v *Settings* ostane po ponovnem zagonu.
* Ikona v opravilni vrstici / Docku / zavihku brskalnika je ostra (16, 24, 32 px).
