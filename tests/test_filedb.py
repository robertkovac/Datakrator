"""A folder of CSV / TSV files and an Excel workbook as databases (drivers/filedb.py): tables and types from the files,
delimiters, encodings, decimal commas, European dates, the header row, Excel tables and a sheet with a title above the
data, reading again after a change, read only – and both as members of a cross-database query."""
import datetime
import io
import os
import shutil
import threading
import time

import pytest

from datakrator import drivers

DIR = "/tmp/dbwtest/filedb"


@pytest.fixture()
def folder():
    shutil.rmtree(DIR, ignore_errors=True)
    os.makedirs(DIR)
    with open(f"{DIR}/kupci.csv", "w", encoding="utf-8") as f:
        f.write("id,naziv,mesto,popust\n1,Ana d.o.o.,Ljubljana,2.5\n2,Bor,Maribor,0\n3,Čebelica,\"Novo mesto\",10\n")
    with open(f"{DIR}/racuni.csv", "w", encoding="cp1250") as f:
        f.write("Številka;Kupec;Znesek;Datum\nR-1;1;1.234,50;31.12.2026\nR-2;2;99,90;01.01.2027\nR-3;1;10;15.02.2027\n")
    with open(f"{DIR}/meritve.tsv", "w", encoding="utf-8") as f:
        f.write("cas\tvrednost\tok\n2026-01-01 10:00:00\t1.5\ttrue\n2026-01-01 11:00:00\t2\tfalse\n")
    with open(f"{DIR}/brez_glave.csv", "w", encoding="utf-8") as f:
        f.write("1,a\n2,b\n")
    with open(f"{DIR}/opomba.md", "w") as f:
        f.write("not a table")
    return DIR


def test_csv_folder(folder):
    d = drivers.create("csv")
    d.connect({"folder": folder})
    try:
        assert sorted(o.name for o in d.list_objects("table")) == ["brez_glave", "kupci", "meritve", "racuni"]
        cols = {c.name: c.type for c in d.get_columns("racuni")}
        assert cols == {"Številka": "TEXT", "Kupec": "INTEGER", "Znesek": "REAL", "Datum": "DATE"}
        assert d.query('SELECT "Številka", "Znesek", "Datum" FROM racuni ORDER BY 1') == [
            ("R-1", 1234.5, "2026-12-31"), ("R-2", 99.9, "2027-01-01"), ("R-3", 10.0, "2027-02-15")]
        assert d.query("SELECT naziv FROM kupci WHERE mesto = 'Novo mesto'") == [("Čebelica",)]
        assert {c.name: c.type for c in d.get_columns("meritve")} == {"cas": "DATETIME", "vrednost": "REAL", "ok": "BOOLEAN"}
        assert [c.name for c in d.get_columns("brez_glave")] == ["COL1", "COL2"]
        assert d.tables_info["racuni"]["delimiter"] == ";"
        res = d.execute("SELECT k.naziv, SUM(r.Znesek) FROM kupci k JOIN racuni r ON r.Kupec = k.id GROUP BY 1 ORDER BY 1")
        assert res[0].rows == [("Ana d.o.o.", 1244.5), ("Bor", 99.9)]
        with pytest.raises(RuntimeError, match="read only"):
            d.execute("DELETE FROM kupci")
        d.execute("CREATE VIEW v_ana AS SELECT * FROM kupci WHERE id = 1")
        # a changed and a new file: read again before the next statement (the view stays)
        time.sleep(0.01)
        with open(f"{folder}/kupci.csv", "a", encoding="utf-8") as f:
            f.write("4,Dren,Koper,5\n")
        with open(f"{folder}/novi.csv", "w", encoding="utf-8") as f:
            f.write("x,y\n1,2\n")
        os.utime(f"{folder}/kupci.csv", None)
        assert d.query("SELECT COUNT(*) FROM kupci") == [(4,)]
        assert "novi" in [o.name for o in d.list_objects("table")]
        assert d.query("SELECT naziv FROM v_ana") == [("Ana d.o.o.",)]
    finally:
        d.close()


