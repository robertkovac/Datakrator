// Renaming of table aliases in SQL text: when the alias of a table in FROM / JOIN / UPDATE / DELETE changes, the
// references "alias.column" of the same statement change with it. Pure functions (unit tested in
// tests/js/aliasrename.test.mjs); the editor (editor.js) decides when an alias edit is finished.
import { tokenize } from "./querymodel.js";

// words that end a table reference – they are never an alias
const NOT_ALIAS = new Set(("WHERE ON USING JOIN INNER LEFT RIGHT FULL CROSS OUTER NATURAL GROUP ORDER HAVING LIMIT OFFSET " +
  "FETCH UNION INTERSECT EXCEPT MINUS WINDOW SET VALUES RETURNING SELECT FROM INTO WITH FOR LATERAL TABLESAMPLE " +
  "PARTITION START CONNECT PIVOT UNPIVOT QUALIFY OPTION ROWS PLAN AS AND OR NOT WHEN THEN ELSE END").split(" "));
const ENDS_FROM_LIST = new Set("WHERE GROUP ORDER HAVING LIMIT OFFSET FETCH UNION INTERSECT EXCEPT MINUS WINDOW RETURNING SET VALUES SELECT QUALIFY PLAN".split(" "));
const isName = (t) => t && (t.t === "id" || t.t === "qid");
/** comparable form of an identifier token text: unquoted names are case-insensitive, quoted ones exact */
export const normName = (raw) => {
  const s = String(raw || "");
  if (/^["`[]/.test(s)) return "Q:" + s.slice(1, -1);
  return "U:" + s.toUpperCase();
};

/** statements of the text (split at ; outside brackets): [{s, e, toks}] */
export function statements(sql) {
  const toks = tokenize(sql);
  const out = [];
  let cur = [], d = 0, start = 0;
  for (const t of toks) {
    if (t.t === "(") d++;
    else if (t.t === ")") d = Math.max(0, d - 1);
    if (t.t === ";" && d === 0) { out.push({ s: start, e: t.s, toks: cur }); cur = []; start = t.e; continue; }
    cur.push(t);
  }
  out.push({ s: start, e: sql.length, toks: cur });
  return out;
}

/**
 * table references of a statement: {s, e (end of the table name), table (raw text of the last name part, null for
 * a subquery / function), alias: {name (raw), s, e} | null, slotEnd (end of the alias or of the table), nameRange: [s, e]}
 */
export function tableRefs(stmt) {
  const toks = stmt.toks;
  const refs = [];
  const fromList = [];         // per bracket depth: inside a FROM list (commas separate tables)
  let d = 0;
  const skipParens = (j) => { let k = j, dd = 0; for (; k < toks.length; k++) { if (toks[k].t === "(") dd++; else if (toks[k].t === ")") { dd--; if (dd === 0) return k + 1; } } return k; };
  function parseRef(j) {
    while (toks[j] && toks[j].t === "id" && ["LATERAL", "ONLY"].includes(toks[j].u)) j++;
    const first = toks[j];
    if (!first) return j;
    let end, table = null, k;
    if (first.t === "(") { k = skipParens(j); end = toks[k - 1]?.e ?? first.e; }
    else if (isName(first)) {
      k = j + 1;
      while (toks[k]?.t === "." && isName(toks[k + 1])) k += 2;
      end = toks[k - 1].e;
      table = raw(toks[k - 1]);
      if (toks[k]?.t === "(") { k = skipParens(k); end = toks[k - 1].e; table = null; }   // table function
    } else return j;
    let a = k;
    if (toks[a]?.t === "id" && toks[a].u === "AS") a++;
    const at = toks[a];
    const alias = isName(at) && !(at.t === "id" && NOT_ALIAS.has(at.u)) ? { name: raw(at), s: at.s, e: at.e } : null;
    refs.push({ s: first.s, e: end, table, alias, slotEnd: alias ? alias.e : end, nameRange: [first.s, end] });
    return alias ? a + 1 : k;
  }
  // text of a name as written (quoted names with their quotes – the tokens keep only the inner text)
  const raw = (t) => stmt.src.slice(t.s, t.e);
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    if (t.t === "(") { d++; fromList[d] = false; continue; }
    if (t.t === ")") { fromList[d] = false; d = Math.max(0, d - 1); continue; }
    if (t.t === "id") {
      if (t.u === "FROM" || t.u === "JOIN" || (t.u === "UPDATE" && (i === 0 || toks[i - 1].t === ";"))) {
        if (t.u === "FROM") fromList[d] = true;
        const j = parseRef(i + 1);
        i = Math.max(i, j - 1);
        continue;
      }
      if (ENDS_FROM_LIST.has(t.u)) fromList[d] = false;
    } else if (t.t === "," && fromList[d]) {
      const j = parseRef(i + 1);
      i = Math.max(i, j - 1);
    }
  }
  return refs;
}

/** statement and table references of the whole text (with the raw text of quoted names) */
export function analyse(sql) {
  return statements(sql).map((st) => { st.src = sql; st.refs = tableRefs(st); return st; });
}

/** qualifier a reference uses for a table: its alias, else the table name */
export const qualifierOf = (ref) => (ref.alias ? ref.alias.name : ref.table);

/** end of the place of the alias after a table: the end of the alias, else the start of the next token */
export function slotLimit(st, r) {
  if (r.alias) return r.alias.e;
  const i = st.toks.findIndex((t) => t.s >= r.e);
  let next = i < 0 ? null : st.toks[i];
  if (next && next.t === "id" && next.u === "AS") next = st.toks[i + 1] || null;   // "kupci AS |"
  return next ? next.s : st.e;
}

/** the table reference whose alias place contains the range [a, b] (an edit or the caret), or null */
export function refAtSlot(stmts, a, b = a) {
  for (const st of stmts) {
    for (const r of st.refs) {
      if (a >= r.e && b <= slotLimit(st, r)) return { stmt: st, ref: r };
    }
  }
  return null;
}

/** the table reference that starts at position s, or null */
export function refAt(stmts, s) {
  for (const st of stmts) for (const r of st.refs) if (r.s === s) return { stmt: st, ref: r };
  return null;
}

/**
 * replacements that change the qualifier oldQ into newQ in the statement ("k.naziv" → "ku.naziv");
 * {edits: [{s, e, text}], skipped: reason | null}
 */
export function qualifierEdits(st, ref, oldQ, newQ) {
  if (!oldQ || !newQ || normName(oldQ) === normName(newQ)) return { edits: [], skipped: null };
  const others = st.refs.filter((r) => r !== ref);
  if (others.some((r) => qualifierOf(r) && normName(qualifierOf(r)) === normName(newQ))) return { edits: [], skipped: `${newQ} is already used in this statement` };
  if (others.some((r) => qualifierOf(r) && normName(qualifierOf(r)) === normName(oldQ))) return { edits: [], skipped: `${oldQ} is used for more than one table in this statement` };
  const inName = (t) => st.refs.some((r) => t.s >= r.nameRange[0] && t.e <= r.nameRange[1]);
  const edits = [];
  const toks = st.toks;
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    if (!isName(t) || toks[i + 1]?.t !== "." || toks[i - 1]?.t === "." || inName(t)) continue;
    const raw = st.src.slice(t.s, t.e);
    if (normName(raw) === normName(oldQ)) edits.push({ s: t.s, e: t.e, text: newQ });
  }
  return { edits, skipped: null };
}

/** apply edits to a text (edits must not overlap) */
export function applyEdits(text, edits) {
  let out = text;
  for (const ed of [...edits].sort((x, y) => y.s - x.s)) out = out.slice(0, ed.s) + ed.text + out.slice(ed.e);
  return out;
}

/** a position moved through the edits */
export function mapPos(pos, edits) {
  let p = pos;
  for (const ed of edits) if (ed.e <= pos) p += ed.text.length - (ed.e - ed.s);
  return p;
}
