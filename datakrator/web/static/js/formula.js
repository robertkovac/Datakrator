// Excel-like formula engine for computed (display only) columns.
//
//   =[@Price] * [@Quantity] * 1.22       row reference (Excel table syntax)
//   =[Price] * 2                          [Col] outside an aggregate = value in the same row
//   =[@Price] / SUM([Price])               [Col] inside SUM/AVERAGE/COUNTIF... = whole column
//   =IF([@Stock] < 10, "order", "OK")    arguments separated with , or ; (then 1,5 is a decimal comma)
//   =C * D                               column letters work as well
//
// Values: number, string, boolean, null, Date, FErr (Excel error value).

export class FErr {
  constructor(code, msg) { this.code = code; this.msg = msg || code; }
  toString() { return this.code; }
}
const E = {
  DIV0: () => new FErr("#DIV/0!", "Division by zero"),
  VALUE: (m) => new FErr("#VALUE!", m || "Wrong type of value"),
  NAME: (m) => new FErr("#NAME?", m || "Unknown name"),
  NA: (m) => new FErr("#N/A", m || "Value not available"),
  NUM: (m) => new FErr("#NUM!", m || "Invalid number"),
  REF: (m) => new FErr("#REF!", m || "Invalid reference"),
};

/** several columns of another table (Table[[A]:[B]] or the whole Table): cols = arrays of values, names */
export class Range {
  constructor(cols, names) { this.cols = cols; this.names = names; }
  get length() { return this.cols[0]?.length || 0; }
}
const isErr = (v) => v instanceof FErr;

// ------------------------------------------------------------------ column letters
export function colLetter(i) {
  let s = "";
  i += 1;
  while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); }
  return s;
}
export function letterIndex(s) {
  let n = 0;
  for (const ch of s.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n - 1;
}

// ------------------------------------------------------------------ tokenizer
const OPS = ["<>", "<=", ">=", "+", "-", "*", "/", "^", "&", "=", "<", ">", "%", "(", ")", ",", ";"];

export function tokenize(src, decComma = false) {
  const toks = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const c = src[i];
    if (/\s/.test(c)) { i++; continue; }
    const start = i;
    if (/[0-9]/.test(c) || (c === "." && /[0-9]/.test(src[i + 1] || ""))) {
      let j = i;
      while (j < n && /[0-9]/.test(src[j])) j++;
      // decimal separator: '.' always; ',' when the formula uses ';' between arguments (Slovenian Excel)
      if ((src[j] === "." || (decComma && src[j] === ",")) && /[0-9]/.test(src[j + 1] || "")) {
        j++; while (j < n && /[0-9]/.test(src[j])) j++;
      }
      if (/[eE]/.test(src[j] || "") && /[-+0-9]/.test(src[j + 1] || "")) {
        j++; if (/[-+]/.test(src[j])) j++; while (j < n && /[0-9]/.test(src[j])) j++;
      }
      toks.push({ t: "num", v: parseFloat(src.slice(i, j).replace(",", ".")), s: start, e: j });
      i = j; continue;
    }
    if (c === '"') {
      let j = i + 1, out = "";
      while (j < n) {
        if (src[j] === '"') { if (src[j + 1] === '"') { out += '"'; j += 2; continue; } break; }
        out += src[j++];
      }
      if (j >= n) throw syntax("Missing closing quote", start);
      toks.push({ t: "str", v: out, s: start, e: j + 1 });
      i = j + 1; continue;
    }
    if (c === "[" || (c === "@" && src[i + 1] === "[")) {
      let at = false, j = i;
      if (c === "@") { at = true; j++; }
      j++;
      if (src[j] === "@") { at = true; j++; }
      const close = src.indexOf("]", j);
      if (close < 0) throw syntax("Missing closing ]", start);
      toks.push({ t: "col", v: src.slice(j, close), at, s: start, e: close + 1 });
      i = close + 1; continue;
    }
    if (/[A-Za-z_À-ɏ]/.test(c)) {
      let j = i;
      while (j < n && /[A-Za-z0-9_.À-ɏ$#]/.test(src[j])) j++;
      if (src[j] === "[") {
        // structured reference to another table (like Excel tables): Table[Column] or Table[[First]:[Last]]
        const table = src.slice(i, j);
        let k = j + 1, c1, c2;
        if (src[k] === "[") {
          const e1 = src.indexOf("]", k + 1);
          if (e1 < 0) throw syntax("Missing closing ]", start);
          c1 = src.slice(k + 1, e1);
          k = e1 + 1;
          if (src[k] === ":" && src[k + 1] === "[") {
            const e2 = src.indexOf("]", k + 2);
            if (e2 < 0) throw syntax("Missing closing ]", start);
            c2 = src.slice(k + 2, e2);
            k = e2 + 1;
          }
          if (src[k] !== "]") throw syntax("Missing closing ] of the table reference", start);
          k++;
        } else {
          const e1 = src.indexOf("]", k);
          if (e1 < 0) throw syntax("Missing closing ]", start);
          c1 = src.slice(k, e1);
          k = e1 + 1;
        }
        toks.push({ t: "ext", table, c1: c1.trim(), c2: c2 === undefined ? undefined : c2.trim(), s: start, e: k });
        i = k; continue;
      }
      toks.push({ t: "id", v: src.slice(i, j), s: start, e: j });
      i = j; continue;
    }
    const op = OPS.find((o) => src.startsWith(o, i));
    if (op) { toks.push({ t: "op", v: op === ";" ? "," : op, s: start, e: i + op.length }); i += op.length; continue; }
    throw syntax(`Unexpected character '${c}'`, start);
  }
  toks.push({ t: "eof", s: n, e: n });
  return toks;
}

function syntax(msg, pos) { const e = new Error(msg); e.pos = pos; e.syntax = true; return e; }

// ------------------------------------------------------------------ parser (Excel precedence)
// comparison < concat (&) < additive < multiplicative < power (^) < unary < percent
export function parse(src) {
  let text = src.trim();
  if (text.startsWith("=")) text = text.slice(1);
  const offset = src.indexOf(text);
  // Slovenian style (decimal comma, ';' separator) when ';' is used or there are no function calls
  const decComma = text.includes(";") || !text.includes("(");
  const toks = tokenize(text, decComma);
  let p = 0;
  const peek = () => toks[p];
  const next = () => toks[p++];
  const isOp = (v) => peek().t === "op" && peek().v === v;
  const expect = (v) => { if (!isOp(v)) throw syntax(`Expected '${v}'`, peek().s + offset); next(); };

  function comparison() {
    let a = concat();
    while (peek().t === "op" && ["=", "<>", "<", ">", "<=", ">="].includes(peek().v)) {
      const op = next().v; a = { t: "bin", op, a, b: concat() };
    }
    return a;
  }
  function concat() {
    let a = additive();
    while (isOp("&")) { next(); a = { t: "bin", op: "&", a, b: additive() }; }
    return a;
  }
  function additive() {
    let a = mult();
    while (isOp("+") || isOp("-")) { const op = next().v; a = { t: "bin", op, a, b: mult() }; }
    return a;
  }
  function mult() {
    let a = power();
    while (isOp("*") || isOp("/")) { const op = next().v; a = { t: "bin", op, a, b: power() }; }
    return a;
  }
  function power() {
    let a = unary();
    while (isOp("^")) { next(); a = { t: "bin", op: "^", a, b: unary() }; }
    return a;
  }
  function unary() {
    if (isOp("-") || isOp("+")) { const op = next().v; return { t: "un", op, a: unary() }; }
    return percent();
  }
  function percent() {
    let a = primary();
    while (isOp("%")) { next(); a = { t: "pct", a }; }
    return a;
  }
  function primary() {
    const tk = next();
    if (tk.t === "num") return { t: "num", v: tk.v };
    if (tk.t === "str") return { t: "str", v: tk.v };
    if (tk.t === "col") return { t: "col", name: tk.v, at: tk.at, s: tk.s + offset, e: tk.e + offset };
    if (tk.t === "ext") return { t: "ext", table: tk.table, c1: tk.c1, c2: tk.c2, s: tk.s + offset, e: tk.e + offset };
    if (tk.t === "op" && tk.v === "(") { const e = comparison(); expect(")"); return e; }
    if (tk.t === "id") {
      if (isOp("(")) {
        next();
        const args = [];
        if (!isOp(")")) {
          do {
            if (isOp(",") || isOp(")")) args.push({ t: "empty" }); else args.push(comparison());
          } while (isOp(",") && next());
        }
        expect(")");
        return { t: "call", name: tk.v.toUpperCase(), args, s: tk.s + offset };
      }
      const up = tk.v.toUpperCase();
      if (up === "TRUE" || up === "RES" || up === "PRAV") return { t: "bool", v: true };
      if (up === "FALSE" || up === "NEPRAV") return { t: "bool", v: false };
      return { t: "name", name: tk.v, s: tk.s + offset, e: tk.e + offset };
    }
    if (tk.t === "eof") throw syntax("Incomplete formula", tk.s + offset);
    throw syntax(`Unexpected '${tk.v}'`, tk.s + offset);
  }

  const ast = comparison();
  if (peek().t !== "eof") throw syntax(`Unexpected text: '${text.slice(peek().s)}'`, peek().s + offset);
  return ast;
}

// ------------------------------------------------------------------ coercion helpers
const EXCEL_EPOCH = Date.UTC(1899, 11, 30);
const DAY = 86400000;
export const dateToSerial = (d) => (d.getTime() - EXCEL_EPOCH) / DAY;
export const serialToDate = (n) => new Date(EXCEL_EPOCH + Math.round(n * DAY));

export function parseDate(s) {
  if (s instanceof Date) return s;
  if (typeof s !== "string") return null;
  let m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?/);
  if (m) return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0)));
  m = s.match(/^(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})$/);
  if (m) return new Date(Date.UTC(+m[3], +m[2] - 1, +m[1]));
  return null;
}

