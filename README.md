# Datakrator

*Vladajte svojim podatkom. – Rule your data.*

Avtor: **Robert Kovač** · © 2026 Robert Kovač

Orodje za delo z bazami podatkov v slogu **MySQL Workbench** / **Upscene Database Workbench** – na voljo kot
**spletna aplikacija v brskalniku** (novo) in kot namizna aplikacija (PySide6). Obe uporabljata iste gonilnike.
Spletni vmesnik je od različice 1.3 v **angleščini** (namizna aplikacija je še v slovenščini).

## Objava: izdaja in predstavitvena stran

* **Izdaja:** različica v `datakrator/__init__.py` (npr. `1.60.0`), razdelek »**Novo v 1.60 …**« v tem README, nato
  `git tag v1.60.0 && git push origin v1.60.0`. GitHub Actions zgradi vse, preizkusi in objavi na *Releases*
  (Windows in Linux takoj, macOS `.dmg`, ko je na vrsti). Programi jo najdejo s *Help ▸ Check for updates*.
* **Predstavitvena stran in navodila:** enkrat *Settings ▸ Pages ▸ Build and deployment ▸ Source: GitHub Actions*;
  nato jo objavi vsak push na `main`, ki spremeni `site/`, navodila ali znak (`.github/workflows/pages.yml`) –
  `https://<lastnik>.github.io/<repozitorij>/`.

## Spletna aplikacija (brskalnik)

```bash
pip install firebird-driver pyodbc pymysql psycopg2-binary oracledb   # le gonilnike, ki jih potrebujete
python -m datakrator.web          # ali run-web.bat / run-web.sh – odpre se brskalnik na http://localhost:8765
```

Strežnik uporablja samo standardno knjižnico Pythona (brez Flaska, Node.js ali prevajanja). Brskalnik se povezuje na
lokalni strežnik, ta pa na baze. Privzeto posluša le na `127.0.0.1`; vsak API klic potrebuje žeton, ki se ustvari ob zagonu,
zato drugih spletnih strani ne more uporabljati. `--host 0.0.0.0` ga odpre v omrežje (le v zaupanja vrednem omrežju),
`--port` spremeni vrata, `--no-browser` ne odpre brskalnika.

**Pregled podatkov kot v Excelu** – enak za tabele, poglede, rezultate procedur in lastne SQL poizvedbe:
* glava s črkami stolpcev (A, B, C …) in številkami vrstic, vrstica za formule (ƒx) z oznako celice (npr. `C5`)
* **▾ v glavi stolpca** = Excelov samodejni filter: razvrščanje naraščajoče/padajoče (Shift = dodatni ključ),
  filter po pogoju (je enako, vsebuje, se začne z, >, <, med, je prazno …) in seznam vrednosti s potrditvenimi polji,
  iskanjem in štetjem; seznam upošteva filtre drugih stolpcev
* hitro iskanje po vseh stolpcih, izbor celic z miško/tipkovnico, **vsota, povprečje, število, min, max** izbora v vrstici stanja,
  Ctrl+C kopira v Excel, izvoz v CSV (podpičje, decimalna vejica), skrivanje stolpcev, spreminjanje širine, samodejna širina
* tisoč vrstic hitro – navidezno drsenje; ko je na strežniku več vrstic, »Naloži več« / »Naloži vse«

**Izračunani stolpci (ƒx Nov stolpec)** – samo za prikaz, baza se ne spremeni:
* formule kot v Excelovih tabelah: `[@Cena]` je vrednost v isti vrstici, `[Cena]` v SUM/AVERAGE/COUNTIF … cel stolpec;
  delujejo tudi črke stolpcev (`=C*D`); ločilo `;` in decimalna vejica (`=[@Cena]*1,22`) ali `,` in pika
* **predogled v živo** med tipkanjem (rezultat za prve vrstice + uporabljeni stolpci), sporočila o napakah, dopolnjevanje imen
  stolpcev (`[`) in funkcij, namig s parametri trenutne funkcije, brskalnik funkcij z opisi, izbira oblike (število, %, €, datum)
  in mesta vstavljanja
* 80 funkcij: IF, IFS, IFERROR, AND/OR/NOT, SWITCH, ROUND…, SUM, AVERAGE, MIN, MAX, MEDIAN, COUNT, COUNTIF, SUMIF,
  AVERAGEIF, RANK, LEFT/RIGHT/MID, LEN, UPPER/LOWER/PROPER, TRIM, CONCAT, TEXTJOIN, SUBSTITUTE, FIND/SEARCH, TEXT, VALUE,
  TODAY, NOW, DATE, YEAR/MONTH/DAY, WEEKDAY, WEEKNUM, EDATE, EOMONTH, DATEDIF, DAYS …
* napake kot v Excelu (`#DIV/0!`, `#VALUE!`, `#NAME?` …), stolpci se lahko sklicujejo drug na drugega (zaznava krožnih sklicev)
* stolpci se za tabele in poglede (in za enake poizvedbe) shranijo v brskalniku in se ob naslednjem odpiranju obnovijo


**Novo v 1.3**
* celoten spletni vmesnik v angleščini; bolj zgoščene vrstice v mreži in navigatorju; barvne ikone za vrste objektov;
  Firebird prikazuje tudi **domene** (Domains), ki jih lahko izberete tudi kot tip stolpca
* filter po vrednostih (▾) se uveljavi **že med izbiranjem**; »Cancel« vrne prejšnje stanje, »OK« ga potrdi
* ena orodna vrstica nad mrežo (izbirnik tabele, ⏮ ⏭, ✚ Row, ✖ Delete, ∅ NULL, ✔ Commit, ↺ Rollback, SQL, razvrščanje,
  filtri, ƒx, Find column, iskanje, Detail); ↻ osveži (F5), WHERE, število vrstic in Σ Count so v manjši vrstici pod mrežo
* **izbirnik tabele** (ime tabele levo v orodni vrstici): iskanje in preklop na katerokoli drugo tabelo ali pogled v istem zavihku
* struktura v zavihkih **Columns / Indexes / Foreign keys / Triggers / References / DDL (changes)**, s števcem sprememb
* stolpci: **tip** (izbira iz vseh tipov baze in domen) ločeno od **dolžine/natančnosti** in **Scale**, **Identity**,
  **vrstni red** z ▲ ▼ (Firebird `ALTER COLUMN … POSITION`, MySQL `MODIFY … AFTER`; ostale baze tega ne omogočajo brez
  ponovne izdelave tabele – DDL zavihek to pove)
* obstoječe **indekse, tuje ključe in prožilce lahko spreminjate** (sprememba = DROP + CREATE v isti skripti)
* zavihek **DDL (changes)** sproti kaže samo stavke, potrebne za neshranjene spremembe (z ustreznimi ločili:
  Firebird `SET TERM`, MySQL `DELIMITER`, Oracle `/`, MS SQL `GO`)

**Novo v 1.60 – Datakrator: novo ime, ikona, tema, uvodni zaslon, predstavitvena stran**
* Program se zdaj imenuje **Datakrator** (prej DB Workbench), z novim znakom – žezlom, katerega glava je sklad
  podatkovnih diskov – povsod: okna, zavihek brskalnika (favicon), glava programa, začetni zavihek, navodila,
  `Datakrator.exe`, namestitveni program (`Datakrator-Setup-….exe`), prenosni ZIP, AppImage, `Datakrator.app` in .dmg
  (ikona `.icns` iz `branding/`, vsaka velikost iz svoje risbe)
* **Help ▸ About Datakrator**: logotip in avtor programa – **Robert Kovač** (tudi v *Copy the report*, v okni Qt,
  v podatkih `.exe` – *Lastnosti ▸ Podrobnosti* – in v namestitvenem programu kot izdajatelj)
* **Prehod z DB Workbencha**: isti AppId namestitvenega programa – posodobitev iz programa pobriše `DBWorkbench.exe` in
  stare bližnjice, naredi nove in program po tihi posodobitvi znova odpre;
  datoteka `.iss` je zdaj v UTF-8 z BOM (pravilni šumniki)
* **Mape in datoteke se imenujejo `datakrator`**: mapa projekta, Pythonov paket (`python -m datakrator.web`,
  `.desktop`, `.window`), `tools/packaging/datakrator-desktop.spec`, `datakrator.iss`, `datakrator_desktop.py`;
  mapa podatkov je `~/.datakrator` – ob prvem zagonu se vanjo **skopira** `~/.dbworkbench` (brez dnevnikov in
  predpomnilnikov; stara mapa ostane za starejšo različico), gesla iz sistemske shrambe pod starim imenom se ob prvi
  uporabi prepišejo pod novo, nastavitve okna Qt in namiznega vmesnika (QSettings, shramba spletnega pogleda) prav tako
* **Tema Datakrator** (temna v barvah znaka: Dark Slate, Electric Purple, Emerald Green): gumb desno zgoraj menja
  svetla → temna → Datakrator; trajno v *Settings ▸ General ▸ Theme*; tema velja od prvega izrisa (`js/boot.js`)
* **Uvodni zaslon**: žezlo se nariše in zasveti, pojavita se ime in slogan (~2 s, program se medtem nalaga); tipka ali
  klik ga zapre takoj; enkrat na zagon, samo v glavnem oknu; izklop v *Settings ▸ Show the start screen*;
  pri »reduce motion« brez animacije
* **Predstavitvena stran** za GitHub Pages: `site/` (angleško in slovensko, `tools/site/build_site.py`), objavi jo
  `.github/workflows/pages.yml` skupaj z navodili (`/docs`) in znakom (`/brand`); povezave na Releases vodijo v
  repozitorij, iz katerega je objavljena
* **Znak v okolju**: `branding/mockups/in-context.png` (opravilna vrstica, Dock, zavihek brskalnika, naslovna vrstica
  okna) – `tools/branding/mockups.py`
* Navodila (F1): *Pregled ▸ Videz: teme in uvodni zaslon*, *Samostojen program ▸ Od DB Workbencha do Datakratorja*
* **Firebird brez skrbniških pravic**: komplet programa in orodja za nadgradnjo uporabijo svojo mapo zaklepov
  (`%LOCALAPPDATA%\Datakrator\firebird-lock`), ko v privzeto (`C:\ProgramData\firebird`, `/tmp/firebird`) ne morejo
  pisati – npr. ko jo je naredila storitev Firebird; GitHub Actions to preizkusi kot uporabnik brez skrbniških pravic,
  s programom v *Program Files*
* **GitHub Actions**: izdaja ne čaka več na macOS (njegov `.dmg` se doda izdaji, ko je gradnja končana, in v
  `SHA256SUMS.txt`); pred objavo `tools/ci/check_release_files.py` preveri imena, vrste in vsebino datotek; besedilo
  izdaje je razdelek »Novo v …« iz README (`tools/ci/release_notes.py`); `macos-15` namesto umaknjenega `macos-14`;
  dejanja na Node.js 24; testi tečejo tudi kot navaden uporabnik (strežniki Firebird pod svojimi uporabniki)
* **AppImage** se gradi na strežniku `ubuntu-24.04` v vsebniku Ubuntu 22.04 (glibc 2.35 – teče tudi na starejših
  distribucijah); `tools/ci/check_glibc.py` po gradnji preveri program in vsebino AppImage
* **Predstavitvena stran**: gumb »Prenos za Windows / Linux / macOS« po sistemu obiskovalca, pri vsakem sistemu gumbi za
  njegove datoteke (neposredne povezave na datoteke zadnje izdaje – skripta jih vzame z GitHuba; `.dmg`, ki ga še ni,
  je zatemnjen); po vsaki izdaji se stran sama objavi znova
* Ročni preizkusi pred izdajo: `MANUAL-TESTS.md` (nadgradnja DB Workbench 1.59 → Datakrator 1.60 na Windows …)
* Preizkusi: `tests/test_datakrator.py`, `tests/test_release_files.py`, `tests/ui_browser_v160.py`

**Novo v 1.59 – nadgradnja datotek Firebird, Firebird 2.5, okno Qt in samoposodobitev AppImage, zadeve ob napakah**
* **namig v dialogu povezave**: že med vnosom poti do datoteke Firebird pod njo piše, kateri Firebird jo je naredil
  (ODS), ali jo brez strežnika odpre komplet / Firebird tega računalnika, prek strežnika pa, kateri strežnik
  potrebuje; gumb *Upgrade to ODS 13.1…*
* **Tools ▸ Upgrade a Firebird database file…**: nova datoteka za najnovejši Firebird – gbak -b s Firebirdom, ki
  odpre staro, gbak -c z najnovejšim, oboje brez strežnika; načrt pred začetkom, napredek, dnevnik (geslo kot ***),
  Cancel, napake z besedami, stara datoteka ostane; preizkušeno 2.5 → 5 in 3 → 5 s podatki
* **Firebird 2.5 v kompletu** za Windows (`firebird/fb25`: fbembed + gbak iz uradnih ZIP-ov) – za nadgradnjo datotek
  Firebird 1.5 – 2.5 (ODS 10, 11); kompletu je dodan tudi gbak Firebirda 5; ODS 11 se bere s pravo podrazličico
* **Linux: AppImage s svojim oknom Qt WebEngine** (gradnja odreže neuporabljene dele Qt – 105 knjižnic, QML);
  brez peskovnika Chromium samo, kjer ga Ubuntu prepove (zapisano v dnevnik)
* **AppImage se posodobi sam**: nov AppImage se prenese poleg starega, preveri (SHA-256), postavi na njegovo mesto
  pod istim imenom in zažene (`--wait-pid`)
* **zadeve ob napakah na GitHubu**: opravilo *report* ob neuspehu odpre zadevo »Build failed: <veja>« s koncem
  dnevnikov (ali doda komentar), ob kasnejšem uspehu jo zapre (`tools/ci/report_failure.py`)
* CI: na Windows samopreizkus nadgradi pravi datoteki Firebirda 2.5 in 3; na Linuxu preizkus okna Qt in
  samoposodobitve AppImage; Firebird 2.5 tudi v opravilu *tests*

**Novo v 1.58 – Linux in macOS, Dependabot, Firebird komplet, testi s pravimi strežniki na GitHubu**
* **Firebird in ODS** (preizkušeno s strežniki in jedri Firebird 3, 4, 5): datoteko odpre *jedro*, ne fbclient –
  prek strežnika gre vsak odjemalec od 3 naprej na vsak strežnik od 3 naprej; brez strežnika (embedded) sam
  fbclient Firebirda 5 datotek Firebirda 3 (ODS 12) ne odpre. Napaka »unsupported on-disk structure« je zdaj
  razložena z besedami (kdo je odpiral, kdo je naredil datoteko, kaj storiti); različica povezave pokaže ODS
* **Firebird komplet** za Windows (komponenta namestitvenega programa, tudi v prenosnem ZIP-u): fbclient Firebirda 5
  z jedroma Firebird 5 in 3 (`Providers = Remote, Engine13, Engine12, Loopback`) – odpre datoteke Firebird 3, 4 in 5
  tudi brez strežnika; `tools/packaging/make_fbkit.py` iz uradnih ZIP-ov; *Help ▸ About* ga pokaže; prazno polje
  Client library = komplet, `system` = nameščeni
* **popravek**: naslov strežnika Firebird ima zdaj vedno vrata (`strežnik/3050:…`) – prej je pri 3050 odjemalec vzel
  vrata iz svojega `firebird.conf` in se lahko povezal na napačen strežnik
* **`.github/workflows/build.yml`** (nadomesti `build-windows.yml`): pet opravil – *tests* (ves pytest na Linuxu s
  PostgreSQL, MariaDB, Firebird 3/4/5), *windows* (komplet, samopreizkus s datoteko Firebirda 3, namestitev s
  kompletom in brez), *linux* (**AppImage** + tar.gz, Ubuntu 22.04), *macos* (**.dmg**, podpis in overitev s
  skrivnostmi), *release*; posodobitve izberejo datoteko svojega sistema
* **`.github/dependabot.yml`**: tedenski pull requesti za akcije GitHub in točne različice paketov gradnje
  (`requirements-desktop.txt` ima zdaj `==`)

**Novo v 1.57 – gradnja na GitHub Actions, podpisovanje, posodobitve, O programu, prenosna različica**
* **`.github/workflows/build-windows.yml`**: ob vsaki oznaki `v*` (ali ročno) na Windows računalniku GitHuba zgradi
  `Datakrator.exe`, ga preizkusi (`--selftest`: strežnik, strani, vsi gonilniki – brez okna), zgradi namestitveni
  program (Inno Setup; če ga ni, ga namesti Chocolatey), ga tiho namesti, preizkusi in odstrani, naredi prenosni ZIP
  in ga preizkusi, izračuna `SHA256SUMS.txt` ter za oznako naredi **Release** z vsemi datotekami
* **podpisovanje**: s skrivnostma `WINDOWS_CERT_PFX` (Base64) in `WINDOWS_CERT_PASSWORD` potek podpiše program in
  namestitveni program (`tools/packaging/sign.ps1`, signtool SHA-256 s časovnim žigom); ročno z `DBW_SIGN_PFX`
