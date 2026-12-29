// Unit tests of the visual query designer model: node tests/js/querymodel.test.mjs
import * as Q from "../../datakrator/web/static/js/querymodel.js";

const cols = { kupci: ["id", "naziv", "mesto", "popust", "start", "rows"], narocila: ["id", "kupec_id", "artikel_id", "kolicina", "datum"], artikli: ["id", "naziv", "cena"] };
function load(m) { for (const t of m.tables) t.cols = (cols[t.name.toLowerCase()] || []).map((n) => ({ name: n })); return Q.resolveModel(m); }
const rt = (sql, dialect = "sqlite") => Q.generateSql(load(Q.parseSql(sql)), { dialect });
let bad = 0, n = 0;
const check = (name, got, exp) => {
  n++;
  const ok = exp instanceof RegExp ? exp.test(got) : got === exp;
  if (!ok) { bad++; console.log("FAIL", name, "\n" + got + "\n--- expected\n" + exp); } else console.log("ok  ", name);
};

check("simple", rt("select * from kupci"), "SELECT kupci.*\nFROM kupci");
check("cols + where + order", rt("SELECT k.naziv, k.mesto FROM kupci k WHERE k.mesto = 'Ljubljana' AND k.popust > 5 ORDER BY k.naziv"),
  "SELECT k.naziv,\n       k.mesto\nFROM kupci k\nWHERE k.mesto = 'Ljubljana'\n  AND k.popust > 5\nORDER BY k.naziv");
check("left join + totals + having", rt("select k.naziv, sum(n.kolicina) as skupaj from kupci k left join narocila n on n.kupec_id = k.id group by k.naziv having sum(n.kolicina) > 10 order by 2 desc"),
  "SELECT k.naziv,\n       SUM(n.kolicina) AS skupaj\nFROM kupci k\n  LEFT OUTER JOIN narocila n ON n.kupec_id = k.id\nGROUP BY k.naziv\nHAVING SUM(n.kolicina) > 10\nORDER BY SUM(n.kolicina) DESC");
check("3 tables + OR rows", rt("SELECT n.id, a.naziv FROM narocila n JOIN kupci k ON k.id = n.kupec_id JOIN artikli a ON a.id = n.artikel_id WHERE k.mesto = 'Kranj' OR k.mesto = 'Koper'"),
  /INNER JOIN kupci k ON k.id = n.kupec_id\n {2}INNER JOIN artikli a ON a.id = n.artikel_id\nWHERE k.mesto = 'Kranj'\n {3}OR k.mesto = 'Koper'/);
check("unqualified columns, hidden criteria fields", rt("select naziv from kupci where popust between 1 and 5 and mesto like 'L%'"),
  "SELECT kupci.naziv\nFROM kupci\nWHERE kupci.popust between 1 and 5\n  AND kupci.mesto like 'L%'");
check("join written in WHERE", rt("select k.naziv, n.datum from kupci k, narocila n where n.kupec_id = k.id and n.kolicina > 3"),
  /FROM kupci k\n {2}INNER JOIN narocila n ON n.kupec_id = k.id\nWHERE n.kolicina > 3/);
check("right join", rt("select * from narocila n right join kupci k on k.id = n.kupec_id"), /RIGHT OUTER JOIN kupci k ON k.id = n.kupec_id/);
check("identifier quoting", Q.quoter("firebird")("naziv") + Q.quoter("firebird")("NAZIV") + Q.quoter("postgres")("Naziv") + Q.quoter("mysql")("order") + Q.quoter("mssql")("a b"),
  "\"naziv\"NAZIV\"Naziv\"`order`[a b]");
check("Access-like criteria", ["5", "Ljubljana", ">=10", "Null", "Not Null", "Lj*", "like 'a%'", "k.id", "<> 'x'"].map((c) => Q.criteriaSql("x", c)).join(" | "),
  "x = 5 | x = 'Ljubljana' | x >= 10 | x IS NULL | x IS NOT NULL | x LIKE 'Lj%' | x like 'a%' | x = k.id | x <> 'x'");