def make_workbook(path):
    import openpyxl
    from openpyxl.worksheet.table import Table
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Cenik"
    ws.append(["Šifra", "Naziv", "Cena", "Velja od", "Aktiven"])
    for i in range(1, 6):
        ws.append([f"A{i}", f"Artikel {i}", i * 1.5, datetime.datetime(2026, 1, i), i % 2 == 1])
    ws2 = wb.create_sheet("Poročilo")
    ws2["B2"] = "Prodaja po mesecih"                     # a title above the data, the table starts in B4
    ws2["B4"], ws2["C4"], ws2["D4"] = "Mesec", "Šifra", "Količina"
    for k, (m, s, q) in enumerate([("jan", "A1", 10), ("feb", "A2", 7), ("mar", "A1", 3)]):
        ws2.cell(5 + k, 2, m), ws2.cell(5 + k, 3, s), ws2.cell(5 + k, 4, q)
    ws3 = wb.create_sheet("Tabele")
    ws3.append(["Skupina", "Opis"])
    ws3.append(["G1", "prva"])
    ws3.append(["G2", "druga"])
    ws3.add_table(Table(displayName="Skupine", ref="A1:B3"))
    wb.create_sheet("Prazen")
    wb.save(path)


def test_excel_workbook():
    pytest.importorskip("openpyxl")
    os.makedirs(DIR, exist_ok=True)
    path = f"{DIR}/zvezek.xlsx"
    make_workbook(path)
    d = drivers.create("excel")
    d.connect({"file": path})
    try:
        assert sorted(o.name for o in d.list_objects("table")) == ["Cenik", "Poročilo", "Skupine"]
        assert {c.name: c.type for c in d.get_columns("Cenik")} == {"Šifra": "TEXT", "Naziv": "TEXT", "Cena": "REAL", "Velja od": "DATE", "Aktiven": "BOOLEAN"}
        assert [c.name for c in d.get_columns("Poročilo")] == ["Mesec", "Šifra", "Količina"]
        assert d.tables_info["Poročilo"]["source"] == "Poročilo!B4"
        assert d.query('SELECT c.Naziv, SUM(p."Količina") FROM Cenik c JOIN "Poročilo" p ON p."Šifra" = c."Šifra" GROUP BY 1 ORDER BY 1') == [
            ("Artikel 1", 13), ("Artikel 2", 7)]
        assert d.query('SELECT "Velja od", Aktiven FROM Cenik WHERE "Šifra" = ?', ("A2",)) == [("2026-01-02", 0)]
        assert d.query("SELECT Opis FROM Skupine ORDER BY 1") == [("druga",), ("prva",)]
    finally:
        d.close()
    with pytest.raises(RuntimeError, match="does not exist"):
        drivers.create("excel").connect({"file": f"{DIR}/nope.xlsx"})


class _Sess:
    def __init__(self, cid, drv, params):
        self.cfg = {"id": cid, "name": cid, "driver": drv}
        self.params = params
        self.lock = threading.RLock()
        self.driver = None

    @property
    def connected(self):
        return self.driver is not None and self.driver.connected


class _Server:
    def __init__(self):
        self.sessions = {}

    def api_connect(self, body):
        s = self.sessions[body["id"]]
        d = drivers.create(s.cfg["driver"])
        d.connect(s.params)
        s.driver = d


def test_files_in_a_cross_database_query(folder):
    pytest.importorskip("apsw")
    pytest.importorskip("openpyxl")
    make_workbook(f"{DIR}/zvezek.xlsx")
    srv = _Server()
    srv.sessions["c"] = _Sess("c", "csv", {"folder": folder})
    srv.sessions["x"] = _Sess("x", "excel", {"file": f"{DIR}/zvezek.xlsx"})
    x = drivers.create("xdb")
    x.bind_server(srv)
    x.connect({"members": [{"alias": "csv", "conn": "c"}, {"alias": "xl", "conn": "x"}]})
    try:
        got = x.query('SELECT k.naziv, c.Naziv FROM csv.kupci k JOIN xl.Cenik c ON c."Šifra" = \'A\' || k.id WHERE k.id <= 2 ORDER BY 1')
        assert got == [("Ana d.o.o.", "Artikel 1"), ("Bor", "Artikel 2")]
    finally:
        x.close()


# ------------------------------------------------------------------ 1.45: changes written back, .ods / .xls
HERE = os.path.dirname(os.path.abspath(__file__))


