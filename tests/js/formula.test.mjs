// node tests/js/formula.test.mjs
import assert from "node:assert/strict";
import { parse, compile, computeAll, display, colLetter, letterIndex, FErr } from "../../datakrator/web/static/js/formula.js";

let n = 0;
const t = (name, fn) => { fn(); n++; console.log("OK", name); };

const cols = [{ name: "Ime" }, { name: "Cena" }, { name: "Količina" }, { name: "Datum" }, { name: "Mesto" }];
const kinds = ["text", "number", "number", "date", "text"];
const base = () => [
  ["Ana", 10, 2, "2025-01-31", "Ljubljana"],
  ["Bojan", 5.5, 4, "2024-02-29", null],
  ["Cene", 0, 0, null, "Maribor"],
  ["Darja", 100, 1, "2025-12-01", "Ljubljana"],
];
function calc(formula, format) {
  const rows = base();
  const st = computeAll(cols, kinds, rows, [{ name: "X", formula }]);
  if (st[0]) return st[0].error;
  return rows.map((r) => (format ? display(r[5], format) : r[5]));
}
const codes = (arr) => arr.map((v) => (v instanceof FErr ? v.code : v));

t("letters", () => { assert.equal(colLetter(0), "A"); assert.equal(colLetter(27), "AB"); assert.equal(letterIndex("AB"), 27); });
t("parse precedence", () => { assert.deepEqual(calc("=1+2*3^2"), [19, 19, 19, 19]); assert.deepEqual(calc("=-2^2"), [4, 4, 4, 4]); });
t("row refs", () => assert.deepEqual(calc("=[@Cena]*[@Količina]"), [20, 22, 0, 100]));
t("implicit row ref and letters", () => assert.deepEqual(calc("=[Cena] + B"), [20, 11, 0, 200]));
t("bare names", () => assert.deepEqual(calc("=Cena*2"), [20, 11, 0, 200]));
t("decimal comma", () => assert.deepEqual(calc("=[@Cena]*1,5"), [15, 8.25, 0, 150]));
t("semicolon args", () => assert.deepEqual(calc('=IF([@Cena]>=10;"drago";"poceni")'), ["drago", "poceni", "poceni", "drago"]));
t("comma args", () => assert.deepEqual(calc('=IF([@Cena]>=10,"drago","poceni")'), ["drago", "poceni", "poceni", "drago"]));
t("whole column SUM", () => assert.deepEqual(calc("=ROUND([@Cena]/SUM([Cena])*100;1)"), [8.7, 4.8, 0, 86.6]));
t("div0 and IFERROR", () => {
  assert.deepEqual(codes(calc("=[@Cena]/[@Količina]")), [5, 1.375, "#DIV/0!", 100]);
  assert.deepEqual(calc("=IFERROR([@Cena]/[@Količina]; 0)"), [5, 1.375, 0, 100]);
});
t("concat & text", () => assert.deepEqual(calc('=UPPER(LEFT([@Ime];2)) & "-" & LEN([@Ime])'), ["AN-3", "BO-5", "CE-4", "DA-5"]));
t("blank handling", () => assert.deepEqual(calc('=IF(ISBLANK([@Mesto]);"?";[@Mesto])'), ["Ljubljana", "?", "Maribor", "Ljubljana"]));
t("dates", () => {
  assert.deepEqual(calc("=YEAR([@Datum])"), [2025, 2024, null, 2025]);
  assert.deepEqual(calc("=[@Datum]+1", "date"), ["2025-02-01", "2024-03-01", "1899-12-31", "2025-12-02"]);
  assert.deepEqual(calc('=TEXT([@Datum];"dd.mm.yyyy")'), ["31.01.2025", "29.02.2024", "", "01.12.2025"]);
  assert.deepEqual(calc('=DATEDIF(DATE(2024;1;15);[@Datum];"M")').slice(0, 2), [12, 1]);
  assert.deepEqual(calc("=EOMONTH([@Datum];1)", "date")[0], "2025-02-28");
});
t("COUNTIF/SUMIF", () => {
  assert.deepEqual(calc('=COUNTIF([Mesto];[@Mesto])'), [2, 1, 1, 2]);
  assert.deepEqual(calc('=SUMIF([Mesto];"Ljub*";[Cena])'), [110, 110, 110, 110]);
  assert.deepEqual(calc('=COUNTIF([Cena];">5")'), [3, 3, 3, 3]);
});
t("RANK", () => assert.deepEqual(calc("=RANK([@Cena];[Cena])"), [2, 3, 4, 1]));
t("comparison and logic", () => assert.deepEqual(calc('=AND([@Cena]>1;[@Količina]<4)'), [true, false, false, true]));
t("percent", () => assert.deepEqual(calc("=[@Cena]*10%"), [1, 0.55, 0, 10]));
t("formats", () => { assert.equal(display(1234.5, "num2"), (1234.5).toLocaleString("en-US", { minimumFractionDigits: 2 })); assert.equal(display(0.125, "pct"), "12.5%"); });
t("errors", () => {
  assert.match(calc("=[Ne obstaja]*2"), /does not exist/);
  assert.match(calc("=FOO(1)"), /Unknown function/);
  assert.match(calc("=1+"), /Incomplete/);
  assert.match(calc('="abc'), /closing quote/);
  assert.deepEqual(codes(calc('=[@Ime]*2')), ["#VALUE!", "#VALUE!", "#VALUE!", "#VALUE!"]);
});
t("computed referencing computed + cycles", () => {
  const rows = base();
  const st = computeAll(cols, kinds, rows, [{ name: "Skupaj", formula: "=[@Cena]*[@Količina]" }, { name: "Z DDV", formula: "=[@Skupaj]*1,22" }]);
  assert.equal(st[0], null); assert.equal(st[1], null); assert.equal(rows[0][6], 24.4);
  const r2 = base();
  const st2 = computeAll(cols, kinds, r2, [{ name: "A1", formula: "=[@B1]" }, { name: "B1", formula: "=[@A1]+1" }]);
  assert.ok(st2[0] && st2[1]);
});
t("column order independence", () => {
  const rows = base();
  const st = computeAll(cols, kinds, rows, [{ name: "Z DDV", formula: "=[@Skupaj]*1,22" }, { name: "Skupaj", formula: "=[@Cena]*[@Količina]" }]);
  assert.equal(st[0], null); assert.equal(rows[0][5], 24.4);
});
t("big data perf", () => {
  const rows = Array.from({ length: 100000 }, (_, i) => ["x" + i, i % 97, i % 7, "2025-01-01", i % 3 ? "A" : "B"]);
  const t0 = Date.now();
  computeAll(cols, kinds, rows, [{ name: "Delež", formula: "=[@Cena]/SUM([Cena])" }, { name: "R", formula: '=IF([@Količina]>3;"veliko";"malo")' }]);
  const ms = Date.now() - t0;
  assert.ok(ms < 3000, ms + " ms");
  console.log("   100,000 rows:", ms, "ms");
});
// ---------------- lookups (like Excel)
const mesta = { names: ["Kraj", "Posta", "Regija"], rows: [["Ljubljana", 1000, "Osrednja"], ["Maribor", 2000, "Štajerska"], ["Koper", 6000, "Primorska"]] };
const tables = (nm) => (nm.toLowerCase() === "mesta" ? mesta : nm === "loading" ? null : { error: `The table ${nm} does not exist` });
function calcT(formula) {
  const rows = base();
  const st = computeAll(cols, kinds, rows, [{ name: "X", formula }], tables);
  if (st[0]) return st[0].error;
  return codes(rows.map((r) => r[5]));
}
t("XLOOKUP in another table", () => assert.deepEqual(calcT("=XLOOKUP([@Mesto], mesta[Kraj], mesta[Posta])"), [1000, "#N/A", 2000, 1000]));
t("XLOOKUP if_not_found, case-insensitive", () => assert.deepEqual(calcT('=XLOOKUP(UPPER([@Mesto]); MESTA[kraj]; Mesta[Regija]; "?")'), ["Osrednja", "?", "Štajerska", "Osrednja"]));
t("XLOOKUP next smaller / larger", () => {
  assert.deepEqual(calcT("=XLOOKUP([@Cena]*30, mesta[Posta], mesta[Kraj], \"-\", -1)"), ["-", "-", "-", "Maribor"]);
  assert.deepEqual(calcT("=XLOOKUP([@Cena]*30, mesta[Posta], mesta[Kraj], \"-\", 1)"), ["Ljubljana", "Ljubljana", "Ljubljana", "Koper"]);
});
t("VLOOKUP exact with column number and name", () => {
  assert.deepEqual(calcT("=VLOOKUP([@Mesto], mesta, 3, FALSE)"), ["Osrednja", "#N/A", "Štajerska", "Osrednja"]);
  assert.deepEqual(calcT('=VLOOKUP([@Mesto], mesta[[Kraj]:[Posta]], "Posta", 0)'), [1000, "#N/A", 2000, 1000]);
  assert.deepEqual(calcT("=VLOOKUP([@Mesto], mesta[[Kraj]:[Posta]], 3, FALSE)"), ["#REF!", "#REF!", "#REF!", "#REF!"]);
});
t("INDEX / MATCH", () => {
  assert.deepEqual(calcT("=INDEX(mesta[Regija], MATCH([@Mesto], mesta[Kraj], 0))"), ["Osrednja", "#N/A", "Štajerska", "Osrednja"]);
  assert.deepEqual(calcT("=INDEX(mesta, 2, 3)"), ["Štajerska", "Štajerska", "Štajerska", "Štajerska"]);
  assert.deepEqual(calcT('=MATCH("Kop*", mesta[Kraj], 0)'), [3, 3, 3, 3]);
  assert.deepEqual(calcT("=XMATCH([@Mesto], mesta[Kraj])"), [1, "#N/A", 2, 1]);
});
t("lookup in a column of the same result", () => {
  assert.deepEqual(calcT('=XLOOKUP("Darja", [Ime], [Cena])'), [100, 100, 100, 100]);
  assert.deepEqual(calcT("=LOOKUP([@Cena], [Cena], [Ime])"), ["Ana", "Bojan", "Cene", "Darja"]);
});
t("numbers and texts as keys", () => {
  const nums = { names: ["id", "naziv"], rows: [[1, "ena"], [2, "dve"]] };
  const rows = [["1"], ["2"], [3]];
  computeAll([{ name: "k" }], ["text"], rows, [{ name: "X", formula: "=XLOOKUP([@k], t[id], t[naziv], \"?\")" }], () => nums);
  assert.deepEqual(rows.map((r) => r[1]), ["ena", "dve", "?"]);
});
t("lookup errors", () => {
  assert.deepEqual(calcT("=XLOOKUP([@Mesto], nic[Kraj], nic[Posta])"), ["#REF!", "#REF!", "#REF!", "#REF!"]);
  assert.deepEqual(calcT("=XLOOKUP([@Mesto], mesta[Nikjer], mesta[Posta])"), ["#REF!", "#REF!", "#REF!", "#REF!"]);
  assert.deepEqual(calcT("=XLOOKUP([@Mesto], loading[a], loading[b])"), ["#N/A", "#N/A", "#N/A", "#N/A"]);
  assert.deepEqual(calcT("=XLOOKUP([@Mesto], mesta[[Kraj]:[Posta]], mesta[Posta])"), ["#VALUE!", "#VALUE!", "#VALUE!", "#VALUE!"]);
  assert.deepEqual(calcT("=SUM(mesta[Posta])"), [9000, 9000, 9000, 9000]);
});
t("lookup speed", () => {
  const big = { names: ["id", "v"], rows: Array.from({ length: 50000 }, (_, i) => [i, "v" + i]) };
  const rows = Array.from({ length: 50000 }, (_, i) => [(i * 7) % 50000]);
  const t0 = Date.now();
  computeAll([{ name: "k" }], ["number"], rows, [{ name: "X", formula: "=XLOOKUP([@k], big[id], big[v])" }], () => big);
  assert.equal(rows[3][1], "v21");
  assert.ok(Date.now() - t0 < 1500, (Date.now() - t0) + " ms");
});

console.log(`\n${n} tests passed`);