function toNum(v) {
  if (isErr(v)) return v;
  if (v === null || v === undefined || v === "") return 0;
  if (typeof v === "number") return v;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (v instanceof Date) return dateToSerial(v);
  if (typeof v === "string") {
    const t = v.trim().replace(/\s/g, "");
    if (/^[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?%?$/.test(t)) {
      let x = parseFloat(t.replace(",", "."));
      if (t.endsWith("%")) x /= 100;
      return x;
    }
    const d = parseDate(v);
    if (d) return dateToSerial(d);
    return E.VALUE(`'${v}' is not a number`);
  }
  return E.VALUE();
}
function toStr(v) {
  if (v === null || v === undefined) return "";
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  if (typeof v === "number") return fmtNumber(v);
  if (v instanceof Date) return fmtDate(v);
  return String(v);
}
function toBool(v) {
  if (isErr(v)) return v;
  if (v === null || v === undefined) return false;
  if (typeof v === "boolean") return v;
  if (typeof v === "number") return v !== 0;
  if (typeof v === "string") {
    const u = v.trim().toUpperCase();
    if (u === "TRUE" || u === "1") return true;
    if (u === "FALSE" || u === "0" || u === "") return false;
  }
  return E.VALUE("A logical value was expected");
}
export function fmtNumber(n) {
  if (!isFinite(n)) return String(n);
  if (Number.isInteger(n)) return String(n);
  return String(parseFloat(n.toPrecision(15)));
}
export function fmtDate(d) {
  const iso = d.toISOString();
  return iso.endsWith("T00:00:00.000Z") ? iso.slice(0, 10) : iso.slice(0, 19).replace("T", " ");
}

function cmp(a, b) {
  const num = (x) => typeof x === "number" || x instanceof Date || typeof x === "boolean";
  if (a === null || a === undefined) a = num(b) ? 0 : "";
  if (b === null || b === undefined) b = num(a) ? 0 : "";
  if (num(a) && num(b)) { const x = toNum(a), y = toNum(b); return x < y ? -1 : x > y ? 1 : 0; }
  if (typeof a === "string" && typeof b === "string") return a.localeCompare(b, undefined, { sensitivity: "accent" });
  // mixed: numbers < text < booleans (Excel order)
  const rank = (x) => (typeof x === "boolean" ? 2 : num(x) ? 0 : 1);
  return rank(a) - rank(b);
}

// wildcard criteria for COUNTIF/SUMIF:  ">10", "<>x", "ab*", "?b"
function criterion(c) {
  if (typeof c === "number" || typeof c === "boolean" || c instanceof Date) return (v) => cmp(v, c) === 0;
  const s = toStr(c);
  const m = s.match(/^(<>|>=|<=|=|>|<)?(.*)$/);
  const op = m[1] || "=", rest = m[2];
  const numeric = toNum(rest);
  const target = rest !== "" && !isErr(numeric) ? numeric : rest;
  if (typeof target === "string" && /[*?]/.test(target) && (op === "=" || op === "<>")) {
    const re = new RegExp("^" + target.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$", "i");
    return op === "=" ? (v) => re.test(toStr(v)) : (v) => !re.test(toStr(v));
  }
  return (v) => {
    if (target === "" && op === "=") return v === null || v === "";
    if (target === "" && op === "<>") return !(v === null || v === "");
    const r = cmp(typeof target === "number" && typeof v === "string" && !isErr(toNum(v)) ? toNum(v) : v, target);
    switch (op) { case "=": return r === 0; case "<>": return r !== 0; case ">": return r > 0;
      case "<": return r < 0; case ">=": return r >= 0; default: return r <= 0; }
  };
}

const flat = (args) => args.flatMap((a) => (Array.isArray(a) ? a : [a]));
const nums = (args) => {
  const out = [];
  for (const a of args) {
    if (Array.isArray(a)) { for (const v of a) if (typeof v === "number") out.push(v); else if (v instanceof Date) out.push(dateToSerial(v)); else if (isErr(v)) return v; }
    else { const n = toNum(a); if (isErr(n)) return n; out.push(n); }
  }
  return out;
};
const firstErr = (arr) => arr.find(isErr);

function round(x, d, mode) {
  const f = Math.pow(10, d);
  const v = x * f;
  let r;
  if (mode === "up") r = Math.sign(v) * Math.ceil(Math.abs(v) - 1e-9);
  else if (mode === "down") r = Math.sign(v) * Math.floor(Math.abs(v) + 1e-9);
  else r = Math.sign(v) * Math.round(Math.abs(v) + 1e-9);
  return r / f;
}

function textFormat(v, fmt) {
  const f = toStr(fmt);
  if (v instanceof Date || (typeof v === "string" && parseDate(v))) {
    const d = v instanceof Date ? v : parseDate(v);
    const p2 = (x) => String(x).padStart(2, "0");
    return f.replace(/yyyy|yy|mm|dd|hh|nn|ss|m|d/gi, (t) => {
      switch (t.toLowerCase()) {
        case "yyyy": return d.getUTCFullYear(); case "yy": return String(d.getUTCFullYear()).slice(2);
        case "mm": return p2(d.getUTCMonth() + 1); case "m": return d.getUTCMonth() + 1;
        case "dd": return p2(d.getUTCDate()); case "d": return d.getUTCDate();
        case "hh": return p2(d.getUTCHours()); case "nn": return p2(d.getUTCMinutes());
        default: return p2(d.getUTCSeconds());
      }
    });
  }
  const n = toNum(v);
  if (isErr(n)) return toStr(v);
  const pct = f.includes("%");
  const x = pct ? n * 100 : n;
  const g = f.replace(/%/g, "");
  let dec, grouping;
  if (g.includes(".")) { dec = (g.split(".").pop().match(/[0#]/g) || []).length; grouping = g.split(".")[0].includes(","); }
  else if (/,[0#]+$/.test(g)) { dec = g.split(",").pop().length; grouping = /[ .]/.test(g); }   // decimal comma style "0,00"
  else { dec = 0; grouping = g.includes(","); }
  const s = x.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec, useGrouping: grouping });
  return s + (pct ? "%" : "");
}

// ------------------------------------------------------------------ functions
// agg: arguments of these functions get whole columns for [Col] references
export const FUNCTIONS = {
  IF: { sig: "IF(logical_test, value_if_true, [value_if_false])", d: "Returns one value if the condition is TRUE and another if it is FALSE.", lazy: true },
  IFS: { sig: "IFS(test1, value1, [test2, value2] …)", d: "Returns the value of the first condition that is TRUE.", lazy: true },
  IFERROR: { sig: "IFERROR(value, value_if_error)", d: "Returns value_if_error if the value is an error.", lazy: true },
  IFNA: { sig: "IFNA(value, value_if_na)", d: "Like IFERROR, but only for #N/A.", lazy: true },
  SWITCH: { sig: "SWITCH(expression, value1, result1, …, [default])", d: "Compares an expression against a list of values." },
  AND: { sig: "AND(logical1, [logical2] …)", d: "TRUE if all arguments are TRUE." },
  OR: { sig: "OR(logical1, [logical2] …)", d: "TRUE if any argument is TRUE." },
  XOR: { sig: "XOR(logical1, [logical2] …)", d: "Exclusive OR." },
  NOT: { sig: "NOT(logical)", d: "Reverses a logical value." },
  ISBLANK: { sig: "ISBLANK(value)", d: "TRUE if the value is empty (NULL)." },
  ISNUMBER: { sig: "ISNUMBER(value)", d: "TRUE if the value is a number." },
  ISTEXT: { sig: "ISTEXT(value)", d: "TRUE if the value is text." },
  ISERROR: { sig: "ISERROR(value)", d: "TRUE if the value is an error.", lazy: true },
  COALESCE: { sig: "COALESCE(v1, v2, …)", d: "The first non-empty value." },
  // math
  ROUND: { sig: "ROUND(number, num_digits)", d: "Rounds a number." },
  ROUNDUP: { sig: "ROUNDUP(number, num_digits)", d: "Rounds up (away from zero)." },
  ROUNDDOWN: { sig: "ROUNDDOWN(number, num_digits)", d: "Rounds down (towards zero)." },
  INT: { sig: "INT(number)", d: "Rounds down to the nearest integer." },
  TRUNC: { sig: "TRUNC(number, [num_digits])", d: "Truncates the decimals." },
  ABS: { sig: "ABS(number)", d: "Absolute value." },
  SIGN: { sig: "SIGN(number)", d: "Sign (-1, 0, 1)." },
  MOD: { sig: "MOD(number, divisor)", d: "Remainder after division." },
  POWER: { sig: "POWER(number, power)", d: "Raises a number to a power." },
  SQRT: { sig: "SQRT(number)", d: "Square root." },
  EXP: { sig: "EXP(number)", d: "e raised to a power." },
  LN: { sig: "LN(number)", d: "Natural logarithm." },
  LOG10: { sig: "LOG10(number)", d: "Base-10 logarithm." },
  PI: { sig: "PI()", d: "The number π." },
  RAND: { sig: "RAND()", d: "Random number between 0 and 1." },
  // aggregates (whole column for [Col])
  SUM: { sig: "SUM(number1, [number2] …)", d: "Sum. SUM([Column]) adds up the whole column.", agg: true },
  AVERAGE: { sig: "AVERAGE(number1, …)", d: "Average.", agg: true },
  MIN: { sig: "MIN(number1, …)", d: "Smallest value.", agg: true },
  MAX: { sig: "MAX(number1, …)", d: "Largest value.", agg: true },
  MEDIAN: { sig: "MEDIAN(number1, …)", d: "Median.", agg: true },
  COUNT: { sig: "COUNT(value1, …)", d: "Number of numeric values.", agg: true },
  COUNTA: { sig: "COUNTA(value1, …)", d: "Number of non-empty values.", agg: true },
  COUNTBLANK: { sig: "COUNTBLANK([Column])", d: "Number of empty values.", agg: true },
  COUNTIF: { sig: "COUNTIF([Column], criteria)", d: "Counts rows that meet the criteria (e.g. \">10\", \"A*\").", agg: true },
  SUMIF: { sig: "SUMIF([Column], criteria, [[Sum_column]])", d: "Adds the values where the criteria is met.", agg: true },
  AVERAGEIF: { sig: "AVERAGEIF([Column], criteria, [[Average_column]])", d: "Average where the criteria is met.", agg: true },
  RANK: { sig: "RANK([@Column], [Column], [order])", d: "Rank of a value in the column (0 = descending).", agg: true },
  // text
  LEN: { sig: "LEN(text)", d: "Length of the text." },
  LEFT: { sig: "LEFT(text, [num_chars])", d: "First characters." },
  RIGHT: { sig: "RIGHT(text, [num_chars])", d: "Last characters." },
  MID: { sig: "MID(text, start_num, num_chars)", d: "Characters starting at a position." },
  UPPER: { sig: "UPPER(text)", d: "Upper case." },
  LOWER: { sig: "LOWER(text)", d: "Lower case." },
  PROPER: { sig: "PROPER(text)", d: "First letter of every word in upper case." },
  TRIM: { sig: "TRIM(text)", d: "Removes extra spaces." },
  CONCAT: { sig: "CONCAT(text1, …)", d: "Joins texts (same as &)." },
  CONCATENATE: { sig: "CONCATENATE(text1, …)", d: "Joins texts." },
  TEXTJOIN: { sig: "TEXTJOIN(delimiter, ignore_empty, text1, …)", d: "Joins texts with a delimiter." },
  SUBSTITUTE: { sig: "SUBSTITUTE(text, old_text, new_text)", d: "Replaces text." },
  REPLACE: { sig: "REPLACE(old_text, start_num, num_chars, new_text)", d: "Replaces part of a text." },
  FIND: { sig: "FIND(find_text, within_text, [start_num])", d: "Position (case-sensitive)." },
  SEARCH: { sig: "SEARCH(find_text, within_text, [start_num])", d: "Position (not case-sensitive)." },
  CONTAINS: { sig: "CONTAINS(text, find_text)", d: "TRUE if the text contains find_text (not case-sensitive)." },
  REPT: { sig: "REPT(text, times)", d: "Repeats a text." },
  TEXT: { sig: "TEXT(value, format)", d: "Formats a value, e.g. TEXT([@Date],\"dd.mm.yyyy\"), TEXT(x,\"#,##0.00\")." },
  VALUE: { sig: "VALUE(text)", d: "Converts text to a number." },
  // lookup (like Excel). A range is a column of this result ([Column]) or of another table: Table[Column],
  // Table[[First]:[Last]] or the whole Table
  XLOOKUP: { sig: "XLOOKUP(lookup_value, lookup_array, return_array, [if_not_found], [match_mode], [search_mode])",
    d: "Finds lookup_value in lookup_array and returns the value from return_array in the same row, e.g. XLOOKUP([@kupec_id], kupci[id], kupci[naziv]). match_mode: 0 exact (default), -1 exact or next smaller, 1 exact or next larger, 2 wildcards (* ?). search_mode: 1 first (default), -1 last.",
    arr: [1, 2] },
  VLOOKUP: { sig: "VLOOKUP(lookup_value, table_array, col_index_num, [range_lookup])",
    d: "Looks in the first column of table_array and returns the value of column col_index_num (a number or a column name) in that row, e.g. VLOOKUP([@kupec_id], kupci, 2, FALSE). range_lookup TRUE (default, like Excel) = approximate match in a sorted first column, FALSE = exact match.",
    arr: [1] },
  LOOKUP: { sig: "LOOKUP(lookup_value, lookup_vector, [result_vector])", d: "Approximate match: the largest value in a sorted lookup_vector that is ≤ lookup_value; returns the value from result_vector.", arr: [1, 2] },
  MATCH: { sig: "MATCH(lookup_value, lookup_array, [match_type])", d: "Position of lookup_value in lookup_array. match_type 1 (default) = largest ≤ (sorted ascending), 0 = exact (wildcards allowed), -1 = smallest ≥ (sorted descending).", arr: [1] },
  XMATCH: { sig: "XMATCH(lookup_value, lookup_array, [match_mode], [search_mode])", d: "Position of lookup_value in lookup_array (match_mode and search_mode as in XLOOKUP).", arr: [1] },
  INDEX: { sig: "INDEX(array, row_num, [column_num])", d: "The value at row_num (and column_num) of array, e.g. INDEX(kupci[naziv], MATCH([@kupec_id], kupci[id], 0)).", arr: [0] },
  // dates
  TODAY: { sig: "TODAY()", d: "Today's date." },
  NOW: { sig: "NOW()", d: "Current date and time." },
  DATE: { sig: "DATE(year, month, day)", d: "Builds a date." },
  DATEVALUE: { sig: "DATEVALUE(date_text)", d: "Converts text to a date." },
  YEAR: { sig: "YEAR(date)", d: "Year." },
  MONTH: { sig: "MONTH(date)", d: "Month (1–12)." },
  DAY: { sig: "DAY(date)", d: "Day of the month." },
  HOUR: { sig: "HOUR(date)", d: "Hour." },
  MINUTE: { sig: "MINUTE(date)", d: "Minute." },
  WEEKDAY: { sig: "WEEKDAY(date, [type])", d: "Day of the week (1 = Sunday; type 2: 1 = Monday)." },
  WEEKNUM: { sig: "WEEKNUM(date)", d: "ISO week number." },
  EDATE: { sig: "EDATE(start_date, months)", d: "The date n months later." },
  EOMONTH: { sig: "EOMONTH(start_date, months)", d: "Last day of the month." },
  DATEDIF: { sig: "DATEDIF(start_date, end_date, \"D\"|\"M\"|\"Y\")", d: "Difference between two dates in days/months/years." },
  DAYS: { sig: "DAYS(end_date, start_date)", d: "Number of days between two dates." },
};

const toDate = (v) => {
  if (v instanceof Date) return v;
  if (typeof v === "number") return serialToDate(v);
  const d = parseDate(v);
  return d || E.VALUE(`'${toStr(v)}' is not a date`);
};

// ------------------------------------------------------------------ lookup
const asVector = (x, what) => {
  if (Array.isArray(x)) return x;
  if (x instanceof Range) return x.cols.length === 1 ? x.cols[0] : E.VALUE(`${what} must be one column (it has ${x.cols.length})`);
  return [x];
};
const lkKey = (v) => (v === null || v === undefined || v === "" ? "∅" : typeof v === "number" ? "n" + v : v instanceof Date ? "n" + dateToSerial(v)
  : typeof v === "boolean" ? "b" + v : "s" + String(v).toLocaleLowerCase());
const keyIndex = new WeakMap();      // array → Map(key → [first, last]) for fast exact matches
function exactPos(arr, v, last = false) {
  let m = keyIndex.get(arr);
  if (!m) {
    m = new Map();
    arr.forEach((x, i) => {
      const k = lkKey(x);
      const e = m.get(k);
      if (e) e[1] = i; else m.set(k, [i, i]);
    });
    keyIndex.set(arr, m);
  }
  let hit = m.get(lkKey(v));
  // the same value as a number or as text (keys of different types in the two tables)
  if (!hit && typeof v === "string" && v.trim() !== "" && !isNaN(+v)) hit = m.get("n" + +v);
  if (!hit && typeof v === "number") hit = m.get("s" + String(v));
  return hit ? hit[last ? 1 : 0] : -1;
}
function wildPos(arr, v, last = false) {
  const re = new RegExp("^" + String(v ?? "").replace(/~([*?~])|([.+^${}()|[\]\\])|(\*)|(\?)/g,
    (m, esc1, special, star, q) => (esc1 ? "\\" + esc1 : special ? "\\" + special : star ? ".*" : ".")) + "$", "i");
  if (last) { for (let i = arr.length - 1; i >= 0; i--) if (re.test(toStr(arr[i]))) return i; return -1; }
  return arr.findIndex((x) => re.test(toStr(x)));
}
/** mode -1: exact or the next smaller, 1: exact or the next larger (data does not need to be sorted) */
function nearPos(arr, v, mode) {
  const ex = exactPos(arr, v);
  if (ex >= 0) return ex;
  let best = -1;
  arr.forEach((x, i) => {
    if (x === null || x === undefined || x === "" || isErr(x)) return;
    const c = cmp(x, v);
    if (mode < 0 ? c < 0 : c > 0) {
      if (best < 0 || (mode < 0 ? cmp(x, arr[best]) > 0 : cmp(x, arr[best]) < 0)) best = i;
    }
  });
  return best;
}
function findPos(arr, v, matchMode = 0, searchMode = 1) {
  if (matchMode === 2) return wildPos(arr, v, searchMode < 0);
  if (matchMode === 0) return exactPos(arr, v, searchMode < 0);
  return nearPos(arr, v, matchMode < 0 ? -1 : 1);
}
const notFound = (v) => E.NA(`${v === null || v === undefined ? "(empty)" : toStr(v)} was not found`);

function lookupFn(name, a) {
  for (const i of FUNCTIONS[name].arr) if (isErr(a[i])) return a[i];     // missing table / column
  const v = a[0];
  if (isErr(v) && name !== "INDEX") return v;
  switch (name) {
    case "XLOOKUP": {
      const look = asVector(a[1], "lookup_array"); if (isErr(look)) return look;
      const ret = asVector(a[2], "return_array"); if (isErr(ret)) return ret;
      if (ret.length !== look.length) return E.VALUE("lookup_array and return_array must have the same number of rows");
      const mm = a[4] === undefined || a[4] === null ? 0 : toNum(a[4]); if (isErr(mm)) return mm;
      const sm = a[5] === undefined || a[5] === null ? 1 : toNum(a[5]); if (isErr(sm)) return sm;
      const i = findPos(look, v, mm, sm);
      if (i < 0) return a.length > 3 && a[3] !== null && a[3] !== undefined ? a[3] : notFound(v);
      return ret[i] ?? null;
    }
    case "VLOOKUP": {
      const t = a[1];
      const cols = t instanceof Range ? t.cols : [asVector(t, "table_array")];
      const names = t instanceof Range ? t.names : [];
      let ci;
      if (typeof a[2] === "string" && isNaN(+a[2])) {
        ci = names.findIndex((n) => n.toLowerCase() === a[2].toLowerCase());
        if (ci < 0) return E.REF(`table_array has no column ${a[2]}`);
      } else {
        const n = toNum(a[2]); if (isErr(n)) return n;
        ci = Math.floor(n) - 1;
        if (ci < 0) return E.VALUE("col_index_num must be 1 or more");
        if (ci >= cols.length) return E.REF(`table_array has only ${cols.length} column${cols.length === 1 ? "" : "s"}`);
      }
      const approx = a[3] === undefined || a[3] === null ? true : toBool(a[3]);
      if (isErr(approx)) return approx;
      const i = approx ? nearPos(cols[0], v, -1) : exactPos(cols[0], v);
      return i < 0 ? notFound(v) : cols[ci][i] ?? null;
    }
    case "LOOKUP": {
      const look = asVector(a[1], "lookup_vector"); if (isErr(look)) return look;
      const ret = a[2] === undefined ? look : asVector(a[2], "result_vector"); if (isErr(ret)) return ret;
      const i = nearPos(look, v, -1);
      return i < 0 ? notFound(v) : ret[i] ?? null;
    }
    case "MATCH": {
      const look = asVector(a[1], "lookup_array"); if (isErr(look)) return look;
      const mt = a[2] === undefined || a[2] === null ? 1 : toNum(a[2]); if (isErr(mt)) return mt;
      const i = mt === 0 ? (typeof v === "string" && /[*?]/.test(v) ? wildPos(look, v) : exactPos(look, v)) : nearPos(look, v, mt > 0 ? -1 : 1);
      return i < 0 ? notFound(v) : i + 1;
    }
    case "XMATCH": {
      const look = asVector(a[1], "lookup_array"); if (isErr(look)) return look;
      const mm = a[2] === undefined || a[2] === null ? 0 : toNum(a[2]); if (isErr(mm)) return mm;
      const sm = a[3] === undefined || a[3] === null ? 1 : toNum(a[3]); if (isErr(sm)) return sm;
      const i = findPos(look, v, mm, sm);
      return i < 0 ? notFound(v) : i + 1;
    }
    case "INDEX": {
      const t = a[0];
      if (isErr(t)) return t;
      const cols = t instanceof Range ? t.cols : [Array.isArray(t) ? t : [t]];
      const r = toNum(a[1]); if (isErr(r)) return r;
      if (isErr(a[1])) return a[1];
      const c = a[2] === undefined || a[2] === null ? 1 : toNum(a[2]); if (isErr(c)) return c;
      if (r < 1 || c < 1) return E.VALUE("row_num and column_num start at 1");
      if (c > cols.length || r > cols[0].length) return E.REF("Outside of the array");
      return cols[Math.floor(c) - 1][Math.floor(r) - 1] ?? null;
    }
  }
  return E.NAME();
}

function callFn(name, a, ctx) {
  if (FUNCTIONS[name]?.arr) return lookupFn(name, a);
  const err = firstErr(a.filter((x) => !Array.isArray(x)));
  const needNum = (i, def) => { const v = a[i] === undefined ? def : a[i]; return toNum(v); };
  switch (name) {
    case "SWITCH": {
      if (err) return err;
      const x = a[0];
      let i = 1;
      for (; i + 1 < a.length; i += 2) if (cmp(x, a[i]) === 0) return a[i + 1];
      return i < a.length ? a[i] : E.NA("No match");
    }
    case "AND": case "OR": case "XOR": {
      const bs = flat(a).filter((v) => v !== null).map(toBool);
      const e = firstErr(bs); if (e) return e;
      if (name === "AND") return bs.every(Boolean);
      if (name === "OR") return bs.some(Boolean);
      return bs.filter(Boolean).length % 2 === 1;
    }
    case "NOT": { const b = toBool(a[0]); return isErr(b) ? b : !b; }
    case "ISBLANK": return a[0] === null || a[0] === undefined || a[0] === "";
    case "ISNUMBER": return typeof a[0] === "number";
    case "ISTEXT": return typeof a[0] === "string";
    case "COALESCE": return a.find((v) => v !== null && v !== undefined && v !== "") ?? null;
  }
  if (FUNCTIONS[name] && FUNCTIONS[name].agg) return aggFn(name, a);
  if (err) return err;
  switch (name) {
    case "ROUND": case "ROUNDUP": case "ROUNDDOWN": case "TRUNC": {
      const x = needNum(0), d = needNum(1, 0);
      if (isErr(x)) return x; if (isErr(d)) return d;
      return round(x, d, name === "ROUNDUP" ? "up" : name === "ROUND" ? null : "down");
    }
    case "INT": { const x = needNum(0); return isErr(x) ? x : Math.floor(x); }
    case "ABS": case "SIGN": case "SQRT": case "EXP": case "LN": case "LOG10": {
      const x = needNum(0); if (isErr(x)) return x;
      if ((name === "SQRT" && x < 0) || ((name === "LN" || name === "LOG10") && x <= 0)) return E.NUM();
      return { ABS: Math.abs, SIGN: Math.sign, SQRT: Math.sqrt, EXP: Math.exp, LN: Math.log, LOG10: Math.log10 }[name](x);
    }
    case "MOD": { const x = needNum(0), y = needNum(1); if (isErr(x)) return x; if (isErr(y)) return y;
      if (y === 0) return E.DIV0(); return x - y * Math.floor(x / y); }
    case "POWER": { const x = needNum(0), y = needNum(1); if (isErr(x)) return x; if (isErr(y)) return y; return Math.pow(x, y); }
    case "PI": return Math.PI;
    case "RAND": return Math.random();
    case "LEN": return toStr(a[0]).length;
    case "LEFT": { const n = needNum(1, 1); return isErr(n) ? n : toStr(a[0]).slice(0, Math.max(0, n)); }
    case "RIGHT": { const n = needNum(1, 1); if (isErr(n)) return n; const s = toStr(a[0]); return n <= 0 ? "" : s.slice(-n); }
    case "MID": { const st = needNum(1), n = needNum(2); if (isErr(st)) return st; if (isErr(n)) return n;
      if (st < 1) return E.VALUE(); return toStr(a[0]).substr(st - 1, n); }
    case "UPPER": return toStr(a[0]).toLocaleUpperCase();
    case "LOWER": return toStr(a[0]).toLocaleLowerCase();
    case "PROPER": return toStr(a[0]).toLocaleLowerCase().replace(/(^|[^\p{L}])(\p{L})/gu, (m, p, c) => p + c.toLocaleUpperCase());
    case "TRIM": return toStr(a[0]).trim().replace(/\s+/g, " ");
    case "CONCAT": case "CONCATENATE": return flat(a).map(toStr).join("");
    case "TEXTJOIN": { const sep = toStr(a[0]); const skip = toBool(a[1]);
      return flat(a.slice(2)).map(toStr).filter((s) => !(skip === true && s === "")).join(sep); }
    case "SUBSTITUTE": return toStr(a[0]).split(toStr(a[1])).join(toStr(a[2]));
    case "REPLACE": { const s = toStr(a[0]); const st = needNum(1), n = needNum(2); if (isErr(st)) return st; if (isErr(n)) return n;
      return s.slice(0, st - 1) + toStr(a[3]) + s.slice(st - 1 + n); }
    case "FIND": case "SEARCH": {
      let hay = toStr(a[1]), nd = toStr(a[0]); const st = needNum(2, 1); if (isErr(st)) return st;
      if (name === "SEARCH") { hay = hay.toLowerCase(); nd = nd.toLowerCase(); }
      const i = hay.indexOf(nd, st - 1); return i < 0 ? E.VALUE("Not found") : i + 1;
    }
    case "CONTAINS": return toStr(a[0]).toLowerCase().includes(toStr(a[1]).toLowerCase());
    case "REPT": { const n = needNum(1); return isErr(n) ? n : toStr(a[0]).repeat(Math.max(0, Math.floor(n))); }
    case "TEXT": return a[0] === null || a[0] === undefined ? "" : textFormat(a[0], a[1]);
    case "VALUE": return toNum(a[0]);
    case "TODAY": { const n = new Date(); return new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate())); }
    case "NOW": { const n = new Date(); return new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate(), n.getHours(), n.getMinutes(), n.getSeconds())); }
    case "DATE": { const y = needNum(0), m = needNum(1), d = needNum(2); const e = firstErr([y, m, d]); if (e) return e;
      return new Date(Date.UTC(y, m - 1, d)); }
    case "DATEVALUE": return toDate(a[0]);
    case "YEAR": case "MONTH": case "DAY": case "HOUR": case "MINUTE": case "WEEKDAY": case "WEEKNUM": {
      if (a[0] === null || a[0] === undefined) return null;
      const d = toDate(a[0]); if (isErr(d)) return d;
      if (name === "YEAR") return d.getUTCFullYear();
      if (name === "MONTH") return d.getUTCMonth() + 1;
      if (name === "DAY") return d.getUTCDate();
      if (name === "HOUR") return d.getUTCHours();
      if (name === "MINUTE") return d.getUTCMinutes();
      if (name === "WEEKDAY") { const t = toNum(a[1] ?? 1); const wd = d.getUTCDay(); return t === 2 ? ((wd + 6) % 7) + 1 : wd + 1; }
      const t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
      const dn = (t.getUTCDay() + 6) % 7; t.setUTCDate(t.getUTCDate() - dn + 3);
      const first = new Date(Date.UTC(t.getUTCFullYear(), 0, 4));
      return 1 + Math.round(((t - first) / DAY - 3 + ((first.getUTCDay() + 6) % 7)) / 7);
    }
    case "EDATE": case "EOMONTH": {
      const d = toDate(a[0]); if (isErr(d)) return d; const m = needNum(1, 0); if (isErr(m)) return m;
      if (name === "EOMONTH") return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + m + 1, 0));
      const r = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + m, 1));
      const last = new Date(Date.UTC(r.getUTCFullYear(), r.getUTCMonth() + 1, 0)).getUTCDate();
      r.setUTCDate(Math.min(d.getUTCDate(), last)); return r;
    }
    case "DAYS": { const e = toDate(a[0]), s = toDate(a[1]); if (isErr(e)) return e; if (isErr(s)) return s;
      return Math.round((e - s) / DAY); }
    case "DATEDIF": {
      const s = toDate(a[0]), e = toDate(a[1]); if (isErr(s)) return s; if (isErr(e)) return e;
      if (e < s) return E.NUM("The start date is after the end date");
      const u = toStr(a[2]).toUpperCase();
      if (u === "D") return Math.floor((e - s) / DAY);
      let months = (e.getUTCFullYear() - s.getUTCFullYear()) * 12 + e.getUTCMonth() - s.getUTCMonth();
      if (e.getUTCDate() < s.getUTCDate()) months--;
      if (u === "M") return months;
      if (u === "Y") return Math.floor(months / 12);
      return E.NUM("The unit must be \"D\", \"M\" or \"Y\"");
    }
  }
  return E.NAME(`Unknown function ${name}`);
}