def test_csv_changes_written_back_in_the_same_form(folder):
    d = drivers.create("csv")
    d.connect({"folder": folder, "write": True})
    try:
        d.execute("UPDATE racuni SET Znesek = 2000.75 WHERE \"Številka\" = 'R-1'")
        d.execute("INSERT INTO racuni VALUES ('R-4', 2, 5.5, '2027-03-01')")
        d.execute("DELETE FROM racuni WHERE \"Številka\" = 'R-2'")
        raw = open(f"{folder}/racuni.csv", "rb").read()
        text = raw.decode("cp1250")                           # (the encoding of the file stays)
        assert text.splitlines() == ["Številka;Kupec;Znesek;Datum", "R-1;1;2000,75;31.12.2026",
                                     "R-3;1;10;15.2.2027", "R-4;2;5,5;1.3.2027"]
        assert os.path.exists(f"{folder}/racuni.csv.bak")      # (the file as it was, before the first change)
        assert open(f"{folder}/racuni.csv.bak", encoding="cp1250").read().count("R-2") == 1
        # the grid: changes in one transaction, written on commit; rollback reads the file again
        d.set_autocommit(False)
        sql, params = d.update_row_sql("kupci", None, ["id"], [2], {"mesto": "Ptuj"})
        d.run(sql, params)
        assert "Ptuj" not in open(f"{folder}/kupci.csv", encoding="utf-8").read()
        d.commit()
        assert "2,Bor,Ptuj,0" in open(f"{folder}/kupci.csv", encoding="utf-8").read()
        sql, params = d.delete_row_sql("kupci", None, ["id"], [1])
        d.run(sql, params)
        d.rollback()
        assert d.query("SELECT COUNT(*) FROM kupci") == [(3,)]
        d.set_autocommit(True)
        # a new table is a new file (the delimiter used in the folder, UTF-8 with BOM)
        d.execute("CREATE TABLE povzetek AS SELECT Kupec, SUM(Znesek) AS skupaj FROM racuni GROUP BY Kupec")
        assert open(f"{folder}/povzetek.csv", encoding="utf-8-sig").read().splitlines()[0] == "Kupec,skupaj"   # (the delimiter most files of the folder use)
        with pytest.raises(RuntimeError, match="not deleted"):
            d.execute("DROP TABLE kupci")
        assert os.path.exists(f"{folder}/kupci.csv")
    finally:
        d.close()
    d2 = drivers.create("csv")                               # read again: the same data
    d2.connect({"folder": folder})
    try:
        assert d2.query('SELECT "Številka", Znesek, Datum FROM racuni ORDER BY 1') == [
            ("R-1", 2000.75, "2026-12-31"), ("R-3", 10.0, "2027-02-15"), ("R-4", 5.5, "2027-03-01")]
        with pytest.raises(RuntimeError, match="Allow changes"):
            d2.execute("INSERT INTO kupci VALUES (9, 'x', 'y', 1)")
        with pytest.raises(RuntimeError, match="read only"):
            d2.run("DELETE FROM kupci")
    finally:
        d2.close()


def test_excel_changes_written_back(folder):
    openpyxl = pytest.importorskip("openpyxl")
    path = f"{DIR}/zvezek.xlsx"
    make_workbook(path)
    wb = openpyxl.load_workbook(path)
    wb["Cenik"]["H1"] = "=SUM(C2:C6)"                         # a formula beside the data stays a formula
    wb.save(path)
    d = drivers.create("excel")
    d.connect({"file": path, "write": True})
    try:
        d.execute("UPDATE Cenik SET Cena = 9.99 WHERE \"Šifra\" = 'A2'")
        d.execute("INSERT INTO \"Poročilo\" VALUES ('apr', 'A2', 4)")       # (the table under a title, from B4)
        d.execute("INSERT INTO Skupine VALUES ('G3', 'tretja')")             # (an Excel table grows)
        d.execute("CREATE TABLE Povzetek AS SELECT \"Šifra\", SUM(\"Količina\") AS kol FROM \"Poročilo\" GROUP BY 1")
        assert os.path.exists(path + ".bak")
    finally:
        d.close()
    wb = openpyxl.load_workbook(path)
    assert wb["Cenik"]["C3"].value == 9.99 and wb["Cenik"]["H1"].value == "=SUM(C2:C6)"
    assert wb["Cenik"]["D3"].is_date
    assert [c.value for c in wb["Poročilo"][8]][1:4] == ["apr", "A2", 4]
    assert wb["Tabele"].tables["Skupine"].ref == "A1:B4"
    assert wb["Povzetek"]["A1"].value == "Šifra"
    d = drivers.create("excel")
    d.connect({"file": path})
    try:
        assert d.query('SELECT Cena FROM Cenik WHERE "Šifra" = \'A2\'') == [(9.99,)]
        assert d.query('SELECT "Šifra", kol FROM Povzetek ORDER BY 1') == [("A1", 13), ("A2", 11)]
        assert d.query("SELECT COUNT(*) FROM Skupine") == [(3,)]
    finally:
        d.close()


