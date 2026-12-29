// node tests/js/tracestats.test.mjs
import assert from "node:assert/strict";
import { normalizeSql, groupStats, sortStats, eventsCsv, statsCsv } from "../../datakrator/web/static/js/tracestats.js";

assert.equal(normalizeSql("select * from t where id = 5 and name = 'Ana''s' -- x\n and v > -2.5"), "select * from t where id = ? and name = ? and v > ?");
assert.equal(normalizeSql("SELECT a1, t2.x FROM T2 WHERE ID IN (1, 2, 3)"), "SELECT a1, t2.x FROM T2 WHERE ID IN (?, …)");
assert.equal(normalizeSql("select /* c */ 1"), "select ?");

const ev = [
  { event: "EXECUTE_STATEMENT_FINISH", sql: "select * from t where id = 1", ms: 10, records: 1, reads: 3, user: "ANA", ts: "2026-01-01T10:00:01" },
  { event: "EXECUTE_STATEMENT_FINISH", sql: "SELECT * FROM t WHERE id = 2", ms: 30, records: 1, reads: 2, user: "BOR", ts: "2026-01-01T10:00:02" },
  { event: "EXECUTE_STATEMENT_FINISH", sql: "update t set x = 'a' where id = 9", ms: 5, records: 0, user: "ANA", ts: "2026-01-01T10:00:03" },
  { event: "ATTACH_DATABASE", user: "ANA" },
  { event: "EXECUTE_PROCEDURE_FINISH", object: "P_CALC", object_kind: "procedure", ms: 50 },
  { event: "ERROR AT JStatement::execute", sql: "select * from t where id = 3", error: "deadlock", ts: "2026-01-01T10:00:04" },
];
const g = groupStats(ev);
assert.equal(g.length, 3);
const sel = g.find((x) => x.norm.toLowerCase().startsWith("select"));
assert.equal(sel.count, 3);
assert.equal(sel.total, 40);
assert.equal(sel.avg, 20);
assert.equal(sel.max, 30);
assert.equal(sel.errors, 1);
assert.deepEqual(sel.users, ["ANA", "BOR"]);
assert.equal(sel.sql, "SELECT * FROM t WHERE id = 2");          // the example: the longest run
assert.equal(sel.first, "2026-01-01T10:00:01");
assert.equal(sortStats(g, "total")[0].norm, "procedure P_CALC");
assert.equal(sortStats(g, "count")[0], sel);
assert.equal(sortStats(g, "avg", false)[0].norm, "update t set x = ? where id = ?");

const csv = eventsCsv(ev.slice(0, 1));
assert.ok(csv.startsWith("\ufefftime;event;connection"));
assert.ok(csv.includes("2026-01-01T10:00:01;EXECUTE_STATEMENT_FINISH;"));
const scsv = statsCsv(sortStats(g));
assert.ok(scsv.split("\r\n")[1].startsWith("procedure P_CALC;1;50;50;50"));
assert.ok(scsv.includes('"ANA, BOR"') === false && scsv.includes("ANA, BOR"));
console.log("tracestats: OK");

// ---- comparison of two periods
import { compareStats, sortCompare, compareCsv } from "../../datakrator/web/static/js/tracestats.js";
const before = [
  { event: "EXECUTE_STATEMENT_FINISH", sql: "select * from t where id = 1", ms: 10 },
  { event: "EXECUTE_STATEMENT_FINISH", sql: "select * from t where id = 2", ms: 30 },
  { event: "EXECUTE_STATEMENT_FINISH", sql: "delete from old where x = 1", ms: 5 },
];
const after = [
  { event: "EXECUTE_STATEMENT_FINISH", sql: "select * from t where id = 7", ms: 5 },
  { event: "EXECUTE_STATEMENT_FINISH", sql: "insert into n values (1)", ms: 2 },
];
const cmp = compareStats(before, after);
assert.equal(cmp.length, 3);
const sel2 = cmp.find((x) => x.norm.startsWith("select"));
assert.equal(sel2.a.avg, 20);
assert.equal(sel2.b.avg, 5);
assert.equal(sel2.change, -75);
assert.equal(cmp.find((x) => x.norm.startsWith("insert")).a, null);
assert.equal(sortCompare(cmp, "change", false)[0], sel2);           // the biggest speed-up first (ascending)
assert.equal(sortCompare(cmp, "total")[0], sel2);
const ccsv = compareCsv(sortCompare(cmp, "sql", false), "before", "after").split("\r\n");
assert.ok(ccsv[0].includes("runs before;runs after"));
assert.ok(ccsv[3].startsWith("select * from t where id = ?;2;1;20;5;-75;40;5"));
console.log("tracestats compare: OK");

// ---- 1.45: trend of a statement and the warning when it becomes slower
{
  const { trendSeries, slowdowns, trendPoints, groupStats: gs } = await import("../../datakrator/web/static/js/tracestats.js");
  const mk = (i, ms, sql = `select * from k where id = ${i}`) => ({ event: "EXECUTE_STATEMENT_FINISH", sql, ms, ts: `2026-01-01T10:00:${String(i).padStart(2, "0")}` });
  const evs = [];
  for (let i = 0; i < 6; i++) evs.push(mk(i, 10));
  for (let i = 6; i < 12; i++) evs.push(mk(i, 40));                  // the same statement, 4× slower
  for (let i = 12; i < 24; i++) evs.push(mk(i, 3, `update x set a = ${i}`));
  const key = gs([evs[0]])[0].key;
  const ser = trendSeries([...evs].reverse(), key);
  assert.equal(ser.length, 12);
  assert.deepEqual(ser.slice(0, 2).map((p) => p.ms), [10, 10]);         // (in time order)
  const sd = slowdowns(evs, { pct: 50 });
  assert.equal(sd.length, 1);
  assert.equal(sd[0].key, key);
  assert.equal(sd[0].baseline, 10);
  assert.equal(sd[0].recent, 40);
  assert.equal(Math.round(sd[0].change), 300);
  assert.equal(slowdowns(evs, { pct: 400 }).length, 0);                // (not slower by more than 400 %)
  assert.equal(slowdowns(evs.slice(0, 8)).length, 0);                   // (too few runs to tell)
  assert.deepEqual(trendPoints(ser, 3), [10, 25, 40]);
  console.log("trend and slowdowns OK");
}

// ---- 1.46: slower than in a saved session (the baseline of Compare with…)
{
  const { slowdownsVs } = await import("../../datakrator/web/static/js/tracestats.js");
  const mk = (i, ms, sql = `select * from k where id = ${i}`) => ({ event: "EXECUTE_STATEMENT_FINISH", sql, ms, ts: `2026-01-01T10:00:${String(i).padStart(2, "0")}` });
  const base = [mk(1, 10), mk(2, 12), mk(3, 8), mk(4, 3, "update x set a = 1")];
  const now = [mk(5, 30), mk(6, 31), mk(7, 29), mk(8, 3, "update x set a = 2"), mk(9, 3, "update x set a = 3"), mk(10, 4, "update x set a = 4"),
    mk(11, 99, "delete from y where id = 1"), mk(12, 99, "delete from y where id = 2"), mk(13, 99, "delete from y where id = 3")];
  const sd = slowdownsVs(base, now, { pct: 50 });
  assert.equal(sd.length, 1);                                     // (the update is not slower; the delete is not in the file)
  assert.equal(sd[0].baseline, 10);
  assert.equal(sd[0].recent, 30);
  assert.equal(sd[0].against, "file");
  assert.equal(slowdownsVs(base, now.slice(0, 2)).length, 0);    // (fewer than 3 runs)
  console.log("slowdowns against a saved session OK");
}
