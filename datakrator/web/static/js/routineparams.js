// Parameters of stored procedures / functions in their source: find the parameter lists of the CREATE statement,
// parse them into objects and write them back. Pure functions (no DOM) – unit tested in tests/js/routineparams.test.mjs.
//
// param: {name, type, notNull, charset, collation, default, mode, output, readonly}
//   type – the data type text as written: "VARCHAR(20)", a domain "D_NAME", "TYPE OF D_NAME", "TYPE OF COLUMN T.C"
//   firebird: charset (CHARACTER SET of a data type), collation (COLLATE), notNull, default (inputs only)
//   postgres: mode IN | OUT | INOUT | VARIADIC, default
//   mssql: default, output (OUTPUT), readonly (READONLY)

/** dialects with a parameter editor and the parameter lists they have */
export const PARAM_DIALECTS = {
  firebird: { lists: ["inputs", "outputs"] },
  postgres: { lists: ["inputs"] },
  mssql: { lists: ["inputs"] },
};

// ------------------------------------------------------------------ scanning helpers
/** index after the token/space/comment run starting at i (skips whitespace and comments) */
function skipWs(s, i) {
  for (;;) {
    while (i < s.length && /\s/.test(s[i])) i++;
    if (s.startsWith("--", i)) { const e = s.indexOf("\n", i); i = e < 0 ? s.length : e + 1; continue; }
    if (s.startsWith("/*", i)) { const e = s.indexOf("*/", i + 2); i = e < 0 ? s.length : e + 2; continue; }
    return i;
  }
}

/** end index (after the closing parenthesis) of the parenthesised group opening at s[i] === "(" */
function matchParen(s, i) {
  let depth = 0;
  for (let j = i; j < s.length; j++) {
    const c = s[j];
    if (c === "'" || c === '"' || c === "`") {
      const e = s.indexOf(c, j + 1);
      if (e < 0) return -1;
      j = e;
      continue;
    }
    if (c === "[") { const e = s.indexOf("]", j + 1); if (e < 0) return -1; j = e; continue; }
    if (s.startsWith("--", j)) { const e = s.indexOf("\n", j); j = e < 0 ? s.length : e; continue; }
    if (s.startsWith("/*", j)) { const e = s.indexOf("*/", j + 2); j = e < 0 ? s.length : e + 1; continue; }
    if (c === "$" && /^\$[A-Za-z_]*\$/.test(s.slice(j))) {     // PostgreSQL dollar quoting
      const tag = s.slice(j).match(/^\$[A-Za-z_]*\$/)[0];
      const e = s.indexOf(tag, j + tag.length);
      if (e < 0) return -1;
      j = e + tag.length - 1;
      continue;
    }
    if (c === "(") depth++;
    else if (c === ")") { depth--; if (depth === 0) return j + 1; }
  }
  return -1;
}

/** split at top-level commas (outside parentheses, strings and comments) */
export function splitTopLevel(s, sep = ",") {
  const out = [];
  let depth = 0, start = 0;
  for (let j = 0; j < s.length; j++) {
    const c = s[j];
    if (c === "'" || c === '"' || c === "`") { const e = s.indexOf(c, j + 1); j = e < 0 ? s.length : e; continue; }
    if (c === "[") { const e = s.indexOf("]", j + 1); j = e < 0 ? s.length : e; continue; }
    if (s.startsWith("--", j)) { const e = s.indexOf("\n", j); j = e < 0 ? s.length : e; continue; }
    if (s.startsWith("/*", j)) { const e = s.indexOf("*/", j + 2); j = e < 0 ? s.length : e + 1; continue; }
    if (c === "(") depth++;
    else if (c === ")") depth--;
    else if (c === sep && depth === 0) { out.push(s.slice(start, j)); start = j + 1; }
  }
  out.push(s.slice(start));
  return out.map((x) => x.trim()).filter((x) => x !== "");
}