def test_excel_not_written_when_it_would_lose_something(folder):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.chart import BarChart, Reference
    path = f"{DIR}/graf.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["a", "b"])
    ws.append([1, 2])
    ws.append([2, "=A3*2"])
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=1, min_row=1, max_row=3))
    ws.add_chart(ch, "D2")
    wb.save(path)
    d = drivers.create("excel")
    d.connect({"file": path, "write": True})
    try:
        with pytest.raises(RuntimeError, match="charts"):
            d.execute("UPDATE Data SET a = 5")
        assert d.query("SELECT a FROM Data ORDER BY 1") == [(1,), (2,)]      # (as in the file)
    finally:
        d.close()
    del wb["Data"]._charts[:]
    wb.save(path)
    d.connect({"file": path, "write": True})
    try:
        with pytest.raises(RuntimeError, match="formula"):
            d.execute("UPDATE Data SET a = 5")
    finally:
        d.close()


def test_ods_and_xls(folder):
    for ext in ("ods", "xls"):
        if ext == "xls":
            pytest.importorskip("xlrd")
        d = drivers.create("excel")
        d.connect({"file": f"{HERE}/data/zvezek.{ext}", "write": ext == "xls"})
        try:
            names = sorted(o.name for o in d.list_objects("table"))
            assert names[:2] == ["Cenik", "Poročilo"], names
            assert d.query('SELECT "Šifra", Cena, "Velja od", Aktiven FROM Cenik WHERE "Šifra" = \'A2\'') == [("A2", 3, "2026-01-02", 0)]
            assert d.tables_info["Poročilo"]["source"] == "Poročilo!B4"
            if ext == "xls":
                assert "read only" in d.server_version                     # (.xls is not written)
            with pytest.raises(RuntimeError, match="read only"):
                d.execute("DELETE FROM Cenik")
        finally:
            d.close()
    d.connect({"file": f"{HERE}/data/zvezek.ods"})
    try:
        assert d.query("SELECT Opis FROM Skupine ORDER BY 1") == [("druga",), ("prva",)]   # (a named range of Calc)
    finally:
        d.close()


def test_row_estimate_and_cross_database_into_a_file(folder):
    pytest.importorskip("apsw")
    srv = _Server()
    srv.sessions["c"] = _Sess("c", "csv", {"folder": folder, "write": True})
    x = drivers.create("xdb")
    x.bind_server(srv)
    x.connect({"members": [{"alias": "csv", "conn": "c"}]})
    try:
        assert srv.sessions["c"].driver.row_estimate("racuni") == 3
        assert x.row_estimate("racuni", "csv") == 3
        x.execute("CREATE TABLE csv.zbir AS SELECT Kupec, COUNT(*) AS n FROM csv.racuni GROUP BY Kupec")
        assert open(f"{folder}/zbir.csv", encoding="utf-8-sig").read().splitlines() == ["Kupec,n", "1,2", "2,1"]
        x.execute("INSERT INTO csv.kupci SELECT 7, 'Novi', 'Kranj', 1")
        assert "7,Novi,Kranj,1" in open(f"{folder}/kupci.csv", encoding="utf-8").read()
    finally:
        x.close()


