import assert from "node:assert/strict";
import { splitRoutine, routineParams, replaceParams, parseParam, paramSql } from "../../datakrator/web/static/js/routineparams.js";
let n = 0;
const t = (name, fn) => { fn(); n++; console.log("OK", name); };

const FB = `CREATE OR ALTER PROCEDURE SEL_KUPCI (
  MIN_ID INTEGER NOT NULL = 0,
  MESTO VARCHAR(40) CHARACTER SET UTF8 COLLATE UNICODE_CI DEFAULT 'Ljubljana', -- town
  D D_DATUM,
  T TYPE OF D_ZNESEK,
  C TYPE OF COLUMN KUPCI.NAZIV
)
RETURNS (
  ID INTEGER,
  "Naziv kupca" VARCHAR(80),
  ZNESEK NUMERIC(15, 2) NOT NULL
)
AS
DECLARE VARIABLE X INTEGER;
BEGIN
  FOR SELECT id, naziv FROM kupci WHERE id >= :min_id INTO :id, :"Naziv kupca" DO SUSPEND; /* ( */
END`;

t("firebird: split", () => {
  const sp = splitRoutine(FB, "firebird");
  assert.equal(sp.name, "SEL_KUPCI");
  assert.ok(FB.slice(sp.restStart).startsWith("AS\nDECLARE"));
});
t("firebird: parse inputs", () => {
  const r = routineParams(FB, "firebird");
  assert.deepEqual(r.inputs.map((p) => [p.name, p.type, p.notNull, p.charset, p.collation, p.default]), [
    ["MIN_ID", "INTEGER", true, "", "", "0"],
    ["MESTO", "VARCHAR(40)", false, "UTF8", "UNICODE_CI", "'Ljubljana'"],
    ["D", "D_DATUM", false, "", "", null],
    ["T", "TYPE OF D_ZNESEK", false, "", "", null],
    ["C", "TYPE OF COLUMN KUPCI.NAZIV", false, "", "", null],
  ]);
});
t("firebird: parse outputs", () => {
  const r = routineParams(FB, "firebird");
  assert.deepEqual(r.outputs.map((p) => [p.name, p.type, p.notNull]), [["ID", "INTEGER", false], ["Naziv kupca", "VARCHAR(80)", false], ["ZNESEK", "NUMERIC(15,2)", true]]);
});
t("firebird: write back (round trip, body kept)", () => {
  const r = routineParams(FB, "firebird");
  const out = replaceParams(FB, "firebird", r.inputs, r.outputs);
  assert.ok(out.includes("  MESTO VARCHAR(40) CHARACTER SET UTF8 COLLATE UNICODE_CI = 'Ljubljana',"));
  assert.ok(out.includes('  "Naziv kupca" VARCHAR(80),'));
  assert.ok(out.endsWith(FB.slice(splitRoutine(FB, "firebird").restStart)));
  assert.deepEqual(routineParams(out, "firebird"), r);
});
t("firebird: add, remove, reorder", () => {
  const r = routineParams(FB, "firebird");
  const ins = [r.inputs[1], r.inputs[0], { name: "NOVI", type: "SMALLINT", default: "1" }];
  const out = replaceParams(FB, "firebird", ins, []);
  const r2 = routineParams(out, "firebird");
  assert.deepEqual(r2.inputs.map((p) => p.name), ["MESTO", "MIN_ID", "NOVI"]);
  assert.equal(r2.outputs.length, 0);
  assert.ok(!/RETURNS/.test(out));
});
t("firebird: no parameters", () => {
  const src = "CREATE PROCEDURE P\nAS\nBEGIN\nEND";
  const r = routineParams(src, "firebird");
  assert.deepEqual([r.inputs.length, r.outputs.length], [0, 0]);
  const out = replaceParams(src, "firebird", [{ name: "A", type: "INTEGER" }], [{ name: "B", type: "VARCHAR(10)" }]);
  assert.equal(out, "CREATE PROCEDURE P (\n  A INTEGER\n)\nRETURNS (\n  B VARCHAR(10)\n)\nAS\nBEGIN\nEND");
});
t("firebird: output parameters never get a default", () => {
  assert.equal(paramSql({ name: "X", type: "INTEGER", default: "1" }, "firebird", true), "X INTEGER");
  assert.equal(parseParam("X INTEGER = 1", "firebird", true).default, null);
});

const PG = `CREATE OR REPLACE FUNCTION public.f(a integer, OUT b text, c numeric(10,2) DEFAULT 0.5, VARIADIC d text[] = '{}')
 RETURNS record
 LANGUAGE plpgsql
AS $function$ BEGIN b := (a)::text; END $function$`;
t("postgres: parse", () => {
  const r = routineParams(PG, "postgres");
  assert.deepEqual(r.inputs.map((p) => [p.mode, p.name, p.type, p.default]), [
    ["", "a", "integer", null], ["OUT", "b", "text", null], ["", "c", "numeric(10,2)", "0.5"], ["VARIADIC", "d", "text[]", "'{}'"]]);
});
t("postgres: write back", () => {
  const r = routineParams(PG, "postgres");
  r.inputs[0].default = "1";
  const out = replaceParams(PG, "postgres", r.inputs);
  assert.ok(out.startsWith("CREATE OR REPLACE FUNCTION public.f (\n  a integer DEFAULT 1,\n  OUT b text,"));
  assert.ok(out.endsWith("RETURNS record\n LANGUAGE plpgsql\nAS $function$ BEGIN b := (a)::text; END $function$"));
});

const MS = `CREATE PROCEDURE dbo.p @a int, @b varchar(10) = 'x' OUTPUT, @t dbo.TT READONLY
WITH RECOMPILE
AS
BEGIN SELECT 1 END`;
t("mssql: parse without parentheses", () => {
  const r = routineParams(MS, "mssql");
  assert.deepEqual(r.inputs.map((p) => [p.name, p.type, p.default, p.output, p.readonly]), [
    ["@a", "int", null, false, false], ["@b", "varchar(10)", "'x'", true, false], ["@t", "dbo.TT", null, false, true]]);
});
t("mssql: write back", () => {
  const r = routineParams(MS, "mssql");
  r.inputs.push({ name: "c", type: "date", default: "NULL" });
  const out = replaceParams(MS, "mssql", r.inputs);
  assert.ok(out.startsWith("CREATE PROCEDURE dbo.p\n  @a int,\n  @b varchar(10) = 'x' OUTPUT,\n  @t dbo.TT READONLY,\n  @c date = NULL\nWITH RECOMPILE"));
  assert.deepEqual(routineParams(out, "mssql").inputs.map((p) => p.name), ["@a", "@b", "@t", "@c"]);
});
t("mssql: parentheses", () => {
  const r = routineParams("CREATE OR ALTER PROC p (@x int = 5)\nAS SELECT @x", "mssql");
  assert.deepEqual(r.inputs.map((p) => [p.name, p.default]), [["@x", "5"]]);
});
t("not a procedure", () => assert.equal(splitRoutine("SELECT 1", "firebird"), null));
console.log(`\n${n} tests passed`);