function aggFn(name, a) {
  switch (name) {
    case "SUM": { const n = nums(a); return isErr(n) ? n : n.reduce((x, y) => x + y, 0); }
    case "AVERAGE": { const n = nums(a); if (isErr(n)) return n; return n.length ? n.reduce((x, y) => x + y, 0) / n.length : E.DIV0(); }
    case "MIN": { const n = nums(a); if (isErr(n)) return n; return n.length ? Math.min(...n) : 0; }
    case "MAX": { const n = nums(a); if (isErr(n)) return n; return n.length ? Math.max(...n) : 0; }
    case "MEDIAN": { const n = nums(a); if (isErr(n)) return n; if (!n.length) return E.NUM();
      n.sort((x, y) => x - y); const m = n.length >> 1; return n.length % 2 ? n[m] : (n[m - 1] + n[m]) / 2; }
    case "COUNT": return flat(a).filter((v) => typeof v === "number").length;
    case "COUNTA": return flat(a).filter((v) => v !== null && v !== undefined && v !== "").length;
    case "COUNTBLANK": return flat(a).filter((v) => v === null || v === undefined || v === "").length;
    case "COUNTIF": { const f = criterion(a[1]); return (Array.isArray(a[0]) ? a[0] : [a[0]]).filter(f).length; }
    case "SUMIF": case "AVERAGEIF": {
      const rng = Array.isArray(a[0]) ? a[0] : [a[0]];
      const vals = a[2] === undefined ? rng : Array.isArray(a[2]) ? a[2] : [a[2]];
      const f = criterion(a[1]);
      let s = 0, c = 0;
      rng.forEach((v, i) => { if (f(v)) { const x = toNum(vals[i]); if (typeof x === "number" && vals[i] !== null) { s += x; c++; } } });
      return name === "SUMIF" ? s : c ? s / c : E.DIV0();
    }
    case "RANK": {
      const x = toNum(a[0]); if (isErr(x)) return x;
      const arr = (Array.isArray(a[1]) ? a[1] : [a[1]]).filter((v) => typeof v === "number");
      const asc = toNum(a[2] ?? 0) !== 0;
      if (!arr.includes(x)) return E.NA();
      return 1 + arr.filter((v) => (asc ? v < x : v > x)).length;
    }
  }
  return E.NAME();
}