def test_big_workbook_cache(folder, monkeypatch):
    pytest.importorskip("openpyxl")
    from datakrator.core import config
    from datakrator.drivers.filedb import ExcelDriver
    monkeypatch.setattr(config, "CONFIG_DIR", f"{DIR}/cfg")
    monkeypatch.setattr(ExcelDriver, "CACHE_ROWS", 1)
    path = f"{DIR}/zvezek.xlsx"
    make_workbook(path)
    got = []
    for _ in range(2):
        d = drivers.create("excel")
        d.connect({"file": path})
        got.append((d.from_cache, d.query('SELECT SUM("Količina") FROM "Poročilo"'), d.tables_info["Poročilo"]["source"]))
        d.close()
    assert got == [(False, [(20,)], "Poročilo!B4"), (True, [(20,)], "Poročilo!B4")]
    time.sleep(0.01)
    make_workbook(path)                                       # (a changed file: read again)
    d.connect({"file": path})
    assert d.from_cache is False
    d.close()


def test_import_with_primary_key_and_add_sheet(folder):
    """the pump from a CSV file into SQLite: a new numbered key column / chosen key columns; the export as a new sheet"""
    from datakrator.core import datapump, dbtools as T
    src = drivers.create("csv")
    src.connect({"folder": folder, "only": "racuni.csv"})
    assert [o.name for o in src.list_objects("table")] == ["racuni"]          # (the import of one file)
    dst = drivers.create("sqlite")
    dst.connect({"database": f"{DIR}/cilj.db"})
    try:
        cfg = {"tables": [{"source": "racuni", "target": "racuni_id", "key": {"mode": "new", "name": "ID"}},
                          {"source": "racuni", "target": "racuni_st", "key": {"mode": "columns", "columns": ["Številka"]}},
                          {"source": "racuni", "target": "racuni_kupec", "key": {"mode": "columns", "columns": ["Kupec"]}}],
               "options": {"mode": "append"}}
        p = datapump.plan(src, dst, cfg)
        by = {t["target"]: t for t in p["tables"]}
        assert by["racuni_id"]["key"] == ["ID"] and by["racuni_id"]["autonum"]["name"] == "ID"
        assert by["racuni_st"]["key"] == ["Številka"]
        assert any("racuni_kupec" in w and "repeated" in w for w in p["warnings"]), p["warnings"]     # (Kupec 1 twice)
        cfg["tables"].pop()
        rep = datapump.run(T.Progress("t"), src, dst, cfg)
        assert all(t["state"] == "ok" for t in rep["tables"]), rep
        assert dst.query("SELECT ID, \"Številka\" FROM racuni_id ORDER BY ID") == [(1, "R-1"), (2, "R-2"), (3, "R-3")]
        pk = [r[1] for r in dst.query("PRAGMA table_info(racuni_id)") if r[5]]
        assert pk == ["ID"]
        assert [r[1] for r in dst.query("PRAGMA table_info(racuni_st)") if r[5]] == ["Številka"]
    finally:
        src.close()
        dst.close()
    openpyxl = pytest.importorskip("openpyxl")
    from datakrator.drivers.filedb import add_sheet
    book = f"{DIR}/zvezek.xlsx"
    make_workbook(book)
    out = openpyxl.Workbook()
    out.active.append(["a", "b"])
    out.active.append([1, "x"])
    out.active.freeze_panes = "A2"
    buf = io.BytesIO()
    out.save(buf)
    assert add_sheet(book, buf.getvalue(), "Cenik") == ("Cenik (2)", False)          # (the name is taken: numbered)
    wb = openpyxl.load_workbook(book)
    assert wb.sheetnames[-1] == "Cenik (2)" and wb["Cenik (2)"]["B2"].value == "x" and wb["Cenik (2)"].freeze_panes == "A2"
    assert wb["Cenik"]["A2"].value == "A1" and os.path.exists(book + ".bak")
    order = wb.sheetnames
    assert add_sheet(book, buf.getvalue(), "cenik", replace=True) == ("cenik", True)   # (replaced in its place)
    wb = openpyxl.load_workbook(book)
    assert wb.sheetnames == ["cenik"] + order[1:] and wb["cenik"]["A2"].value == 1


