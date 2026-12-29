// Query model of the visual designer (Access-like "Design view"):
//   tables (with alias + position), joins between columns, and a field grid
//   (field, table, alias, total, sort, show, criteria rows).
// generateSql(model) builds a SELECT; parseSql(text) turns a simple SELECT back into a model.
// Pure functions – no DOM – so they can be unit tested with Node.

export const TOTALS = ["Group By", "Sum", "Avg", "Min", "Max", "Count", "Expression", "Where"];
export const AGG = { Sum: "SUM", Avg: "AVG", Min: "MIN", Max: "MAX", Count: "COUNT" };
export const JOIN_TYPES = ["INNER", "LEFT", "RIGHT", "FULL"];
export const CRIT_ROWS = 3;

let seq = 0;
export const newId = (p = "t") => `${p}${++seq}${Math.random().toString(36).slice(2, 6)}`;

export function emptyModel() {
  return { tables: [], joins: [], fields: [], distinct: false, totals: false };
}

export function newField(over = {}) {
  return { id: newId("f"), kind: "col", t: null, col: null, expr: "", alias: "", total: "Group By", sort: "", show: true,
    crit: Array(CRIT_ROWS).fill(""), ...over };
}

// ------------------------------------------------------------------ identifiers
const RESERVED = new Set(("select from where group by order having join inner left right full outer cross on and or not null is in like " +
  "between as distinct all union case when then else end table index key primary foreign references user date time timestamp " +
  "value values level size type position count sum min max avg desc asc limit offset top first skip rows row column check default " +
  "grant role session current natural using with into insert update delete create drop alter set exists any some").split(" "));

/** identifier quoting for a dialect: {dialect} */
export function quoter(dialect) {
  const [o, c] = dialect === "mysql" ? ["`", "`"] : dialect === "mssql" || dialect === "access" ? ["[", "]"] : ["\"", "\""];
  const upper = dialect === "firebird" || dialect === "oracle";
  const lower = dialect === "postgres";
  return (name) => {
    if (name === "*") return name;
    const plain = /^[A-Za-z_][A-Za-z0-9_$]*$/.test(name) && !RESERVED.has(name.toLowerCase());
    if (plain && (!upper || name === name.toUpperCase()) && (!lower || name === name.toLowerCase())) return name;
    return o + name.replaceAll(c, c + c) + c;
  };
}

// ------------------------------------------------------------------ SQL generation
export function tableRef(t, q, defaultSchema) {
  let name = (t.schema && t.schema !== defaultSchema ? q(t.schema) + "." : "") + q(t.name);
  if (t.proc) {
    // null = the parameter is left out (its default value is used): trailing ones are dropped, a left-out one before
    // a given argument is written as its default (t.inputs[i].fill)
    const args = [...(t.args || [])];
    while (args.length && (args[args.length - 1] === null || args[args.length - 1] === undefined)) args.pop();
    name += `(${args.map((a, i) => (a === null || a === undefined ? t.inputs?.[i]?.fill ?? "NULL" : String(a).trim() || "NULL")).join(", ")})`;
  }   // selectable procedure / table function
  return t.alias ? `${name} ${q(t.alias)}` : name;
}
export const qualifier = (t, q) => (t.alias ? q(t.alias) : q(t.name));

export function fieldExpr(f, model, q) {
  if (f.kind === "col") {
    const t = model.tables.find((x) => x.id === f.t);
    if (!t) return f.col === "*" ? "*" : q(f.col || "?");
    return `${qualifier(t, q)}.${f.col === "*" ? "*" : q(f.col)}`;
  }
  return (f.expr || "").trim();
}

/** expression as it appears in SELECT / HAVING / ORDER BY (with the aggregate when totals are on) */
export function outExpr(f, model, q) {
  const e = fieldExpr(f, model, q);
  if (model.totals && AGG[f.total]) return `${AGG[f.total]}(${e})`;
  return e;
}

