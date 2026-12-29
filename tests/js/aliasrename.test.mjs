import assert from "node:assert/strict";
import { analyse, refAtSlot, refAt, qualifierEdits, qualifierOf, applyEdits, mapPos } from "../../datakrator/web/static/js/aliasrename.js";

let n = 0;
const t = (name, fn) => { fn(); n++; console.log("OK", name); };
const refsOf = (sql) => analyse(sql).flatMap((st) => st.refs.map((r) => [sql.slice(r.s, r.e), r.alias?.name ?? null]));
/** rename the qualifier of the table reference starting at the text `at` from oldQ to newQ */
function rename(sql, at, oldQ, newQ) {
  const sts = analyse(sql);
  const hit = refAt(sts, sql.indexOf(at));
  assert.ok(hit, "no table at " + at);
  const r = qualifierEdits(hit.stmt, hit.ref, oldQ, newQ);
  return r.skipped ? "SKIPPED: " + r.skipped : applyEdits(sql, r.edits);
}

t("table references and aliases", () => {
  assert.deepEqual(refsOf("select k.naziv from kupci k join narocila as n on n.kupec_id = k.id where k.id > 1"),
    [["kupci", "k"], ["narocila", "n"]]);
  assert.deepEqual(refsOf("select * from dbo.kupci k, artikli a, (select 1 x) s left join t on 1=1"),
    [["dbo.kupci", "k"], ["artikli", "a"], ["(select 1 x)", "s"], ["t", null]]);
  assert.deepEqual(refsOf('select * from "Order Items" "oi" where 1=1'), [['"Order Items"', '"oi"']]);
  assert.deepEqual(refsOf("update kupci k set naziv = 'x' where k.id = 1"), [["kupci", "k"]]);
  assert.deepEqual(refsOf("delete from kupci k where k.id = 1"), [["kupci", "k"]]);
  assert.deepEqual(refsOf("select * from kupci where id = 1 order by naziv"), [["kupci", null]]);
  assert.deepEqual(refsOf("select * from kupci group by 1"), [["kupci", null]]);
  // functions with commas inside do not start a new table
  assert.deepEqual(refsOf("select coalesce(a, b) from t1 x where f(1, 2) = 3"), [["t1", "x"]]);
});

t("rename an alias in the same statement only", () => {
  const sql = "select k.naziv, K.id, upper(k.naziv) from kupci k join narocila n on n.kupec_id = k.id where k.id = 1 order by k.naziv;\nselect k.x from tabela k";
  assert.equal(rename(sql, "kupci k", "k", "ku"),
    "select ku.naziv, ku.id, upper(ku.naziv) from kupci k join narocila n on n.kupec_id = ku.id where ku.id = 1 order by ku.naziv;\nselect k.x from tabela k");
});

t("strings, comments, schema names and column names are not touched", () => {
  const sql = "select k.naziv, 'k.x' as k, k -- k.y\n from k.kupci k /* k.z */ where k.k = 1";
  assert.equal(rename(sql, "k.kupci", "k", "ku"), "select ku.naziv, 'k.x' as k, k -- k.y\n from k.kupci k /* k.z */ where ku.k = 1");
});

t("adding and removing an alias", () => {
  assert.equal(rename("select kupci.naziv from kupci where kupci.id = 1", "kupci where", "kupci", "k"),
    "select k.naziv from kupci where k.id = 1");
  assert.equal(rename("select k.naziv from kupci where k.id = 1", "kupci where", "k", "kupci"),
    "select kupci.naziv from kupci where kupci.id = 1");
});

t("conflicts are not renamed", () => {
  assert.match(rename("select k.a, n.b from kupci k join narocila n on 1=1", "kupci k", "k", "n"), /already used/);
  assert.match(rename("select k.a from kupci k where exists (select 1 from x k)", "kupci k", "k", "ku"), /more than one table/);
});

t("quoted aliases", () => {
  assert.equal(rename('select "k".naziv, k.id from kupci "k"', 'kupci "k"', '"k"', '"Kupec"'), 'select "Kupec".naziv, k.id from kupci "k"');
});

t("where an alias is edited", () => {
  const sql = "select * from kupci k where 1=1";
  const sts = analyse(sql);
  const at = (pos) => refAtSlot(sts, pos)?.ref.table ?? null;
  assert.equal(at(sql.indexOf(" k ") + 2), "kupci");          // after the alias
  assert.equal(at(sql.indexOf(" k ") + 1), "kupci");          // before the alias
  assert.equal(at(sql.indexOf("where") + 2), null);
  const s2 = "select * from kupci as  where 1";
  assert.equal(refAtSlot(analyse(s2), s2.indexOf("as  ") + 3)?.ref.table, "kupci");   // after AS, alias removed
  const s3 = "select * from kupci";
  assert.equal(refAtSlot(analyse(s3), s3.length)?.ref.table, "kupci");
  assert.equal(qualifierOf(analyse("select * from kupci")[0].refs[0]), "kupci");
});

t("positions through edits", () => {
  const edits = [{ s: 7, e: 8, text: "ku" }, { s: 20, e: 21, text: "ku" }];
  assert.equal(mapPos(5, edits), 5);
  assert.equal(mapPos(10, edits), 11);
  assert.equal(mapPos(25, edits), 27);
});

console.log(`${n} tests passed`);