// ------------------------------------------------------------------ compile & evaluate
/**
 * columns: [{name}]  (all columns visible to formulas, base + computed, in order)
 * returns {ast, deps:Set<int>, error}
 */
export function compile(formula, columns) {
  const deps = new Set();
  const exts = new Set();
  const byName = new Map(columns.map((c, i) => [c.name.toLowerCase(), i]));
  let ast;
  try {
    ast = parse(formula);
  } catch (e) {
    return { error: e.message, pos: e.pos };
  }
  let error = null;
  function resolve(node, inAgg) {
    if (!node || error) return;
    if (node.t === "ext") {
      if (!node.table) { error = "Missing table name before ["; return; }
      exts.add(node.table);
      return;
    }
    if (node.t === "col" || node.t === "name") {
      let idx = byName.get(node.name.toLowerCase());
      if (idx === undefined && node.t === "name" && /^[A-Z]{1,3}$/.test(node.name)) {
        const li = letterIndex(node.name);
        if (li < columns.length) idx = li;
      }
      if (idx === undefined) {
        error = node.t === "col" ? `Column [${node.name}] does not exist` : `Unknown name '${node.name}' (write column names in square brackets [ ])`;
        return;
      }
      node.idx = idx;
      node.whole = inAgg && !node.at;
      node.t = "col";
      deps.add(idx);
      return;
    }
    if (node.t === "call") {
      const f = FUNCTIONS[node.name];
      if (!f) { error = `Unknown function ${node.name}`; return; }
      if (f.arr) {
        // lookup: the array arguments are whole columns ([Column], Table[Column], Table[[A]:[B]] or a Table name)
        node.args.forEach((a, i) => {
          const isArr = f.arr.includes(i);
          if (isArr && a.t === "name" && !byName.has(a.name.toLowerCase())) Object.assign(a, { t: "ext", table: a.name, whole: true });
          resolve(a, isArr);
        });
        node.constant = false;
        return;
      }
      // SUMIF/COUNTIF: criterion argument is evaluated per row
      node.args.forEach((a, i) => resolve(a, !!f.agg && !(node.name.endsWith("IF") && i === 1) && !(node.name === "RANK" && i !== 1)));
      node.constant = !!f.agg && node.args.every(isRowIndependent);
      return;
    }
    if (node.t === "bin") { resolve(node.a, inAgg); resolve(node.b, inAgg); return; }
    if (node.t === "un" || node.t === "pct") resolve(node.a, inAgg);
  }
  resolve(ast, false);
  if (error) return { error };
  return { ast, deps, exts };
}