* **Help ▸ Check for updates…**: najnovejša izdaja na GitHubu (repozitorij zapiše gradnja, ali Settings ▸ General ▸
  Updates), novosti, **Download and install** v enem kliku (preverjeno s SHA-256, tiha namestitev, program se zapre
  in znova zažene); samodejno preverjanje enkrat na dan ob zagonu, *Skip this version*
* **Help ▸ About** na novo: različica, vrsta programa in okna, **pot do podatkov in dnevnika**, seznam gonilnikov
  (moduli Pythona; fbclient, ODBC za SQL Server in Access, WebView2) – manjkajoči s povezavo za prenos;
  *Copy the report*
* **prenosna različica** `Datakrator-…-portable.zip`: datoteka `portable.txt` poleg programa → podatki v mapi `data`
  poleg njega (tudi dnevniki in profil okna), gesla ne v sefu sistema; `--portable` / `DBW_HOME` iz izvorne kode
* **način Edge**: ponoven zagon prinese okno Edge v ospredje tudi na Windows (drugi zagon najde okno in ga obnovi)

**Novo v 1.56 – samostojen program: spletna različica v oknu sistema, strežnik skrit**
* **`python -m datakrator.desktop`** (`run-desktop.sh` / `.bat`, po namestitvi `Datakrator.exe`): spletna različica v
  oknu operacijskega sistema (pywebview – WebView2 na Windows, WebKit na macOS / Linuxu), brez brskalnika, naslovne
  vrstice in konzole; strežnik teče skrit v programu (127.0.0.1, žeton) in se ustavi z zaprtjem okna
* **En sam primerek**: ponoven zagon prinese odprto okno v ospredje
* **Okna zavihkov so okna programa** (nova okna, ⇤, *Other windows*, *Merge all windows*, sporočila med okni gredo prek
  programa); glavno okno in okna zavihkov se ob naslednjem zagonu odprejo tam, kjer so bila
* **Pogovorna okna sistema** za *Browse…* in shranjevanje prenosov (izvoz, SQL); čez datoteko, odprto v drugem programu, ne shrani
* **Nastavitve strani ostanejo** (trajni profil v `~/.datakrator/webview`, vedno ista vrata); navodila v oknu programa
* **Rezervni način Edge / Chrome** (`--shell appmode` ali samodejno brez WebView2): okno brez orodnih vrstic z lastnim profilom
* **Pakiranje**: `tools/packaging` – PyInstaller (`datakrator-desktop.spec`, brez Qt), Inno Setup (`datakrator.iss`:
  za vse ali samo zame, preverjanje in namestitev WebView2), `build-windows.bat`, `build-linux.sh`, ročni preizkusi
  `MANUAL-TESTS.md`; nova stran navodil *Samostojen program*
* Dnevnik programa brez konzole: `~/.datakrator/logs/desktop.log`

**Novo v 1.55 – preverjanje stolpcev pri dodajanju, stiskanje, število nedavnih map**
* **CSV – dodaj na konec**: kartica pokaže stolpce obstoječe datoteke; če ima izvoz druge stolpce, vprašanje
  *Append anyway* / *Cancel*, preden se karkoli zapiše
* **Stiskanje pri izvozu na disk**: *Compress ▸ ZIP archive (.zip)* ali *gzip (.gz)* (npr. `kupci.csv.zip`); deluje tudi s
  hitrim izvozom in z datumom v imenu
* **File ▸ Settings ▸ General ▸ Export**: koliko nedavnih map si program zapomni (privzeto 5, 0 = nobene)

**Novo v 1.54 – hitri izvoz, datum v imenu, dodajanje v CSV, nedavne mape, odpiranje izvožene datoteke**
* **Hitri izvoz – Ctrl+Alt+Shift+E** (mreža; SQL urejevalnik za svoje rezultate; kontekstni meni mreže): zadnja oblika
  in možnosti, v zadnjo mapo, brez okna – okno se pokaže le, ko je treba kaj odločiti
* **Datum in čas v imenu** (`kupci_2026-12-26_1725.csv`): prejšnje datoteke ostanejo; v isti minuti se dodajo sekunde
* **CSV – dodaj na konec obstoječe datoteke**: brez imen stolpcev in brez drugega BOM, v koncu vrstic datoteke
* **Nedavne mape** (zadnjih 5): gumbi pod mapo in seznam v izbirniku mape
* **Obvestilo po izvozu na disk**: *Open the folder* / *Open the file*
* Popravek: Escape zapre okno tudi, če se je med njegovim odprtjem pokazalo obvestilo

**Novo v 1.53 – izvoz v datoteko na disku, obvestilo ob zaprtju datoteke**
* **Izvoz ▸ Save to ▸ A file on disk**: datoteka se shrani neposredno v izbrano mapo (tudi v spletni različici, ne kot
  prenos brskalnika); obstoječa datoteka se zamenja šele po vprašanju, odprta v Excelu / LibreOfficu se ne zapiše
  (opozorilo že prej, vrstica izgine sama); okno si zapomni izbiro in mapo; zapis cel ali nič (začasna datoteka)
* **Kratko obvestilo**, ko vrstica o odprti datoteki izgine sama (mreža, uvoz / Data pump, izvoz v zvezek ali na disk):
  npr. »cene.csv is closed – changes made here can be written now«

**Novo v 1.52 – gumb ⇤, opozorila, ki izginejo sama, shranjevanje čez odprto datoteko**
* **⇤ na zavihku** v oknu posameznega zavihka: en klik ga vrne v glavno okno (z vsem stanjem)
* **Opozorila o odprti datoteki izginejo sama**: v mreži tabele CSV / Excel, pri uvozu in Data pumpu ter pri izvozu
  v zvezek se ponovno preverjajo vsake 3 s, dokler so prikazana – ko datoteko zapreš v Excelu / LibreOfficu, vrstica
  v nekaj sekundah izgine (*Check again* ni več potreben)
* **Okno programa – shranjevanje datoteke**: ko izbrana datoteka (npr. izvoz CSV) že obstaja in je odprta v drugem
  programu, vprašanje *Try again* / *Another name…* / *Cancel* – čeznjo se ne shrani

**Novo v 1.51 – premik v odprto okno, združi vsa okna, naslovi oken, vrste datotek pri uvozu, opozorilo pri izvozu**
* **Zavihek v okno, ki je že odprto**: kontekstni meni ▸ *Move to the window: …* ali zavihek izvlečeš iz vrstice in
  ga spustiš na eno od odprtih oken s seznama (*Release to move it to …*)
* **Window ▸ Merge all windows into this one**: vsa okna posameznih zavihkov vrnejo zavihke (vsakega na svoje mesto)
  in se zaprejo
* **Naslov okna** posameznega zavihka (tudi v opravilni vrstici): zavihek in povezava, npr. *Query 1 – Demo SQLite*
* **Uvoz**: kartici vira in cilja povesta *CSV file*, *Excel workbook*, *Calc workbook*, *CSV files* namesto »sqlite«
* **Izvoz v obstoječi zvezek**: ko je zvezek odprt v Excelu / LibreOfficu, vrstica to pove takoj, izvoz pa vanj ne
  piše (*Check again*)

**Novo v 1.50 – podrejene tabele in vlečenje med okni, seznam oken, položaj oken, opozorilo pri uvozu**
* **Tabela s podrejeno (detail) tabelo** se premakne v novo okno skupaj z njo: povezano z isto vrstico nadrejene
  tabele, z vrsticami in nepotrjenimi spremembami (*Commit* tam)
* **Nazaj na svoje mesto**: zavihek, ki se vrne v glavno okno, pride na mesto, ki ga je imel v vrstici zavihkov
* **Povleci zavihek nazaj**: iz okna posameznega zavihka ga povlečeš v vrstico zavihkov glavnega okna (črta pokaže,
  kam pride) – vrne se z vsem stanjem, drugo okno se zapre
* **Window ▸ Other windows**: seznam odprtih oken posameznih zavihkov (in *The main window*); klik prinese okno v ospredje
* **Okno programa**: okna, ki se odprejo ob naslednjem zagonu, so spet tam, kjer so bila, in enako velika (če je zaslon
  še priključen)
* **Uvoz in Data pump v CSV / Excel**: *Order & checks* opozori, ko je datoteka ciljne tabele odprta v drugem
  programu, in ne začne, dokler je tam ne zapreš (*Check again*)

**Novo v 1.49 – mreže in nepotrjene spremembe v novem oknu, izvlečeni zavihki, okna ob naslednjem zagonu, opozorilo v SQL**
* **Pogled mreže gre z rezultati**: pri premiku poizvedbe v novo okno ostanejo razvrščanje, filtri, iskanje, izračunani
  stolpci, širine in skriti stolpci (tudi nepotrjeni popravki v rezultatih)
* **Tabela z nepotrjenimi spremembami se premakne**: z naloženimi vrsticami, istim kurzorjem strežnika, pogledom in
  spremembami – *Commit* v novem oknu jih zapiše; prvo okno jo spusti brez vprašanja
* **Izvleci zavihek**: zavihek povlečeš iz vrstice zavihkov navzdol (ali iz okna) in spustiš – odpre se v novem oknu
* **Okna ob naslednjem zagonu**: okna posameznih zavihkov, odprta ob zaprtju programa, se ob naslednjem zagonu spet
  odprejo z zavihki (v brskalniku, ki tega ne dovoli, z gumbom v vrstici spodaj); okno, zaprto posebej, se ne; F5 v
  takem oknu ohrani zavihke
* **SQL urejevalnik – opozorilo pred spremembo datoteke**: `INSERT`/`UPDATE`/`DELETE`/`CREATE` … na povezavi CSV / Excel
  najprej preveri, ali je datoteka tabele odprta v drugem programu (*Run anyway* / *Cancel*)

**Novo v 1.48 – celotno stanje zavihka v novem oknu, vrnitev v glavno okno, primerjava shranjenih sej, opozorilo pred urejanjem**
* **Celotno stanje gre v novo okno**: orodje na istem koraku z vsemi izbirami, **tudi med izvajanjem** (uvoz ali Data
  pump teče naprej, napredek in poročilo prideta v novo okno); poizvedba **z rezultati** (doslej naložene vrstice in
  sporočila; *Load all* prebere preostanek iz istega kurzorja strežnika); trace, ki teče ali je ustavljen
* **Return to the main window**: kontekstni meni zavihka ali *Window ▸ Return this tab to the main window* v novem
  oknu vrne zavihek (z vsem stanjem) v prvo okno; novo okno se zapre
* **Trace – primerjava dveh shranjenih sej brez traca**: *⇄ Compare saved sessions…* na prvem koraku (ali *Baselines ▾*)
  primerja dve izhodišči ali izhodišče in datoteko `.log`, razvrščanje, *Save CSV…*
* **CSV / Excel – opozorilo že pred urejanjem**: ko je datoteka odprta v Excelu / LibreOfficu (ali jo je spremenil
  drug program), vrstica nad mrežo to pove takoj (*Check again* / *Reload*), ne šele ob Commit
* F1 na mreži tabele datoteke odpre poglavje *Datoteke kot baze*

**Novo v 1.47 – zavihek v novem oknu, izhodišča trace, zamenjava lista, indeksi in tuji ključi pri uvozu, zaščita datotek**
* **Zavihek v novem oknu**: kontekstni meni zavihka ▸ *Open in a new window* (tudi *Window ▸ Open this tab in a new
  window*) premakne zavihek v lastno okno – v brskalniku nov zavihek brskalnika, v lastnem oknu programa novo okno
  programa (npr. za drugi zaslon). Pokaže samo ta zavihek (navigator po želji prek *Window ▸ Show the navigator*),
  poizvedba gre s svojim SQL, načrtom in parametri, tabela s filtrom, objekt s kodo; **Firebird trace, ki teče, se
  nadaljuje v novem oknu** (z že prejetimi dogodki, prvo okno ga spusti brez ustavitve). Zapiranje zadnjega zavihka
  zapre okno; takšno okno ne spreminja shranjenega delovnega okolja. Ne premakne se: tabela z nepotrjenimi
  spremembami, orodje med izvajanjem (sporočilo pove zakaj); rezultati poizvedbe se ne prenesejo
* **Trace – poimenovana izhodišča**: *Baselines ▾* shrani seznam pod imenom (`~/.datakrator/trace-baselines`),
  en klik primerja z njim (in ga uporabi kot izhodišče opozoril), brisanje v istem meniju
* **Izvoz v obstoječi zvezek**: možnost *A sheet of the same name: replace it* zamenja list na njegovem mestu
* **Uvoz iz datoteke / Data pump – indeksi in tuji ključi nove tabele**: indeks ali enolični indeks na stolpcu in tuji
  ključ iz stolpca na primarni ključ obstoječe tabele cilja; dodajo se po podatkih, tuji ključ se ne ustvari, če
  vrstice nimajo para (poročilo pove koliko); SQLite jih ima v CREATE TABLE
* **Datoteke, ki jih ima drug program**: sprememba CSV / Excel / Calc se ne zapiše, če je datoteko po branju spremenil
  drug program ali je odprta v Excelu / LibreOfficeu (zaklepni datoteki `~$ime` / `.~lock.ime#`; LibreOffice tudi z
  imenom uporabnika) – sporočilo pove, katera datoteka je odprta kje, datoteke se preberejo znova; preverijo se le
  datoteke, ki bi se spremenile. Različica povezave opozori že ob povezovanju
* navodila (sl/en) dopolnjena za vse našteto

**Novo v 1.46 – pisanje v .ods, izvoz v obstoječi zvezek, ključ pri uvozu, izhodišče trace, meni okna**
* **Pisanje v LibreOffice Calc (.ods)** pri vključenem *Allow changes*: zapiše se le `content.xml` (vsebina listov) –
  slogi, grafi, slike in drugi listi ostanejo nespremenjeni; poimenovani obsegi se povečajo z vrsticami, nove celice
  dobijo slog prve vrstice podatkov, prava formula v podatkih ustavi pisanje (TRUE()/FALSE() iz Calca sta vrednosti).
  Preverjeno tudi z branjem v LibreOfficeu
* **Izvoz v obstoječi Excelov zvezek**: v izvozu Excel *Export to ▸ A new sheet in an existing workbook* – vrstice
  postanejo nov list izbranega `.xlsx` / `.xlsm` (oblike, širine stolpcev, zamrznjena vrstica, AutoFilter); drugi listi
  ostanejo, kopija `.bak`, zasedeno ime lista dobi številko; zvezek z grafi ali slikami se ne spremeni
* **Navigator pri povezavah na datoteke**: oznaka *csv ✎* / *excel ✎*, ko je pisanje vključeno (z razlago v namigu);
  kontekstni meni *Open the folder* / *Show the file in its folder* in *Open the workbook (Excel / Calc)* – tudi za
  SQLite, Access in dBase
* **Uvoz iz datoteke / Data pump – primarni ključ nove tabele**: *None*, *Chosen columns* (preverjanje praznih in
  ponovljenih vrednosti v koraku Order & checks) ali *A new column numbered 1, 2, 3 …* (npr. `ID`, prvi stolpec);
  pri prenosu iz baze še *As in the source*
* **Trace – izhodišče iz shranjene seje**: med *Compare with…* se počasnejši stavki merijo proti povprečju v tej
  datoteki (zadnjih 5 izvedb, vsaj 3) – npr. danes proti včeraj; graf pokaže to povprečje črtkano
* **Lastno okno**: meni *File* (ponovno nalaganje Ctrl+Shift+R, odpri v brskalniku, *Create a desktop shortcut*,
  izhod Ctrl+Q), *View* (povečava Ctrl + / − / 0, ki se zapomni, celoten zaslon F11), *Help* (navodila, o programu);
  lastna ikona (`icon.svg` / `.png` / `.ico`) v oknu in opravilni vrstici (Windows: lasten AppUserModelID, Linux:
  `datakrator.desktop`); `python -m datakrator.window --shortcut` naredi bližnjico na namizju in v meniju sistema
  (Windows .lnk, Linux .desktop, macOS .command)
* popravek: F1 in Ctrl+Alt+N v navigatorju sta upoštevala navigator le, če je imel fokus – po kliku na povezavo, ki
  se poveže, se drevo nariše znova in fokus se izgubi; zdaj šteje zadnji klik / tipka v navigatorju
* navodila (sl/en) dopolnjena za vse našteto

**Novo v 1.45 – pisanje v Excel/CSV, .ods in .xls, uvoz iz datoteke, trend v traceu, iskanje po navodilih, lastno okno**
* **Datakrator v svojem oknu**: `python -m datakrator.window` (`run-window.sh` / `.bat`) – spletni vmesnik z vsemi
  funkcijami v lastnem oknu (Qt WebEngine iz PySide6), brez brskalnika. Strežnik teče v programu na prostih vratih
  računalnika; prenosi (izvoz, poročila, logi) vprašajo, kam shraniti, povezave na druge strani in »Open in the
  browser« se odprejo v sistemskem brskalniku, okno si zapomni velikost in položaj
