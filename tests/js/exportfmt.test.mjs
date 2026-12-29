import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import {
  DEFAULTS, quoteIdent, sqlLiteral, sqlType, sqlProblems, exportText, fixedWidths, xmlName, encodeCp1250, crc32,
  buildXlsx, excelSerial, excelDateFormat, sheetName,
} from "../../datakrator/web/static/js/exportfmt.js";

let n = 0;
const tests = [];
const t = (name, fn) => tests.push([name, fn]);

const COLS = [
  { name: "id", kind: "number", scale: 0, pk: true, nullable: false },
  { name: "naziv", kind: "text" },
  { name: "cena", kind: "number", scale: 2 },
  { name: "datum", kind: "date" },
  { name: "ustvarjen", kind: "datetime" },
  { name: "aktiven", kind: "bool" },
];
const ROWS = [
  [1, "Miza; \"hrastova\"", 129.9, "2024-03-07", "2024-03-07 09:05:01", true],
  [2, "O'Brien\nnova vrstica", null, null, null, false],
  [3, "čšž ČŠŽ", 1234567.5, "1999-12-31", "2000-01-01 00:00:00", null],
];
const sql = (o) => ({ ...DEFAULTS.sql, table: "artikli", ...o });

t("identifiers per dialect", () => {
  assert.equal(quoteIdent("naziv", "sqlite"), "naziv");
  assert.equal(quoteIdent("naziv", "firebird"), '"naziv"');          // lower case is case sensitive in Firebird
  assert.equal(quoteIdent("NAZIV", "firebird"), "NAZIV");
  assert.equal(quoteIdent("Naziv", "postgres"), '"Naziv"');
  assert.equal(quoteIdent("order", "mysql"), "`order`");             // reserved word
  assert.equal(quoteIdent("Order Items", "mssql"), "[Order Items]");
  assert.equal(quoteIdent("naziv", "sqlite", "always"), '"naziv"');
  assert.equal(quoteIdent("naziv", "firebird", "never"), "naziv");
});

t("SQL literals", () => {
  assert.equal(sqlLiteral(null, COLS[1]), "NULL");
  assert.equal(sqlLiteral("O'Brien", COLS[1], "sqlite"), "'O''Brien'");
  assert.equal(sqlLiteral("a\\b", COLS[1], "mysql"), "'a\\\\b'");
  assert.equal(sqlLiteral("čšž", COLS[1], "mssql"), "N'čšž'");
  assert.equal(sqlLiteral(12.5, COLS[2]), "12.5");
  assert.equal(sqlLiteral("12345678901234567890", COLS[0]), "12345678901234567890");
  assert.equal(sqlLiteral("2024-03-07", COLS[3], "oracle"), "DATE '2024-03-07'");
  assert.equal(sqlLiteral("2024-03-07", COLS[3], "sqlite"), "'2024-03-07'");
  assert.equal(sqlLiteral("2024-03-07 09:05:01", COLS[4], "generic"), "TIMESTAMP '2024-03-07 09:05:01'");
  assert.equal(sqlLiteral(true, COLS[5], "postgres"), "TRUE");
  assert.equal(sqlLiteral(true, COLS[5], "mssql"), "1");
  assert.equal(sqlLiteral(0, COLS[5], "sqlite"), "0");
  assert.equal(sqlLiteral("(BLOB 12 B)", { kind: "blob" }), "NULL");
});