function isRowIndependent(n) {
  if (!n) return true;
  if (n.t === "col") return n.whole;
  if (n.t === "ext") return true;
  if (n.t === "call") return !["RAND", "NOW", "TODAY"].includes(n.name) && n.args.every(isRowIndependent);
  if (n.t === "bin") return isRowIndependent(n.a) && isRowIndependent(n.b);
  if (n.t === "un" || n.t === "pct") return isRowIndependent(n.a);
  return true;
}

/** ctx: {row: array, column(idx) -> array of all values, kinds: [], memo: Map} */
export function evaluate(node, ctx) {
  switch (node.t) {
    case "num": case "str": case "bool": return node.v;
    case "empty": return null;
    case "ext": return ctx.ext ? ctx.ext(node) : E.REF(`Tables can not be used here (${node.table})`);
    case "col": {
      if (node.whole) return ctx.column(node.idx);
      let v = ctx.row[node.idx];
      if (v !== null && v !== undefined && typeof v === "string") {
        const k = ctx.kinds[node.idx];
        if (k === "date" || k === "datetime") v = parseDate(v) || v;
      }
      return v === undefined ? null : v;
    }
    case "un": {
      const v = toNum(evaluate(node.a, ctx));
      return isErr(v) ? v : node.op === "-" ? -v : v;
    }
    case "pct": { const v = toNum(evaluate(node.a, ctx)); return isErr(v) ? v : v / 100; }
    case "bin": {
      const a = evaluate(node.a, ctx), b = evaluate(node.b, ctx);
      if (isErr(a)) return a;
      if (isErr(b)) return b;
      if (Array.isArray(a) || Array.isArray(b)) return E.VALUE("A whole column is allowed only inside functions such as SUM");
      const op = node.op;
      if (op === "&") return toStr(a) + toStr(b);
      if (["=", "<>", "<", ">", "<=", ">="].includes(op)) {
        const r = cmp(a, b);
        return op === "=" ? r === 0 : op === "<>" ? r !== 0 : op === "<" ? r < 0 : op === ">" ? r > 0 : op === "<=" ? r <= 0 : r >= 0;
      }
      if ((op === "+" || op === "-") && a instanceof Date && !(b instanceof Date)) {
        const n = toNum(b); if (isErr(n)) return n;
        return new Date(a.getTime() + (op === "+" ? n : -n) * DAY);
      }
      if (op === "+" && b instanceof Date && !(a instanceof Date)) {
        const n = toNum(a); if (isErr(n)) return n;
        return new Date(b.getTime() + n * DAY);
      }
      const x = toNum(a), y = toNum(b);
      if (isErr(x)) return x;
      if (isErr(y)) return y;
      switch (op) {
        case "+": return x + y;
        case "-": return x - y;
        case "*": return x * y;
        case "/": return y === 0 ? E.DIV0() : x / y;
        case "^": return Math.pow(x, y);
      }
      return E.VALUE();
    }
    case "call": {
      if (node.constant && ctx.memo && ctx.memo.has(node)) return ctx.memo.get(node);
      const f = FUNCTIONS[node.name];
      let r;
      if (f && f.lazy) r = lazyFn(node, ctx);
      else r = callFn(node.name, node.args.map((a) => evaluate(a, ctx)), ctx);
      if (typeof r === "number" && !isFinite(r)) r = E.NUM();
      if (node.constant && ctx.memo) ctx.memo.set(node, r);
      return r;
    }
  }
  return E.VALUE();
}

