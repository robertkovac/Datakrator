"""The demo SQLite database of the browser tests (/tmp/dbwtest/demo.db, and demo.bak – the copy restored before every
test).  Run: python tests/make_demo_db.py [folder]

Tables: kupci (60 customers), artikli (120 articles, vrednost = cena*zaloga generated), narocila (orders, FK to both),
dokumenti (booleans, dates, a PNG and a text BLOB), the view v_promet and the trigger trg_artikli."""
import os
import shutil
import sqlite3
import struct
import sys
import zlib

SCHEMA = """
CREATE TABLE kupci (
    id INTEGER PRIMARY KEY,
    naziv VARCHAR(50) NOT NULL,
    mesto VARCHAR(40),
    popust NUMERIC(5,2) DEFAULT 0,
    telefon VARCHAR(20)
);
CREATE TABLE artikli (
    id INTEGER PRIMARY KEY,
    sifra VARCHAR(10) NOT NULL,
    naziv VARCHAR(60) NOT NULL,
    cena NUMERIC(10,2),
    zaloga INTEGER DEFAULT 0,
    skupina VARCHAR(20),
    vrednost NUMERIC(12,2) GENERATED ALWAYS AS (cena*zaloga) VIRTUAL
);
CREATE TABLE narocila (
    id INTEGER PRIMARY KEY,
    kupec_id INTEGER NOT NULL REFERENCES kupci (id),
    artikel_id INTEGER NOT NULL REFERENCES artikli (id),
    kolicina INTEGER NOT NULL DEFAULT 1,
    datum DATE
);
CREATE INDEX ix_narocila_datum ON narocila (datum);
CREATE INDEX ix_narocila_kupec ON narocila (kupec_id);
CREATE TABLE dokumenti (
    id INTEGER PRIMARY KEY,
    naslov VARCHAR(80),
    aktiven BOOLEAN,
    datum DATE,
    ustvarjen DATETIME,
    kupec_id INTEGER REFERENCES kupci (id),
    vsebina BLOB
);
CREATE TRIGGER trg_artikli AFTER UPDATE OF cena ON artikli
BEGIN
    SELECT RAISE(ABORT, 'price can not be negative') WHERE NEW.cena < 0;
END;
CREATE VIEW v_promet AS
    SELECT k.naziv, k.mesto, SUM(n.kolicina * a.cena) AS promet
    FROM narocila n JOIN kupci k ON k.id = n.kupec_id JOIN artikli a ON a.id = n.artikel_id
    GROUP BY k.naziv, k.mesto;
"""
MESTA = ["Ljubljana", "Maribor", "Kranj", "Celje", "Novo mesto", "Ljubljana", "Koper", None]
SKUPINE = ["pisarna", "tehnika", "hrana", "orodje", "vrt"]


def png(w=64, h=32):
    """a small PNG picture (a coloured gradient) without any packages"""
    raw = b"".join(b"\x00" + bytes(v for x in range(w) for v in (x * 4 % 256, y * 8 % 256, 160)) for y in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def make(folder="/tmp/dbwtest"):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "demo.db")
    for p in (path, path + "-journal", path + "-wal"):
        if os.path.exists(p):
            os.remove(p)
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    popust25 = {3, 7, 12, 18, 24, 31, 36, 41, 47, 52, 58}          # 11 customers with a discount of 2.5
    others = [0, 5, 10, 7.5, 15, 3, 20]
    for i in range(1, 61):
        c.execute("INSERT INTO kupci VALUES (?,?,?,?,?)",
                  (i, f"Podjetje {i} d.o.o.", MESTA[i % len(MESTA)], 2.5 if i in popust25 else others[i % len(others)],
                   None if i % 9 == 0 else f"0{30 + i % 41} {100 + i:03d} {(i * 37) % 1000:03d}"))
    for i in range(1, 121):
        c.execute("INSERT INTO artikli (id, sifra, naziv, cena, zaloga, skupina) VALUES (?,?,?,?,?,?)",
                  (i, f"A{i:04d}", f"Artikel {i}", 42.18 if i == 2 else round(1.25 + (i * 7.31) % 250, 2),
                   40 if i == 2 else (i * 13) % 90, SKUPINE[i % len(SKUPINE)]))       # (article 2: vrednost 1.687,20)
    for i in range(1, 301):
        c.execute("INSERT INTO narocila VALUES (?,?,?,?,?)",
                  (i, (i * 7) % 60 + 1, (i * 11) % 120 + 1, i % 9 + 1, f"2025-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}"))
    docs = [
        (1, "Logotip podjetja", 1, "2025-03-01", "2025-03-02 08:15:00", 1, png()),
        (2, "Opomin", 0, "2025-03-05", "2025-03-05 10:40:00", 2,
         "Spoštovani,\n\nprosimo za plačilo računa št. 2025-117 v znesku 1.250,00 EUR.\n\nLep pozdrav".encode("utf-8")),
        (3, "Pogodba", 1, "2025-02-11", "2025-02-11 14:00:00", 3, None),
        (4, "Ponudba", None, None, None, 4, None),
        (5, "Dobavnica", 1, "2025-04-02", "2025-04-02 07:30:00", 5, b"DOB-5"),
    ]
    c.executemany("INSERT INTO dokumenti VALUES (?,?,?,?,?,?,?)", docs)
    c.commit()
    c.close()
    shutil.copyfile(path, os.path.join(folder, "demo.bak"))
    return path


if __name__ == "__main__":
    print(make(sys.argv[1] if len(sys.argv) > 1 else "/tmp/dbwtest"))