def test_ods_changes_written_back(folder):
    """only content.xml of the .ods file changes: values, a growing named range, a new sheet; TRUE() / FALSE() of Calc
    are values, a real formula in the data stops the writing"""
    import zipfile
    path = f"{DIR}/zvezek.ods"
    shutil.copy(f"{HERE}/data/zvezek.ods", path)
    before = {i.filename: zipfile.ZipFile(path).read(i.filename) for i in zipfile.ZipFile(path).infolist()}
    d = drivers.create("excel")
    d.connect({"file": path, "write": True})
    try:
        d.execute("UPDATE Cenik SET Cena = 9.5 WHERE \"Šifra\" = 'A2'")
        d.execute("INSERT INTO \"Poročilo\" VALUES ('apr', 'A2', 4)")
        d.execute("INSERT INTO Skupine VALUES ('G3', 'tretja')")
        d.execute("DELETE FROM Cenik WHERE \"Šifra\" = 'A5'")
        d.execute("CREATE TABLE Nov AS SELECT \"Šifra\", Cena FROM Cenik")
        assert os.path.exists(path + ".bak")
    finally:
        d.close()
    z = zipfile.ZipFile(path)
    assert z.infolist()[0].filename == "mimetype" and z.infolist()[0].compress_type == zipfile.ZIP_STORED
    assert all(z.read(n) == before[n] for n in before if n != "content.xml")       # (styles, settings … unchanged)
    d.connect({"file": path})
    try:
        assert d.query('SELECT "Šifra", Cena, "Velja od", Aktiven FROM Cenik') == [
            ("A1", 1.5, "2026-01-01", 1), ("A2", 9.5, "2026-01-02", 0), ("A3", 4.5, "2026-01-03", 1), ("A4", 6, "2026-01-04", 0)]
        assert d.query('SELECT * FROM "Poročilo"')[-1] == ("apr", "A2", 4) and d.tables_info["Poročilo"]["source"] == "Poročilo!B4"
        assert d.query("SELECT COUNT(*) FROM Skupine") == [(3,)]
        assert d.query("SELECT * FROM Nov") == [("A1", 1.5), ("A2", 9.5), ("A3", 4.5), ("A4", 6)]
    finally:
        d.close()
    # a real formula in the data
    text = z.read("content.xml").decode()
    text = text.replace('office:value="9.5"', 'table:formula="of:=[.C2]*2" office:value="9.5"', 1)
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(path + ".new", "w") as zo:
        for i in zi.infolist():
            zo.writestr(i, text.encode() if i.filename == "content.xml" else zi.read(i.filename))
    os.replace(path + ".new", path)
    d.connect({"file": path, "write": True})
    try:
        with pytest.raises(RuntimeError, match="formula"):
            d.execute("UPDATE Cenik SET Cena = 1")
    finally:
        d.close()


def test_not_written_when_changed_or_open_elsewhere(folder):
    d = drivers.create("csv")
    d.connect({"folder": folder, "write": True})
    try:
        d.set_autocommit(False)
        sql, params = d.update_row_sql("kupci", None, ["id"], [2], {"mesto": "Ptuj"})
        d.run(sql, params)
        time.sleep(0.02)
        with open(f"{folder}/kupci.csv", "a", encoding="utf-8") as f:     # another program changes the file meanwhile
            f.write("4,Drugi,Bled,0\n")
        with pytest.raises(RuntimeError, match="changed by another program"):
            d.commit()
        assert d.query("SELECT COUNT(*) FROM kupci") == [(4,)]                # (read again: with the row of the other program)
        assert "Ptuj" not in open(f"{folder}/kupci.csv", encoding="utf-8").read()
        d.set_autocommit(True)
        open(f"{folder}/.~lock.kupci.csv#", "w").write(",Janez Novak,PC,26.12.2026 10:00,file:///home/janez/.config/libreoffice;\n")
        with pytest.raises(RuntimeError, match=r"open in another program \(kupci.csv in LibreOffice \(Janez Novak\)\)"):
            d.execute("UPDATE kupci SET mesto = 'Ptuj' WHERE id = 2")
        assert "Ptuj" not in open(f"{folder}/kupci.csv", encoding="utf-8").read()
        os.unlink(f"{folder}/.~lock.kupci.csv#")
        open(f"{folder}/~$racuni.csv", "wb").write(b"\x05Janez")
        d2 = drivers.create("csv")
        d2.connect({"folder": folder})
        assert "open in another program: racuni.csv (Excel)" in d2.server_version
        d2.close()
        d.execute("UPDATE kupci SET mesto = 'Ptuj' WHERE id = 2")          # (only racuni is open elsewhere: kupci is written)
        assert "2,Bor,Ptuj" in open(f"{folder}/kupci.csv", encoding="utf-8").read()
        with pytest.raises(RuntimeError, match="racuni.csv in Excel"):
            d.execute("DELETE FROM racuni")
    finally:
        d.close()