function lazyFn(node, ctx) {
  const ev = (i) => (node.args[i] ? evaluate(node.args[i], ctx) : null);
  switch (node.name) {
    case "IF": {
      const c = toBool(ev(0));
      if (isErr(c)) return c;
      return c ? (node.args.length > 1 ? ev(1) : true) : (node.args.length > 2 ? ev(2) : false);
    }
    case "IFS": {
      for (let i = 0; i + 1 < node.args.length; i += 2) {
        const c = toBool(ev(i)); if (isErr(c)) return c; if (c) return ev(i + 1);
      }
      return E.NA("No condition is TRUE");
    }
    case "IFERROR": { const v = ev(0); return isErr(v) ? ev(1) : v; }
    case "IFNA": { const v = ev(0); return isErr(v) && v.code === "#N/A" ? ev(1) : v; }
    case "ISERROR": return isErr(ev(0));
  }
  return E.NAME();
}

/**
 * Compute all computed columns for all rows (mutates rows: computed values are written
 * at index base.length + k).  computed: [{name, formula}] in display order.
 * Returns array of per-column {error} (null if OK).
 */
/** values of another table for Table[Column] references; t = {names, rows} as loaded from the database */
function tableRef(t, node) {
  if (!t._cols) t._cols = new Map();
  const idxOf = (nm) => t.names.findIndex((n) => n.toLowerCase() === String(nm).toLowerCase());
  const colArr = (i) => {
    if (!t._cols.has(i)) t._cols.set(i, t.rows.map((r) => { const v = r[i]; return v === undefined ? null : typeof v === "string" && /^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$/.test(v) ? parseDate(v) || v : v; }));
    return t._cols.get(i);
  };
  if (node.whole || node.c1 === undefined) return new Range(t.names.map((_, i) => colArr(i)), t.names);
  const a = idxOf(node.c1);
  if (a < 0) return E.REF(`${node.table} has no column ${node.c1}`);
  if (node.c2 === undefined) return colArr(a);
  const b = idxOf(node.c2);
  if (b < 0) return E.REF(`${node.table} has no column ${node.c2}`);
  const [x, y] = a <= b ? [a, b] : [b, a];
  const idx = []; for (let i = x; i <= y; i++) idx.push(i);
  return new Range(idx.map(colArr), idx.map((i) => t.names[i]));
}