* **Allow changes pri povezavah CSV in Excel** (privzeto izključeno): INSERT, UPDATE, DELETE, urejanje v mreži
  (ob Commit) in CREATE TABLE (… AS SELECT) se zapišejo nazaj v datoteke. CSV v svoji obliki (ločilo, kodiranje,
  glava, konci vrstic, `1,50`, `3.1.2026`); Excel: vrednosti celic (oblike datumov ostanejo), tabela zvezka se poveča /
  zmanjša, drugi listi, formule ob podatkih in makri ostanejo; nova tabela = nova datoteka `.csv` ali nov list.
  Pred prvo spremembo kopija `.bak`, zapis prek začasne datoteke. Ne piše (s pojasnilom): formule v podatkih, zvezki z
  grafi / slikami / vrtilnimi tabelami (openpyxl bi jih izgubil), `.ods`, `.xls`; DROP/ALTER TABLE zavrnjena.
  Deluje tudi v poizvedbi čez več baz (`CREATE TABLE csv.povzetek AS SELECT …`)
* **LibreOffice Calc (.ods)** z lastnim bralnikom (tudi poimenovani obsegi kot tabele) in **Excel 97–2003 (.xls)**
  prek paketa `xlrd`; vrsta povezave se zdaj imenuje *Workbook (.xlsx, .ods, .xls)*
* **Hitrejši veliki zvezki**: lasten pretočni bralnik `.xlsx` (200.000 vrstic × 8 stolpcev: ~6 s namesto ~26 s z
  openpyxl); zvezki z več kot 20.000 vrsticami se shranijo kot SQLite v `~/.datakrator/cache` – naslednja povezava na
  nespremenjeno datoteko je takojšnja. openpyxl je potreben le še za pisanje
* **Tools ▸ Import from a file** (Ctrl+Alt+Shift+I): listi zvezka ali datoteka CSV v tabele katerekoli baze – datoteka
  (z možnostmi glave, ločila, kodiranja in pregledom najdenih tabel), ciljna baza, listi (nova ali obstoječa tabela,
  preslikava stolpcev, filter), možnosti in preverjanje kot pri Data pump, uvoz, poročilo. Datoteka je začasna
  povezava (ni shranjena, ni v navigatorju)
* **Trace – trend in opozorilo**: stolpec *Trend* v statistiki (črta časov izvedb), »⚠ slower by … %« (zadnjih 5
  izvedb proti prvim 5, privzeto 50 % in vsaj 5 ms): označene vrstice, števec na gumbu Σ Statistics, sporočilo v živem
  traceu; klik na stavek pokaže graf časov vseh njegovih izvedb s črtkanim povprečjem prvih
* **Cross-database**: tabele iz datotek imajo natančno število vrstic (ocena v grafičnem načrtu)
* **Iskanje po navodilih** v oknu F1: polje *Search the guide…* poišče besede v vseh straneh (zadetki po razdelkih z
  označenimi besedami, Enter odpre prvega; šumniki niso pomembni)
* **Navodila** (sl/en): nova stran *Uvoz iz datoteke*, dopolnjeni *Datoteke kot baze* (pisanje, .ods/.xls, veliki
  zvezki), *Trace* (trend, opozorila), *Pregled* (trije načini zagona, iskanje), *Orodja*, *Cross-database*
* popravek: v Data pump / uvozu je bil preslikan stolpec obstoječe tabele prikazan sivo, dokler se seznam ni osvežil;
  strežnik ne izpisuje več napak, ko stran zapre povezavo med čakanjem na odgovor

**Novo v 1.44 – Excel in CSV kot baza, cross-database v namizni različici, primerjava trace sej, navodila za ves program**
* **Excelov zvezek kot povezava** (vrsta *Excel workbook (.xlsx)*, paket `openpyxl`): tabele zvezka (Vstavljanje ▸
  Tabela) in listi s podatki so tabele, samo za branje. Pri listih program sam poišče območje podatkov (naslov nad
  tabelo in prazne vrstice/stolpce izpusti, npr. tabela od `B4` naprej), izbira *Names of the columns*: auto / first
  row / none. Tipi iz vrednosti (INTEGER, REAL, DATE, DATETIME, BOOLEAN, TEXT); DDL tabele pove, kje je bila najdena
* **Mapa CSV / TSV datotek kot povezava** (vrsta *CSV / TSV folder*): vsaka `.csv`, `.tsv`, `.txt`, `.tab` je tabela;
  ločilo, kodiranje (UTF-8 / Windows-1250) in vrstica z imeni se ugotovijo sami ali izberejo; decimalna vejica in datumi
  `3.1.2026` so prepoznani. Spremenjena datoteka se pred naslednjim stavkom prebere znova (pogledi ostanejo)
* obe vrsti: poln SQL SQLite (JOIN, GROUP BY, pogledi, začasne tabele), mreža, design, izvoz; spremembe so zavrnjene
  (datoteke se nikoli ne spremenijo); lastni ikoni, oznaka *csv* / *excel* v navigatorju. Sta tudi člana poizvedb čez
  več baz (aliasa `xl`, `csv`) – npr. CSV + Excel + SQLite v enem SQL-u ali uvoz cenika iz Excela z *Into table…*
* **Cross-database – ključi joinov skupaj**: namesto `WHERE id = ?` za vsako vrstico program ključe joinov najprej
  zbere (do štirih nivojev joinov) in jih prebere z `WHERE id IN (…)` po 500 naenkrat; Messages pove, koliko ključev
  je bilo prebranih skupaj
* **Cross-database v namizni (Qt) različici**: vrsta *Cross-database* v oknu povezave s tabelo baz (alias = povezava,
  predlagani aliasi), ob povezovanju se najprej povežejo baze, navigator pokaže shemo za vsak alias, dnevnik pa, kaj je
  bilo vprašano posamezno bazo
* **Trace – Open… / Compare with…**: shranjen `.log` (tega programa, `fbtracemgr` ali audit log) se odpre v seznamu
  z enakimi filtri in statistiko (✕ na znački vrne žive dogodke); pri statistiki *Compare with…* postavi statistiko
  shranjenega loga ob trenutno: izvedbe in povprečni čas obeh, sprememba (rdeče > +10 %, zeleno < −10 %), shranjevanje
  primerjave v CSV. *Save…* zdaj po končnici: `.log` = dogodki, `.csv` = statistika/primerjava
* **Firebird – izbira knjižnice odjemalca** na povezavi (*Client library (fbclient)*, npr. `fbclient.dll` Firebirda 5);
  odloči prva povezava Firebird v programu, kasnejša drugačna izbira da opozorilo
* **Navodila za ves program** (sl/en, s slikami): povezave in navigator, SQL urejevalnik, grafični načrt, mreža s
  formulami in izvozom, struktura (tudi spremembe v korakih in tuji ključi), orodja (backup/restore, primerjave, data
  pump, iskanje), datoteke kot baze; dopolnjeni trace (odpiranje, primerjava) in cross-database (paketno branje, Excel/CSV,
  namizna različica). **F1** odpre navodila tistega, kar delaš: navigator, SQL urejevalnik ali design, podatki ali
  struktura tabele, orodje, poizvedba čez več baz ali na Excel/CSV. Namizna različica: *Pomoč ▸ Navodila (v brskalniku)*
  (Shift+F1)
* manjše: Ctrl+Alt+N v navigatorju odpre poizvedbo povezave, izbrane v navigatorju (prej povezave aktivnega zavihka);
  privzeta pot pri shranjevanju loga trace / GTT mirror ni več javljala »folder does not exist«; pri povezavah samo za
  branje (Excel, CSV, cross-database) ni več razdelka Behaviour
* preizkušeno: pytest (tudi Excel/CSV gonilnika in paketno branje), Firebird 4 / 5 z obema knjižnicama, GUI (lažni in
  pravi Qt offscreen), vsi brskalniški testi (nov v143: Excel, CSV, cross-database z datotekama, F1)

**Novo v 1.43 – navodila (sl/en), F1, cross-database pisanje in pohitritve, statistika tracea, Firebird 4 in 5**
* **Navodila v slovenščini in angleščini** kot spletne strani: `datakrator/web/static/docs/` (pregled, Firebird trace &
  audit, Firebird GTT mirror, poizvedbe čez več baz – s slikami, kazalom vsebine in povezavo na isto stran v drugem
  jeziku). V programu: **Help ▸ User guide (in the browser)** in naslov `http://localhost:8765/docs`; mapo lahko
  kopirate na katerikoli spletni strežnik. Izvorne strani so v `docs-src/<jezik>/`, `python tools/build_docs.py`
  zgradi strani (glava, kazalo, noga)
* **F1** odpre pomoč z vsebino na levi: bližnjice in vsa navodila, v izbranem jeziku (zapomni si ga); v orodju trace
  & audit, GTT mirror ali v poizvedbi povezave čez več baz odpre navodila tega orodja; **Open in the browser ↗**
* **Cross-database – manj klicev v bazo:** `IN (…)` gre v bazo v enem stavku (po 500 vrednosti), `<>` in `LIKE`
  (na besedilnih stolpcih, kot pogoj brez razlikovanja velikih/malih črk – `ILIKE` / `LOWER() LIKE LOWER()`) se
  pošljeta bazi, `ORDER BY` števil in datumov ter `LIMIT` / `OFFSET` tudi (ko je bil celoten pogoj poslan natančno;
  z ustrezno razvrstitvijo `NULL` za vsako bazo)
* **Cross-database – rezultat v tabelo:** `CREATE TABLE alias.ime AS SELECT …` (tipi iz izvornih stolpcev, pretvorjeni
  za ciljno bazo, sicer ocenjeni iz vrednosti) in `INSERT INTO alias.tabela [(stolpci)] SELECT …`; vrstice se najprej
  preberejo, nato zapišejo v eni transakciji. V SQL editorju gumb **Into table…** (baza, nova/obstoječa tabela,
  prikaz stavka)
* **Visual query design – predlagani joini med bazami:** črtkana črta z **+** po imenih in vrstah stolpcev
  (`kupec_id` ↔ `kupci.id`, `SKUPINA` ↔ `skupine.id`, isto ime ključa); klik naredi join, desni klik zavrne predlog
* **Trace & audit – statistika:** **Σ Statistics** združi stavke po besedilu brez vrednosti (število izvedb, skupni /
  povprečni / najdaljši čas, vrstice, branja, napake), razvrščanje po stolpcih, klik pokaže izvedbe stavka;
  **Save…** shrani dogodke kot `.log` ali `.csv` (tabela) oz. statistiko kot CSV (`;`, odpre se v Excelu)
* **Firebird 4 in 5:** trace, audit in GTT mirror preizkušeni na strežnikih 4.0.5 in 5.0.1 (s klientsko knjižnico
  Firebirda 3 in z lastno). S klientom Firebirda 3 program po povezavi nastavi `SET BIND OF INT128 / DECFLOAT /
  TIME ZONE TO LEGACY`, zato se novi tipi berejo kot starejši (zapisano pri verziji povezave). GTT mirror pozna
  parametre `INT128` in `DECFLOAT`; vrednosti tipov s časovnim pasom trace Firebirda 4/5 ne izpiše – taki stavki se
  označijo kot neponovljeni
* Testi: generator testne baze `tests/make_demo_db.py` (vsi brskalniški testi spet tečejo), `tests/fbtarget.py`
  (Firebird testi tudi za 4/5: `DBW_FB=5`), `tests/test_fb_newer.py`, `tests/js/tracestats.test.mjs`,
  `tests/ui_browser_v142.py` (pomoč in navodila)

**Novo v 1.42 – Cross-database: en SQL čez tabele več baz**
* Nova vrsta povezave **Cross-database** (v oknu za povezavo): izbereš obstoječe povezave in vsaki daš kratko ime
  (alias – privzeto po vrsti baze: `fb`, `pg`, `my`, `sq` …). V SQL editorju nato v isti poizvedbi uporabljaš
  tabele vseh teh baz, tudi različnih vrst:
  `SELECT … FROM fb.ARTIKLI a JOIN pg.prodaja p ON p.artikel_id = a.ID JOIN my.skupine s ON s.id = a.SKUPINA`
  (tabela druge sheme: `pg.sales.orders`)
* Deluje kot pri mORMotu: poizvedbo izvede SQLite v pomnilniku (paket **apsw**), vsaka uporabljena tabela je
  **virtualna tabela** – SQLite ji poda pogoje, ki jih lahko uporabi (`=`, `<`, `<=`, `>`, `>=`, `IS [NOT] NULL`,
  tudi `BETWEEN`/`IN`), in stolpce, ki jih potrebuje; to se pošlje bazi kot SQL v njenem narečju, zato baza vrne le
  ustrezne vrstice. Joine, pogoje čez več baz, združevanje in razvrščanje naredi SQLite
* Join po ključu bere drugo tabelo po vrsticah (`WHERE id = ?`); ko se ista tabela v enem stavku bere tako več kot
  40-krat in nima več kot 200.000 vrstic, se prebere enkrat v celoti, ostalo pa iz pomnilnika. Ponovljena enaka
  branja v istem stavku se ne pošiljajo znova
* V zavihku **Messages** je za vsak stavek seznam poizvedb, poslanih v posamezne baze (število klicev, vrstic, čas);
  **Plan** pokaže plan SQLite
* Navigator: povezava kaže vsako bazo kot svojo shemo (`fb – Poslovanje (Firebird)`); SQL editor, dopolnjevanje,
  mreža rezultatov, izvoz in Copy as delujejo kot pri drugih povezavah. Povezave baz se ob odprtju samodejno odprejo
  (ista povezava kot v Datakratorju – vidijo se tudi vrstice GTT mirrorja)
* **Visual query design**: seznam tabel z izbiro baze (ali vse baze), tabele z barvno oznako baze, joini z
  vlečenjem tudi med bazami (samodejni joini po tujih ključih le znotraj iste baze), opozorilo pri joinu stolpcev
  različnih vrst (npr. `char` in `integer`), pod glavo vsake tabele pa: koliko pogojev filtrira baza sama
  (»⇣ 1 in the database«), koliko jih preveri SQLite, ali se tabela bere po ključu, ocena števila vrstic iz statistike
  baze in opozorilo, ko bi se brala velika tabela v celoti. Ustvarjeni SQL ima predpone baz; ročno popravljen SQL se
  prebere nazaj (tudi `alias.shema.tabela`)
* Samo branje (`SELECT`/`WITH`, začasne tabele in pogledi); narečje je SQLite. Pri tabelah brez celoštevilskega
  primarnega ključa se berejo vsi stolpci (SQLite potrebuje stalen `rowid`)
* Orodja (backup, primerjave …) cross-database povezave ne ponujajo; v namizni (Qt) različici je ni

**Novo v 1.41 – GTT mirror: podatki v celotnem Datakratorju**
* **Firebird GTT mirror** privzeto piše vrstice v **povezavo Datakratorja** (korak Connection ▸ »Mirrored rows go
  to«): potrjene vrstice ogledala vidijo SQL editor, prikaz podatkov tabele, izvoz in vse ostalo, kar uporablja to
  povezavo – npr. `SELECT * FROM TG_P` ali join s trajnimi tabelami. Druga možnost je ločena povezava (samo v
  pogledu orodja, podatki povezave Datakratorja ostanejo nedotaknjeni); pri spremljanju povezave tega programa se
  vedno uporabi ločena povezava
* Ob začetku lahko orodje pobriše vrstice, ki jih povezava Datakratorja že ima v tabeli (privzeto vključeno), sicer
  opozori, da se mešajo z ogledalom
* V vrstici stanja: oznaka »in Datakrator's connection« in gumb **Open in SQL editor** (`SELECT * FROM tabela`)
* **SQL on the picture**: poljuben `SELECT` (tudi z join na trajne tabele) v transakciji prikazane slike – tako so
  dosegljive tudi nepotrjene vrstice odprte transakcije in vrstice tabel `ON COMMIT DELETE ROWS`, ki obstajajo le
  znotraj transakcije in jih SQL editor ne more videti; **To SQL editor** prenese poizvedbo v SQL editor
* **Delete rows** pobriše potrjene vrstice ogledala v povezavi Datakratorja (izvirnik ostane nespremenjen)
* Ko se spremljana povezava zapre ali ko ogledalo ustaviš, potrjene vrstice ostanejo v povezavi Datakratorja in jih
  lahko še naprej uporabljaš; ob prekinitvi povezave Datakratorja se ogledalo ustavi
* Popravek: gumb odprte transakcije v seznamu je bil zaradi kolizije imena CSS razreda preozek

**Novo v 1.40.1 – GTT mirror: Run**
* V orodju **Firebird GTT mirror** ima stavek, ki ni bil ponovljen (⤼), ni uspel (✕) ali ga ogledalo ni videlo (!),
  v podrobnostih gumb **▶ Run** (pri napaki **▶ Run again**), ki ga vseeno izvede v ogledalu – po potrditvi, ki pove,
  zakaj ni bil ponovljen in da so spremembe izven kopije v ogledalu (generator, trajne tabele, procedura) resnične in
  se potrdijo s transakcijo; opozori tudi, če so bili kasnejši stavki že ponovljeni (drug vrstni red)
