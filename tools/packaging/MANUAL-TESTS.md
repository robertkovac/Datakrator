# Datakrator kot samostojen program – ročni preizkusi / manual tests

Avtomatski testi (`tests/desktop_window.py`, `tests/desktop_appmode.py`) tečejo na Linuxu s Qt pogonom pywebview in s
Chrome v načinu aplikacije. **WebView2 na Windows ni preizkušen samodejno** – ta seznam je za prvi zagon na Windows
(Windows 10 in 11, po možnosti tudi računalnik brez WebView2 in z dvema zaslonoma).

The automatic tests run on Linux with the Qt engine of pywebview and Chrome in app mode. **WebView2 on Windows is not
tested automatically** – this list is for the first run on Windows (10 and 11, if possible also a computer without
WebView2 and one with two screens).

Za vsako točko: ✅ deluje / ❌ ne deluje (+ kaj se zgodi, vrstice iz `%USERPROFILE%\.datakrator\logs\desktop.log`).

## 1. Namestitev / Installation
- [ ] `Datakrator-Setup-x.y.z.exe` – »samo zame« (brez skrbniških pravic) in »za vse uporabnike« / "only for me" and "for all users"
- [ ] Bližnjici v meniju Start: *Datakrator* in *Datakrator (način Edge)*; ikona na namizju (če izbrana) / shortcuts, desktop icon
- [ ] Računalnik brez WebView2: namestitveni program vpraša in ga namesti (z `MicrosoftEdgeWebview2Setup.exe`) / offers WebView2
- [ ] Posodobitev čez starejšo različico, ko program teče: program se zapre in po namestitvi spet odpre / update while running
- [ ] Odstranitev: mapa programa izgine, `%USERPROFILE%\.datakrator` ostane / uninstall keeps the user data
- [ ] SmartScreen / protivirusni program: kaj pokaže pri nepodpisanem `.exe` (zapiši) / what SmartScreen shows

## 2. Zagon in okno / Start and the window
- [ ] Ni okna konzole, ni naslovne vrstice; ikona programa v opravilni vrstici (ne Edge) / no console, own taskbar icon
- [ ] Drugi zagon (dvoklik na bližnjico): odprto okno pride v ospredje, novega primerka ni (Upravitelj opravil) / one copy
- [ ] Glavno okno se odpre tam, kjer je bilo, in enako veliko (tudi na drugem zaslonu; zaslon odklopljen → na glavnem) / position
- [ ] Zapri okno: `Datakrator.exe` ni več v Upravitelju opravil, `desktop.json` je izginil / the process ends

## 3. Bližnjice in vnos / Keys and input (WebView2 lahko prestreže tipke / may take keys)
- [ ] `Ctrl+Enter`, `F9`, `F5` (ne osveži strani!), `Ctrl+Alt+N`, `Ctrl+Alt+Shift+E`, `Ctrl+Shift+F`, `Ctrl+/`, `Ctrl+F` v SQL urejevalniku
- [ ] `Ctrl+P`, `Ctrl+R`, `Ctrl+Shift+I`, `F12`, `Ctrl+W`: nič »brskalniškega« (tiskanje, osvežitev, orodja) / nothing of a browser
- [ ] `Ctrl+C` / `Ctrl+V` / `Ctrl+X` v SQL urejevalniku, v poljih in v mreži; desni klik v vnosnem polju / clipboard
- [ ] Odložišče: *Copy as ▾*, kopiranje celic mreže v Excel in nazaj / clipboard API
- [ ] `Alt` + podčrtana črka odpre meni; `Alt+F4` zapre okno / menus by keyboard
- [ ] Šumniki (č, š, ž) v SQL in v filtrih; slovenska tipkovnica (AltGr) / Slovenian keyboard
- [ ] Povečava `Ctrl` + kolešček / `Ctrl+0` (ali je in ali je zaželena) / zoom

## 4. Okna zavihkov / Windows of tabs
- [ ] *Open in a new window*: okno programa (ne Edge), z naslovom »Query 1 – Povezava – Datakrator« / a window of the program
- [ ] Izvlečen zavihek (povleci navzdol) in spuščen na odprto okno s seznama / pulled out, dropped on a window
- [ ] **⇤**, kontekstni meni *Return to the main window*, *Window ▸ Other windows* (klik prinese okno naprej, tudi pomanjšano)
- [ ] Vlečenje zavihka iz ločenega okna v vrstico zavihkov glavnega okna (HTML5 povleci in spusti med okni) / drag between windows
- [ ] *Window ▸ Merge all windows into this one*
- [ ] Poizvedba z rezultati in tabela z nepotrjeno spremembo v novem oknu; uvoz med izvajanjem v novem oknu
- [ ] Zapri glavno okno z odprtima dvema oknoma zavihkov → ob naslednjem zagonu se obe odpreta tam, kjer sta bili
- [ ] Ločeno okno zapri samo (X) → ob naslednjem zagonu se ne odpre / closed by itself – not reopened

