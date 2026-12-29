// Configurable SQL formatter: line breaks and blank lines per clause, indentation, list layout,
// AND/OR placement, CASE layout, keyword case and spacing around operators, commas and parentheses.
// Only DML statements (SELECT / WITH / INSERT / UPDATE / DELETE / MERGE) are re-laid out; other statements
// (procedure bodies, DDL …) keep their line structure and only get keyword case + spacing inside lines left alone.

export const CLAUSES = [
  // key, label, list clause (items separated by commas)
  ["WITH", "WITH", true],
  ["SELECT", "SELECT", true],
  ["FROM", "FROM", true],
  ["JOIN", "JOIN", false],
  ["WHERE", "WHERE", false],
  ["GROUP BY", "GROUP BY", true],
  ["HAVING", "HAVING", false],
  ["ORDER BY", "ORDER BY", true],
  ["LIMIT", "LIMIT / OFFSET / FETCH", false],
  ["UNION", "UNION / INTERSECT / EXCEPT", false],
  ["INSERT", "INSERT INTO", false],
  ["VALUES", "VALUES", true],
  ["UPDATE", "UPDATE", false],
  ["SET", "SET", true],
  ["DELETE", "DELETE", false],
];

export const DEFAULT_FORMAT = {
  keywordCase: "upper",        // upper | lower | preserve
  functionCase: "preserve",    // upper | lower | preserve
  indent: 4,                   // spaces, 0 = tab
  clauses: Object.fromEntries(CLAUSES.map(([k, , list]) => [k, {
    newline: true,                       // the clause starts on a new line
    blank: k === "UNION",                // blank line before the clause
    items: list && ["SELECT", "GROUP BY", "ORDER BY", "SET"].includes(k) ? "lines" : "inline",   // lines | inline (list clauses)
    contentNewline: false,               // the content goes on its own (indented) line under the keyword
  }])),
  joinIndent: true,            // JOIN lines indented under FROM
  onNewline: false,            // ON on its own line under the JOIN
  andOrNewline: true,          // AND / OR of WHERE, HAVING and ON start a new line
  andOrPosition: "before",     // before | after (operator at the start or at the end of the line)
  caseNewline: true,           // WHEN / ELSE on separate lines, END aligned with CASE
  commaPosition: "after",      // after | before (leading commas)
  subqueryIndent: true,        // subqueries on their own indented lines
  blankBetweenStatements: true,
  spaces: {
    comparison: true,          // a = b, a <> b
    arithmetic: true,          // a + b, a || b
    afterComma: true,          // f(a, b)
    insideParens: false,       // f( a )
    beforeFuncParen: false,    // COUNT (x)
    afterKeywordParen: true,   // IN (1, 2)
  },
};

export const SAMPLE_SQL = `with top_customers as (select customer_id, sum(amount) total from orders where status='paid' group by customer_id having sum(amount)>1000)
select c.id,c.name,upper(c.city) as city,t.total,case when t.total>5000 then 'gold' when t.total>2000 then 'silver' else 'bronze' end as level
from customers c join top_customers t on t.customer_id=c.id left join regions r on r.id=c.region_id and r.active=1
where c.country in ('SI','HR') and (c.vip=1 or t.total>=2500) and c.id not in (select customer_id from blacklist)
order by t.total desc,c.name;
update customers set level='gold',updated=current_timestamp where id=42;`;

const KEYWORDS = new Set(("select from where group by order having limit offset fetch first next rows row only top distinct all as on and or not in is null " +
  "like between exists join inner left right full outer cross natural using union intersect except minus with recursive insert into values update set " +
  "delete merge when matched then else end case asc desc nulls last over partition window into returning default true false create alter drop table view " +
  "index procedure function trigger sequence begin declare return returns primary key foreign references constraint unique check grant revoke commit " +
  "rollback for each execute procedure similar to escape collate cast containing starting any some lateral apply filter within interval current_date " +
  "current_time current_timestamp current_user skip percent ties").split(" "));
const CLAUSE_START = new Set(["SELECT", "FROM", "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT", "OFFSET", "FETCH", "UNION", "INTERSECT", "EXCEPT", "MINUS",
  "INSERT", "VALUES", "UPDATE", "SET", "DELETE", "WITH", "RETURNING", "WINDOW"]);