* Stavek se izvede v transakciji ogledala za njegovo transakcijo, če je ta še odprta; če je bila potrjena
  (`PRESERVE ROWS`), v lastni transakciji, ki se potrdi; za transakcijo, ki je bila preklicana, ali za končano
  transakcijo pri `DELETE ROWS` ga orodje zavrne (vrstic tudi v izvirniku ni več)
* V dnevniku se doda vrstica ▶ (run on request) s številom vrstic, izvirna vrstica je označena kot opravljena; če se
  število vrstic ujema z izvirnikom, se razlika odšteje od stanja (»matches the original«). Časi v dnevniku so vsi v
  času strežnika

**Novo v 1.40 – Firebird GTT mirror**
* Novo orodje **Tools ▸ Firebird GTT mirror** (`Ctrl+Alt+Shift+G`): sproti zgrajena slika vsebine globalne začasne
  tabele (GTT) druge povezave. Zapisi GTT pripadajo povezavi (`ON COMMIT PRESERVE ROWS`) ali transakciji
  (`ON COMMIT DELETE ROWS`) in jih nobena druga povezava ne more prebrati – orodje povezavo spremlja s trace sejo
  (samo ta povezava: stavki s parametri, transakcije, statistika po tabelah) in vsak njen `INSERT`, `UPDATE`,
  `DELETE`, `MERGE` in `UPDATE OR INSERT` v tabelo ponovi v svoji povezavi, v svoji transakciji za vsako transakcijo
  spremljane povezave (commit, rollback, retaining). Pogoje, privzete vrednosti, izračunana polja in varne triggerje
  izvede sam Firebird
* Koraki **Database → Table → Connection → Mirror**
* **Table**: seznam GTT (komu pripadajo zapisi, stolpci) in analiza: triggerji (kateri se ponovijo in kateri ne – ker
  pišejo v trajne tabele, uporabljajo generatorje, kličejo procedure, pošiljajo dogodke, dinamični SQL, avtonomne
  transakcije), identity stolpci, procedure/triggerji/funkcije, ki pišejo v tabelo
* **Connection**: povezava s seznama odprtih povezav ali povezava tega programa
* **Mirror**: vrstice tabele za odprto transakcijo (z nepotrjenimi spremembami) ali potrjene vrstice povezave; nove
  vrstice so obarvane zeleno, spremenjene rumeno; seznam transakcij; dnevnik sprememb (ponovljeno ✓, ni ponovljeno ⤼,
  napaka ✕, drugačno število vrstic ≠, ni vidno !) s podrobnostmi, Open in SQL editor, Copy in Save…; stanje
  »matches the original« ali število razlik
* **Varnost**: stavek se ne ponovi, če bi spremenil kaj zunaj kopije v ogledalu – generator (`GEN_ID`,
  `NEXT VALUE FOR`, identity stolpec brez vrednosti), klic procedure ali funkcije, trigger tabele s stranskimi učinki
  – in se le označi kot ne ponovljen. Vsak stavek, ki je v izvirniku spremenil tabelo, se preveri s statistiko
  strežnika: spremembe znotraj procedur in triggerjev drugih tabel (trace jih ne pokaže) so prijavljene kot razlike
* Ob začetku orodje iz `MON$TABLE_STATS` preveri, ali je povezava v tabelo že kaj zapisala (tega slika ne vsebuje).
  Ko se spremljana povezava zapre, se slika izprazni in spremljanje konča
* Popravek: trace (in sporočila strežnika pri FBK backupu/restoru) z znaki izven ASCII (npr. šumniki v SQL ali
  parametrih) je prekinil branje – izpis strežnika se zdaj bere kot UTF-8. Parametri z več vrsticami in statistika
  po tabelah se pravilno razčlenijo

**Novo v 1.39 – Firebird trace & audit**
* Novo orodje **Tools ▸ Firebird trace & audit** (`Ctrl+Alt+Shift+T`) s koraki **Database → Connections → Events →
  Live trace → Audit**
* **Connections**: vse povezave na bazi, ena povezava (izbrana s seznama odprtih povezav iz `MON$ATTACHMENTS` –
  uporabnik, vloga, program, PID, IP, čas priklopa, število aktivnih stavkov; povezava tega programa je označena) ali
  samo povezava Datakratorja. Trace vseh povezav zahteva SYSDBA, lastnika baze ali privilegij `TRACE_ANY_ATTACHMENT`;
  drugi uporabniki vidijo le svoje povezave
* **Events**: stavki (s parametri, časom, vrsticami, branji), prepare, priklopi/odklopi, transakcije, procedure,
  funkcije, triggerji, napake, opozorila, sweep, kontekstne spremenljivke; plan, vrednosti parametrov, statistika
  po tabelah; filtri na strežniku (SQL vsebuje / ne vsebuje, najmanjši čas v ms)
* **Live trace**: uporabniška trace seja prek Services API – brez ponovnega zagona strežnika in brez datotek na
  strežniku. Dogodki se sproti pojavljajo v tabeli (čas, dogodek, povezava, uporabnik, program, ms, vrstice, SQL),
  filtri v pogledu (vrsta dogodka, besedilo, uporabnik, program, ms ali več), pavza, brisanje, shranjevanje v datoteko,
  podrobnosti dogodka (SQL, parametri, plan, transakcija, izvirno besedilo strežnika) in **Open in SQL editor** (SQL s
  parametri v komentarju). Stop / Start again; seja na strežniku se ustavi ob zapustitvi koraka, zaprtju zavihka ali
  (če stran ni več odprta) po eni minuti. Zavihek med tracom kaže indikator delovanja
* **Audit**: sistemski audit, ki ga piše strežnik sam (od zagona naprej, tudi ko program ne teče). Prikaže stanje
  (`firebird.conf`, `AuditTraceConfigFile`, konfiguracija, log datoteke z velikostjo); **Switch on for this database**
  zapiše `dbw_audit.conf` poleg `firebird.conf` (z dogodki iz koraka Events in izbrano log datoteko, rotacija pri 50 MB)
  in nastavi `AuditTraceConfigFile` (prej naredi kopijo `firebird.conf.dbw-backup`); **Switch off** vrstico zakomentira.
  Sprememba začne veljati po ponovnem zagonu strežnika Firebird – program na to opozori. Log se sproti prikazuje v
  istem pogledu kot live trace (zadnji del datoteke in nato novi dogodki, tudi po rotaciji)
* Audit je mogoče nastaviti le za strežnik na tem računalniku in s pravicami za pisanje v konfiguracijo (root /
  Administrator); sicer program pokaže konfiguracijo, ki jo administrator doda ročno (gumb Copy)

**Novo v 1.38 – log v orodjih**
* Polje z logom je v koraku izvajanja vseh orodij odprto takoj od začetka (pri Firebird backupu / restoru z naslovom
  »Messages of the server«); s klikom na naslov se še vedno zloži
* Daljši časi so v vseh orodjih prikazani v minutah in sekundah: v stolpcu časa v logu, v števcu med izvajanjem, v
  rezultatih in v sporočilih (npr. `3 min 58 s` namesto `238.3 s`, nad uro `1 h 02 min`); pod minuto ostane `12.3 s`.
  Enako v shranjeni datoteki loga

**Novo v 1.37 – Backup: korak Format pred izbiro tabel**
* Backup ima zdaj korake **Database → Format → Tables → Options → Backup → Result**. V koraku **Format** se izbereta
  format (SQL skripta, ZIP, Firebird backup) in datoteka; ker je izbira tabel odvisna od formata, je ta korak pred njo.
  Korak **Options** ima vsebino (struktura, podatki, koda) in možnosti formata (pri FBK: stiskanje v ZIP, samo struktura,
  možnosti gbak)
* Pri **Firebird backupu (.fbk)** se korak Tables preskoči (FBK vedno vsebuje celo bazo): v vrstici korakov je označen
  z »–« in »whole database (FBK)«, Next iz koraka Format gre naravnost na Options, Back pa nazaj na Format
* Čarovniki orodij znajo korake preskočiti, kadar jih trenutne izbire ne potrebujejo (splošno, za vsa orodja)

**Novo v 1.36.1**
* Popravek: v Search in database rezultati in log nista zapolnila okna (višina strani ni bila določena, zato se
  razdelitev na pol ni raztegnila). Zdaj stran Results zavzame vso višino okna: zgoraj seznam zadetkov in vrstice,
  spodaj log, vsak po polovico; pri nizkem oknu vsaj 150 pik vsak, šele nato se stran pomika

**Novo v 1.36 – log v Results, indikator delovanja na zavihkih, premikanje zavihkov, Copy as z zamiki**
* **Log v koraku Results** uporabi razpoložljivo višino: pri Backup / Restore zapolni prostor do spodnjega roba
  (vsaj približno 40 % višine okna); gumba »Back up again…« in »Restore from this file…« sta zdaj v spodnji vrstici
  čarovnika, seznam vrstic po tabelah je nižji. Pri Search in database si log z rezultati deli višino na pol
* **Close tab** in **Close all tabs** sta iz menija File preseljena v meni **Window**
* **Indikator delovanja na zavihkih**: zavihek, v katerem teče poizvedba (SQL editor, izvajanje procedure) ali orodje,
  ima vrtečo se oznako ob imenu – vidno tudi, ko zavihek ni aktiven
* **Premikanje zavihkov z miško je animirano**: zavihek sledi miški, ostali zavihki zdrsnejo na nova mesta, ob
  spustu se zavihek mehko postavi na svoje mesto