def test_import_indexes_and_foreign_keys(folder):
    """indexes and foreign keys to existing tables asked for a new table (SQLite: in CREATE TABLE; PostgreSQL: after
    the data, not created when rows have no pair)"""
    from datakrator.core import datapump, dbtools as T
    src = drivers.create("csv")
    src.connect({"folder": folder, "only": "racuni.csv"})
    targets = [("sqlite", {"database": f"{DIR}/cilj2.db"})]
    try:
        pg = drivers.create("postgres")
        pg.connect({"host": "localhost", "database": "dbw2", "user": "postgres", "password": "postgres"})
        pg.close()
        targets.append(("postgres", {"host": "localhost", "database": "dbw2", "user": "postgres", "password": "postgres"}))
    except Exception:      # noqa: BLE001
        pass
    try:
        for drv, params in targets:
            dst = drivers.create(drv)
            dst.connect(params)
            try:
                for t in ("racuni_fk", "racuni_bad", "stranke_ref"):
                    try:
                        dst.run(f"DROP TABLE {t}")
                        dst.commit()
                    except Exception:      # noqa: BLE001
                        dst.rollback()
                dst.run("CREATE TABLE stranke_ref (id INTEGER PRIMARY KEY, naziv VARCHAR(20))")
                dst.run("INSERT INTO stranke_ref VALUES (1, 'Ana')")
                dst.run("INSERT INTO stranke_ref VALUES (2, 'Bor')")
                dst.commit()
                spec = {"source": "racuni", "key": {"mode": "new", "name": "id"}, "indexes": [{"columns": ["Datum"]}, {"columns": ["Številka"], "unique": True}],
                        "fks": [{"columns": ["Kupec"], "ref_table": "stranke_ref"}]}
                cfg = {"tables": [dict(spec, target="racuni_fk")], "options": {"mode": "append"}}
                p = datapump.plan(src, dst, cfg)
                assert any("foreign key" in n and "stranke_ref" in n for n in p["tables"][0]["notes"]), p["tables"][0]["notes"]
                rep = datapump.run(T.Progress("t"), src, dst, cfg)
                assert rep["tables"][0]["state"] == "ok" and not rep["tables"][0].get("message"), rep["tables"][0]
                fks = dst.get_foreign_keys("racuni_fk", None if drv == "sqlite" else "public")
                assert [(f.columns, f.ref_table.lower()) for f in fks] == [(["Kupec"], "stranke_ref")], fks
                ix = {tuple(i.columns): i.unique for i in dst.get_indexes("racuni_fk", None if drv == "sqlite" else "public")}
                assert ix.get(("Datum",)) is False and ix.get(("Številka",)) is True, ix
                # a customer that is not there: the foreign key is not created – the report says why (PostgreSQL: the key
                # comes after the data; SQLite has it in CREATE TABLE, so such rows fail there already)
                if drv != "sqlite":
                    for t in ("stranke_ref2",):
                        try:
                            dst.run(f"DROP TABLE {t}")
                            dst.commit()
                        except Exception:      # noqa: BLE001
                            dst.rollback()
                    dst.run("CREATE TABLE stranke_ref2 (id INTEGER PRIMARY KEY)")
                    dst.run("INSERT INTO stranke_ref2 VALUES (1)")
                    dst.commit()
                    cfg = {"tables": [dict(spec, target="racuni_bad", indexes=[], fks=[{"columns": ["Kupec"], "ref_table": "stranke_ref2"}])],
                           "options": {"mode": "append"}}
                    rep = datapump.run(T.Progress("t"), src, dst, cfg)
                    assert "1 row(s) have values of Kupec that are not in stranke_ref2" in (rep["tables"][0].get("message") or ""), rep["tables"][0]
                    assert dst.get_foreign_keys("racuni_bad", "public") == []
                    for t in ("racuni_bad", "stranke_ref2"):
                        dst.run(f"DROP TABLE {t}")
                    dst.commit()
                for t in ("racuni_fk", "stranke_ref"):
                    dst.run(f"DROP TABLE {t}")
                dst.commit()
            finally:
                dst.close()
    finally:
        src.close()