check("columns named start / rows", rt("select k.start, k.rows from kupci k"), /k\.start,\n\s+k\."rows"/);
check("count(*) + group by", rt("select k.mesto, count(*) from kupci k group by k.mesto"), "SELECT k.mesto,\n       COUNT(*)\nFROM kupci k\nGROUP BY k.mesto");
check("distinct + alias without AS", rt("select distinct k.mesto kraj from kupci k"), "SELECT DISTINCT k.mesto AS kraj\nFROM kupci k");
check("schema-qualified table", rt("select x.naziv from public.kupci x", "postgres"), "SELECT x.naziv\nFROM public.kupci x");
check("expression field", rt("select k.popust * 2 as dvojni, upper(k.naziv) from kupci k"), "SELECT k.popust * 2 AS dvojni,\n       upper(k.naziv)\nFROM kupci k");
check("criteria on expression", rt("select k.naziv from kupci k where upper(k.mesto) = 'KOPER'"), /WHERE upper\(k\.mesto\) = 'KOPER'/);

// model built by hand (as the designer does)
const m = Q.emptyModel();
const t1 = { id: "a", name: "kupci", alias: "", cols: [] }, t2 = { id: "b", name: "narocila", alias: "", cols: [] };
m.tables.push(t1, t2);
m.joins.push({ id: "j", a: { t: "a", col: "id" }, b: { t: "b", col: "kupec_id" }, type: "LEFT" });
m.fields.push(Q.newField({ t: "a", col: "naziv" }), Q.newField({ t: "b", col: "kolicina", total: "Sum", alias: "qty" }), Q.newField({ t: "b", col: "datum", total: "Where", show: false, crit: [">= '2025-01-01'", "", ""] }));
m.totals = true;
check("designer model → SQL", Q.generateSql(m, { dialect: "sqlite" }),
  "SELECT kupci.naziv,\n       SUM(narocila.kolicina) AS qty\nFROM kupci\n  LEFT OUTER JOIN narocila ON narocila.kupec_id = kupci.id\nWHERE narocila.datum >= '2025-01-01'\nGROUP BY kupci.naziv");
m.tables.push({ id: "c", name: "artikli", alias: "", cols: [] });
check("unjoined table → CROSS JOIN", Q.generateSql(m, {}), /CROSS JOIN artikli/);

// selectable procedure in FROM
{
  const pm = Q.parseSql("select p.a, p.b from MYPROC(:id, 5, '') p where p.a > 1");
  const pt = pm.tables[0];
  check("procedure in FROM parsed", JSON.stringify([pt.name, pt.proc, pt.args, pt.alias]), JSON.stringify(["MYPROC", true, [":id", "5", "''"], "p"]));
  pt.cols = [{ name: "a" }, { name: "b" }];
  const rm = Q.resolveModel(pm);
  check("procedure in FROM → SQL", Q.generateSql(rm, {}), /FROM MYPROC\(:id, 5, ''\) p/);
  rm.tables[0].args = [":id", "", "'x'"];
  check("empty procedure argument → NULL", Q.generateSql(rm, {}), /MYPROC\(:id, NULL, 'x'\)/);
}

// procedure parameters with a default value left out (null)
{
  const pm = Q.parseSql("select p.a from P(:x) p");
  pm.tables[0].cols = [{ name: "a" }];
  const rm = Q.resolveModel(pm);
  const t = rm.tables[0];
  t.inputs = [{ name: "X", fill: null }, { name: "Y", fill: "0" }, { name: "Z", fill: "'a'" }];
  t.args = [":x", null, null];
  check("trailing left-out parameters dropped", Q.generateSql(rm, {}), /FROM P\(:x\) p/);
  t.args = [":x", null, "'b'"];
  check("left-out parameter before a given one → its default", Q.generateSql(rm, {}), /FROM P\(:x, 0, 'b'\) p/);
  t.args = [null, null, null];
  check("all left out → P()", Q.generateSql(rm, {}), /FROM P\(\) p/);
}

for (const badSql of ["select 1 union select 2", "with a as (select 1) select * from a", "select * from (select 1) x", "select * from kupci limit 5",
  "delete from kupci", "select * from kupci k join narocila n using (id)", "select * from kupci k join narocila n on n.kupec_id > k.id"]) {
  n++;
  try { load(Q.parseSql(badSql)); bad++; console.log("FAIL should reject:", badSql); } catch (e) { console.log("ok   rejects:", e.message); }
}
console.log(bad ? `${bad} of ${n} FAILED` : `${n} tests passed`);
process.exit(bad ? 1 : 0);