* **Copy as (Delphi, C#, Java, PHP, VB.NET …)**: zamaknjene vrstice SQL so zdaj zamaknjene kot cele vrstice kode
  (presledki pred narekovajem, ne znotraj njega), npr. `    'AND x = 1';` namesto `  '  AND x = 1';`. To je privzeto;
  v Settings ▸ Copy as / Paste from se lahko izklopi (»Indentation of SQL lines in front of the literal«).
  Paste from vrne zamike nazaj v SQL

**Novo v 1.35 – meniji s tipkovnico, bližnjice, ikone orodij, log v Results**
* **Meniji s tipkovnico**: `Alt` + podčrtana črka odpre meni (`Alt+F` File, `Alt+E` Edit, `Alt+D` Editors, `Alt+T`
  Tools, `Alt+W` Window, `Alt+H` Help; `F10` prvi meni). V odprtem meniju ima vsak ukaz svojo podčrtano črko (pritisk
  jo izvede ali odpre podmeni), `↑ ↓ Home End` izbirajo, `→`/`Enter` odpre podmeni, `←`/`Esc` ga zapre, `← →` na vrhu
  preklopi na sosednji meni. Črke so podčrtane v meniju, odprtem s tipkovnico, in med držanjem tipke Alt.
  Velja za vse menije programa (tudi kontekstne)
* **Bližnjice** (prikazane tudi ob ukazih v menijih in v Help ▸ Help and shortcuts):
  * okna: `Ctrl+Alt+N` nova poizvedba, `Ctrl+Alt+W` zapri zavihek, `Ctrl+Alt+PgDn / PgUp` naslednji / prejšnji zavihek,
    `Ctrl+Alt+H` začetna stran, `Ctrl+Alt+O` filter navigatorja, `Ctrl+Alt+Shift+N` nova povezava, `Ctrl+,` nastavitve, `F1` pomoč
  * SQL datoteke: `Ctrl+O` odpri, `Ctrl+S` shrani, `Ctrl+Shift+S` shrani kot
  * Editors (aktivne povezave): `Ctrl+Alt+T` tabela, `V` pogled, `P` procedura, `U` funkcija, `R` trigger, `G` sekvenca/generator,
    `D` domena, `I` indeks, `X` izjema, `K` paket
  * Tools: `Ctrl+Alt+C` primerjava strukture, `Ctrl+Alt+Shift+C` primerjava podatkov, `Ctrl+Alt+M` data pump,
    `Ctrl+Alt+B` backup, `Ctrl+Alt+Shift+B` restore, `Ctrl+Alt+S` iskanje po bazi, `Ctrl+Alt+Shift+S` iskanje po strukturi
  * Na tipkovnicah, kjer je Ctrl+Alt hkrati AltGr (Windows, slovenska razporeditev), kombinacija, ki vpiše znak
    (`Ctrl+Alt+V` = @, `Ctrl+Alt+B` = {), v besedilnem polju vpiše znak, drugje pa izvede ukaz
* **Ikone orodij** v meniju Window in v seznamu zavihkov (gumb ▾ desno od zavihkov)
* **Log v koraku Results** se prilagodi višini okna: zapolni prostor do spodnjega roba (pri Search in database si ga
  deli z rezultati), stran se pomika le, kadar je vsebina nad njim višja od okna; log se s klikom na naslov zloži

**Novo v 1.34 – tuji ključi pri spremembi strukture, Search in database**
* **Nov tuji ključ na obstoječi tabeli**: pred potrditvijo program primerja obstoječe vrednosti s povezano tabelo.
  Če kakšna vrstica nima para, je to odločitev v oknu procesa (z vzorcem vrstic in gumbom za SQL editor):
  **izbriši te vrstice**, **nastavi stolpce na NULL** (le če niso obvezni – pri NOT NULL te izbire ni) ali **ustavi**.
  Če imajo vse vrednosti par, okno vpraša, ali naj skripta vrednosti še enkrat preveri pred dodajanjem ključa
  (privzeto: preveri – proces se ustavi, če je medtem nastala vrstica brez para), ali naj take vrstice izbriše /
  nastavi na NULL, ali brez preverjanja. Izbrani korak je del procesa in skripte (pred dodajanjem ključa)
* **Stolpec tujega ključa**: sprememba tipa (tip, dolžina, decimalke) stolpca, ki je povezan s tujim ključem, takoj
  javi, da ga tu ni mogoče spremeniti, ker morata imeti oba stolpca enak tip, in ponudi odprtje strukture povezane
  tabele – sprememba tamkajšnjega stolpca prenese nov tip tudi na stolpce tujih ključev. Tip ostane nespremenjen;
  takšna polja so v mreži označena (namig ob polju). Če tuji ključ v isti spremembi izbrišete, je sprememba mogoča
* **Search in database**: log sproti izpisuje pregledane tabele (število najdenih vrstic po stolpcih, čas) in
  pregledane poglede/procedure; log je na koncu tudi v koraku Results (Save to a file… / Copy)
* **Cancel** zdaj takoj prekine poizvedbo, ki teče (Firebird `fb_cancel_operation`, PostgreSQL cancel, MySQL
  `KILL QUERY`, SQLite interrupt) – prej je počakal na konec tabele. Med prekinjanjem in po njej se nič več ne vrti,
  vrstica napredka ostane siva tam, kjer se je delo ustavilo; nepregledane tabele so označene. Rezultati do prekinitve
  se pokažejo v Results (z opozorilom). Popravek: orodje, ki se je končalo z napako ali preklicem, je delni rezultat
  zavrglo (status z napako je bil obravnavan kot napaka povezave)

**Novo v 1.33.4 – višina okna s sporočili med izvajanjem**
* Popravek: v koraku izvajanja (npr. Backup) je bilo polje s sporočili strežnika lahko višje od okna, ker se je
  večalo z vsakim sporočilom. Zdaj se stran izvajanja prilagodi višini okna: seznam tabel se po potrebi skrči, sporočila
  zapolnijo preostali prostor in se pomikajo znotraj polja (zadnje sporočilo je vedno vidno). Gumb Cancel po koncu
  izvajanja ni več prikazan

**Novo v 1.33.3 – hitrejši prvi korak orodij, popravek preverjanja Firebird backupa**
* Prvi korak (izbira baze) se prikaže takoj: tabele izbrane baze se berejo v ozadju (na kartici »reading the tables…«),
  »Next« po potrebi počaka nanje. Za Firebird se seznam tabel s stolpci, ključi in tujimi ključi zdaj prebere z nekaj
  poizvedbami za celo bazo namesto s petimi za vsako tabelo – pri 300 tabelah 0,13 s namesto 2,6 s lokalno, prek omrežja
  pa razlika ena ali dve minuti. Domena se razreši enkrat, ne za vsak stolpec
* Popravek: backup velike Firebird baze je po 100 % javil »The backup did not finish … writing privilege for user
  PUBLIC«. Program je hranil le prvih 50 000 sporočil strežnika in zaključnega sporočila zato ni videl. Zdaj se zadnja
  sporočila hranijo posebej; vsa so v logu izvajanja in v shranjeni datoteki, stran pa prikaže zadnjih 3 000
* Restore se zdaj preveri po stanju obnovljene baze: gbak bazo do svojega zadnjega koraka drži zaustavljeno (shutdown),
  zato je še zaustavljena baza zanesljiv znak nedokončanega restora – neodvisno od sporočil. Pri backupu manjkajoče
  zaključno sporočilo ni več napaka, ampak opozorilo v logu (napake gbak javi kot napake)

**Novo v 1.33.2 – Firebird backup (.fbk) na Windows**
* Popravek: backup v .fbk je na Windows javil `[Errno 13] Permission denied` za začasno mapo `.dbw-fbk-…`. Python
  (od 3.13) ustvari začasno mapo z dovoljenji samo za trenutnega uporabnika, datoteko v njej pa je napisal Firebird
  strežnik (servis z drugim uporabnikom), zato je program ni smel prebrati
* Strežnik zdaj datoteko .fbk zapiše **kar na izbrano mesto** – brez začasne mape in brez kopiranja (hitreje pri
  velikih bazah). Pri ZIP-u jo zapiše poleg (skrita datoteka `.ime.fbk….part`), program jo stisne in pobriše
* Če strežnik v izbrano mapo ne sme pisati, uporabi začasno mapo sistema (ustvarjeno z dovoljenji za vse); če program
  datoteke, ki jo je napisal strežnik, ne sme brati, se backup prenese prek povezave. Vsak tak korak je zapisan v logu

**Novo v 1.33.1 – zanesljiv Firebird restore / backup (.fbk)**
* Popravek: kadar se gbak na strežniku ustavi sredi dela (poškodovana ali nepopolna datoteka backupa, objekt, ki ga
  strežnik ne more ustvariti …), strežnik tega ne javi vedno kot napako – njegova sporočila se preprosto končajo.
  Program je tak restore prej štel za uspešen. Zdaj preveri zaključno sporočilo gbak (»finishing, closing, and going
  home« pri restoru, »closing file, committing, and finishing« pri backupu) in nepopoln potek javi kot napako, z zadnjim
  sporočilom strežnika in opozorilom, da obnovljena baza ni popolna
* Restore po koncu odpre obnovljeno bazo in prešteje, kar je v njej (tabele, pogledi, procedure, triggerji, generatorji,
  domene, indeksi); to je v poročilu. Obnova brez tabel, čeprav jih backup vsebuje, je napaka
* Popravek: napaka brez besedila (npr. iz gonilnika) je orodje končala brez rezultata in brez napake – v poročilu je
  pisalo samo »No report«. Zdaj se vedno pokaže kot napaka (vrsta napake in mesto), čarovnik pa ne pokaže praznega poročila
* Sporočila strežnika se zdaj res izpisujejo sproti: gonilnik je privzeto zbiral izpis do konca dela, zato so se pri
  večjih bazah vsa sporočila pojavila šele na koncu. Med branjem/pisanjem velike tabele se napredek osvežuje na vsakih
  10 000 vrstic

**Novo v 1.33 – sistemski dialogi za datoteke, log v rezultatu Backupa, Open in table**
* **Sistemski dialog za datoteke**: SQL Query (Open, Save, Save as), Backup / Restore (Browse za datoteko dumpa in za
  novo bazo) in shranjevanje loga odprejo dialog operacijskega sistema. Pokaže ga strežnik programa, ki teče na istem
  računalniku (na Windows in macOS izvorni dialog prek tkinter, na Linuxu dialog Qt / PySide6). Kadar dialoga ni mogoče
  pokazati (ni namizja ali knjižnice, brskalnik na drugem računalniku pri `--host 0.0.0.0`), se uporabi vgrajeni dialog
  kot doslej. Sistemski dialog sam vpraša pred prepisom datoteke; manjkajoča končnica (.sql, .db …) se doda
* **Backup → Result**: log izvajanja (pri Firebird .fbk vsa sporočila strežnika) je v zadnjem koraku prikazan odprt, z
  gumboma **Save to a file…** (sistemski dialog, privzeto ime ob datoteki backupa, npr. `baza_….log`) in **Copy**.
  SQL in ZIP backup zdaj tudi pišeta log (vsebina, tabele z vrsticami, velikost in čas)
* **Search in database → Open in table**: odpre tabelo in se postavi na najdeni zapis (po primarnem ključu, tabela
  brez njega po prikazanih vrednostih). Klik na vzorčno vrstico jo izbere, dvojni klik jo takoj odpre. Če zapis ni med
  naloženimi vrsticami, se pokaže sam z oznako »FOUND ROW« in gumbom »Show all rows«
* Popravek: v Restore → New database je bila izbira vrste baze (SQLite file / Firebird database) prikazana izven
  dialoga, skrajno levo (spopad s slogom vrstic mreže); Browse za shranjevanje je v polje vpisal `[object Object]`

**Novo v 1.32 – Firebird backup (.fbk) in popravki čarovnikov**
* **Backup → Firebird backup (.fbk)**: tretji format (prikazan le za Firebird baze) – Firebirdov lasten format (gbak),
  ki ga naredi Firebird strežnik prek Services API: cela baza z vsemi objekti, pravicami in nastavitvami.
  **Sporočila strežnika se med izvajanjem sproti izpisujejo** v odprtem oknu »Messages of the server«, vrstice tabel
  pa kažejo napredek (število vrstic na tabelo). Po izbiri **stisnjeno v ZIP** (`.fbk.zip`), samo struktura in možnosti
  gbak (brez garbage collection, prezri napake kontrolnih vsot / limbo transakcije, ne-prenosljiv format).
  Rezultat prikaže vrstice po tabelah in vsa sporočila strežnika (gumb za shranjevanje v .log)
* **Restore** prepozna `.fbk` / `.gbk` (tudi `.fbk` v ZIP-u): cilj je Firebird baza, ki jo backup v celoti zamenja –
  obstoječa povezava ali **nova Firebird baza** (gumb »New database…«). Možnosti: velikost strani, neaktivni indeksi,
  brez preverjanja veljavnosti, commit po vsaki tabeli, samo struktura. Pred zagonom potrditev; lastna povezava programa
  se za čas obnove zapre in nato znova odpre; če je baza v uporabi (drugi programi/uporabniki), strežnik zavrne in to
  jasno javi. Sporočila strežnika se tudi tu izpisujejo sproti
* Backup in restore izvede strežnik: datoteko piše/bere strežnik (uporabnik `firebird`), zato program uporabi začasno
  mapo, do katere strežnik lahko dostopa, in datoteko nato premakne na izbrano mesto. Če je strežnik na drugem računalniku
  ali do datoteke ne more, se backup prenese kar prek povezave (takrat strežnik ne pošilja sporočil – to je v rezultatu označeno)
* Popravek: v čarovnikih se drugi klik dvojnega klika na »Next« ne šteje več kot še en korak, gumbi so med gradnjo
  strani onemogočeni, ponoven klik na že izbrano bazo pa ne briše več izbire tabel in imena datoteke (zato se ni več
  pojavljalo »Choose at least one table« / »Choose the file«, čeprav je bilo vse izbrano)
* Popravek: »New database…« za Firebird je javljal napako (`page_size`) – nova Firebird baza se zdaj ustvari z velikostjo
  strani 8 kB in znakovnim naborom UTF8

**Novo v 1.31 – Backup, Restore in iskanje po strukturi (meni Tools)**
* **Backup**: dump cele baze (ali izbranih tabel) v datoteko, kot čarovnik z enakimi koraki kot ostala orodja
  (baza · tabele · datoteka in možnosti · izvajanje · rezultat). Dva formata:
  * **SQL skripta (besedilna)**: domene in sekvence, tabele v vrstnem redu tujih ključev, podatki kot INSERT (COMMIT
    vsakih n vrstic), ključi in indeksi po podatkih, nato pogledi, procedure, funkcije, triggerji in nastavitev
    identity/sekvenc; po izbiri z DROP stavki. Berljiva, zažene se tudi v SQL urejevalniku – za isti sistem baze
  * **ZIP**: struktura kot skripta in kot opis (manifest), podatki z ohranjenimi tipi (JSON po tabelah) – manjši,
    hitrejši in ga je mogoče obnoviti tudi v **drug sistem baze** (tipi se preslikajo kot pri Data pump)
  * dosledna slika: vse tabele se berejo v eni transakciji (Firebird snapshot, PostgreSQL repeatable read, MySQL
    consistent snapshot); datoteka se piše kot .part in preimenuje šele, ko je dokončana; konec datoteke nosi oznako,
    zato restore prepozna prekinjen dump
* **Restore**: datoteka (prikaz vsebine: vir, datum, tabele in vrstice, objekti) · ciljna baza – obstoječa povezava ali
  **nova baza** (nova SQLite datoteka ali nova Firebird baza; povezava se shrani sama) · možnosti · izvajanje · poročilo.
  Obstoječe tabele: ustavi, izbriši in ustvari znova, obdrži in dodaj vrstice, obdrži in zamenjaj vrstice. Napake se
  zbirajo v poročilu ali ustavijo obnovo; pogledi/procedure, ki so odvisni drug od drugega, se ponavljajo, dokler se
  da. Iz ZIP v drug sistem se ustvarijo tabele, podatki, ključi in indeksi; koda (pogledi, procedure) se ne prevaja in
  je navedena v poročilu. Pri Firebirdu se brisanje tabel ne začne, če je na bazo povezan še kdo drug (Firebird bi na
  DROP TABLE čakal brez konca) – poročilo pove, kdo
* **Iskanje po strukturi** (Search in structure): objekti po imenu – tabele, pogledi, stolpci (tudi stolpci pogledov),
  indeksi, primarni in tuji ključi, unique in check omejitve, triggerji, procedure, funkcije, sekvence, domene …;
  vsebuje / celo ime / začne / konča / vzorec z * in ?, po želji tudi po tipih stolpcev. Zadetki po vrstah, z mestom
  (tabela) in podrobnostmi; tabelo odpreš naravnost v strukturi ali podatkih
* popravki: Data pump v SQLite ustvari unique omejitve kot unique indekse; pri prenosu v drug sistem ostane identity
  samo na primarnem ključu (MySQL dovoli en sam AUTO_INCREMENT); MySQL literali z \ v skriptah; Firebird časovni
  žigi s 4 decimalkami
* preizkušeno na Firebird 3, PostgreSQL 16, MariaDB 10.11 in SQLite: SQL in ZIP dump ter obnova v isti sistem (tudi
  pogledi, procedure, triggerji, sekvence, domene, izjeme, identity), ZIP iz Firebird → PostgreSQL, PostgreSQL →
  MariaDB, MariaDB → Firebird, Firebird → SQLite; MS SQL in Oracle še nista preizkušena na pravem strežniku

**Novo v 1.30 – meni Tools: napredna orodja**
* nov meni **Tools** (in razdelek Tools na začetni strani); vsako orodje se odpre v svojem zavihku kot čarovnik v
  korakih. Koraki, ki jih imajo orodja skupne, delujejo povsod enako: izbira baz (kartice povezav, shema, zamenjava
  vira in cilja ⇄), izbira tabel (filter, vse/nič/obrni, število vrstic, podrobnosti tabele), možnosti (kartice),
  izvajanje (skupni napredek, vrstica za vsako tabelo, dnevnik, preklic) in rezultati (filtri s števci, seznam in
  podrobnosti, poročilo HTML). Orodja delajo na lastnih povezavah, zato odprti zavihki niso moteni; zadnje izbire si
  zapomnijo
* **Primerjava strukture** (Schema compare): tabele s stolpci (tip, NULL, privzeta vrednost, izračunan stolpec,
  identity, collation), primarnim ključem, tujimi ključi (s pravili ON DELETE/UPDATE), indeksi, unique in check
  omejitvami; pogledi, procedure, funkcije, triggerji, sekvence, domene … po izvorni kodi. Razlike po objektih,
  vzporedni prikaz DDL z označenimi vrsticami, možnosti (velike/male črke imen, imena omejitev, vrstni red stolpcev,
  privzete vrednosti, presledki in komentarji v kodi). **Sinhronizacijska skripta** cilj ← vir: tuji ključi najprej
  odstranjeni in na koncu dodani, nove tabele v vrstnem redu tujih ključev, tipi za ciljni sistem; spremembe, ki jih
  baza z ALTER ne zmore (krajšanje VARCHAR, ključni stolpci, stolpci v pogledih …), dobijo v skripti celoten postopek
  iz urejevalnika strukture. Skripta se odpre v SQL urejevalniku ciljne baze ali shrani
* **Primerjava podatkov** (Data compare): vrstice, ujemane po ključu (primarni ali izbrani stolpci), izbira stolpcev in
  pogoj WHERE po tabelah; možnosti (presledki na koncu, velike/male črke, prazno = NULL, delci sekund, BLOB).
  Vrednosti različnih sistemov se primerjajo po pomenu (števila, datumi …). Rezultat: različne vrstice z označenimi
  celicami (vir → cilj), samo v viru, samo v cilju. **Sinhronizacija** (vstavi manjkajoče, posodobi različne, izbriši
  odvečne): takoj ali kot skripta v SQL urejevalniku; brisanje gre od otrok k staršem, vstavljanje od staršev k otrokom
* **Data pump**: prenos podatkov tabel v drugo bazo (tudi drug sistem). Tabele, ki jih v cilju ni, se ustvarijo (tipi
  za ciljni sistem, primarni ključ; tuji ključi, indeksi in unique omejitve po podatkih); preslikava stolpcev in pogoj
  WHERE po tabelah. Načini: dodaj vrstice, zamenjaj vse vrstice, posodobi ali vstavi, samo nove vrstice. **Vrstni red
  polnjenja** po tujih ključih (starši pred otroki), prikazan po nivojih v koraku "Order & checks" skupaj z opozorili;
  tuji ključi v krogu (tabeli, ki se sklicujeta druga na drugo, ali tabela sama nase) se rešijo samodejno: v dveh
  prehodih (vrednosti nastavljene z UPDATE po vstavljanju), z izklopom preverjanja (SQLite, MySQL) ali z odstranitvijo
  in ponovno izdelavo ključa (ta se ponovno ustvari tudi, če se prenos ustavi). Pri "zamenjaj" se vrstice brišejo od
  otrok k staršem. Commit po vsakem paketu, ob napaki ustavi ali preskoči slabe vrstice (zapisane v poročilu),
  izklop triggerjev, nadaljevanje identity/sekvenc, preverjanje števila vrstic
* **Iskanje po bazi** (Search in database, dodatno orodje): besedilo ali vrednost v vseh tabelah (vsebuje / cela
  vrednost / začne / konča, velike/male črke, samo besedilni ali vsi stolpci) in v kodi pogledov, procedur, triggerjev
  … Zadetki po tabelah in stolpcih z označenimi vzorci; tabelo ali poizvedbo z vsemi zadetki odpreš z enim klikom
* preizkušeno na pravih strežnikih Firebird 3, PostgreSQL 16, MariaDB 10.11 in SQLite, tudi med različnimi sistemi
  (Firebird → PostgreSQL, PostgreSQL → MariaDB, MariaDB → Firebird, SQLite → Firebird …); MS SQL in Oracle sta
  podprta v kodi, a še nista preizkušena na pravem strežniku. Orodja so v brskalniški različici (ne v namizni)

**Novo v 1.29.2 – osvežitev povezanih tabel po spremembi strukture**
* po uveljavljeni spremembi strukture (tudi po postopku v korakih in po ustvarjanju nove tabele s tujim ključem) se
  osvežijo odprti zavihki povezanih objektov: tabele, povezane s tujim ključem v obe smeri, tabele, katerih stolpci so
  sledili spremembi tipa ključa, in pogledi, ki uporabljajo spremenjene stolpce – struktura, podatki in DDL
* zavihek z neshranjenimi spremembami strukture ali podatkov se ne osveži (spremembe ostanejo); obvestilo pove, kateri
  zavihki so bili osveženi in kateri ne
* tudi namizna različica osveži odprte zavihke tabel, povezanih s tujim ključem
* popravek: preimenovanje stolpca primarnega ključa ni več obravnavano kot sprememba ključa (prej je to pri SQLite
  vodilo v napako ali v nepotrebno obnovo tabele)
* popravek (SQLite): če se tabela obnavlja in je hkrati preimenovan stolpec, se ta najprej preimenuje z RENAME COLUMN,
  tako da se popravijo tudi tuji ključi drugih tabel, pogledi in triggerji, ki ga uporabljajo (prej so ostali s starim
  imenom)

**Novo v 1.29.1 – popravek: COLLATE pri Firebirdu**
* pri spremembi tipa stolpca `ALTER TABLE … ALTER COLUMN … TYPE` ne vsebuje več `COLLATE` (Firebird ga tam ne
  sprejme); stolpec obdrži svojo collation
* `COLLATE` se v definiciji stolpca (nova tabela, nov stolpec) in parametra procedure doda le pri besedilnih tipih in
  domenah, nikoli pri številih, datumih ali binarnih BLOB-ih
* sprememba collation ali nabora znakov obstoječega stolpca se izvede s postopkom zamenjave stolpca (nov stolpec z
  novo collation, kopiranje, preklop, obnova pogledov, procedur …), saj je z ALTER TABLE ni mogoče narediti
* popravljena pretvorba besedila v število v triggerju za sprotno usklajevanje, kadar se stolpec imenuje npr. `S`
  (ime se je zamenjalo tudi znotraj besede `SIMILAR`)

**Novo v 1.29 – spremembe strukture, ki jih baza ne zna narediti neposredno**
* pred uveljavitvijo sprememb tabele program preveri, ali jih baza sprejme z enim ALTER-jem; če jih ne (krajšanje
  VARCHAR-ja, sprememba tipa ali merila, tip stolpca v PK/FK/UNIQUE, preimenovanje ali brisanje stolpca, ki ga
  uporabljajo pogled, trigger, procedura ali izračunan stolpec, NOT NULL nad stolpcem z NULL-i …), na to opozori in
  namesto ALTER-ja pripravi celoten postopek – viden že v zavihku DDL (changes)
* ugotovitve s podatki: koliko vrstic je predolgih, izven obsega ali jih ni mogoče pretvoriti, z vzorcem vrstic in
  gumbom za prikaz vseh v SQL urejevalniku; izbereš, kaj naj se zgodi (ustavi – podatke popravim sam, skrajšaj,
  nastavi NULL, vpiši vrednost); dokler ni odločeno, se postopek ne more zagnati
* postopek za delo med uporabo baze (Firebird): nov stolpec, trigger, ki ga sproti usklajuje s spremembami drugih
  uporabnikov, kopiranje v paketih s commitom po vsakem paketu (velikost paketa nastavljiva), preverjanje kopije,
  kratek preklop in ponovna izdelava odvisnih objektov (pogledi, triggerji, procedure, indeksi, omejitve) z novimi
  imeni; PostgreSQL in MS SQL naredita spremembo v eni transakciji s časovno omejitvijo zaklepanja, MySQL/MariaDB
  odstrani in obnovi tuje ključe, SQLite tabelo varno prezida (ohrani COLLATE, CHECK, UNIQUE, izračunane stolpce,
  indekse, triggerje in poglede ter pred COMMIT preveri tuje ključe)
* stolpci, povezani s tujim ključem, sledijo spremembi tipa (pri Firebirdu in MySQL obvezno, drugje izbirno)
* pri izgubi podatkov se privzeto najprej naredi varnostna tabela `<TABELA>_BAK_llllmmdd_uumm` s ključem in starimi
  vrednostmi
* postopek se izvaja korak za korakom ali v celoti, z vidnim stanjem vsakega koraka in SQL-om; pred zagonom se celotna
  skripta (z izvorno kodo vseh odstranjenih objektov) shrani v `~/.datakrator/migrations`; če se ustavi pred
  preklopom, en gumb odstrani vse dodano; skripto lahko odpreš tudi v SQL urejevalniku
* preizkušeno na Firebird 3, PostgreSQL 16, MariaDB 10.11 in SQLite; MS SQL in Oracle še nista preizkušena na pravem
  strežniku; pri Firebirdu morajo programi, ki so bili med preklopom povezani, ponovno vzpostaviti povezavo

**Novo v 1.28 – preimenovanje aliasov v SQL urejevalniku**
* ko spremeniš alias tabele v FROM / JOIN / UPDATE / DELETE, se spremenijo tudi vsa sklicevanja nanj v istem stavku
  (`k.naziv` → `ku.naziv` v SELECT, ON, WHERE, ORDER BY …)
* deluje tudi, če alias najprej v celoti izbrišeš in vpišeš novega, če tabeli, ki aliasa nima, dodaš alias
  (`kupci.naziv` → `k.naziv`) in če alias odstraniš (sklicevanja dobijo ime tabele)
* preimenovanje se izvede, ko je urejanje aliasa končano – kazalka zapusti alias, urejevalnik izgubi fokus, poizvedbo
  zaženeš (Ctrl+Enter, F5, F9, Run), shraniš ali preklopiš v Design – zato npr. tipkanje »where« za tabelo ne
  spreminja ničesar; sprememba je en korak razveljavitve (Ctrl+Z), v vrstici stanja je izpisano število sprememb
* nedotaknjeni ostanejo nizi, komentarji, imena shem in drugi stavki skripte; če je novi alias že uporabljen ali je
  stari uporabljen za več tabel, se sklicevanja ne preimenujejo (opozorilo v vrstici stanja)

**Novo v 1.27 – navigator**
* tip baze je viden tudi pri povezavah, ki niso povezane: logotip v barvah in sivo oznako tipa (npr. firebird) na
  desni; ko je povezava vzpostavljena, je oznaka zelena
* večje, izrazitejše puščice za odpiranje povezav, tipov objektov in objektov
* število sistemskih tabel se izračuna v ozadju, kot pri ostalih tipih objektov, in je vidno, še preden skupino odpreš
* popravek: dvoklik na povezavo, ki ni povezana, jo poveže in tudi odpre (prej je ostala zaprta); povezava se ob
  več hkratnih klikih vzpostavi samo enkrat

**Novo v 1.26.3**
* odstranjena možnost lastnih ikon v mapi `~/.datakrator/db-icons` in napis o njej v nastavitvah povezave;
  uporabljajo se samo logotipi, vgrajeni v program (obvestilo o blagovnih znamkah ostane)

**Novo v 1.26.2**
* vgrajeni logotipi proizvajalcev za Firebird, Microsoft SQL Server, MySQL, PostgreSQL, Oracle, Microsoft Access,
  SQLite in dBase (ODBC ostane z narisano ikono); logotipi so na svetli ploščici, da so vidni tudi v temni temi;
  pri SQLite in dBase je uporabljen le simbol (pero, rdeči »d«), ker besedilo pri majhni velikosti ni berljivo

**Novo v 1.26.1**
* logotipi tipov baz so lahko vgrajeni v program (brez ločenih slikovnih datotek): `python tools/embed_db_icons.py
  <mapa>` zapiše slike iz mape (firebird.svg, mssql.png, …) v `web/static/js/dbicons.js`
* obvestilo o blagovnih znamkah v Help ▸ About (z ikonami podprtih baz), v oknu povezave in spodaj v README

**Novo v 1.26 – čarovnik za izvoz, nastavitve povezave**
* izvoz podatkov je čarovnik v štirih korakih: **Format** (kartice z ikonami formatov) → **Rows & columns** →
  **Options** → **Preview & export**; vsak korak odpreš tudi neposredno s klikom v vrstici korakov, ki kaže izbrani
  format ter število vrstic in stolpcev; Export deluje iz vsakega koraka; korak s težavo (npr. manjka ključ) je
  označen, sporočilo ima gumb za skok nanj
* seznam stolpcev kaže primarni ključ (PK), izračunani stolpec mreže (ƒx, s formulo), stolpec, ki ga izračuna
  baza (computed, z izrazom), samodejno ustvarjeno vrednost (auto) in privzeto vrednost (Default); stolpci, ki jih
  izračuna baza, so pri SQL skripti samodejno izpuščeni (INSERT/UPDATE vanje ne more pisati) in se pri drugih
  formatih vrnejo
* nastavitve povezave: na dnu se pokaže vrstica »More settings below: …« z imeni razdelkov, ki so še nižje; klik
  pomakne na naslednji razdelek
* Browse… odpre sistemsko okno za izbiro datoteke ali mape (Windows, macOS; Linux z namizjem) prek PySide6 ali
  tkinter v ločenem procesu; kjer to ni mogoče, ostane vgrajeno okno
* lastne ikone tipov baz (npr. logotipi proizvajalcev): slike z imenom tipa (firebird.png, mssql.svg, postgres.png,
  mysql.png, oracle.png, sqlite.png, access.png, dbase.png, odbc.png) v mapi `~/.datakrator/db-icons`; okno
  povezave kaže pot do mape in jo ob vsakem odpiranju prebere znova

**Novo v 1.25 – nastavitve povezave, gumb Export**
* novo okno nastavitev povezave: levo seznam tipov baz z ikonami in kratkim opisom, desno nastavitve, razdeljene v
  razdelke (Server, Database, Sign-in, Options, Behaviour), z razlagami pod polji; vrednosti, vpisane pri enem
  tipu baze, ostanejo, če se med izbiranjem vrneš nanj
* polja z nespremenljivim naborom vrednosti (Transaction isolation, SSL mode, Authentication, Mode) so spustni
  seznami; polja s predlaganimi vrednostmi (Character set, Code page, ODBC driver) imajo gumb ▾ s seznamom vseh
  vrednosti (tudi Alt+↓ / F4, puščice in Enter), vanje pa lahko vpišeš tudi drugo vrednost; MySQL Character set
  ima zdaj seznam
* Browse… pri datoteki baze (prikaže samo datoteke tega tipa, npr. .fdb, .db, .accdb) in pri mapi (DBF)
* ikone tipov baz tudi na kartici povezave na začetni strani in v navigatorju
* mreža podatkov: izrazit gumb **⇩ Export** z napisom; gumb Copy selection je odstranjen (kopiranje ostane s Ctrl+C
  in v kontekstnem meniju)

**Novo v 1.24.1**
* Firebird: podatki, ki jih med delom vpiše in potrdi (commit) drug program, so zdaj vidni ob osvežitvi (↻ / F5) –
  prej je gonilnik firebird-driver (Firebird 3+) glavno transakcijo odprl v načinu SNAPSHOT, ki do konca transakcije
  kaže podatke, kot so bili ob njenem začetku; ker se transakcija ob samodejnem potrjevanju potrdi le z
  COMMIT RETAINING, je trajala do ponovne povezave
* nova nastavitev povezave Firebird **Transaction isolation**: read committed (privzeto – vsak stavek vidi zadnje
  potrjene podatke), snapshot, snapshot table stability

**Novo v 1.24 – izvoz podatkov**
* v vseh pregledih podatkov (podatki tabele ali pogleda in rezultati poizvedb) gumb ⇩ v orodni vrstici mreže,
  v kontekstnem meniju celice (Export… / Export the selection…) ali Ctrl+Shift+E odpre okno za izvoz
* katere vrstice: vse (preostale vrstice se najprej preberejo s strežnika), samo naložene, vrstice od–do ali samo
  označene celice (takrat so izbrani tudi samo označeni stolpci); upoštevajo se filtri, iskanje in razvrstitev mreže
* stolpci: izbira s kljukicami (tudi skriti in izračunani stolpci), vrstni red s puščicama ▲▼, gumbi All / None / Visible
* formati:
  * **SQL skripta** – INSERT (tudi več vrstic v enem INSERT), UPDATE … WHERE ključ ali INSERT OR UPDATE za izbrano
    narečje (SQLite/PostgreSQL `ON CONFLICT`, MySQL `ON DUPLICATE KEY UPDATE`, Firebird `UPDATE OR INSERT … MATCHING`,
    MS SQL/Oracle/standard `MERGE`); ključne stolpce označiš v seznamu stolpcev (privzeto primarni ključ); ciljna
    shema in tabela, navajanje imen, COMMIT na vsakih N vrstic, po želji CREATE TABLE
  * **Excel (.xlsx)** – prave številke in datumi (oblika datuma po nastavitvah Data display), zamrznjena prva vrstica,
    AutoFilter, širine stolpcev
  * **besedilo z ločilom (CSV)** – podpičje, vejica, tabulator, | ali poljubno ločilo, narekovaji, decimalna vejica ali
    pika, zapis NULL, konec vrstic, kodiranje UTF-8 (z BOM ali brez) ali Windows-1250
  * **besedilo fiksne širine** – širine samodejno ali nastavljene za vsak stolpec, številke poravnane desno
  * **XML** – stolpci kot elementi ali atributi, NULL izpuščen / prazen element / `xsi:nil`
  * **JSON** – tabela objektov, stolpci + vrstice ali JSON Lines
  * dodatno še **HTML tabela** in **Markdown tabela**
* vrednosti v izvorni obliki (ISO datumi) ali tako, kot so prikazane v mreži; sprotni predogled prvih vrstic
* izvoz v datoteko, kopiranje v odložišče ali (za SQL) odpiranje skripte v novem urejevalniku SQL; nastavitve vsakega
  formata se zapomnijo
* 300.000 vrstic: Excel v ~6 s, CSV v ~1 s

**Novo v 1.23.2 – poraba pomnilnika** (meritev: `python3 tools/measure_memory.py`)
* zaprti zavihki z rezultati se zdaj sprostijo iz pomnilnika (od 1.23 jih je zadrževala nastavitev prikaza podatkov –
  vsak zaprt zavihek s 300.000 vrsticami je ostal v pomnilniku, ~70 MB); zadnji urejevalnik SQL ne zadržuje več
  zaprtega zavihka
* Load all pri zelo velikih tabelah (nad ~120.000 vrstic) ni nikoli končal – popravljeno; nalaga po 20.000 vrstic
  naenkrat in sproti kaže število naloženih
* strežnik: pri velikih rezultatih SQLite (nad 20.000 vrstic) ne drži več vseh preostalih vrstic v pomnilniku, ampak
  naslednjo stran prebere znova (LIMIT/OFFSET); datoteka baze ostaja odklenjena; že poslanih vrstic ne hrani več
  (odprta tabela s 300.000 vrsticami: strežnik 33 MB namesto 179 MB)

**Novo v 1.23.1**
* Data display: cela in decimalna števila imajo ločene nastavitve – vsaka svoj znak za ločilo tisočic; opozorilo o
  enakem ločilu tisočic in decimalnem ločilu velja le za decimalna števila (prej se je napačno pokazalo že ob
  vklopu ločila tisočic pri celih številih); izbira znaka je onemogočena, dokler ločilo tisočic ni vklopljeno
* obliko datuma in časovnega žiga izbereš s seznama najpogostejših oblik (s primerom prikaza ob vsaki), lastno
  obliko pa vpišeš z izbiro Custom…

**Novo v 1.23 – premikanje zavihkov, prikaz podatkov**
* zavihke (okna) lahko premikaš z miško: primeš zavihek in ga povlečeš na novo mesto (ob robu vrstice se zavihki
  sami pomikajo); vrstni red se shrani v delovno okolje
* File ▸ Settings ▸ **Data display** – privzet prikaz stolpcev glede na tip:
  * cela števila: ločilo tisočic da/ne
  * decimalna števila: ločilo tisočic da/ne, znak za ločilo tisočic (pika, vejica, presledek, opuščaj), znak za
    decimalno ločilo (vejica, pika), število decimalk (po tipu stolpca, npr. NUMERIC(10,2) → 2, ali vedno 0–8)
  * datumi in časovni žigi: oblika (yyyy, yy, mm, m, dd, d, hh, h, nn – minute, ss, fff), s seznamom pogostih oblik
  * sproten primer prikaza in opozorilo, če sta ločilo tisočic in decimalno ločilo enaka; odprte mreže se takoj
    osvežijo. Spremeni se le prikaz – urejanje, kopiranje, razvrščanje in filtri delajo s pravimi vrednostmi;
    izračunani (ƒx) stolpci ohranijo svoj format. Privzete nastavitve prikazujejo podatke kot doslej.

**Novo v 1.22.1**
* gumba ‹ › in ▾ ob zavihkih sta bolj vidna (večja, krepka, osenčena); ▾ prikazuje še število odprtih zavihkov
* glavni meni **Window**: vsa odprta okna (izbira okno prikaže; aktivno je označeno z ●), **Show Start page**, če je
  začetna stran zaprta, in **Close all windows except the active one**

**Novo v 1.22 – zavihki in prikaz povezave**
* popravek: pri večjem številu odprtih zavihkov se je celotna stran premaknila v levo in navigator je izginil z
  zaslona (vrstica zavihkov je razširila stran, izbira zavihka pa jo je pomaknila); zdaj se premika le vrstica zavihkov
* ko zavihki ne gredo v vrstico, se prikažeta gumba **‹ ›** za pomik zavihkov (tudi kolešček miške nad zavihki);
  gumb **▾** odpre seznam vseh odprtih zavihkov (s povezavo in oznako aktivnega) – izbrani zavihek se aktivira in
  pomakne v vidno polje
* povezava trenutnega zavihka je spodaj desno prikazana kot dobro vidna značka: zelena (povezano), oranžna z oznako
  MANUAL TRANSACTION (ročne transakcije), rdeča (ni povezave); ime povezave je poudarjeno

**Novo v 1.21.2**
* meni tabele v SQL Designu: »Add all columns to the grid« in »Remove all columns from the grid« sta drug za drugim,
  »Add related table« je tik nad »Remove table«

**Novo v 1.21 – SQL Design**
* kontekstni meni tabele (tudi pogleda in stored procedure): **Bring to front** / **Send to back** nastavita vrstni
  red prekrivanja okvirjev (Z-order); vrstni red se shrani v delovno okolje, na vrstni red tabel v SQL ne vpliva
* odprt kontekstni meni se zapre, ko začneš premikati tabelo (ali vleči stolpec)
* **Remove all columns from the grid** – odstrani vse stolpce te tabele iz mreže (s pogoji in razvrščanjem);
  povezave (JOIN) ostanejo; onemogočeno, če tabela v mreži nima stolpcev

**Novo v 1.20.1**
* Firebird: privzete vrednosti vhodnih parametrov se zdaj preberejo tudi takrat, ko jih baza hrani pri implicitni
  domeni parametra (RDB$FIELDS) in ne pri parametru – prej se v takem primeru niso prikazale
* urejevalnik parametrov: stolpec Default je takoj za Not null (kot pri stolpcih tabele); tabela je široka toliko kot
  njena vsebina – brez praznega prostora med gumboma ▲▼ in imenom, polja imajo stalne širine

**Novo v 1.20 – parametri stored procedur**
* urejevalnik procedure ima zavihka **Source** in **Parameters**: vhodne in izhodne parametre urejaš kot stolpce
  tabele (dodajanje, brisanje, vrstni red ▲▼, ime, tip, dolžina/natančnost, skala); vsaka sprememba sproti
  prepiše seznam parametrov v izvorni kodi, telo procedure ostane nespremenjeno; ob vrnitvi na Parameters se
  parametri znova preberejo iz kode (ročni popravki v kodi se upoštevajo)
* Firebird – vsi atributi parametrov: podatkovni tip ali domena, **TYPE OF** domena (tip brez omejitev domene),
  **TYPE OF COLUMN** tabela.stolpec, **NOT NULL**, **CHARACTER SET** (le pri znakovnih tipih), **COLLATE**,
  privzeta vrednost (**le vhodni** parametri – izhodni je ne morejo imeti) in **opis** (shrani se s
  `COMMENT ON PARAMETER` po shranjevanju procedure)
* PostgreSQL: način (IN / OUT / INOUT / VARIADIC), ime, tip, privzeta vrednost; SQL Server: ime, tip, privzeta
  vrednost, OUTPUT, READONLY
* popravek: DDL Firebird procedure je doslej izpustil NOT NULL, privzete vrednosti, COLLATE, CHARACTER SET in TYPE OF –
  ob shranjevanju so se te nastavitve izgubile
* SQL query Design: parametri procedure, ki imajo privzeto vrednost, se privzeto **izpustijo** iz klica
  (`FROM SEL_KUPCI(:MIN_ID)`); v oknu Arguments je pri njih stikalo **Use default** s prikazom privzete vrednosti.
  Če je za izpuščenim parametrom podan argument, se izpuščeni zapiše kot njegova privzeta vrednost (SQL Server:
  `DEFAULT`). SQL z manj argumenti se pravilno odpre v Designu.

**Novo v 1.19.1**
* število objektov v navigatorju se izračunava v ozadju: skupine se prikažejo takoj, števila (med štetjem »…«) pa
  sproti, skupino za skupino; navigator in ostali del programa sta medtem normalno uporabna, skupina, odprta med
  štetjem, takoj prikaže svoje objekte in število

**Novo v 1.19 – število objektov v navigatorju**
* ob vsaki skupini objektov (Tables, Views, Procedures, Triggers …) je prikazano število objektov že preden skupino
  odpreš
* če je vpisan filter, je prikazano še število objektov, ki mu ustrezajo, npr. **3** / 4; skupine brez zadetkov so
  zatemnjene. Število se sproti posodablja ob spreminjanju filtra in ob osvežitvi skupine.

**Novo v 1.18.1**
* ob odpiranju seznama povezane tabele (Ctrl+preslednica ali ▾) so prikazane samo vrstice, ki ustrezajo vrednosti v
  polju (tudi pri celici, ki se šele začne urejati); vrstica s trenutno vrednostjo je izbrana

**Novo v 1.18 – Ctrl+preslednica v seznamih povezanih tabel**
* Ctrl+preslednica (ali ▾) odpre seznam povezane tabele z iskanjem samo po enem (ključnem) stolpcu; pri odprtem
  seznamu Ctrl+preslednica (ali ▾) preklaplja med iskanjem po vseh stolpcih in iskanjem samo po ključnem stolpcu.
  Glava seznama vedno pove, po čem se išče in kam preklopi Ctrl+preslednica. Enako v tabelah in pri vnosu parametrov.

**Novo v 1.17.1**
* stolpci v seznamu povezane tabele so v enakem vrstnem redu kot v pregledu podatkov te tabele – izračunani stolpci so
  na mestu, kamor so bili vstavljeni (»Insert after column« ali premik stolpca)

**Novo v 1.17 – izračunani stolpci v seznamih povezanih tabel**
* če ima povezana tabela v pregledu podatkov nastavljene izračunane (ƒx) stolpce, so prikazani tudi v seznamu za vnos v
  stolpec s tujim ključem (pri tipkanju in s Ctrl+preslednica), v predogledu povezane vrstice in v seznamu pri vnosu
  parametrov, povezanih s tujim ključem ali primarnim ključem; izračunajo se z istim formatom kot v tabeli, deluje
  tudi lookup v druge tabele (npr. `COUNTIF(narocila[kupec_id]; [@id])`)
* ƒx stolpci so v seznamu označeni in obarvani; prikazani so, iskanje pa poteka le po stolpcih tabele v bazi
  (izračunani stolpci niso shranjeni v bazi). Stolpec, ki ga v seznamu ni mogoče izračunati (npr. ker uporablja BLOB
  stolpec), se izpusti.

**Novo v 1.16 – lookup v izračunanih stolpcih (kot v Excelu)**
* nove funkcije v formulah izračunanih stolpcev: **XLOOKUP**, **VLOOKUP**, **LOOKUP**, **MATCH**, **XMATCH**, **INDEX**
  (argumenti in privzete vrednosti kot v Excelu, tudi `;` kot ločilo)
* obseg je lahko stolpec istega rezultata (`[Stolpec]`) ali stolpec **druge tabele v bazi** v obliki Excelovih
  strukturiranih sklicev: `Tabela[Stolpec]`, `Tabela[[Prvi]:[Zadnji]]` ali cela `Tabela` (npr. pri VLOOKUP), npr.
  `=XLOOKUP([@kupec_id]; kupci[id]; kupci[naziv]; "?")`, `=VLOOKUP([@kupec_id]; kupci; 3; FALSE)`,
  `=INDEX(artikli[naziv]; MATCH([@artikel_id]; artikli[id]; 0))`; tudi `SUM(kupci[popust])` ipd.
* podatki druge tabele se naložijo enkrat (do 200.000 vrstic, brez BLOB stolpcev) in se ob osvežitvi tabele
  naložijo znova; iskanje po ključu je indeksirano (hitro tudi pri velikih tabelah); ključi kot število ali besedilo
  se ujemajo med seboj, besedilo brez razlikovanja velikih in malih črk
* match_mode kot v Excelu: 0 natančno, -1 natančno ali naslednja manjša, 1 natančno ali naslednja večja, 2 nadomestni
  znaki (* ?); search_mode -1 išče od konca; neobstoječa tabela ali stolpec → `#REF!`, ni zadetka → `#N/A`
* code completion v urejevalniku formul ponudi tabele baze, po `Tabela[` pa njene stolpce; predogled prikaže že
  izračunane vrednosti iz druge tabele; lookup deluje v pregledu tabele in v rezultatih poizvedb

**Novo v 1.15 – preverjanje SQL pred vnosom parametrov**
* pri poizvedbi s parametri program pred odpiranjem okna za parametre preveri pravilnost SQL – stavek se prevede na
  strežniku, ne izvede pa se (SQLite: EXPLAIN, Firebird: prepare, PostgreSQL: PREPARE/DEALLOCATE v savepointu,
  SQL Server: SET NOEXEC ON). Preverijo se skladnja ter obstoj tabel in stolpcev.
* če SQL ni pravilen, se okno s parametri ne odpre: napaka se izpiše v sporočilih poizvedbe, v statusni vrstici in
  obvestilu, napačen stavek pa je označen v urejevalniku
* pri skriptih se preverijo vsi stavki do prvega DDL stavka (CREATE/ALTER/DROP …), saj so lahko naslednji odvisni od njega

**Novo v 1.14.1**
* okno s parametri: polje z vrednostjo ima vedno dovolj prostora (stalne širine stolpcev, okno širše); brskalnikov
  seznam nazadnje vnesenih vrednosti je odstranjen (prejšnje vrednosti so na voljo v »Saved sets«)

**Novo v 1.14 – parametri**
* parameter, ki se primerja s stolpcem **primarnega ključa** (npr. `WHERE k.id = :id`), omogoča izbiro vrstice iz te
  tabele enako kot pri tujem ključu (tipkanje išče po ključu, Ctrl+preslednica ali ▾ po vseh stolpcih)
* če je stolpec definiran z **domeno**, se tip parametra določi iz podatkovnega tipa domene (Firebird, PostgreSQL;
  pri SQL Serverju iz osnovnega tipa uporabniškega tipa); v oknu je prikazano ime domene in njen tip
* popravki: Enter med nalaganjem seznama povezane tabele počaka na seznam (ne izbere več stare vrstice); v oknu za
  datoteke se pot med tipkanjem ne prepiše več

**Novo v 1.13 – SQL urejevalnik in query builder**
* okno s parametri: pri tipih Date in Timestamp gumb s **koledarjem** (tudi Alt+↓ / F4); pri parametru, ki se primerja s
  stolpcem s tujim ključem, izbira iz **povezane tabele** enako kot v pregledu podatkov (tipkanje išče po ključu,
  Ctrl+preslednica ali ▾ preklopi na iskanje po vseh stolpcih, Enter izbere vrstico, drugi Enter zažene poizvedbo)
* code completion: vnos »* – all columns« je ponujen le v SELECT seznamu (ne v WHERE, ON, ORDER BY …)
* code completion v `JOIN … ON`: takoj po vnosu `ON ` (ali s Ctrl+preslednica) ponudi celotne pogoje iz tujih ključev
  med pridruženo tabelo in tabelami pred njo, npr. `n.kupec_id = k.id` (z aliasi); izbira vstavi cel pogoj
* **Open… ▾ / Save ▾**: datoteke se odpirajo in shranjujejo z dejansko potjo (Save shrani nazaj v isto datoteko,
  Save as…, Download…); seznam **nazadnje uporabljenih datotek** v meniju ▾ in v oknu Open (z brskanjem po mapah);
  nalaganje iz brskalnika je še vedno na voljo (Upload from this computer…). Dovoljene so datoteke .sql, .txt, .ddl.
* Design: »Add related table« je v meniju tabele takoj pod »Add all columns to the grid«
* lasten kontekstni meni v SQL urejevalniku (namesto sistemskega): Run, Undo/Redo, Cut/Copy/Paste/Delete, Select all,
  Code completion, Comment, Format, Change case, Copy as ▸, Paste from ▸, Open/Save

**Novo v 1.12 – parametri poizvedb**
* program sam določi tip parametra glede na stolpec, s katerim je primerjan (`k.id >= :od_id` → Integer,
  `datum BETWEEN :od AND :do` → Date, `naziv LIKE :ime` → Text …); upošteva tudi `IN (…)`, `CAST(:p AS …)`,
  `INSERT … VALUES`, `UPDATE … SET`, argumente procedur v FROM ter `FIRST/ROWS/LIMIT`. Pod imenom parametra je
  prikazan stolpec in njegov podatkovni tip; tip lahko ročno spremeniš (ročna izbira se zapomni). Nov tip Boolean.
* vsak zagon se shrani kot **komplet vrednosti** (enake vrednosti se ne podvajajo); v oknu za parametre izbereš
  komplet iz seznama **Saved sets** – ponujeni so kompleti z enakimi parametri iz vseh poizvedb (najprej popolni in
  poimenovani). Komplet lahko poimenuješ (**Save as…**) in tako trajno ohraniš ali izbrišeš (**Delete**).
  Kompleti so shranjeni v `~/.datakrator/param_sets.json` (zadnjih 60 nepoimenovanih).

**Novo v 1.11 – SQL urejevalnik in Design**
* parametri v obliki `:ime` (npr. `WHERE id >= :od_id`): pred zagonom se odpre okno za vnos vrednosti
  (tip Auto/besedilo/število/NULL); prazno = NULL. Vrednosti se shranijo pri poizvedbi (tudi v delovnem okolju) in
  se ob naslednjem zagonu ponudijo znova; zadnjih 12 vrednosti posameznega parametra je na voljo v seznamu.
  `:ime` v nizih, komentarjih, `::` pretvorbah in `:=` se ne šteje za parameter.
* Design: poleg tabel in pogledov tudi **selectable stored procedure** (Firebird) oz. tabelarične funkcije
  (PostgreSQL, SQL Server) – izhodni stolpci kot polja, argumenti v glavi okvirja (dvoklik ali desni klik ▸
  Arguments…); privzeto se vstavijo kot parametri `:IME`, ki jih program vpraša ob zagonu
* desni klik na tabelo v Designu ▸ **Add related table** – seznam tabel, povezanih s tujimi ključi (v obe smeri);
  izbrana tabela se doda skupaj s povezavo (JOIN)
* v okvirjih tabel v Designu je ob vsakem stolpcu prikazan podatkovni tip

**Novo v 1.10 – pregled in urejanje podatkov**
* logični stolpci (BOOLEAN, BIT …) so prikazani s potrditvenim poljem; klik ali preslednica preklopi vrednost
* datumska, časovna in timestamp polja: med urejanjem gumb ▦ (ali F4 / Alt+↓) odpre koledar z uro
  (Today/Now, NULL, OK)
* polja s tujim ključem: tipkanje odpre seznam vrstic povezane tabele (vsi stolpci), ki išče **samo po povezanem
  polju** (oznaka v glavi seznama, iskani stolpec je podčrtan); izbrana je le vrstica z enakim ključem, zato Enter
  vpiše natipkano vrednost. **Ctrl+preslednica** (ali ▾) preklopi na iskanje po vseh stolpcih; ↑↓ in Enter izbereta.
  Ob kratkem mirovanju miške nad poljem se pokaže povezana vrstica
* BLOB: v celici velikost, vrsta (PNG, JPEG, PDF, ZIP, besedilo …) in začetek besedila; dvoklik ali ⊙ odpre
  pregledovalnik (slika, besedilo, hex) s prenosom vsebine
* dvoklik na celico zdaj zanesljivo odpre urejanje

**Novo v 1.9**
* vrstni red stolpcev v strukturi: # · ▲▼ · PK · Identity · Name · Type · Length · Scale · Not null · Default ·
  Computed by · Character set · Collation · Description
* naslovna vrstica tabel v strukturi in vrstica z gumbom »+ Column« ostaneta vidni pri pomikanju po dolgih seznamih
* Description: gumb … odpre večje okno za daljši opis

**Novo v 1.8 – urejanje strukture tabele**
* stolpec PK je drugi, takoj za zaporedno številko
* Firebird: stolpci **Character set**, **Collation** (seznam kolacij izbranega nabora) in **Description**
  (`ALTER … TYPE … CHARACTER SET … COLLATE …`, `COMMENT ON COLUMN`)
* Firebird: seznam indeksov ne prikazuje indeksov primarnega ključa, tujih ključev in omejitev UNIQUE
* Firebird: zavihek **Constraints** za urejanje omejitev **UNIQUE** in **CHECK** (dodajanje, spreminjanje = DROP + ADD,
  brisanje; pri novi tabeli gredo v `CREATE TABLE`)
* Default: gumb ▾ ponudi kontekstne spremenljivke in funkcije, primerne za tip stolpca (npr. Firebird DATE:
  CURRENT_DATE, 'TODAY', 'TOMORROW', 'YESTERDAY', 'NOW'; TIMESTAMP: CURRENT_TIMESTAMP, LOCALTIMESTAMP …;
  VARCHAR: CURRENT_USER, CURRENT_ROLE; INTEGER: CURRENT_CONNECTION, CURRENT_TRANSACTION) – za vse podprte baze
* Computed by (in pogoji CHECK): gumb … odpre večje okno z urejevalnikom, dopolnjevanjem kode (stolpci, funkcije,
  ključne besede) in gumbom **Validate**, ki izraz preveri v bazi (`SELECT izraz FROM (SELECT CAST(NULL AS tip) AS stolpec …) WHERE 1 = 0`
  – nič se ne prebere in nič ne spremeni)

**Novo v 1.7**
* gumb **New…** je samo še v izbirnem oknu menija Editors (obrazci objektov imajo le izbirnik imena)
* obrazec za **novo tabelo** ima enake zavihke kot obstoječa tabela: Columns, **Indexes, Foreign keys, Triggers** in DDL;
  tuji ključi gredo v sam `CREATE TABLE` (deluje tudi na SQLite), indeksi in prožilci pa takoj za njim v isti skripti

**Novo v 1.6**
* Settings ▸ SQL formatting: izbira **JOIN lines** – zamaknjeni pod FROM ali brez zamika (poravnani s FROM);
  upošteva jo tudi SQL iz pogleda Design
* vsi obrazci objektov (tabela, pogled, procedura, funkcija, prožilec, sekvenca, domena, …) imajo levo zgoraj
  **izbirnik imena** z iskanjem po vseh objektih istega vrste in gumb **＋ New…** za nov objekt
* meni **Editors** odpre isti obrazec kot dvoklik v navigatorju: najprej izbira objekta (z iskanjem) ali **New…**;
  v meniju je tudi **New query (SQL editor)** (Ctrl+Alt+N)
* odpiranje in shranjevanje datotek SQL (**Open file… / Save file**) je v orodni vrstici urejevalnika SQL

**Novo v 1.5**
* **delovno okolje** (odprte povezave in zavihki z vsebino: besedilo SQL in pogled Design, WHERE in število vrstic
  tabel, neshranjena koda objektov, odprti urejevalniki) se med delom in ob zapiranju samodejno shranjuje v
  `~/.datakrator/workspaces.json` in se ob zagonu obnovi (gesla, ki niso shranjena, program vpraša; zavihki povezav,
  ki se ne povežejo, počakajo in se odprejo ob kasnejši povezavi)
* **glavni meni** v naslovni vrstici: File, Edit, Editors, Help
  * File: nova povezava / poizvedba, odpri / shrani datoteko SQL, **Save workspace (as…)**, **Open workspace ▸**,
    Manage workspaces…, **Settings…**, zapiranje zavihkov
  * Edit: Undo / Redo, Cut / Copy / Paste / Select all, Comment, **Format SQL** (Ctrl+Shift+F), UPPER / lower case,
    Copy as / Paste from
  * Editors: urejevalnik za vsako vrsto objektov baze (Table, View, Procedure, Function, Trigger, Sequence, Domain,
    Package …) – seznam obstoječih objektov z iskanjem in gumb **＋ New** za nov objekt; domene (Firebird, PostgreSQL)
    imajo obrazec (tip, dolžina, Not null, Default, Check) z DDL samo sprememb (`ALTER DOMAIN …`)
* **Settings**: General (samodejno shranjevanje / obnova okolja, tema), **SQL formatting** (velikost črk ključnih besed
  in funkcij, zamik, nova vrstica / prazna vrstica / elementi v svojih vrsticah / vsebina v novi vrstici za vsak blok
  WITH, SELECT, FROM, JOIN, WHERE, GROUP BY, HAVING, ORDER BY, LIMIT, UNION, INSERT, VALUES, UPDATE, SET, DELETE,
  položaj vejic in AND/OR, JOIN, ON, CASE, podpoizvedbe, presledki okrog primerjav, aritmetike, vejic in oklepajev –
  s predogledom) in **Copy as / Paste from**. Oblikovanje uporablja urejevalnik SQL (gumb { } Format, Ctrl+Shift+F)
  in pogled Design. Proceduralna koda (BEGIN … END) in skripte s `SET TERM` / `DELIMITER` / `GO` obdržijo svojo obliko.
* polje »Filter objects…« in druga polja programa brskalniku ne ponujajo več shranjenih prijav / gesel

**Novo v 1.4**
* struktura stolpcev: potrditveno polje **PK je prvo**, izračunani stolpci imajo svoje polje **Computed by** (izraz);
  podprto za Firebird `COMPUTED BY`, MS SQL `AS (…)`, PostgreSQL/MySQL/Oracle/SQLite `GENERATED ALWAYS AS (…)` – Firebird
  izraz spremeni z `ALTER … COMPUTED BY`, ostale baze stolpec izbrišejo in dodajo znova
* brisanje vrstic v strukturi z rdečo ikono ⊖, razveljavitev z ↶
* seznam indeksov ne prikazuje več indeksov, ki jih baza ustvari za tuje ključe (Firebird `RDB$FOREIGN…`, MySQL)
* navigator: ikone le pri povezavi, shemi in skupinah objektov (skupina ima ikono svoje vrste objektov)
* dopolnjevanje kode: prvi predlog v seznamu stolpcev je **»* – all N columns«**, ki vstavi vse stolpce (`k.id, k.naziv, …`)
* **Copy as / Paste from** v urejevalniku SQL: SQL (izbor ali vse) kopira kot niz v programskem jeziku in obratno – iz kode
  vzame SQL (tudi samodejno prepoznavanje jezika). Vgrajeni: C#, C# verbatim, Java, Java text block, JavaScript/TypeScript,
  Python, Delphi/Pascal, Delphi `SQL.Add`, PHP, VB.NET, C/C++, Go. V nastavitvah (⚙) lahko jezike dodajate, urejate
  (začetek, začetek/konec vrstice, prelom, ubežna zaporedja, enovrstični ali večvrstični niz), izberete privzetega
  (Ctrl+Shift+C / Ctrl+Shift+V) in sproti vidite predogled ter preverjanje, ali »Paste from« vrne enak SQL
* **Design** – grafično urejanje poizvedbe kot v Accessu: tabele povlečete ali dvokliknete s seznama, stiki se ustvarijo
  iz tujih ključev ali z vlečenjem stolpca na stolpec, klik na črto odpre lastnosti stika (INNER / LEFT / RIGHT / FULL);
  spodaj mreža Field / Table / Alias / Total (Σ: Group By, Sum, Avg, Min, Max, Count, Expression, Where) / Sort / Show /
  Criteria / Or. Kriteriji kot v Accessu (`>10`, `Ljubljana`, `Lj*`, `Null`, `between 1 and 5`); ista vrstica = AND, vrstice = OR.
  Vsaka sprememba sproti zapiše SQL, obstoječ SELECT se ob preklopu prebere v načrt (WITH, UNION, podpoizvedbe v FROM,
  LIMIT in zapleteni stiki ostanejo v besedilnem načinu)

**Delo s podatki v mreži (v1.2)**
* **premikanje stolpcev** z vlečenjem glave (ali »Premakni na začetek/konec« v meniju ▾) in **širina** z vlečenjem roba
  (dvoklik = samodejna širina); vrstni red in širine se zapomnijo za vsako tabelo
* v glavi vsakega stolpca je **tip polja** (npr. `VARCHAR(80)`, `NUMERIC(10,2)`; pri poizvedbah število/besedilo/datum),
  🔑 označuje primarni ključ, ↗ tuji ključ
* **orodna vrstica**: ⏮ ⏭ (na začetek / na konec tabele – ⏭ naloži tudi preostale vrstice),
  razvrsti A↓ Z↓, filtriraj po izbrani vrednosti / izključi vrednost, počisti filtre, samodejna širina vseh stolpcev,
  prikaži skrite, ƒx nov stolpec, kopiraj, CSV
* **Najdi stolpec** (Ctrl+G): vpišite del imena, izberite in prikaz se premakne na ta stolpec
* **urejanje podatkov**: dvoklik, F2 ali kar tipkanje; Delete = NULL, Insert = nova vrstica, Ctrl+Delete = označi za brisanje.
  Spremenjene celice so rumene, nove vrstice zelene, izbrisane prečrtane. **Nič se ne zapiše takoj** – šele **✔ Commit**
  pošlje vse spremembe v eni transakciji (če katera ne uspe, se razveljavijo vse); **↺ Rollback** jih zavrže; gumb **SQL**
  pokaže ukaze, ki se bodo izvedli. Vrstice se prepoznajo po primarnem ključu.
* **tuji ključi**: v celici s tujim ključem klik na ↗ (ali Ctrl+klik) odpre povezano tabelo (če še ni odprta) in se postavi
  na povezan zapis; če ta ni med naloženimi vrsticami, se tabela filtrira nanj
* **master–detail**: **⇲ Detail ▾** ponudi tabele, ki se sklicujejo na trenutno tabelo; izbrana se odpre v spodnjem podoknu
  in se ob vsakem premiku v masterju filtrira (na strežniku). Nova vrstica v detailu samodejno dobi ključ masterja.
  Kot detail lahko povežete tudi poljuben drug odprt zavihek (»Poveži odprt zavihek kot detail…«, stolpce izberete sami).

**Urejanje strukture**
* tabele – zavihek **Struktura**: dodajanje, preimenovanje, sprememba tipa, NULL/NOT NULL, privzete vrednosti in brisanje
  stolpcev, primarni ključ, indeksi, tuji ključi, preimenovanje tabele, seznam prožilcev; vse spremembe se zberejo, pred
  izvedbo pa se pokaže ustrezna ALTER skripta za izbrano bazo (lahko jo uredite)
* nova tabela – oblikovalnik (desni klik na »Tabele« → Nova tabela…)
* pogledi – zavihek **Definicija**; procedure, funkcije, prožilci, paketi – urejanje kode in Uveljavi;
  sekvence, domene, izjeme, sinonimi, indeksi – urejanje DDL in »Izvedi DDL«

**Sistemski objekti** – stikalo »sistemski objekti« v navigatorju prikaže sistemske tabele (Firebird `RDB$`/`MON$`,
SQLite `sqlite_master`, MS SQL `sys`, Access `MSys*`) in sistemske sheme (PostgreSQL `pg_catalog`, `information_schema`,
MySQL `mysql`/`sys`/`performance_schema`, Oracle sistemski uporabniki). Sistemske tabele so samo za branje.

**SQL poizvedbe** – urejevalnik z barvanjem, številkami vrstic, samodejnim zamikom, Ctrl+/ komentarji in
**dopolnjevanjem kode** (Ctrl+Space, samodejno po 2 črkah in po piki): ključne besede in funkcije baze, tabele, pogledi,
procedure, sheme in **stolpci glede na alias** (`SELECT k.| FROM kupci k`). Ctrl+Enter izvede stavek pod kazalcem, Ctrl+Shift+Enter
celo skripto (več rezultatov v zavihkih), načrt izvajanja, prekinitev, privzeta shema, autocommit/Commit/Rollback, odpiranje in
shranjevanje .sql.

**Procedure in funkcije** – zavihek z izvorno kodo (urejanje in »Uveljavi«) ter oknom za zagon s pripravljenim klicem
(`EXEC`, `CALL`, `SELECT * FROM proc` …); rezultat se prikaže v enaki Excel mreži. Prožilci, paketi, pogledi … se urejajo enako.

---

## Namizna aplikacija

Napisana v Pythonu s PySide6 (Qt), deluje na Windows, Linux in macOS.

## Podprte baze

| Baza | Python gonilnik | Opombe |
|---|---|---|
| **Firebird / InterBase** | `firebird-driver` (FB 3+) ali `fdb` (FB 2.5) | potrebna je knjižnica `fbclient` (namesti se s Firebird strežnikom/clientom); podpira tudi embedded |
| **Microsoft SQL Server** | `pyodbc` + *ODBC Driver 18 for SQL Server* (ali `pymssql`) | SQL in Windows avtentikacija, instance (`SQLEXPRESS`) |
| **MySQL / MariaDB** | `pymysql` (ali `mysql-connector-python`) | |
| **PostgreSQL** | `psycopg2-binary` (ali `psycopg` 3) | |
| **Oracle** | `oracledb` | »thin« način, Oracle Client ni potreben; SYSDBA/SYSOPER |
| **Microsoft Access** (.mdb/.accdb) | `pyodbc` + *Microsoft Access Database Engine* | samo Windows; bitnost ACE gonilnika = bitnost Pythona |
| **dBase / FoxPro (DBF)** | vgrajeno | mapa z .dbf datotekami = baza, poln SQL, zapisovanje nazaj v DBF |
| **SQLite** | vgrajeno | |
| **Splošni ODBC** | `pyodbc` | poljuben DSN ali connection string |

## Namestitev in zagon

```bash
pip install PySide6
pip install firebird-driver pyodbc pymysql psycopg2-binary oracledb   # le tiste, ki jih potrebujete
python -m datakrator          # ali run.bat / run.sh
```

Meni **Pomoč → Gonilniki** pokaže, kateri gonilniki so nameščeni.

## Funkcionalnosti

**Navigator baz** (levo) – drevo *povezava → shema → vrsta objekta → objekt → stolpci*, filter po imenu, kontekstni meni
(odpri, uredi definicijo, generiraj SELECT/INSERT/UPDATE/DELETE/DDL, izbriši, nov objekt, osveži). Neveljavni Oracle objekti so označeni z rdečo.

**Objekti po bazah**

* Firebird: tabele, pogledi, procedure, funkcije (FB3+), prožilci, generatorji/sekvence, domene, izjeme, indeksi
* MS SQL: tabele, pogledi, procedure, funkcije, prožilci, sekvence, sinonimi, indeksi (po shemah)
* MySQL: tabele, pogledi, procedure, funkcije, prožilci, dogodki (events), indeksi (po bazah)
* PostgreSQL: tabele, pogledi, materializirani pogledi, funkcije, procedure, prožilci, sekvence, indeksi, tipi, domene
* Oracle: tabele, pogledi, mat. pogledi, procedure, funkcije, paketi in telesa paketov, prožilci, sekvence, sinonimi, tipi, indeksi
* Access: tabele, poizvedbe, procedure · dBase/SQLite: tabele, pogledi (in prožilci/indeksi v SQLite)

**Urejevalnik tabele** (dvoklik na tabelo)
* *Podatki* – mreža s sprotnim nalaganjem (po straneh), filter `WHERE`, `ORDER BY`, urejanje celic, dodajanje in brisanje vrstic,
  nastavitev NULL, shranjevanje v eni transakciji (po primarnem ključu), štetje vrstic, izvoz v CSV
* *Stolpci* – dodajanje, spreminjanje (ime, tip, NULL, privzeta vrednost) in brisanje stolpcev, preimenovanje tabele –
  ustrezen `ALTER` SQL za vsako bazo se pokaže v predogledu in ga lahko pred izvedbo uredite
* *Indeksi* (nov / izbriši), *Tuji ključi*, *Prožilci*, *DDL*

**Urejevalnik izvorne kode** za poglede, procedure, funkcije, prožilce, pakete …: urejanje in »Uveljavi« (F9 / Ctrl+S) –
samodejno uporabi `CREATE OR ALTER` / `CREATE OR REPLACE` / `ALTER` / `DROP + CREATE`, odvisno od baze. Pri Oraclu prikaže napake prevajanja.
Novi objekti se ustvarijo iz predloge; nova tabela z oblikovalnikom tabel.

**SQL urejevalnik**
* barvanje sintakse, številke vrstic, samodejni zamik, Ctrl+/ komentar, iskanje (Ctrl+F, F3), velike/male črke
* **dopolnjevanje kode** (Ctrl+Space ali samodejno po 3 znakih in po piki): ključne besede in funkcije baze, tabele, pogledi,
  procedure, sheme in **stolpci glede na aliase** v trenutnem stavku (`SELECT k.| FROM kupci k`)
* izvedba trenutnega stavka/izbora (F9, Ctrl+Enter) ali cele skripte (F5, Ctrl+Shift+Enter) v ozadju, z možnostjo prekinitve
* razumevanje ločil skript: Firebird `SET TERM`, MySQL `DELIMITER`, MS SQL `GO`, Oracle `/` za PL/SQL bloke, PostgreSQL `$$`
* več rezultatov naenkrat (zavihki), sporočila s časi izvajanja, načrt izvajanja (Ctrl+L)
* autocommit ali ročne transakcije (Commit/Rollback), izbira privzete sheme, odpiranje/shranjevanje .sql datotek

Ostalo: dnevnik vseh izvedenih SQL stavkov, shranjene povezave (`~/.datakrator/connections.json`; gesla v sistemskem
keyringu, če je nameščen paket `keyring`, sicer le zakrita), temna tema, nastavljiva velikost strani.

## Bližnjice

| | |
|---|---|
| F9 / Ctrl+Enter | izvedi trenutni stavek ali izbor |
| F5 / Ctrl+Shift+Enter | izvedi skripto |
| Ctrl+Space | dopolnjevanje kode |
| Ctrl+L | načrt izvajanja |
| Ctrl+/ | (od)komentiraj vrstice |
| Insert / Ctrl+Del / Ctrl+0 / Ctrl+S | nova vrstica / briši / NULL / shrani (v mreži podatkov) |
| Ctrl+N / Ctrl+T / Ctrl+W | nova povezava / nov SQL urejevalnik / zapri zavihek |

## Opombe

* **dBase**: tabele se naložijo v pomnilniški SQLite, zato deluje poln SQL (JOIN, GROUP BY …). Spremembe se takoj zapišejo
  v DBF; pred prvim zapisom se naredi kopija `.bak`. Zapisovanje je podprto za polja C, N, F, D, L (klasični dBase); tabele z
  memo ali FoxPro posebnimi polji so samo za branje. Izbrisani (`*`) zapisi se ob zapisu odstranijo (pack). `DROP TABLE` datoteko
  preimenuje v `.deleted`.
* **Access**: ODBC gonilnik ne vrača SQL definicij shranjenih poizvedb.
* **MS SQL**: pri ODBC gonilniku je vklopljen MARS, da je lahko odprtih več rezultatov hkrati.
* Urejanje podatkov brez primarnega ključa uporabi vse stolpce za identifikacijo vrstice.

## Struktura projekta

```
datakrator/
  core/      model, razčlenjevalnik SQL skript, dopolnjevanje kode, DBF bralnik/pisalnik, nastavitve
  drivers/   en razred na bazo (katalog, DDL, ALTER, predloge) – nova baza = nov podrazred Driver
  ui/        glavno okno, navigator, SQL urejevalnik, urejevalniki objektov, mreža, dialogi
tests/       test_core.py (jedro, SQLite, dBase), test_gui_smoke.py (logika vmesnika brez zaslona)
```

Spletni del: `datakrator/web/server.py` (HTTP/JSON API) in `datakrator/web/static/` (HTML, CSS, JS moduli:
`grid.js` – Excel mreža, `formula.js` – formule, `editor.js` – SQL urejevalnik, `app.js` – lupina).

Testi: `python tests/test_core.py`, `python tests/test_gui_smoke.py`, `python tests/test_web_api.py`,
`node tests/js/formula.test.mjs`.

## Blagovne znamke

Firebird, InterBase, Microsoft SQL Server, Microsoft Access, MySQL, MariaDB, PostgreSQL, Oracle, SQLite, dBase in
FoxPro so blagovne znamke ali registrirane blagovne znamke svojih lastnikov. Njihova imena in logotipi so uporabljeni
le za označevanje podprtih baz; Datakrator ni povezan z njimi in ga ne podpirajo.