const JOIN_WORDS = new Set(["JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL", "OUTER"]);
const DML = new Set(["SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "MERGE"]);
const KW_BEFORE_PAREN = new Set(["IN", "VALUES", "AS", "ON", "AND", "OR", "NOT", "EXISTS", "USING", "OVER", "FROM", "JOIN", "WHERE", "SELECT", "INTO",
  "ANY", "SOME", "ALL", "THEN", "ELSE", "WHEN", "BY", "HAVING", "RETURNING", "LATERAL", "FILTER", "WITHIN", "SET", "TABLE", "CASE", "BETWEEN", "IS", "LIKE", "UNION"]);

// ------------------------------------------------------------------ tokenizer (keeps comments)
export function tokens(src) {
  const out = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i], s = i;
    if (ch === "\n") { out.push({ t: "nl", v: "\n" }); i++; continue; }
    if (/\s/.test(ch)) { i++; continue; }
    if (ch === "-" && src[i + 1] === "-") { while (i < n && src[i] !== "\n") i++; out.push({ t: "lc", v: src.slice(s, i) }); continue; }
    if (ch === "/" && src[i + 1] === "*") { const e = src.indexOf("*/", i + 2); i = e < 0 ? n : e + 2; out.push({ t: "bc", v: src.slice(s, i) }); continue; }
    if (ch === "'") { i++; while (i < n) { if (src[i] === "'" && src[i + 1] === "'") i += 2; else if (src[i++] === "'") break; } out.push({ t: "str", v: src.slice(s, i) }); continue; }
    if (ch === "\"" || ch === "`" || ch === "[") { const c = ch === "[" ? "]" : ch; i++; while (i < n && src[i] !== c) i++; i++; out.push({ t: "qid", v: src.slice(s, i) }); continue; }
    if (/[0-9]/.test(ch) || (ch === "." && /[0-9]/.test(src[i + 1] || ""))) { const m = src.slice(i).match(/^\d*\.?\d+(?:[eE][+-]?\d+)?/); i += m[0].length; out.push({ t: "num", v: m[0] }); continue; }
    if (/[A-Za-z_À-￿]/.test(ch)) { const m = src.slice(i).match(/^[A-Za-z_À-￿][\w$#À-￿]*/); i += m[0].length; out.push({ t: "w", v: m[0], u: m[0].toUpperCase() }); continue; }
    if ((ch === ":" || ch === "@") && /[A-Za-z_@]/.test(src[i + 1] || "")) { const m = src.slice(i + 1).match(/^@?\w+/); i += 1 + m[0].length; out.push({ t: "param", v: src.slice(s, i) }); continue; }
    if (ch === "?") { i++; out.push({ t: "param", v: "?" }); continue; }
    const two = src.slice(i, i + 2);
    if (["<=", ">=", "<>", "!=", "||", "::", ":="].includes(two)) { i += 2; out.push({ t: "op", v: two }); continue; }
    i++;
    out.push({ t: "(),.;".includes(ch) ? ch : "op", v: ch });
  }
  return out;
}

const isCmp = (v) => ["=", "<", ">", "<=", ">=", "<>", "!="].includes(v);
const isArith = (v) => ["+", "-", "*", "/", "%", "||"].includes(v);

/** split into statements at top-level ";" */
function statements(toks) {
  const out = [[]];
  let d = 0;
  for (const t of toks) {
    if (t.t === "(") d++;
    if (t.t === ")") d = Math.max(0, d - 1);
    out.at(-1).push(t);
    if (t.t === ";" && d === 0) out.push([]);
  }
  return out.filter((s) => s.some((t) => t.t !== "nl"));
}

export function formatSql(src, options = {}) {
  const o = mergeOpts(options);
  // scripts with changed terminators (SET TERM, DELIMITER, GO) are left alone
  if (/^\s*(SET\s+TERM|DELIMITER)\b/im.test(src) || /^\s*GO\s*$/im.test(src)) return src;
  const all = tokens(src);
  // procedural code (BEGIN … END blocks) keeps its layout – only the keyword case changes
  if (all.some((t) => t.t === "w" && (t.u === "BEGIN" || t.u === "DECLARE"))) return keepLayout(all, o) + (/\n\s*$/.test(src) ? "\n" : "");
  const parts = statements(all);
  const out = parts.map((st) => {
    const first = st.find((t) => t.t === "w");
    const code = st.some((t) => t.t === "w" && (t.u === "BEGIN" || t.u === "DECLARE")) || (first && first.u === "CREATE" && st.some((t) => t.t === "w" && ["PROCEDURE", "FUNCTION", "TRIGGER", "PACKAGE"].includes(t.u)));
    if (!first || !DML.has(first.u) || code) return keepLayout(st, o);
    return layout(st.filter((t) => t.t !== "nl"), o);
  });
  return out.join(o.blankBetweenStatements ? "\n\n" : "\n").replace(/[ \t]+$/gm, "") + (/\n\s*$/.test(src) ? "\n" : "");
}

function mergeOpts(opt) {
  const d = DEFAULT_FORMAT;
  return { ...d, ...opt, spaces: { ...d.spaces, ...(opt.spaces || {}) },
    clauses: Object.fromEntries(CLAUSES.map(([k]) => [k, { ...d.clauses[k], ...((opt.clauses || {})[k] || {}) }])) };
}

const word = (t, o) => {
  if (t.t !== "w") return t.v;
  if (KEYWORDS.has(t.v.toLowerCase())) return o.keywordCase === "upper" ? t.u : o.keywordCase === "lower" ? t.v.toLowerCase() : t.v;
  return t.v;
};

/** non-DML: keep the lines, only change keyword case */
function keepLayout(st, o) {
  let s = "", prevNl = true;
  for (const t of st) {
    if (t.t === "nl") { s += "\n"; prevNl = true; continue; }
    s += (prevNl ? "" : " ") + word(t, o);
    prevNl = false;
  }
  return s.replace(/ ([,;)])/g, "$1").replace(/\( /g, "(").replace(/ \. /g, ".").trim();
}

// ------------------------------------------------------------------ the layout engine
function layout(toks, o) {
  const IND = o.indent > 0 ? " ".repeat(o.indent) : "\t";
  const lines = [];
  let line = "", lineIndent = 0;
  const startLine = (ind, blank = false) => {
    if (line.trim()) lines.push(IND.repeat(lineIndent) + line.trimEnd());
    if (blank && lines.length && lines.at(-1) !== "") lines.push("");
    line = "";
    lineIndent = Math.max(0, ind);
  };
  // stack of contexts: {kind: "stmt"|"sub"|"paren"|"case", base, clause, content, openIndent}
  const stack = [{ kind: "stmt", base: 0, clause: null, content: 1 }];
  const top = () => stack[stack.length - 1];
  const frame = () => [...stack].reverse().find((f) => f.kind === "stmt" || f.kind === "sub");
  let prev = null;           // previous emitted token
  let pendingSpace = null;   // forced space decision for next token

  const emit = (text, space) => {
    if (line === "") { line = text; }
    else line += (space ? " " : "") + text;
  };
  const spaceBefore = (t) => {
    if (!prev) return false;
    if (pendingSpace !== null) { const s = pendingSpace; pendingSpace = null; return s; }
    const p = prev;
    if (t.t === "," ) return o.commaPosition === "before" && false;
    if (t.t === ";" || t.t === "." || p.t === ".") return false;
    if (t.t === ")") return o.spaces.insideParens && p.t !== "(";
    if (p.t === "(") return o.spaces.insideParens && t.t !== ")";
    if (p.t === ",") return o.spaces.afterComma;
    if (t.t === "(") {
      if ((p.t === "w" || p.t === "qid") && frame().clause === "INSERT") return true;    // INSERT INTO t (a, b)
      if (p.t === "w" && !KEYWORDS.has(p.v.toLowerCase())) return o.spaces.beforeFuncParen;
      if (p.t === "w" && KW_BEFORE_PAREN.has(p.u)) return o.spaces.afterKeywordParen;
      if (p.t === "w") return o.spaces.beforeFuncParen;
      if (p.t === "op") return opSpace(p, true);
      return true;
    }
    if (t.t === "op" && t.v === "::") return false;
    if (p.t === "op" && p.v === "::") return false;
    if (t.t === "op") return opSpace(t, false);
    if (p.t === "op") return p._unary ? false : opSpace(p, true);
    return true;
  };
  const opSpace = (t) => {
    if (t._star) return true;
    if (isCmp(t.v)) return o.spaces.comparison;
    if (isArith(t.v)) return o.spaces.arithmetic;
    return true;
  };
  const contentIndent = (f) => f.base + 1;
  const listLines = (f) => f.clause && o.clauses[f.clause] && o.clauses[f.clause].items === "lines";

  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    const f = frame();
    const tp = top();
    const nx = toks[i + 1];

    // comments
    if (t.t === "lc") { emit(t.v, !!line); startLine(f.clause && tp === f ? Math.max(lineIndent, contentIndent(f)) : lineIndent); prev = null; continue; }
    if (t.t === "bc") { emit(t.v, !!line); prev = t; continue; }

    // clause keywords at the level of the current statement / subquery
    if (t.t === "w" && tp === f) {
      let key = null, take = 1;
      const u = t.u;
      if (u === "GROUP" && nx?.u === "BY") { key = "GROUP BY"; take = 2; }
      else if (u === "ORDER" && nx?.u === "BY") { key = "ORDER BY"; take = 2; }
      else if (["UNION", "INTERSECT", "EXCEPT", "MINUS"].includes(u)) { key = "UNION"; take = nx?.u === "ALL" || nx?.u === "DISTINCT" ? 2 : 1; }
      else if (["LIMIT", "OFFSET", "FETCH"].includes(u)) key = "LIMIT";
      else if (u === "INSERT") { key = "INSERT"; take = nx?.u === "INTO" ? 2 : 1; }
      else if (u === "DELETE") { key = "DELETE"; take = nx?.u === "FROM" ? 2 : 1; }
      else if (u === "SET" && f.stmt === "UPDATE") key = "SET";
      else if (u === "FROM" && f.clause === "DELETE") key = null;
      else if (["SELECT", "FROM", "WHERE", "HAVING", "VALUES", "UPDATE", "WITH", "RETURNING"].includes(u)) key = u;
      else if (JOIN_WORDS.has(u) && f.clause && ["FROM", "JOIN"].includes(f.clause)) {
        // collect the whole join keyword sequence (LEFT OUTER JOIN …)
        let j = i;
        while (toks[j] && toks[j].t === "w" && JOIN_WORDS.has(toks[j].u)) j++;
        if (toks[j - 1]?.u === "JOIN") { key = "JOIN"; take = j - i; }
      } else if (u === "ON" && f.clause === "JOIN" && o.onNewline) {
        startLine(f.base + (o.joinIndent ? 2 : 1));
        emit(word(t, o), false); prev = t; continue;
      }
      if (key === "SELECT" && f.clause === "INSERT") key = "SELECT";
      if (key) {
        const c = o.clauses[key];
        f.stmt ||= key === "WITH" ? "SELECT" : key;
        const ind = key === "JOIN" ? f.base + (o.joinIndent ? 1 : 0) : f.base;
        const first = line.trim() === "" || (stack.length > 1 && f.kind === "sub" && prev?.t === "(");
        if (c.newline && !first) startLine(ind, c.blank);
        else if (first && line.trim() === "") lineIndent = ind;
        else if (!c.newline && line) { /* stays on the line */ }
        const words = toks.slice(i, i + take).map((x) => word(x, o)).join(" ");
        emit(words, !!line && !first);
        if (first && f.kind === "sub" && prev?.t === "(" && line.endsWith("(" + words)) { /* "(SELECT" on one line when not subquery-indented */ }
        f.clause = key;
        f.items = 0;
        prev = toks[i + take - 1];
        i += take - 1;
        if (c.contentNewline && !["UNION", "JOIN"].includes(key)) { startLine(contentIndent(f)); prev = null; }
        // the first item of DISTINCT / ALL stays with SELECT
        continue;
      }
    }

    // AND / OR in conditions
    if (t.t === "w" && (t.u === "AND" || t.u === "OR") && tp === f && ["WHERE", "HAVING", "JOIN"].includes(f.clause) && o.andOrNewline && !f.between) {
      const ind = f.clause === "JOIN" ? f.base + (o.joinIndent ? 1 : 0) + (o.onNewline ? 2 : 1) : contentIndent(f);
      if (o.andOrPosition === "before") { startLine(ind); emit(word(t, o), false); prev = t; }
      else { emit(word(t, o), true); startLine(ind); prev = null; }
      continue;
    }
    if (t.t === "w" && t.u === "BETWEEN") f.between = true;
    else if (t.t === "w" && t.u === "AND" && f.between) f.between = false;

    // CASE layout
    if (t.t === "w" && t.u === "CASE") {
      emit(word(t, o), spaceBefore(t));
      stack.push({ kind: "case", openIndent: f.clause && tp === f ? Math.max(lineIndent, contentIndent(f)) : lineIndent });
      prev = t;
      continue;
    }
    if (t.t === "w" && tp.kind === "case" && ["WHEN", "ELSE"].includes(t.u) && o.caseNewline) {
      startLine(tp.openIndent + 1);
      emit(word(t, o), false);
      prev = t;
      continue;
    }
    if (t.t === "w" && tp.kind === "case" && t.u === "END") {
      if (o.caseNewline) { startLine(tp.openIndent); emit(word(t, o), false); }
      else emit(word(t, o), spaceBefore(t));
      stack.pop();
      prev = t;
      continue;
    }

    // parentheses
    if (t.t === "(") {
      const isSub = nx && nx.t === "w" && (nx.u === "SELECT" || nx.u === "WITH");
      emit("(", spaceBefore(t));
      if (isSub && o.subqueryIndent) {
        const openIndent = lineIndent;
        stack.push({ kind: "sub", base: (f.clause && o.clauses[f.clause]?.contentNewline ? contentIndent(f) : lineIndent) + 1, openIndent, clause: null });
        startLine(top().base);
        prev = null;
      } else {
        stack.push({ kind: isSub ? "sub" : "paren", base: isSub ? lineIndent : 0, clause: null, inline: true });
        prev = t;
      }
      continue;
    }
    if (t.t === ")") {
      const c = stack.length > 1 ? stack.pop() : null;
      if (c && c.kind === "sub" && !c.inline) { startLine(c.openIndent); emit(")", false); }
      else emit(")", spaceBefore(t));
      prev = t;
      continue;
    }

    // commas
    if (t.t === ",") {
      if (tp === f && listLines(f)) {
        const ind = contentIndent(f);
        if (o.commaPosition === "before") { startLine(ind); emit(",", false); pendingSpace = o.spaces.afterComma; prev = t; }
        else { emit(",", false); startLine(ind); prev = null; }
        f.items++;
        continue;
      }
      if (tp === f && f.clause === "WITH") {     // between CTEs
        emit(",", false); startLine(f.base); prev = null; continue;
      }
      emit(",", spaceBefore(t));
      prev = t;
      continue;
    }

    if (t.t === ";") { emit(";", false); prev = t; continue; }

    // operators: unary minus / plus and the star of SELECT * / COUNT(*) / t.*
    if (t.t === "op") {
      if ((t.v === "-" || t.v === "+") && (!prev || prev.t === "(" || prev.t === "," || prev.t === "op" || (prev.t === "w" && KEYWORDS.has(prev.v.toLowerCase())))) {
        const sp = spaceBefore({ t: "w" });
        emit(t.v, sp && prev?.t !== "(");
        prev = { ...t, _unary: true };
        continue;
      }
      if (t.v === "*" && (!prev || prev.t === "(" || prev.t === "," || prev.t === "." || (prev.t === "w" && KEYWORDS.has(prev.v.toLowerCase())))) {
        emit("*", prev && prev.t !== "." && prev.t !== "(" ? spaceBefore({ t: "w" }) : false);
        prev = { t: "w", v: "*", u: "*" };
        continue;
      }
    }

    // ordinary token
    const text = t.t === "w" && !KEYWORDS.has(t.v.toLowerCase()) && nx?.t === "(" && o.functionCase !== "preserve"
      ? (o.functionCase === "upper" ? t.v.toUpperCase() : t.v.toLowerCase()) : word(t, o);
    emit(text, spaceBefore(t));
    prev = t;
  }
  startLine(0);
  return lines.join("\n");
}

// ------------------------------------------------------------------ settings storage (browser)
const KEY = "dbw.sqlFormat.v1";
export function getFormatOptions() {
  try { return mergeOpts(JSON.parse(localStorage.getItem(KEY) || "{}")); } catch { return mergeOpts({}); }
}
export function saveFormatOptions(o) { try { localStorage.setItem(KEY, JSON.stringify(o)); } catch { /* ignore */ } }
