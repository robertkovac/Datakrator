// Unit tests of the SQL formatter: node tests/js/sqlformat.test.mjs
import { formatSql, DEFAULT_FORMAT } from "../../datakrator/web/static/js/sqlformat.js";
let bad = 0, n = 0;
const check = (name, got, exp) => { n++; if (got !== exp) { bad++; console.log("FAIL", name, "\n" + got + "\n--- expected\n" + exp); } else console.log("ok  ", name); };
const opt = (f) => { const o = JSON.parse(JSON.stringify(DEFAULT_FORMAT)); f(o); return o; };
check("default", formatSql("select a,b from t where x=1 and y<>2 order by a"), "SELECT a,\n    b\nFROM t\nWHERE x = 1\n    AND y <> 2\nORDER BY a");
check("lower + leading commas + no cmp spaces", formatSql("SELECT a,b FROM t WHERE x=1", opt((o) => { o.keywordCase = "lower"; o.commaPosition = "before"; o.spaces.comparison = false; })),
  "select a\n    , b\nfrom t\nwhere x=1");
check("joins", formatSql("select * from a join b on b.id=a.id left outer join c on c.id=b.id and c.x=1"),
  "SELECT *\nFROM a\n    JOIN b ON b.id = a.id\n    LEFT OUTER JOIN c ON c.id = b.id\n        AND c.x = 1");
check("subquery + IN", formatSql("select a from t where id in (select id from u where z>0)"),
  "SELECT a\nFROM t\nWHERE id IN (\n    SELECT id\n    FROM u\n    WHERE z > 0\n)");
check("case", formatSql("select case when a>1 then 'x' else 'y' end v from t"), "SELECT CASE\n        WHEN a > 1 THEN 'x'\n        ELSE 'y'\n    END v\nFROM t");
check("between + unary + star + params", formatSql("select count(*),t.*,-x from t where a between 1 and 5 and b=:p"),
  "SELECT count(*),\n    t.*,\n    -x\nFROM t\nWHERE a BETWEEN 1 AND 5\n    AND b = :p");
check("tab indent + content on next line", formatSql("select a,b from t", opt((o) => { o.indent = 0; o.clauses.SELECT.contentNewline = true; o.clauses.FROM.contentNewline = true; })),
  "SELECT\n\ta,\n\tb\nFROM\n\tt");
check("insert / update / statements", formatSql("insert into t (a,b) values (1,'x');update t set a=1,b=2 where id=3"),
  "INSERT INTO t (a, b)\nVALUES (1, 'x');\n\nUPDATE t\nSET a = 1,\n    b = 2\nWHERE id = 3");
check("comments kept", formatSql("select a -- first\n, b from t /* tbl */"), "SELECT a -- first\n    ,\n    b\nFROM t /* tbl */");
check("procedure untouched", formatSql("create procedure p as begin\n  select 1;\nend"), "CREATE PROCEDURE p AS BEGIN\nSELECT 1;\nEND");
check("SET TERM scripts untouched", formatSql("SET TERM ^ ;\ncreate procedure x as begin end^"), "SET TERM ^ ;\ncreate procedure x as begin end^");
check("spaces inside parens + before func paren", formatSql("select max(a) from t", opt((o) => { o.spaces.insideParens = true; o.spaces.beforeFuncParen = true; })), "SELECT max ( a )\nFROM t");
check("union blank line", formatSql("select a from t union all select a from u"), "SELECT a\nFROM t\n\nUNION ALL\nSELECT a\nFROM u");
console.log(bad ? `${bad} of ${n} FAILED` : `${n} tests passed`);
process.exit(bad ? 1 : 0);