## 5. Datoteke in pogovorna okna / Files and dialogs
- [ ] *Browse…* (povezava Firebird, SQLite, CSV/Excel, izvoz v mapo): okno Windows, pravilna začetna mapa, filtri vrst datotek
- [ ] Izvoz »Save as…«: okno Windows *Shrani kot*, datoteka shranjena, obvestilo z *Open the folder* (Raziskovalec z označeno datoteko)
- [ ] Shrani čez datoteko, odprto v Excelu: zavrnjeno z opozorilom / not over a file open in Excel
- [ ] Izvoz na disk (mapa, datum v imenu, ZIP), *Open the file* odpre Excel
- [ ] SQL urejevalnik: *Open…* / *Save as…* datoteke `.sql`

## 6. Podatki in nastavitve / Data and settings
- [ ] Nastavitve izvoza, nedavne mape, jezik navodil, tema (svetla/temna) ostanejo po ponovnem zagonu / kept after restart
- [ ] Delovni prostor (odprti zavihki) se obnovi
- [ ] Vrata zasedena (drug program na vratih iz `desktop-port`): program se vseeno odpre (nastavitve strani se začnejo na novo – pričakovano)

## 7. Navodila in povezave / Guide and links
- [ ] `F1` na začetni strani odpre »Samostojen program«; *Open in its own window* odpre navodila v oknu programa
- [ ] Povezava na zunanjo spletno stran (npr. v navodilih) se odpre v privzetem brskalniku

## 8. Način Edge / Edge mode (`--shell appmode` ali brez WebView2)
- [ ] Okno Edge brez orodnih vrstic, lasten profil (ni prijavljen v Microsoftov račun uporabnika)
- [ ] Nova okna zavihkov se odprejo kot okna brez orodnih vrstic (popup)
- [ ] Zapri okno → `Datakrator.exe` se ustavi v ~20 s
- [ ] Drugi zagon, ko že teče: nič novega se ne odpre, okno Edge pride v ospredje (tudi pomanjšano) / a second start raises the Edge window

## 9. Gonilniki / Drivers
- [ ] Firebird z `fbclient.dll` (pot v nastavitvah povezave), PostgreSQL, MySQL, MS SQL (ODBC Driver 18), Oracle (thin), SQLite, CSV/Excel
- [ ] Brez `fbclient.dll`: jasno sporočilo, kaj manjka / a clear message
- [ ] *Help ▸ About*: pravilne poti (podatki, dnevnik), ✓/✗ za fbclient, ODBC za SQL Server in Access, WebView2; povezave *Download…* se odprejo v brskalniku; *Copy the report*

## 10. Zmogljivost / Performance
- [ ] Čas od dvoklika do okna (hladen in topel zagon) / start time
- [ ] Velikost nameščene mape in namestitvenega programa / size
- [ ] Rezultat s 100 000 vrsticami, drsenje po mreži / a large result

## 11. Posodobitve / Updates (v1.57)
- [ ] Z izdajo novejše različice na GitHubu: *Help ▸ Check for updates…* pokaže novosti; *Download and install* → program se zapre, namestitveni program teče tiho, program se znova odpre z novo različico, povezave in delovni prostor ostanejo
- [ ] Brez interneta: razumljivo sporočilo / a clear message without the internet
- [ ] Samodejno ob zagonu (enkrat na dan), *Skip this version*

## 12. Prenosna različica / Portable (v1.57)
- [ ] ZIP razpakiran na ključek USB: zagon, mapa `data` nastane poleg programa, v `%USERPROFILE%\.datakrator` se nič ne spremeni
- [ ] Isti ključek na drugem računalniku: povezave in delovni prostor so tam
- [ ] ZIP razpakiran v *Program Files* (brez pravic pisanja): sporočilo, program se ne zažene

## 13. Podpis / Signature (v1.57, s potrdilom)
- [ ] *Lastnosti ▸ Digitalni podpisi* pri `Datakrator.exe` in namestitvenem programu; SmartScreen pokaže izdajatelja

## 14. Firebird komplet / The Firebird kit (v1.58)
- [ ] Namestitev *Celotna*: mapa `firebird` poleg programa; *Samo program*: je ni / full vs. compact
- [ ] Brez nameščenega Firebirda: povezava na strežnik Firebird 3, 4 in 5 / connect to servers 3, 4, 5
- [ ] Brez strežnika (Embedded): datoteka Firebirda 3, 4 in 5 se odpre; različica povezave pokaže ODS
- [ ] Datoteka, ki je ne odpre nihče (npr. Firebird 2.5): razlaga z besedami / the explanation in words
- [ ] Posodobitev z izbrano komponento *Samo program*: mapa `firebird` izgine / an update without the component

## 15. Linux in macOS (v1.58)
- [ ] AppImage na Ubuntu 22.04 / 24.04, Fedora: zagon (okno Chrome/Chromium/Edge), drugi zagon prinese okno naprej
- [ ] `.dmg` na macOS (Apple Silicon): povleci v Applications, zagon (desni klik ▸ Open, če ni podpisan)

## 16. Nadgradnja datotek / Upgrade of files (v1.59)
- [ ] Windows s kompletom: datoteka Firebirda 2.5 (in 3) → *Tools ▸ Upgrade…* → nova datoteka ODS 13.1 se odpre
- [ ] Namig pod potjo v dialogu povezave (Embedded in prek strežnika)

## 17. AppImage (v1.59)
- [ ] Okno Qt na Ubuntu 24.04 (Wayland in X11), Fedora; v dnevniku zapis o peskovniku
- [ ] *Check for updates* z novejšo izdajo: AppImage se zamenja (isto ime) in znova zažene