/** comments inside a parameter text are dropped (they can not be kept when the list is written again) */
const stripComments = (s) => s.replace(/--[^\n]*/g, " ").replace(/\/\*[\s\S]*?\*\//g, " ").trim();

const NAME_RE = String.raw`(?:"(?:[^"]|"")+"|\[[^\]]+\]|\x60[^\x60]+\x60|[\w$#@.]+)`;

// ------------------------------------------------------------------ split the source
/**
 * Find the parameter lists in the CREATE statement of a procedure / function.
 * Returns {head, name, inputs: {start, end, text}|null, outputs: … |null, restStart} or null (not recognised).
 * head = text up to and including the name; restStart = where the part after the parameter lists begins.
 */
export function splitRoutine(source, dialect) {
  const s = String(source || "");
  const kw = dialect === "mssql" ? "PROC(?:EDURE)?" : dialect === "postgres" ? "(?:PROCEDURE|FUNCTION)" : "PROCEDURE";
  const re = new RegExp(String.raw`^((?:\s|--[^\n]*\n|/\*[\s\S]*?\*/)*(?:CREATE(?:\s+OR\s+(?:ALTER|REPLACE))?|RECREATE|ALTER)\s+${kw}\s+)(${NAME_RE}(?:\s*\.\s*${NAME_RE})?)`, "i");
  const m = s.match(re);
  if (!m) return null;
  const head = m[0];
  const name = m[2];
  let i = skipWs(s, head.length);
  const out = { head, name, inputs: null, outputs: null, restStart: i };
  if (dialect === "mssql") {
    // parameters with or without parentheses, up to WITH / FOR REPLICATION / AS
    if (s[i] === "(") {
      const e = matchParen(s, i);
      if (e < 0) return null;
      out.inputs = { start: i, end: e, text: s.slice(i + 1, e - 1), paren: true };
      out.restStart = skipWs(s, e);
      return out;
    }
    if (s[i] === "@") {
      // scan to the first top-level WITH / FOR / AS keyword
      let j = i, depth = 0;
      for (; j < s.length; j++) {
        const c = s[j];
        if (c === "'") { const e = s.indexOf("'", j + 1); j = e < 0 ? s.length : e; continue; }
        if (c === "(") depth++;
        else if (c === ")") depth--;
        else if (depth === 0 && /\s/.test(s[j - 1] || " ") && /^(WITH|FOR|AS)\b/i.test(s.slice(j))) break;
      }
      let e = j;
      while (e > i && /\s/.test(s[e - 1])) e--;
      out.inputs = { start: i, end: e, text: s.slice(i, e), paren: false };
      out.restStart = j;
    }
    return out;
  }
  if (s[i] === "(") {
    const e = matchParen(s, i);
    if (e < 0) return null;
    out.inputs = { start: i, end: e, text: s.slice(i + 1, e - 1), paren: true };
    i = skipWs(s, e);
    out.restStart = i;
  }
  if (dialect === "firebird" && /^RETURNS\s*\(/i.test(s.slice(i))) {
    const p = s.indexOf("(", i);
    const e = matchParen(s, p);
    if (e < 0) return null;
    out.outputs = { start: i, end: e, text: s.slice(p + 1, e - 1) };
    out.restStart = skipWs(s, e);
  }
  return out;
}

// ------------------------------------------------------------------ parse one parameter
function takeName(t) {
  const m = t.match(new RegExp("^" + NAME_RE));
  return m ? [m[0], t.slice(m[0].length).trim()] : ["", t];
}
const unq = (n) => (/^".*"$/.test(n) ? n.slice(1, -1).replace(/""/g, '"') : /^\[.*\]$|^`.*`$/.test(n) ? n.slice(1, -1) : n);

/** the data type at the start of t (with its parentheses and multi-word names); returns [type, rest] */
function takeType(t, stopWords) {
  const words = [];
  let rest = t;
  for (;;) {
    rest = rest.trim();
    if (!rest) break;
    const up = rest.toUpperCase();
    if (stopWords.some((w) => up.startsWith(w) && !/[\w$]/.test(up[w.length] || ""))) break;
    if (rest[0] === "=" ) break;
    if (rest[0] === "(") {
      const e = matchParen(rest, 0);
      if (e < 0) break;
      words.push(rest.slice(0, e).replace(/\s+/g, ""));
      rest = rest.slice(e);
      continue;
    }
    const m = rest.match(/^("(?:[^"]|"")+"|\[[^\]]+\]|[\w$#.]+)/);
    if (!m) break;
    words.push(m[0]);
    rest = rest.slice(m[0].length);
  }
  return [words.join(" ").replace(/ \(/g, "(").replace(/\s+\(/g, "("), rest.trim()];
}

export function parseParam(text, dialect, isOutput = false) {
  let t = stripComments(text);
  const p = { name: "", type: "", notNull: false, charset: "", collation: "", default: null, mode: "", output: false, readonly: false };
  if (dialect === "postgres") {
    const mm = t.match(/^(INOUT|IN|OUT|VARIADIC)\s+/i);
    if (mm) { p.mode = mm[1].toUpperCase(); t = t.slice(mm[0].length); }
    // the name is optional: "integer" alone is a type
    const [n, r] = takeName(t);
    const typeOnly = !r || /^(DEFAULT\b|=)/i.test(r) || /^\(/.test(r) || /^\[\]/.test(r);
    if (!typeOnly) { p.name = unq(n); t = r; }
    const dm = t.match(/\s*(?:\bDEFAULT\b|=)\s*([\s\S]*)$/i);
    if (dm) { p.default = dm[1].trim(); t = t.slice(0, dm.index); }
    p.type = t.trim();
    return p;
  }
  if (dialect === "mssql") {
    const [n, r] = takeName(t);
    p.name = n;
    t = r.replace(/^AS\s+/i, "");
    if (/\bREADONLY\s*$/i.test(t)) { p.readonly = true; t = t.replace(/\s*\bREADONLY\s*$/i, ""); }
    if (/\b(OUT|OUTPUT)\s*$/i.test(t)) { p.output = true; t = t.replace(/\s*\b(OUT|OUTPUT)\s*$/i, ""); }
    const dm = t.match(/\s*=\s*([\s\S]*)$/);
    if (dm) { p.default = dm[1].trim(); t = t.slice(0, dm.index); }
    p.type = t.replace(/\s+VARYING\s*$/i, "").trim();
    return p;
  }
  // firebird: name type [CHARACTER SET cs] [NOT NULL] [COLLATE c] [{= | DEFAULT} value]
  const [n, r] = takeName(t);
  p.name = unq(n);
  t = r;
  let type;
  if (/^TYPE\s+OF\s+COLUMN\s+/i.test(t)) {
    const mm = t.match(/^TYPE\s+OF\s+COLUMN\s+(\S+)/i);
    type = "TYPE OF COLUMN " + mm[1];
    t = t.slice(mm[0].length);
  } else if (/^TYPE\s+OF\s+/i.test(t)) {
    const mm = t.match(/^TYPE\s+OF\s+(\S+)/i);
    type = "TYPE OF " + mm[1];
    t = t.slice(mm[0].length);
  } else {
    [type, t] = takeType(t, ["CHARACTER SET", "NOT NULL", "COLLATE", "DEFAULT", "="]);
  }
  p.type = type;
  t = t.trim();
  for (;;) {
    let mm;
    if ((mm = t.match(/^CHARACTER\s+SET\s+(\S+)\s*/i))) { p.charset = mm[1]; t = t.slice(mm[0].length); continue; }
    if ((mm = t.match(/^NOT\s+NULL\s*/i))) { p.notNull = true; t = t.slice(mm[0].length); continue; }
    if ((mm = t.match(/^COLLATE\s+(\S+)\s*/i))) { p.collation = mm[1]; t = t.slice(mm[0].length); continue; }
    if ((mm = t.match(/^(?:DEFAULT\b|=)\s*([\s\S]*)$/i))) { if (!isOutput) p.default = mm[1].trim(); t = ""; continue; }
    break;
  }
  return p;
}

export function parseParams(text, dialect, isOutput = false) {
  if (text === null || text === undefined) return [];
  return splitTopLevel(text).map((x) => parseParam(x, dialect, isOutput)).filter((p) => p.name || p.type);
}

/** both lists of a source: {inputs, outputs} (null when the statement is not recognised) */
export function routineParams(source, dialect) {
  const sp = splitRoutine(source, dialect);
  if (!sp) return null;
  return { inputs: parseParams(sp.inputs?.text, dialect), outputs: parseParams(sp.outputs?.text, dialect, true) };
}

// ------------------------------------------------------------------ write
const needsQuote = (n, dialect) => dialect !== "mssql" && n && !/^[A-Za-z_][\w$]*$/.test(n);
const qn = (n, dialect) => (needsQuote(n, dialect) ? `"${n.replace(/"/g, '""')}"` : n);

export function paramSql(p, dialect, isOutput = false) {
  const type = String(p.type || "").trim();
  const dflt = p.default === null || p.default === undefined || String(p.default).trim() === "" ? null : String(p.default).trim();
  if (dialect === "postgres") {
    return [p.mode && p.mode !== "IN" ? p.mode : "", p.name ? qn(p.name, dialect) : "", type, dflt !== null && p.mode !== "OUT" ? `DEFAULT ${dflt}` : ""]
      .filter(Boolean).join(" ");
  }
  if (dialect === "mssql") {
    const name = p.name && !p.name.startsWith("@") ? "@" + p.name : p.name;
    return [name, type, dflt !== null ? `= ${dflt}` : "", p.output ? "OUTPUT" : "", p.readonly ? "READONLY" : ""].filter(Boolean).join(" ");
  }
  const plain = !/^TYPE\s+OF\b/i.test(type);
  return [qn(p.name, dialect), type, plain && p.charset ? `CHARACTER SET ${p.charset}` : "", p.notNull ? "NOT NULL" : "",
    p.collation ? `COLLATE ${p.collation}` : "", !isOutput && dflt !== null ? `= ${dflt}` : ""].filter(Boolean).join(" ");
}

/** the source with the parameter lists written from inputs / outputs (the rest of the source is kept as it is) */
export function replaceParams(source, dialect, inputs, outputs = []) {
  const s = String(source || "");
  const sp = splitRoutine(s, dialect);
  if (!sp) return s;
  const list = (arr, out) => arr.filter((p) => (p.name || "").trim() || (p.type || "").trim()).map((p) => "  " + paramSql(p, dialect, out));
  const ins = list(inputs, false);
  const rest = s.slice(sp.restStart);
  let head = sp.head;
  if (dialect === "mssql") {
    head += ins.length ? "\n" + ins.join(",\n") + "\n" : "\n";
    return head + rest;
  }
  if (dialect === "postgres") {
    head += " (" + (ins.length ? "\n" + ins.join(",\n") + "\n" : "") + ")\n";
    return head + rest;
  }
  if (ins.length) head += " (\n" + ins.join(",\n") + "\n)";
  const outs = list(outputs, true);
  if (outs.length) head += "\nRETURNS (\n" + outs.join(",\n") + "\n)";
  return head + "\n" + rest;
}