const WORD_LITERALS = new Set(["null", "true", "false", "current_date", "current_time", "current_timestamp", "current_user", "sysdate", "now", "user"]);

/** Access-like criteria: "5" → "= 5", ">10", "Like 'A%'", "Ljubljana" → "= 'Ljubljana'", "Null", "Not Null", "between 1 and 5" */
export function criteriaSql(expr, crit) {
  let c = String(crit || "").trim();
  if (!c) return "";
  if (/^null$/i.test(c)) return `${expr} IS NULL`;
  if (/^not\s+null$/i.test(c)) return `${expr} IS NOT NULL`;
  const op = c.match(/^(<>|!=|<=|>=|=|<|>)\s*/);
  if (op) return `${expr} ${op[1]} ${critValue(c.slice(op[0].length))}`;
  if (/^(not\s+)?(like|in|between|is|containing|starting(\s+with)?|similar\s+to)\b/i.test(c)) return `${expr} ${c}`;
  if (/^[^'"]*[*%][^'"]*$/.test(c) && !/[()]/.test(c)) return `${expr} LIKE '${c.replaceAll("*", "%").replaceAll("'", "''")}'`;
  return `${expr} = ${critValue(c)}`;
}
function critValue(v) {
  v = v.trim();
  if (/^[A-Za-z_À-￿][\wÀ-￿]*$/.test(v) && !WORD_LITERALS.has(v.toLowerCase())) return `'${v}'`;   // bare word = text
  return v;
}

/** build the FROM clause with joins (the join graph is walked from the first table) */
export function fromClause(model, q, defaultSchema, joinIndent = true) {
  const J = joinIndent ? "\n  " : "\n";
  const ts = model.tables;
  if (!ts.length) return "";
  const done = new Set([ts[0].id]);
  let sql = tableRef(ts[0], q, defaultSchema);
  const used = new Set();
  const colOf = (end) => {
    const t = ts.find((x) => x.id === end.t);
    return `${qualifier(t, q)}.${q(end.col)}`;
  };
  while (done.size < ts.length) {
    // next table: one joined to an already placed table, in canvas order
    let next = null, links = [];
    for (const t of ts) {
      if (done.has(t.id)) continue;
      links = model.joins.filter((j) => !used.has(j.id) && ((j.a.t === t.id && done.has(j.b.t)) || (j.b.t === t.id && done.has(j.a.t))));
      if (links.length) { next = t; break; }
    }
    if (!next) {
      next = ts.find((t) => !done.has(t.id));
      sql += `${J}CROSS JOIN ${tableRef(next, q, defaultSchema)}`;
      done.add(next.id);
      continue;
    }
    // join type seen from the placed side: a LEFT join stored as (a = all rows) flips when a is the new table
    const j0 = links[0];
    let type = j0.type || "INNER";
    if (j0.a.t === next.id && (type === "LEFT" || type === "RIGHT")) type = type === "LEFT" ? "RIGHT" : "LEFT";
    const conds = links.map((j) => {
      used.add(j.id);
      const [mine, other] = j.a.t === next.id ? [j.a, j.b] : [j.b, j.a];
      return `${colOf(mine)} = ${colOf(other)}`;
    });
    // joins between the new table and tables placed later are handled when those are placed
    sql += `${J}${type === "INNER" ? "INNER" : type + " OUTER"} JOIN ${tableRef(next, q, defaultSchema)} ON ${conds.join(" AND ")}`;
    done.add(next.id);
  }
  // remaining joins between tables that were already both placed (cycles): add them to the last ON? – put them in WHERE
  const extra = model.joins.filter((j) => !used.has(j.id) && ts.some((t) => t.id === j.a.t) && ts.some((t) => t.id === j.b.t));
  return { sql, extra: extra.map((j) => `${colOf(j.a)} = ${colOf(j.b)}`) };
}

export function generateSql(model, { dialect = "", defaultSchema = null, joinIndent = true } = {}) {
  const q = quoter(dialect);
  if (!model.tables.length && !model.fields.some((f) => f.kind === "expr" && f.expr.trim())) return "";
  const fields = model.fields.filter((f) => (f.kind === "col" ? f.col : f.expr.trim()));
  const sel = fields.filter((f) => f.show && !(model.totals && f.total === "Where"))
    .map((f) => outExpr(f, model, q) + (f.alias.trim() ? ` AS ${q(f.alias.trim())}` : ""));
  let sql = `SELECT ${model.distinct ? "DISTINCT " : ""}${sel.length ? sel.join(",\n       ") : "*"}`;
  const from = fromClause(model, q, defaultSchema, joinIndent);
  if (from) sql += `\nFROM ${from.sql}`;
  // criteria: same row = AND, rows = OR; aggregated fields go to HAVING
  const rows = Math.max(CRIT_ROWS, ...fields.map((f) => f.crit.length));
  const whereRows = [], havingRows = [];
  for (let r = 0; r < rows; r++) {
    const w = [], hv = [];
    for (const f of fields) {
      const c = f.crit[r];
      if (!c || !c.trim()) continue;
      if (model.totals && AGG[f.total]) hv.push(criteriaSql(outExpr(f, model, q), c));
      else w.push(criteriaSql(fieldExpr(f, model, q), c));
    }
    if (w.length) whereRows.push(w);
    if (hv.length) havingRows.push(hv);
  }
  const cond = (rs) => (rs.length === 1 ? rs[0].join("\n  AND ") : rs.map((r) => (r.length > 1 ? `(${r.join(" AND ")})` : r[0])).join("\n   OR "));
  let where = whereRows.length ? cond(whereRows) : "";
  if (from && from.extra.length) where = [...from.extra, where ? (whereRows.length > 1 ? `(${where})` : where) : ""].filter(Boolean).join("\n  AND ");
  if (where) sql += `\nWHERE ${where}`;
  if (model.totals) {
    const gb = fields.filter((f) => f.total === "Group By").map((f) => fieldExpr(f, model, q));
    if (gb.length) sql += `\nGROUP BY ${gb.join(", ")}`;
  }
  if (havingRows.length) sql += `\nHAVING ${cond(havingRows)}`;
  const ob = fields.filter((f) => f.sort).map((f) => `${outExpr(f, model, q)}${f.sort === "DESC" ? " DESC" : ""}`);
  if (ob.length) sql += `\nORDER BY ${ob.join(", ")}`;
  return sql;
}

// ------------------------------------------------------------------ tokenizer
export function tokenize(src) {
  const out = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i];
    if (/\s/.test(ch)) { i++; continue; }
    if (ch === "-" && src[i + 1] === "-") { while (i < n && src[i] !== "\n") i++; continue; }
    if (ch === "/" && src[i + 1] === "*") { const e = src.indexOf("*/", i + 2); i = e < 0 ? n : e + 2; continue; }
    const s = i;
    if (ch === "'") {
      i++;
      while (i < n) { if (src[i] === "'" && src[i + 1] === "'") i += 2; else if (src[i] === "'") { i++; break; } else i++; }
      out.push({ t: "str", v: src.slice(s, i), s, e: i });
      continue;
    }
    if (ch === "\"" || ch === "`" || ch === "[") {
      const close = ch === "[" ? "]" : ch;
      i++;
      while (i < n && src[i] !== close) i++;
      i++;
      out.push({ t: "qid", v: src.slice(s + 1, i - 1), s, e: i });
      continue;
    }
    if (/[0-9]/.test(ch) || (ch === "." && /[0-9]/.test(src[i + 1] || ""))) {
      const m = src.slice(i).match(/^(\d*\.?\d+(?:[eE][+-]?\d+)?)/);
      i += m[0].length;
      out.push({ t: "num", v: m[0], s, e: i });
      continue;
    }
    if (/[A-Za-z_À-￿]/.test(ch)) {
      const m = src.slice(i).match(/^[A-Za-z_À-￿][\w$#À-￿]*/);
      i += m[0].length;
      out.push({ t: "id", v: m[0], u: m[0].toUpperCase(), s, e: i });
      continue;
    }
    if ((ch === ":" || ch === "@") && /[A-Za-z_]/.test(src[i + 1] || "")) {
      const m = src.slice(i + 1).match(/^\w+/);
      i += 1 + m[0].length;
      out.push({ t: "param", v: src.slice(s, i), s, e: i });
      continue;
    }
    const two = src.slice(i, i + 2);
    if (["<=", ">=", "<>", "!=", "||", "::"].includes(two)) { i += 2; out.push({ t: "op", v: two, s, e: i }); continue; }
    i++;
    out.push({ t: ch === "(" || ch === ")" || ch === "," || ch === "." || ch === ";" ? ch : "op", v: ch, s, e: i });
  }
  return out;
}

class ParseError extends Error {}
const fail = (msg) => { throw new ParseError(msg); };
const isKw = (tok, ...words) => tok && tok.t === "id" && words.includes(tok.u);
const isName = (tok) => tok && (tok.t === "id" || tok.t === "qid");
const nameOf = (tok) => (tok.t === "qid" ? tok.v : tok.v);
export const normExpr = (s) => String(s || "").replace(/\s+/g, "").toLowerCase();

/** split tokens at depth 0 where pred(tok, index) is true */
function splitTop(toks, pred) {
  const parts = [[]];
  let d = 0;
  toks.forEach((t, i) => {
    if (t.t === "(") d++;
    if (t.t === ")") d--;
    if (d === 0 && pred(t, i)) parts.push([]);
    else parts.at(-1).push(t);
  });
  return parts;
}

/** strip parentheses that enclose the whole token list */
function stripParens(toks) {
  while (toks.length > 1 && toks[0].t === "(" && toks.at(-1).t === ")") {
    let d = 0, whole = true;
    for (let i = 0; i < toks.length; i++) {
      if (toks[i].t === "(") d++;
      if (toks[i].t === ")") d--;
      if (d === 0 && i < toks.length - 1) { whole = false; break; }
    }
    if (!whole) break;
    toks = toks.slice(1, -1);
  }
  return toks;
}

/** split a condition at top-level AND – but not the AND of BETWEEN x AND y */
function splitAnd(toks) {
  const parts = [[]];
  let d = 0, between = false;
  for (const t of toks) {
    if (t.t === "(") d++;
    if (t.t === ")") d--;
    if (d === 0 && isKw(t, "BETWEEN")) between = true;
    if (d === 0 && isKw(t, "AND")) {
      if (between) { between = false; parts.at(-1).push(t); continue; }
      parts.push([]);
      continue;
    }
    parts.at(-1).push(t);
  }
  return parts.filter((p) => p.length);
}

/** a column reference: col | q.col | schema.q.col | q.* */
function colRef(toks) {
  if (toks.length === 1 && isName(toks[0])) return { q: null, col: nameOf(toks[0]), quoted: toks[0].t === "qid" };
  if (toks.length === 3 && isName(toks[0]) && toks[1].t === "." && (isName(toks[2]) || toks[2].v === "*"))
    return { q: nameOf(toks[0]), col: toks[2].v === "*" ? "*" : nameOf(toks[2]) };
  if (toks.length === 5 && isName(toks[0]) && toks[1].t === "." && isName(toks[2]) && toks[3].t === "." && (isName(toks[4]) || toks[4].v === "*"))
    return { q: nameOf(toks[2]), col: toks[4].v === "*" ? "*" : nameOf(toks[4]) };
  return null;
}

const CLAUSE_STOP = ["UNION", "INTERSECT", "EXCEPT", "MINUS", "LIMIT", "OFFSET", "FETCH", "INTO", "WINDOW", "RETURNING"];
const CLAUSE_STOP_IF = { FOR: ["UPDATE", "READ", "XML", "JSON", "BROWSE", "SHARE"], CONNECT: ["BY"], START: ["WITH"], ROWS: null, PLAN: null };
function stopWord(toks, i) {
  const t = toks[i];
  if (CLAUSE_STOP.includes(t.u)) return !(toks[i - 1] && (toks[i - 1].t === "." || isKw(toks[i - 1], "AS")));
  if (!(t.u in CLAUSE_STOP_IF)) return false;
  const nx = toks[i + 1];
  const need = CLAUSE_STOP_IF[t.u];
  if (need === null) return !!nx && (nx.t === "num" || nx.t === "(") && toks[i - 1]?.t !== ",";
  return isKw(nx, ...need);
}
const JOIN_WORDS = ["JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL", "OUTER", "ON", "USING", "WHERE", "GROUP", "ORDER", "HAVING"];

/**
 * Parse a simple SELECT into a "raw" model; table columns are resolved later (see resolveModel).
 * Throws an Error with a user-readable message when the query is beyond the design view.
 */
export function parseSql(sql, opts = {}) {
  let toks = tokenize(sql);
  while (toks.length && toks.at(-1).t === ";") toks.pop();
  if (!toks.length) return emptyModel();
  if (toks.some((t) => t.t === ";")) fail("The text contains more than one statement.");
  if (!isKw(toks[0], "SELECT")) fail(isKw(toks[0], "WITH") ? "Common table expressions (WITH …) are not supported in the design view." : "Only SELECT statements can be shown in the design view.");
  // clauses at depth 0
  const clauses = {};
  let cur = null, d = 0;
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    if (t.t === "(") d++;
    if (t.t === ")") d--;
    if (d === 0 && t.t === "id") {
      let key = null;
      if (i === 0) key = "SELECT";
      else if (t.u === "FROM" || t.u === "WHERE" || t.u === "HAVING") key = t.u;
      else if ((t.u === "GROUP" || t.u === "ORDER") && isKw(toks[i + 1], "BY")) { key = t.u; i++; }
      else if (stopWord(toks, i)) fail(`${t.u} is not supported in the design view.`);
      if (key) {
        if (clauses[key]) fail(`${key} appears twice – subqueries and set operations are not supported in the design view.`);
        clauses[key] = [];
        cur = key;
        continue;
      }
    }
    if (cur) clauses[cur].push(t);
  }
  if (toks.slice(1).some((t, i) => t.t === "id" && t.u === "SELECT" && !insideParens(toks, i + 1)))
    fail("Set operations (UNION …) are not supported in the design view.");
  const model = emptyModel();
  model._raw = { sql };
  const text = (ts) => (ts.length ? sql.slice(ts[0].s, ts.at(-1).e) : "");

  // ---- FROM / JOIN
  const from = clauses.FROM || [];
  const tables = [];
  const rawJoins = [];   // {type, on: [[refA, refB]], newT}
  let i = 0;
  const parseTable = () => {
    if (!from[i]) fail("Table name expected.");
    if (from[i].t === "(") fail("Derived tables (subqueries in FROM) are not supported in the design view.");
    const parts = [];
    if (!isName(from[i])) fail(`Unexpected "${from[i].v}" in FROM.`);
    parts.push(nameOf(from[i++]));
    while (from[i] && from[i].t === "." && isName(from[i + 1])) { parts.push(nameOf(from[i + 1])); i += 2; }
    let args;
    if (from[i] && from[i].t === "(") {           // selectable procedure / table function: name(arg, …)
      let d = 0;
      const start = i;
      for (; i < from.length; i++) {
        if (from[i].t === "(") d++;
        if (from[i].t === ")" && --d === 0) break;
      }
      if (d !== 0) fail("Unbalanced parentheses in FROM.");
      const inner = from.slice(start + 1, i);
      args = inner.length ? splitTop(inner, (t) => t.t === ",").map((p) => text(p)) : [];
      i++;
    }
    let alias = "";
    if (isKw(from[i], "AS")) i++;
    if (isName(from[i]) && !(from[i].t === "id" && JOIN_WORDS.includes(from[i].u))) alias = nameOf(from[i++]);
    // a cross-database query: alias.schema.table = the table "schema.table" of the database with the alias
    const t = opts.threePart && parts.length === 3
      ? { id: newId("t"), name: `${parts[1]}.${parts[2]}`, schema: parts[0], alias, x: 0, y: 0, cols: null }
      : { id: newId("t"), name: parts.at(-1), schema: parts.length > 1 ? parts.at(-2) : null, alias, x: 0, y: 0, cols: null };
    if (args) { t.proc = true; t.args = args; }
    tables.push(t);
    return t;
  };
  if (from.length) {
    parseTable();
    while (i < from.length) {
      const tk = from[i];
      if (tk.t === ",") { i++; parseTable(); continue; }
      let type = "INNER";
      if (isKw(tk, "NATURAL")) fail("NATURAL joins are not supported in the design view.");
      if (isKw(tk, "INNER")) i++;
      else if (isKw(tk, "LEFT", "RIGHT", "FULL")) { type = tk.u; i++; if (isKw(from[i], "OUTER")) i++; }
      else if (isKw(tk, "CROSS")) { type = "CROSS"; i++; }
      if (!isKw(from[i], "JOIN")) fail(`Unexpected "${from[i]?.v}" in FROM.`);
      i++;
      const nt = parseTable();
      if (type === "CROSS") continue;
      if (isKw(from[i], "USING")) fail("JOIN … USING is not supported in the design view – use ON.");
      if (!isKw(from[i], "ON")) fail("JOIN without ON is not supported in the design view.");
      i++;
      const start = i;
      let dd = 0;
      while (i < from.length) {
        const t = from[i];
        if (t.t === "(") dd++;
        if (t.t === ")") dd--;
        if (dd === 0 && (t.t === "," || isKw(t, "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL"))) break;
        i++;
      }
      const on = splitAnd(stripParens(from.slice(start, i))).map((term) => {
        term = stripParens(term);
        const eq = term.findIndex((t) => t.t === "op" && t.v === "=");
        const a = eq > 0 && colRef(term.slice(0, eq)), b = eq > 0 && colRef(term.slice(eq + 1));
        if (!a || !b) fail(`The join condition "${text(term)}" is too complex for the design view (only column = column is supported).`);
        return [a, b];
      });
      rawJoins.push({ type, on, newT: nt });
    }
  }
  model.tables = tables;

  // ---- SELECT list
  let sel = clauses.SELECT || [];
  if (isKw(sel[0], "DISTINCT")) { model.distinct = true; sel = sel.slice(1); }
  else if (isKw(sel[0], "ALL")) sel = sel.slice(1);
  if (isKw(sel[0], "TOP", "FIRST", "SKIP")) fail(`${sel[0].u} is not supported in the design view.`);
  const items = splitTop(sel, (t) => t.t === ",").filter((p) => p.length);
  const raw = { fields: [], where: clauses.WHERE || null, having: clauses.HAVING || null, group: clauses.GROUP || null, order: clauses.ORDER || null };
  for (let it of items) {
    let alias = "";
    if (it.length >= 3 && isKw(it.at(-2), "AS") && isName(it.at(-1))) { alias = nameOf(it.at(-1)); it = it.slice(0, -2); }
    else if (it.length >= 2 && isName(it.at(-1)) && !["."].includes(it.at(-2).t) && it.at(-2).t !== "op"
      && !(it.at(-1).t === "id" && ["END"].includes(it.at(-1).u))) { alias = nameOf(it.at(-1)); it = it.slice(0, -1); }
    if (it.length === 1 && it[0].t === "op" && it[0].v === "*") { raw.fields.push({ star: true }); continue; }
    raw.fields.push({ toks: it, alias, show: true });
  }
  model._raw = { ...raw, joins: rawJoins, text };
  return model;
}

function insideParens(toks, idx) {
  let d = 0;
  for (let i = 0; i < idx; i++) { if (toks[i].t === "(") d++; if (toks[i].t === ")") d--; }
  return d > 0;
}

/** find the table of a column reference; tables need .cols (array of names) for unqualified columns */
function findTable(model, ref) {
  const eq = (a, b) => (a || "").toLowerCase() === (b || "").toLowerCase();
  if (ref.q) return model.tables.find((t) => eq(t.alias, ref.q)) || model.tables.find((t) => !t.alias && eq(t.name, ref.q))
    || model.tables.find((t) => eq(t.name, ref.q));
  const hits = model.tables.filter((t) => (t.cols || []).some((c) => eq(c.name, ref.col)));
  return hits.length === 1 ? hits[0] : null;
}
const colName = (t, name) => (t.cols || []).find((c) => c.name.toLowerCase() === name.toLowerCase())?.name || name;

/**
 * Second phase: tables now have .cols (loaded from the server). Builds fields, joins and criteria.
 */
export function resolveModel(model) {
  const raw = model._raw;
  delete model._raw;
  if (!raw || !raw.text) return model;
  const { text } = raw;
  const asField = (toks, extra = {}) => {
    // aggregate?
    let total = "", inner = toks;
    if (toks.length >= 3 && toks[0].t === "id" && ["SUM", "AVG", "MIN", "MAX", "COUNT"].includes(toks[0].u) && toks[1].t === "(" && toks.at(-1).t === ")"
      && stripParens(toks.slice(1)).length === toks.length - 3) {
      total = Object.keys(AGG).find((k) => AGG[k] === toks[0].u);
      inner = toks.slice(2, -1);
      if (isKw(inner[0], "DISTINCT")) { total = ""; inner = toks; }
    }
    const ref = colRef(inner);
    const t = ref && (ref.col === "*" && !ref.q ? null : findTable(model, ref));
    const f = t ? newField({ kind: "col", t: t.id, col: ref.col === "*" ? "*" : colName(t, ref.col), ...extra })
      : newField({ kind: "expr", expr: text(inner), ...extra });
    if (total) f.total = total;
    f._agg = !!total;
    return f;
  };
  const fields = [];
  for (const rf of raw.fields) {
    if (rf.star) { if (model.tables.length === 1) fields.push(newField({ kind: "col", t: model.tables[0].id, col: "*" })); else model.tables.forEach((t) => fields.push(newField({ kind: "col", t: t.id, col: "*" }))); continue; }
    fields.push(asField(rf.toks, { alias: rf.alias }));
  }
  // joins
  for (const j of raw.joins) {
    for (const [ra, rb] of j.on) {
      const ta = findTable(model, ra), tb = findTable(model, rb);
      if (!ta || !tb) fail("A join condition refers to an unknown table.");
      // a = the side that was already there, b = the joined table
      let [ea, eb] = tb === j.newT ? [{ t: ta.id, col: colName(ta, ra.col) }, { t: tb.id, col: colName(tb, rb.col) }]
        : [{ t: tb.id, col: colName(tb, rb.col) }, { t: ta.id, col: colName(ta, ra.col) }];
      model.joins.push({ id: newId("j"), a: ea, b: eb, type: j.type });
    }
  }
  const sameField = (f, g) => f.kind === g.kind && (f.kind === "col" ? f.t === g.t && f.col === g.col : normExpr(f.expr) === normExpr(g.expr));
  const findOrAdd = (proto, extra) => {
    let f = fields.find((g) => sameField(g, proto) && (!!g._agg === !!proto._agg) && (!proto._agg || g.total === proto.total));
    if (!f) { f = Object.assign(proto, { show: false }, extra); fields.push(f); }
    return f;
  };
  const totals = !!raw.group || fields.some((f) => f._agg) || !!raw.having;
  // GROUP BY: grouped fields get "Group By", other plain fields "Expression"; grouped expressions not selected are added hidden
  if (totals) {
    const groups = raw.group ? splitTop(raw.group, (t) => t.t === ",").filter((p) => p.length).map((g) => asField(g)) : [];
    for (const f of fields) if (!f._agg) f.total = groups.some((g) => sameField(g, f)) ? "Group By" : "Expression";
    for (const g of groups) if (!fields.some((f) => !f._agg && sameField(g, f))) { g.show = false; g.total = "Group By"; fields.push(g); }
  }
  // criteria
  const critRows = (cond, having) => {
    const ors = splitTop(stripParens(cond), (t) => isKw(t, "OR")).filter((p) => p.length);
    ors.forEach((orPart, r) => {
      for (let term of splitAnd(stripParens(orPart))) {
        term = stripParens(term);
        const k = term.findIndex((t, ix) => ix > 0 && ((t.t === "op" && ["=", "<", ">", "<=", ">=", "<>", "!="].includes(t.v))
          || isKw(t, "LIKE", "IN", "BETWEEN", "IS", "NOT", "CONTAINING", "STARTING", "SIMILAR")) && !insideParens(term, ix));
        if (k <= 0) fail(`The condition "${text(term)}" is too complex for the design view.`);
        const lhs = term.slice(0, k), rest = term.slice(k);
        // join condition written in WHERE (old style): col = col of two different tables
        if (!having && ors.length === 1 && rest[0].v === "=" && colRef(lhs) && colRef(rest.slice(1))) {
          const ra = colRef(lhs), rb = colRef(rest.slice(1));
          const ta = findTable(model, ra), tb = findTable(model, rb);
          if (ta && tb && ta !== tb) { model.joins.push({ id: newId("j"), a: { t: ta.id, col: colName(ta, ra.col) }, b: { t: tb.id, col: colName(tb, rb.col) }, type: "INNER" }); continue; }
        }
        const proto = asField(lhs);
        if (totals && !having && proto._agg) fail("Aggregates in WHERE are not valid SQL.");
        const f = findOrAdd(proto, totals && !having ? { total: "Where" } : {});
        let c = text(rest);
        if (rest[0].v === "=" && rest.length === 2 && (rest[1].t === "num" || rest[1].t === "str")) c = rest[1].v;
        while (f.crit.length <= r) f.crit.push("");
        if (f.crit[r]) fail("Two conditions on the same column in one row are not supported in the design view.");
        f.crit[r] = c;
      }
    });
  };
  if (raw.where) critRows(raw.where, false);
  if (raw.having) critRows(raw.having, true);
  // ORDER BY
  if (raw.order) {
    for (let o of splitTop(raw.order, (t) => t.t === ",").filter((p) => p.length)) {
      let dir = "ASC";
      if (isKw(o.at(-1), "ASC", "DESC")) { dir = o.at(-1).u; o = o.slice(0, -1); }
      if (isKw(o.at(-1), "LAST", "FIRST") && isKw(o.at(-2), "NULLS")) o = o.slice(0, -2);
      let f = null;
      if (o.length === 1 && o[0].t === "num") f = fields.filter((x) => x.show)[+o[0].v - 1];
      if (!f && o.length === 1 && isName(o[0])) f = fields.find((x) => x.alias && x.alias.toLowerCase() === nameOf(o[0]).toLowerCase());
      if (!f) f = findOrAdd(asField(o));
      f.sort = dir;
    }
  }
  for (const f of fields) delete f._agg;
  model.fields = fields;
  model.totals = totals;
  return model;
}

/** model → plain JSON (for comparisons / storage) */
export const cloneModel = (m) => JSON.parse(JSON.stringify(m));