/** names of the other tables the formulas refer to (Table[Column], Table) */
export function formulaTables(baseCols, computed) {
  const all = [...baseCols.map((c) => ({ name: c.name })), ...computed.map((c) => ({ name: c.name }))];
  const out = new Set();
  for (const c of computed) { const r = compile(c.formula, all); if (r.exts) r.exts.forEach((t) => out.add(t)); }
  return out;
}

/**
 * tables(name) → {names, rows} of another table, {error} or null while it is still loading
 */
export function computeAll(baseCols, kinds, rows, computed, tables = null) {
  const all = [...baseCols.map((c) => ({ name: c.name })), ...computed.map((c) => ({ name: c.name }))];
  const nb = baseCols.length;
  const compiled = computed.map((c) => compile(c.formula, all));
  const status = compiled.map((c) => (c.error ? { error: c.error } : null));
  // topological order with cycle detection
  const order = [];
  const state = new Array(computed.length).fill(0);
  const visit = (k, path) => {
    if (state[k] === 2) return true;
    if (state[k] === 1) { status[k] = { error: "Circular reference: " + path.map((i) => computed[i].name).join(" → ") }; return false; }
    if (compiled[k].error) { state[k] = 2; return false; }
    state[k] = 1;
    let ok = true;
    for (const d of compiled[k].deps) if (d >= nb && d - nb !== k) ok = visit(d - nb, [...path, d - nb]) && ok;
      else if (d - nb === k) { status[k] = { error: "The formula refers to itself" }; ok = false; }
    state[k] = 2;
    if (ok && !status[k]) order.push(k); else if (!status[k]) status[k] = { error: "Depends on a column with an error" };
    return ok && !status[k];
  };
  computed.forEach((_, k) => visit(k, [k]));
  const colCache = new Map();
  const kindsAll = [...kinds, ...computed.map(() => "computed")];
  const ctx = {
    row: null, kinds: kindsAll, memo: new Map(),
    ext(node) {
      const t = tables ? tables(node.table) : undefined;
      if (t === undefined) return E.REF(`Tables can not be used here (${node.table})`);
      if (t === null) return E.NA(`Loading ${node.table}…`);
      if (t.error) return E.REF(t.error);
      return tableRef(t, node);
    },
    column(idx) {
      if (!colCache.has(idx)) {
        colCache.set(idx, rows.map((r) => {
          let v = r[idx];
          const k = kindsAll[idx];
          if (typeof v === "string" && (k === "date" || k === "datetime")) v = parseDate(v) || v;
          return v === undefined ? null : v;
        }));
      }
      return colCache.get(idx);
    },
  };
  for (const r of rows) r.length = nb + computed.length;
  for (const k of computed.keys()) if (!order.includes(k)) for (const r of rows) r[nb + k] = status[k] ? new FErr("#REF!", status[k].error) : null;
  for (const k of order) {
    const ast = compiled[k].ast;
    ctx.memo = new Map();
    for (const r of rows) {
      ctx.row = r;
      let v;
      try { v = evaluate(ast, ctx); } catch (e) { v = E.VALUE(e.message); }
      if (Array.isArray(v)) v = E.VALUE("The result is a whole column – use e.g. SUM()");
      r[nb + k] = v;
    }
    colCache.delete(nb + k);
  }
  return status;
}

/** Display text for a value (used by the grid for computed results). */
export function display(v, format) {
  if (v === null || v === undefined) return "";
  if (isErr(v)) return v.code;
  if (format && format !== "general") {
    const n = typeof v === "number" ? v : v instanceof Date ? null : toNum(v);
    switch (format) {
      case "num0": case "num2": if (typeof n === "number") return n.toLocaleString("en-US", { minimumFractionDigits: format === "num2" ? 2 : 0, maximumFractionDigits: format === "num2" ? 2 : 0 }); break;
      case "pct": if (typeof n === "number") return (n * 100).toLocaleString("en-US", { maximumFractionDigits: 2 }) + "%"; break;
      case "eur": if (typeof n === "number") return n.toLocaleString("en-US", { style: "currency", currency: "EUR" }); break;
      case "date": { const d = v instanceof Date ? v : typeof v === "number" ? serialToDate(v) : parseDate(String(v));
        if (d) return d.toISOString().slice(0, 10); break; }
      case "text": return toStr(v);
    }
  }
  if (v instanceof Date) return fmtDate(v);
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  if (typeof v === "number") return fmtNumber(v);
  return String(v);
}

export { isErr, toNum, toStr, cmp };