t("INSERT, multi-row INSERT and COMMIT", () => {
  const s = exportText("sql", COLS, ROWS, sql({ dialect: "sqlite" }), { rows: 3 });
  assert.match(s, /^-- exported by Datakrator/);
  assert.equal((s.match(/^INSERT INTO artikli \(id, naziv, cena, datum, ustvarjen, aktiven\) VALUES \(/gm) || []).length, 3);
  assert.ok(s.includes("VALUES (1, 'Miza; \"hrastova\"', 129.9, '2024-03-07', '2024-03-07 09:05:01', 1);"));
  const m = exportText("sql", COLS, ROWS, sql({ dialect: "postgres", batch: 2, commit: 2 }), {});
  assert.equal((m.match(/INSERT INTO/g) || []).length, 2);
  assert.ok(m.includes("VALUES\n  (1, "));
  assert.equal((m.match(/^COMMIT;$/gm) || []).length, 2);
  assert.equal((m.match(/^BEGIN;$/gm) || []).length, 2);   // at the start and after the first COMMIT
  const fb = exportText("sql", COLS, ROWS, sql({ dialect: "firebird", commit: 2 }), {});
  assert.ok(!/BEGIN/.test(fb) && (fb.match(/^COMMIT;$/gm) || []).length === 2);
  // Firebird has no multi-row VALUES
  const f = exportText("sql", COLS, ROWS, sql({ dialect: "firebird", batch: 50 }), {});
  assert.equal((f.match(/INSERT INTO/g) || []).length, 3);
});

t("UPDATE with key columns", () => {
  const o = sql({ dialect: "sqlite", stmt: "update", keys: ["id"] });
  assert.equal(sqlProblems(COLS, o), "");
  const s = exportText("sql", COLS, ROWS, o, {});
  assert.ok(s.includes("UPDATE artikli SET naziv = 'Miza; \"hrastova\"', cena = 129.9, datum = '2024-03-07', ustvarjen = '2024-03-07 09:05:01', aktiven = 1 WHERE id = 1;"));
  assert.match(sqlProblems(COLS, { ...o, keys: [] }), /key/);
  assert.match(sqlProblems(COLS.slice(0, 1), { ...o, keys: ["id"] }), /not a key/);
  assert.match(sqlProblems(COLS, { ...o, table: " " }), /table/);
});

t("INSERT OR UPDATE per dialect", () => {
  const up = (d) => exportText("sql", COLS, ROWS.slice(0, 1), sql({ dialect: d, stmt: "upsert", keys: ["id"] }), {});
  assert.ok(up("sqlite").includes("ON CONFLICT (id) DO UPDATE SET naziv = excluded.naziv"));
  assert.ok(up("postgres").includes("ON CONFLICT (id) DO UPDATE SET"));
  assert.ok(up("mysql").includes("ON DUPLICATE KEY UPDATE naziv = VALUES(naziv)"));
  assert.ok(up("firebird").includes('UPDATE OR INSERT INTO ARTIKLI'.replace("ARTIKLI", '"artikli"')) && up("firebird").includes('MATCHING ("id");'));
  const ms = up("mssql");
  assert.ok(ms.includes("MERGE INTO artikli AS t\nUSING (SELECT 1 AS id, 'Miza; \"hrastova\"' AS naziv"));
  assert.ok(ms.includes("WHEN MATCHED THEN UPDATE SET naziv = s.naziv") && ms.includes("WHEN NOT MATCHED THEN INSERT (id, naziv"));
  assert.ok(up("oracle").includes(" FROM dual) s\n"));
  // only key columns: nothing to update
  assert.ok(exportText("sql", COLS.slice(0, 1), [[1]], sql({ dialect: "sqlite", stmt: "upsert", keys: ["id"] }), {}).includes("DO NOTHING;"));
});

t("CREATE TABLE", () => {
  const s = exportText("sql", COLS, ROWS, sql({ dialect: "postgres", create: true }), {});
  assert.ok(s.includes("CREATE TABLE artikli (\n  id BIGINT NOT NULL,\n  naziv VARCHAR(50),\n  cena NUMERIC(18,2),\n  datum DATE,\n  ustvarjen TIMESTAMP,\n  aktiven BOOLEAN,\n  PRIMARY KEY (id)\n);"), s);
  assert.equal(sqlType({ kind: "text" }, "mssql", 300), "NVARCHAR(1000)");
  assert.equal(sqlType({ kind: "text", type: "VARCHAR(80)", sameDialect: true }, "firebird"), "VARCHAR(80)");
});

t("delimited text", () => {
  const s = exportText("csv", COLS, ROWS, { ...DEFAULTS.csv }, {});
  const lines = s.split("\r\n");
  assert.equal(lines[0], "id;naziv;cena;datum;ustvarjen;aktiven");
  assert.equal(lines[1], '1;"Miza; ""hrastova""";129,9;2024-03-07;2024-03-07 09:05:01;true');
  assert.ok(s.includes('2;"O\'Brien\nnova vrstica";;;;false'));
  const tab = exportText("csv", COLS, ROWS.slice(0, 1), { ...DEFAULTS.csv, delim: "tab", dec: ".", header: false, quoteAll: true, nullText: "NULL", eol: "lf" }, {});
  assert.equal(tab, '1\t"Miza; ""hrastova"""\t129.9\t"2024-03-07"\t"2024-03-07 09:05:01"\ttrue\n');
  assert.equal(exportText("csv", COLS.slice(2, 3), [[0.1 + 0.2]], { ...DEFAULTS.csv, header: false, eol: "lf" }, {}), "0,3\n");
  const shown = exportText("csv", COLS.slice(0, 3), [["1", "x", "1.234,50"]], { ...DEFAULTS.csv, values: "display", header: false, eol: "lf" }, {});
  assert.equal(shown, "1;x;1.234,50\n");
});

t("fixed width", () => {
  const o = { ...DEFAULTS.fixed, eol: "lf", widths: {} };
  const cols = COLS.slice(0, 3);
  const rows = ROWS.map((r) => r.slice(0, 3));
  assert.deepEqual(fixedWidths(cols, rows, o), [2, 20, 9]);
  const s = exportText("fixed", cols, rows, o, {}).split("\n");
  assert.equal(s[0], "id naziv                     cena");
  assert.equal(s[1], "-- -------------------- ---------");
  assert.equal(s[2], " 1 Miza; \"hrastova\"         129,9");
  assert.equal(s[3], " 2 O'Brien nova vrstica");
  const cut = exportText("fixed", cols, rows, { ...o, header: false, widths: { naziv: 4 }, sep: "|" }, {}).split("\n");
  assert.equal(cut[0], "1|Miza|    129,9");
});

t("XML", () => {
  assert.equal(xmlName("2nd col"), "_2nd_col");
  assert.equal(xmlName("naziv"), "naziv");
  const s = exportText("xml", COLS, ROWS, { ...DEFAULTS.xml, nulls: "nil" }, { table: "artikli" });
  assert.ok(s.startsWith('<?xml version="1.0" encoding="UTF-8"?>\n<artikli xmlns:xsi='));
  assert.ok(s.includes("    <naziv>Miza; &quot;hrastova&quot;</naziv>"));
  assert.ok(s.includes('<cena xsi:nil="true"/>'));
  assert.ok(s.includes("<ustvarjen>2024-03-07T09:05:01</ustvarjen>"));
  const a = exportText("xml", COLS.slice(0, 2), [[1, "a<b"], [2, null]], { ...DEFAULTS.xml, mode: "attributes", indent: false, root: "data" }, {});
  assert.equal(a, '<?xml version="1.0" encoding="UTF-8"?><data><row id="1" naziv="a&lt;b"/><row id="2"/></data>');
});

t("JSON in all shapes is valid", () => {
  for (const shape of ["objects", "arrays"]) for (const pretty of [true, false]) {
    const v = JSON.parse(exportText("json", COLS, ROWS, { shape, pretty }, {}));
    const first = shape === "objects" ? v[0] : Object.fromEntries(v.columns.map((c, i) => [c, v.rows[0][i]]));
    assert.deepEqual(first, { id: 1, naziv: 'Miza; "hrastova"', cena: 129.9, datum: "2024-03-07", ustvarjen: "2024-03-07T09:05:01", aktiven: true });
  }
  const lines = exportText("json", COLS, ROWS, { shape: "lines" }, {}).trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(lines.length, 3);
  assert.equal(lines[1].naziv, "O'Brien\nnova vrstica");
  assert.equal(exportText("json", COLS, [], { shape: "objects", pretty: true }, {}), "[]\n");
  assert.equal(exportText("json", [{ name: "n", kind: "number" }], [["12345678901234567890"]], { shape: "objects" }, {}), '[{"n":12345678901234567890}]\n');
});

t("HTML and Markdown", () => {
  const html = exportText("html", COLS.slice(0, 2), [[1, "<b>&"]], { values: "raw" }, { title: "artikli" });
  assert.ok(html.includes("<title>artikli</title>") && html.includes('<td class="n">1</td><td>&lt;b&gt;&amp;</td>'));
  const md = exportText("md", COLS.slice(0, 2), [[1, "a|b"]], { values: "raw" }, {});
  assert.equal(md, "| id | naziv |\n| ---: | --- |\n| 1 | a\\|b |\n");
});

t("Windows-1250 and CRC-32", () => {
  assert.deepEqual([...encodeCp1250("čšžČŠŽ a€")], [0xE8, 0x9A, 0x9E, 0xC8, 0x8A, 0x8E, 0x20, 0x61, 0x80]);
  assert.deepEqual([...encodeCp1250("→")], [63]);
  assert.equal(crc32(new TextEncoder().encode("The quick brown fox jumps over the lazy dog")), 0x414FA339);
});

t("Excel values", () => {
  assert.equal(excelSerial("1900-03-01", "date"), 61);
  assert.equal(excelSerial("2024-03-07", "date"), 45358);
  assert.equal(excelSerial("2024-03-07 12:00:00", "datetime"), 45358.5);
  assert.equal(excelSerial("06:00", "time"), 0.25);
  assert.equal(excelSerial("1850-01-01", "date"), null);
  assert.equal(excelDateFormat("dd.mm.yyyy hh:nn:ss"), "dd\\.mm\\.yyyy hh:mm:ss");
  assert.equal(sheetName("a/b:c?"), "a_b_c_");
});

t("Excel workbook", async () => {
  const rows = [...ROWS, [4, "x".repeat(10), "12345678901234567890", "2024-02-29", "2024-02-29 23:59:59", "1"]];
  const blob = await buildXlsx(COLS, rows, { ...DEFAULTS.xlsx, sheet: "Artikli" }, { dateFmt: "dd.mm.yyyy", tsFmt: "dd.mm.yyyy hh:nn" });
  writeFileSync(process.env.XLSX_OUT || "/tmp/export_test.xlsx", Buffer.from(await blob.arrayBuffer()));
  assert.ok(blob.size > 1000);
});

for (const [name, fn] of tests) { await fn(); n++; console.log("OK", name); }
console.log(`${n} tests passed`);
