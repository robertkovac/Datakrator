// Export of grid data: writers for SQL scripts, Excel (.xlsx), delimited and fixed-width text, XML, JSON,
// HTML and Markdown. Pure functions (no DOM) – unit tested in tests/js/exportfmt.test.mjs.
//
// Columns: [{name, kind, scale, type, pk, nullable}] – kind: number | text | date | datetime | time | bool | blob
// Values (raw mode): null, number, boolean, or a string (dates "yyyy-mm-dd", timestamps "yyyy-mm-dd hh:mm:ss[.f]",
// numbers too large for JavaScript as digit strings). In "display" mode the values are the texts shown in the
// grid (null stays null) and the writers write them as they are.

export const FORMATS = [
  { id: "sql", label: "SQL script", ext: "sql", hint: "INSERT, UPDATE, INSERT OR UPDATE" },
  { id: "xlsx", label: "Excel workbook", ext: "xlsx", hint: ".xlsx – real numbers and dates" },
  { id: "csv", label: "Delimited text", ext: "csv", hint: "CSV – ; , tab or any delimiter" },
  { id: "fixed", label: "Fixed-width text", ext: "txt", hint: "columns aligned with spaces" },
  { id: "xml", label: "XML", ext: "xml", hint: "one element per row" },
  { id: "json", label: "JSON", ext: "json", hint: "objects, rows or JSON Lines" },
  { id: "html", label: "HTML table", ext: "html", hint: "a web page with the table" },
  { id: "md", label: "Markdown table", ext: "md", hint: "for docs, wikis, Git…" },
];

export const DEFAULTS = {
  sql: { stmt: "insert", dialect: "", table: "", schema: "", quote: "auto", batch: 1, commit: 0, create: false, keys: null },
  xlsx: { header: true, sheet: "", freeze: true, filter: true, target: "file", book: "", replace: false },
  csv: { values: "raw", delim: ";", delimCustom: "", quote: '"', quoteAll: false, header: true, dec: ",", nullText: "", eol: "crlf", enc: "utf8bom" },
  fixed: { values: "raw", header: true, underline: true, sep: " ", dec: ",", nullText: "", eol: "crlf", enc: "utf8bom", widths: {} },
  xml: { values: "raw", root: "", row: "row", mode: "elements", nulls: "omit", indent: true },
  json: { shape: "objects", pretty: true },
  html: { values: "display", title: "" },
  md: { values: "display" },
};

export const SQL_DIALECTS = [
  ["sqlite", "SQLite"], ["postgres", "PostgreSQL"], ["mysql", "MySQL / MariaDB"], ["firebird", "Firebird"],
  ["mssql", "MS SQL Server"], ["oracle", "Oracle"], ["generic", "Standard SQL"],
];
/** dialects without a multi-row VALUES list */
export const NO_MULTI_ROW = new Set(["firebird", "oracle"]);

const NUM_RE = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;
/** number as text without binary noise (0.1 + 0.2 → 0.3), like Excel shows it: 15 significant digits */
export const numText = (v) => (Number.isInteger(v) ? String(v) : String(parseFloat(v.toPrecision(15))));
const truthy = (v) => v === true || v === 1 || v === "1" || (typeof v === "string" && /^(true|t|y|yes)$/i.test(v));

// ------------------------------------------------------------------ SQL
const RESERVED = new Set(("ADD ALL ALTER AND ANY AS ASC BETWEEN BY CASE CAST CHECK COLUMN COMMENT CONSTRAINT COUNT CREATE CROSS " +
  "CURRENT DATE DAY DEFAULT DELETE DESC DISTINCT DROP ELSE END EXISTS FOR FOREIGN FROM FULL GRANT GROUP HAVING HOUR IN INDEX " +
  "INNER INSERT INTO IS JOIN KEY LEFT LEVEL LIKE LIMIT MATCH MAX MERGE MIN MINUTE MONTH NOT NULL NUMBER OF OFFSET ON OR ORDER " +
  "OUTER PASSWORD POSITION PRIMARY REFERENCES RIGHT ROW ROWS SECOND SELECT SET SIZE SUM TABLE THEN TIME TIMESTAMP TO TYPE " +
  "UNION UNIQUE UPDATE USER USING VALUE VALUES VIEW WHEN WHERE WITH YEAR").split(" "));

/** identifier for the dialect; mode: auto (when needed, incl. case), always, never (only for unusual characters) */
export function quoteIdent(name, dialect, mode = "auto") {
  const s = String(name);
  let need = mode === "always" || !/^[A-Za-z_][A-Za-z0-9_$]*$/.test(s);
  if (!need && mode === "auto") {
    if (RESERVED.has(s.toUpperCase())) need = true;
    else if ((dialect === "firebird" || dialect === "oracle") && s !== s.toUpperCase()) need = true;
    else if (dialect === "postgres" && s !== s.toLowerCase()) need = true;
  }
  if (!need) return s;
  if (dialect === "mysql") return "`" + s.replace(/`/g, "``") + "`";
  if (dialect === "mssql") return "[" + s.replace(/]/g, "]]") + "]";
  return '"' + s.replace(/"/g, '""') + '"';
}

function sqlString(s, d) {
  let t = String(s).replace(/'/g, "''");
  if (d === "mysql") t = t.replace(/\\/g, "\\\\");
  return (d === "mssql" && /[^\x00-\x7f]/.test(t) ? "N'" : "'") + t + "'";
}

/** SQL literal of a value of the column for the dialect */
export function sqlLiteral(v, col, d = "generic") {
  if (v === null || v === undefined) return "NULL";
  const k = col.kind;
  if (k === "blob") return "NULL";
  if (typeof v === "boolean" || k === "bool") {
    const b = typeof v === "boolean" ? v : truthy(v);
    return ["postgres", "firebird", "generic", "mysql"].includes(d) ? (b ? "TRUE" : "FALSE") : (b ? "1" : "0");
  }
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "NULL";
  const s = String(v);
  if (k === "number" && NUM_RE.test(s.trim())) return s.trim();
  if (k === "date" && /^\d{4}-\d\d-\d\d$/.test(s)) return d === "oracle" || d === "generic" ? `DATE '${s}'` : `'${s}'`;
  if (k === "datetime" && /^\d{4}-\d\d-\d\d[ T]\d\d:\d\d/.test(s)) {
    const t = s.replace("T", " ");
    return d === "oracle" || d === "generic" ? `TIMESTAMP '${t}'` : `'${t}'`;
  }
  return sqlString(s, d);
}

/** column type for CREATE TABLE in the target dialect */
export function sqlType(col, d, maxLen = 0) {
  if (col.type && col.sameDialect) return col.type;
  const T = (map, dflt) => map[d] ?? dflt;
  switch (col.kind) {
    case "number":
      if (col.scale === 0) return T({ oracle: "NUMBER(18)", mssql: "BIGINT", mysql: "BIGINT", firebird: "BIGINT", postgres: "BIGINT" }, "INTEGER");
      if (col.scale > 0) return T({ oracle: `NUMBER(18,${col.scale})`, sqlite: "NUMERIC" }, `NUMERIC(18,${col.scale})`);
      return T({ sqlite: "REAL", mysql: "DOUBLE", mssql: "FLOAT", oracle: "NUMBER" }, "DOUBLE PRECISION");
    case "date": return "DATE";
    case "datetime": return T({ mssql: "DATETIME2", mysql: "DATETIME", oracle: "TIMESTAMP", sqlite: "TIMESTAMP" }, "TIMESTAMP");
    case "time": return T({ oracle: "VARCHAR2(16)" }, "TIME");
    case "bool": return T({ mssql: "BIT", oracle: "NUMBER(1)", sqlite: "BOOLEAN" }, "BOOLEAN");
    case "blob": return T({ sqlite: "BLOB", postgres: "BYTEA", mssql: "VARBINARY(MAX)", mysql: "LONGBLOB" }, "BLOB");
    default: {
      if (d === "sqlite") return "TEXT";
      const n = Math.max(1, maxLen);
      if (n > 4000) return T({ postgres: "TEXT", mysql: "LONGTEXT", mssql: "NVARCHAR(MAX)", oracle: "CLOB", firebird: "BLOB SUB_TYPE TEXT" }, "CLOB");
      const len = n <= 10 ? 10 : n <= 50 ? 50 : n <= 100 ? 100 : n <= 255 ? 255 : n <= 1000 ? 1000 : 4000;
      return T({ mssql: `NVARCHAR(${len})`, oracle: `VARCHAR2(${len} CHAR)` }, `VARCHAR(${len})`);
    }
  }
}

/** problems of the SQL options (empty = OK) */
export function sqlProblems(cols, o) {
  const keys = new Set(o.keys || []);
  if (!String(o.table || "").trim()) return "Enter the name of the target table.";
  if (o.stmt === "update" || o.stmt === "upsert") {
    if (!cols.some((c) => keys.has(c.name))) return "Mark at least one exported column as a key (column Key) – it identifies the rows.";
    if (o.stmt === "update" && !cols.some((c) => !keys.has(c.name))) return "UPDATE needs at least one exported column that is not a key.";
  }
  return "";
}

export function sqlWriter(cols, o, info = {}) {
  const d = o.dialect || "generic";
  const q = (n) => quoteIdent(n, d, o.quote);
  const tbl = (o.schema ? q(o.schema) + "." : "") + q(o.table || "exported_data");
  const keys = new Set(o.keys || []);
  const keyCols = cols.filter((c) => keys.has(c.name));
  const valCols = cols.filter((c) => !keys.has(c.name));
  const colList = cols.map((c) => q(c.name)).join(", ");
  const batch = o.stmt === "insert" && !NO_MULTI_ROW.has(d) ? Math.max(1, Math.min(1000, +o.batch || 1)) : 1;
  const commitEvery = Math.max(0, +o.commit || 0);
  let pending = [];
  let n = 0;
  // dialects with autocommit need an explicit start of the transaction (SQLite even refuses a COMMIT without one)
  const begin = { sqlite: "BEGIN TRANSACTION;", postgres: "BEGIN;", mysql: "START TRANSACTION;", mssql: "BEGIN TRANSACTION;" }[d] || "";
  const commitSql = d === "mssql" ? "COMMIT TRANSACTION;" : "COMMIT;";
  const lits = (vals) => vals.map((v, i) => sqlLiteral(v, cols[i], d));
  const cond = (vals, alias = "") => keyCols.map((c) => {
    const v = vals[cols.indexOf(c)];
    return v === null || v === undefined ? `${alias}${q(c.name)} IS NULL` : `${alias}${q(c.name)} = ${sqlLiteral(v, c, d)}`;
  }).join(" AND ");

  function upsert(vals) {
    const L = lits(vals);
    const keyList = keyCols.map((c) => q(c.name)).join(", ");
    switch (d) {
      case "sqlite": case "postgres":
        return `INSERT INTO ${tbl} (${colList}) VALUES (${L.join(", ")})\n  ON CONFLICT (${keyList}) DO ` +
          (valCols.length ? `UPDATE SET ${valCols.map((c) => `${q(c.name)} = excluded.${q(c.name)}`).join(", ")};` : "NOTHING;");
      case "mysql":
        return `INSERT INTO ${tbl} (${colList}) VALUES (${L.join(", ")})\n  ON DUPLICATE KEY UPDATE ` +
          (valCols.length ? valCols : keyCols.slice(0, 1)).map((c) => `${q(c.name)} = VALUES(${q(c.name)})`).join(", ") + ";";
      case "firebird":
        return `UPDATE OR INSERT INTO ${tbl} (${colList}) VALUES (${L.join(", ")})\n  MATCHING (${keyList});`;
      default: {
        const src = cols.map((c, i) => `${L[i]} AS ${q(c.name)}`).join(", ");
        const as = d === "oracle" ? "" : "AS ";
        const on = keyCols.map((c) => `t.${q(c.name)} = s.${q(c.name)}`).join(" AND ");
        return `MERGE INTO ${tbl} ${as}t\nUSING (SELECT ${src}${d === "oracle" ? " FROM dual" : ""}) ${as}s\n  ON (${on})\n` +
          (valCols.length ? `  WHEN MATCHED THEN UPDATE SET ${valCols.map((c) => `${q(c.name)} = s.${q(c.name)}`).join(", ")}\n` : "") +
          `  WHEN NOT MATCHED THEN INSERT (${colList}) VALUES (${cols.map((c) => "s." + q(c.name)).join(", ")});`;
      }
    }
  }

  function flush() {
    if (!pending.length) return "";
    const s = pending.length === 1
      ? `INSERT INTO ${tbl} (${colList}) VALUES (${pending[0]});\n`
      : `INSERT INTO ${tbl} (${colList}) VALUES\n${pending.map((p) => `  (${p})`).join(",\n")};\n`;
    pending = [];
    return s;
  }

  return {
    head(rowsForCreate) {
      const lines = [`-- ${info.title ? info.title + " – " : ""}exported by Datakrator ${info.when || ""}`.trimEnd()];
      lines.push(`-- ${info.rows ?? "?"} rows · ${cols.length} columns · ${SQL_DIALECTS.find((x) => x[0] === d)?.[1] || d}`);
      if (cols.some((c) => c.kind === "blob")) lines.push("-- binary (BLOB) columns are written as NULL");
      lines.push("");
      if (o.create && o.stmt === "insert") {
        const maxLen = cols.map(() => 0);
        const R = rowsForCreate || [];
        for (let j = 0; j < R.length; j++) R.at(j).forEach((v, i) => { if (typeof v === "string" && v.length > maxLen[i]) maxLen[i] = v.length; });
        const pk = cols.filter((c) => c.pk);
        const defs = cols.map((c, i) => `  ${q(c.name)} ${sqlType(c, d, maxLen[i])}${c.nullable === false || c.pk ? " NOT NULL" : ""}`);
        if (pk.length) defs.push(`  PRIMARY KEY (${pk.map((c) => q(c.name)).join(", ")})`);
        lines.push(`CREATE TABLE ${tbl} (\n${defs.join(",\n")}\n);`, "");
      }
      if (commitEvery && begin) lines.push(begin);
      return lines.join("\n") + "\n";
    },
    row(vals) {
      n++;
      let out = "";
      if (o.stmt === "update") out = `UPDATE ${tbl} SET ${valCols.map((c) => `${q(c.name)} = ${sqlLiteral(vals[cols.indexOf(c)], c, d)}`).join(", ")} WHERE ${cond(vals)};\n`;
      else if (o.stmt === "upsert") out = upsert(vals) + "\n";
      else {
        pending.push(lits(vals).join(", "));
        if (pending.length >= batch) out = flush();
      }
      if (commitEvery && n % commitEvery === 0) out += flush() + commitSql + "\n" + (begin ? begin + "\n" : "");
      return out;
    },
    foot() {
      let out = flush();
      if (commitEvery && (begin || n % commitEvery !== 0)) out += commitSql + "\n";
      return out;
    },
  };
}

// ------------------------------------------------------------------ text helpers
/** raw value as text (delimited / fixed width / markdown) */
export function plainText(v, col, o = {}) {
  if (v === null || v === undefined) return o.nullText ?? "";
  if (o.values === "display") return String(v);
  if (typeof v === "boolean") return v ? "true" : "false";
  if (col.kind === "bool") return truthy(v) ? "true" : "false";
  if (typeof v === "number") return o.dec === "," ? numText(v).replace(".", ",") : numText(v);
  if (col.kind === "number" && o.dec === "," && NUM_RE.test(String(v))) return String(v).replace(".", ",");
  return String(v);
}

const eolOf = (o) => (o.eol === "lf" ? "\n" : "\r\n");

export function csvWriter(cols, o) {
  const delim = o.delim === "custom" ? (o.delimCustom || ";") : o.delim === "tab" ? "\t" : (o.delim || ";");
  const qc = o.quote || "";
  const eol = eolOf(o);
  const quote = (s, isText) => {
    if (!qc) return s.replace(/\r?\n|\r/g, " ");
    if ((o.quoteAll && isText) || s.includes(delim) || s.includes(qc) || /[\r\n]/.test(s) || /^\s|\s$/.test(s)) return qc + s.split(qc).join(qc + qc) + qc;
    return s;
  };
  const isText = (c) => c.kind !== "number" && c.kind !== "bool";
  return {
    head: () => (o.header ? cols.map((c) => quote(c.name, true)).join(delim) + eol : ""),
    row: (vals) => vals.map((v, i) => (v === null || v === undefined ? (o.nullText ?? "") : quote(plainText(v, cols[i], o), isText(cols[i])))).join(delim) + eol,
    foot: () => "",
  };
}

/** widths of the fixed-width columns: the set width or the longest text (header included) */
export function fixedWidths(cols, rows, o) {
  return cols.map((c, i) => {
    const set = +(o.widths || {})[c.name];
    if (set > 0) return set;
    let w = o.header ? String(c.name).length : 1;
    for (let j = 0; j < rows.length; j++) { const t = plainText(rows.at(j)[i], c, o).replace(/[\r\n\t]+/g, " "); if (t.length > w) w = t.length; }
    return Math.min(w, 1000);
  });
}

export function fixedWriter(cols, o, widths) {
  const sep = o.sep ?? " ";
  const eol = eolOf(o);
  const right = (c) => c.kind === "number";
  const cell = (t, i) => {
    t = String(t).replace(/[\r\n\t]+/g, " ");
    const w = widths[i];
    if (t.length > w) t = t.slice(0, w);
    return right(cols[i]) ? t.padStart(w) : t.padEnd(w);
  };
  const line = (cells) => cells.join(sep).replace(/\s+$/, "") + eol;
  return {
    head: () => {
      if (!o.header) return "";
      let s = line(cols.map((c, i) => cell(c.name, i)));
      if (o.underline) s += line(widths.map((w) => "-".repeat(w)));
      return s;
    },
    row: (vals) => line(vals.map((v, i) => cell(plainText(v, cols[i], o), i))),
    foot: () => "",
  };
}

// ------------------------------------------------------------------ XML / JSON / HTML / Markdown
// characters not allowed in XML 1.0
// eslint-disable-next-line no-control-regex
const XML_BAD = /[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]/g;
export const xmlEsc = (s) => String(s).replace(XML_BAD, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** a valid XML element / attribute name made from a column name */
export function xmlName(s) {
  let n = String(s).trim().replace(/[^\p{L}\p{N}_.\-]/gu, "_");
  if (!n || !/^[\p{L}_]/u.test(n) || /^xml/i.test(n)) n = "_" + n;
  return n;
}

const isoValue = (v, col) => {
  if (typeof v === "boolean") return v ? "true" : "false";
  if (col.kind === "bool" && typeof v !== "string") return truthy(v) ? "true" : "false";
  if (col.kind === "datetime" && typeof v === "string") return v.replace(" ", "T");
  if (typeof v === "number") return numText(v);
  return String(v);
};

export function xmlWriter(cols, o, info = {}) {
  const root = xmlName(o.root || info.table || "data");
  const rowEl = xmlName(o.row || "row");
  const names = cols.map((c) => xmlName(c.name));
  const nl = o.indent ? "\n" : "";
  const i1 = o.indent ? "  " : "", i2 = o.indent ? "    " : "";
  const val = (v, i) => xmlEsc(o.values === "display" ? String(v) : isoValue(v, cols[i]));
  const nil = o.nulls === "nil" && o.mode !== "attributes";
  return {
    head: () => `<?xml version="1.0" encoding="UTF-8"?>${nl}<${root}${nil ? ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"' : ""}` +
      `${info.table ? ` source="${xmlEsc(info.table)}"` : ""}${info.when ? ` exported="${xmlEsc(info.when)}"` : ""}>${nl}`,
    row(vals) {
      if (o.mode === "attributes") {
        return `${i1}<${rowEl}${vals.map((v, i) => (v === null || v === undefined ? "" : ` ${names[i]}="${val(v, i)}"`)).join("")}/>${nl}`;
      }
      const parts = vals.map((v, i) => {
        if (v === null || v === undefined) {
          if (o.nulls === "empty") return `${i2}<${names[i]}/>${nl}`;
          if (nil) return `${i2}<${names[i]} xsi:nil="true"/>${nl}`;
          return "";
        }
        return `${i2}<${names[i]}>${val(v, i)}</${names[i]}>${nl}`;
      });
      return `${i1}<${rowEl}>${nl}${parts.join("")}${i1}</${rowEl}>${nl}`;
    },
    foot: () => `</${root}>${nl}`,
  };
}

const jsonVal = (v, col) => {
  if (v === null || v === undefined) return "null";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "null";
  if (col.kind === "bool") return truthy(v) ? "true" : "false";
  if (col.kind === "number" && /^-?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?$/.test(v)) return v;   // exact big numbers
  return JSON.stringify(isoValue(v, col));
};

export function jsonWriter(cols, o) {
  const keys = cols.map((c) => JSON.stringify(c.name));
  const pretty = !!o.pretty;
  let n = 0;
  const obj = (vals) => {
    const parts = vals.map((v, i) => `${keys[i]}:${pretty ? " " : ""}${jsonVal(v, cols[i])}`);
    return pretty && o.shape !== "lines" ? `{\n    ${parts.join(",\n    ")}\n  }` : `{${parts.join(pretty ? ", " : ",")}}`;
  };
  if (o.shape === "lines") return { head: () => "", row: (vals) => obj(vals) + "\n", foot: () => "" };
  if (o.shape === "arrays") {
    return {
      head: () => `{${pretty ? "\n  " : ""}"columns":${pretty ? " " : ""}[${keys.join(pretty ? ", " : ",")}],${pretty ? "\n  " : ""}"rows":${pretty ? " " : ""}[`,
      row: (vals) => `${n++ ? "," : ""}${pretty ? "\n    " : ""}[${vals.map((v, i) => jsonVal(v, cols[i])).join(pretty ? ", " : ",")}]`,
      foot: () => `${pretty && n ? "\n  " : ""}]${pretty ? "\n" : ""}}\n`,
    };
  }
  return {
    head: () => "[",
    row: (vals) => `${n++ ? "," : ""}${pretty ? "\n  " : ""}${obj(vals)}`,
    foot: () => `${pretty && n ? "\n" : ""}]\n`,
  };
}

const htmlEsc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function htmlWriter(cols, o, info = {}) {
  const title = o.title || info.title || "Data";
  const num = (c) => c.kind === "number";
  return {
    head: () => `<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<title>${htmlEsc(title)}</title>\n<style>\n` +
      "body { font: 13px system-ui, sans-serif; margin: 20px; }\ntable { border-collapse: collapse; }\n" +
      "th, td { border: 1px solid #ccc; padding: 3px 8px; vertical-align: top; }\nth { background: #f0f2f5; text-align: left; }\n" +
      "td.n { text-align: right; } td.null { color: #aaa; }\ntr:nth-child(even) td { background: #fafbfc; }\n</style>\n</head>\n<body>\n" +
      `<h3>${htmlEsc(title)}</h3>\n<table>\n<thead><tr>${cols.map((c) => `<th>${htmlEsc(c.name)}</th>`).join("")}</tr></thead>\n<tbody>\n`,
    row: (vals) => `<tr>${vals.map((v, i) => (v === null || v === undefined ? '<td class="null"></td>'
      : `<td${num(cols[i]) ? ' class="n"' : ""}>${htmlEsc(plainText(v, cols[i], o)).replace(/\r?\n/g, "<br>")}</td>`)).join("")}</tr>\n`,
    foot: () => "</tbody>\n</table>\n</body>\n</html>\n",
  };
}

export function mdWriter(cols, o) {
  const cell = (s) => String(s).replace(/\|/g, "\\|").replace(/\r?\n|\r/g, "<br>");
  return {
    head: () => `| ${cols.map((c) => cell(c.name)).join(" | ")} |\n|${cols.map((c) => (c.kind === "number" ? " ---: " : " --- ")).join("|")}|\n`,
    row: (vals) => `| ${vals.map((v, i) => cell(plainText(v, cols[i], o))).join(" | ")} |\n`,
    foot: () => "",
  };
}

/** writer for a text format; rows are needed in advance only by fixed width (widths) and SQL CREATE TABLE (lengths) */
export function textWriter(format, cols, o, info, rows) {
  switch (format) {
    case "sql": return sqlWriter(cols, o, info);
    case "csv": return csvWriter(cols, o);
    case "fixed": return fixedWriter(cols, o, fixedWidths(cols, rows || [], o));
    case "xml": return xmlWriter(cols, o, info);
    case "json": return jsonWriter(cols, o);
    case "html": return htmlWriter(cols, o, info);
    case "md": return mdWriter(cols, o);
    default: throw new Error("Unknown format " + format);
  }
}

/** whole text output at once (small data, preview, tests) */
export function exportText(format, cols, rows, o, info = {}) {
  const w = textWriter(format, cols, o, info, rows);
  const parts = [w.head(rows)];
  for (const r of rows) parts.push(w.row(r));
  parts.push(w.foot());
  return parts.join("");
}

// ------------------------------------------------------------------ encodings
const CP1250_HIGH = "€\u0081‚\u0083„…†‡\u0088‰Š‹ŚŤŽŹ\u0090‘’“”•–—\u0098™š›śťžź\u00a0ˇ˘Ł¤Ą¦§¨©Ş«¬\u00ad®Ż°±˛ł´µ¶·¸ąş»Ľ˝ľżŔÁÂĂÄĹĆÇČÉĘËĚÍÎĎĐŃŇÓÔŐÖ×ŘŮÚŰÜÝŢßŕáâăäĺćçčéęëěíîďđńňóôőö÷řůúűüýţ˙";
let CP1250 = null;
/** text → bytes in Windows-1250 (characters it does not have become "?") */
export function encodeCp1250(s) {
  if (!CP1250) { CP1250 = new Map(); [...CP1250_HIGH].forEach((ch, i) => CP1250.set(ch.codePointAt(0), 128 + i)); }
  const out = new Uint8Array(s.length);
  let n = 0;
  for (const ch of s) {
    const c = ch.codePointAt(0);
    out[n++] = c < 128 ? c : (CP1250.get(c) ?? 63);
  }
  return out.subarray(0, n);
}

/** parts of text → Blob in the encoding: utf8, utf8bom, cp1250 */
export function encodeParts(parts, enc, mime = "text/plain") {
  if (enc === "cp1250") return new Blob(parts.map((p) => encodeCp1250(p)), { type: mime + ";charset=windows-1250" });
  return new Blob(enc === "utf8bom" ? ["\ufeff", ...parts] : parts, { type: mime + ";charset=utf-8" });
}

// ------------------------------------------------------------------ ZIP (for .xlsx)
let CRC_T = null;
export function crc32(bytes, crc = 0) {
  if (!CRC_T) {
    CRC_T = new Uint32Array(256);
    for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; CRC_T[n] = c >>> 0; }
  }
  crc = ~crc >>> 0;
  for (let i = 0; i < bytes.length; i++) crc = CRC_T[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return ~crc >>> 0;
}

async function compress(chunks) {
  const enc = new TextEncoder();
  let crc = 0, size = 0;
  if (typeof CompressionStream === "undefined") {
    const bufs = [];
    for await (const s of chunks) { const b = enc.encode(s); crc = crc32(b, crc); size += b.length; bufs.push(b); }
    const data = new Uint8Array(size);
    let p = 0;
    for (const b of bufs) { data.set(b, p); p += b.length; }
    return { method: 0, crc, size, data };
  }
  const cs = new CompressionStream("deflate-raw");
  const w = cs.writable.getWriter();
  const out = new Response(cs.readable).arrayBuffer();
  for await (const s of chunks) {
    const b = enc.encode(s);
    crc = crc32(b, crc);
    size += b.length;
    await w.write(b);
  }
  await w.close();
  return { method: 8, crc, size, data: new Uint8Array(await out) };
}

/** files: [{name, chunks: iterable / async iterable of strings}] → Blob of a ZIP archive */
export async function zipFiles(files, mime = "application/zip") {
  const enc = new TextEncoder();
  const parts = [], central = [];
  let offset = 0;
  const now = new Date();
  const dtime = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
  const ddate = ((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate();
  for (const f of files) {
    const name = enc.encode(f.name);
    const z = await compress(f.chunks);
    const lh = new DataView(new ArrayBuffer(30));
    lh.setUint32(0, 0x04034b50, true); lh.setUint16(4, 20, true); lh.setUint16(6, 0x0800, true); lh.setUint16(8, z.method, true);
    lh.setUint16(10, dtime, true); lh.setUint16(12, ddate, true); lh.setUint32(14, z.crc, true);
    lh.setUint32(18, z.data.length, true); lh.setUint32(22, z.size, true); lh.setUint16(26, name.length, true); lh.setUint16(28, 0, true);
    parts.push(lh.buffer, name, z.data);
    const ch = new DataView(new ArrayBuffer(46));
    ch.setUint32(0, 0x02014b50, true); ch.setUint16(4, 20, true); ch.setUint16(6, 20, true); ch.setUint16(8, 0x0800, true);
    ch.setUint16(10, z.method, true); ch.setUint16(12, dtime, true); ch.setUint16(14, ddate, true); ch.setUint32(16, z.crc, true);
    ch.setUint32(20, z.data.length, true); ch.setUint32(24, z.size, true); ch.setUint16(28, name.length, true);
    ch.setUint32(42, offset, true);
    central.push(ch.buffer, name);
    offset += 30 + name.length + z.data.length;
  }
  const cdSize = central.reduce((a, b) => a + b.byteLength, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, cdSize, true); end.setUint32(16, offset, true);
  return new Blob([...parts, ...central, end.buffer], { type: mime });
}

// ------------------------------------------------------------------ Excel
export const XLSX_MAX_ROWS = 1048576;

/** display pattern (yyyy mm dd hh nn ss fff) → Excel number format */
export function excelDateFormat(p) {
  return String(p || "yyyy-mm-dd").replace(/nn/g, "mm").replace(/fff/g, "000").replace(/\./g, "\\.").replace(/\//g, "\\/");
}

/** "yyyy-mm-dd[ hh:mm[:ss[.f]]]" or "hh:mm[:ss]" → Excel serial number (null when it cannot be one) */
export function excelSerial(s, kind) {
  if (kind === "time") {
    const m = String(s).match(/^(\d{1,2}):(\d{2})(?::(\d{2})(\.\d+)?)?$/);
    return m ? ((+m[1]) * 3600 + (+m[2]) * 60 + (+(m[3] || 0)) + (+(m[4] || 0))) / 86400 : null;
  }
  const m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(\.\d+)?)?)?/);
  if (!m || +m[1] < 1900) return null;
  const day = Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000 + 25569;
  const t = m[4] ? ((+m[4]) * 3600 + (+m[5]) * 60 + (+(m[6] || 0)) + (+(m[7] || 0))) / 86400 : 0;
  return day + t;
}

const colRef = (i) => { let s = ""; i++; while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; };
export const sheetName = (s) => (String(s || "Data").replace(/[[\]:*?/\\]/g, "_").replace(/^'+|'+$/g, "").slice(0, 31) || "Data");

/**
 * Excel workbook. rows: array of value arrays (raw mode). ds: display settings (date formats).
 * progress(done, total) is called now and then; the work yields to the browser between parts.
 */
export async function buildXlsx(cols, rows, o, ds = {}, progress = null) {
  if (rows.length + (o.header ? 1 : 0) > XLSX_MAX_ROWS) throw new Error(`Excel allows at most ${XLSX_MAX_ROWS.toLocaleString("en-US")} rows in a sheet.`);
  // styles: 0 normal, 1 header, 2 date, 3 timestamp, 4 time, 5 whole number, 6+ decimal places by scale
  const scales = [...new Set(cols.filter((c) => c.kind === "number" && c.scale > 0).map((c) => Math.min(c.scale, 10)))];
  const numFmts = [[164, excelDateFormat(ds.dateFmt)], [165, excelDateFormat(ds.tsFmt || "yyyy-mm-dd hh:nn:ss")], [166, "hh:mm:ss"],
    ...scales.map((s, i) => [167 + i, "#,##0." + "0".repeat(s)])];
  const styleOf = cols.map((c) => {
    if (c.kind === "date") return 2;
    if (c.kind === "datetime") return 3;
    if (c.kind === "time") return 4;
    if (c.kind === "number") return c.scale === 0 ? 5 : c.scale > 0 ? 6 + scales.indexOf(Math.min(c.scale, 10)) : 0;
    return 0;
  });
  const xf = (fmt, extra = "") => `<xf numFmtId="${fmt}" fontId="0" fillId="0" borderId="0" xfId="0"${fmt ? ' applyNumberFormat="1"' : ""}${extra}/>`;
  const styles = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="${numFmts.length}">${numFmts.map(([id, f]) => `<numFmt numFmtId="${id}" formatCode="${xmlEsc(f)}"/>`).join("")}</numFmts>
<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE9EDF3"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left/><right/><top/><bottom style="thin"><color rgb="FFB0B8C4"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="${6 + scales.length}">${xf(0)}<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>${xf(164)}${xf(165)}${xf(166)}${xf(3)}${scales.map((_, i) => xf(167 + i)).join("")}</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>`;
  // column widths from the header and the first rows
  const widths = cols.map((c, i) => {
    let w = String(c.name).length + 3;
    if (c.kind === "date") w = Math.max(w, 11);
    if (c.kind === "datetime") w = Math.max(w, 19);
    for (let r = 0; r < Math.min(rows.length, 300); r++) { const v = rows.at(r)[i]; if (v !== null && v !== undefined) w = Math.max(w, String(v).length + 2); }
    return Math.min(60, Math.max(6, w));
  });
  const refs = cols.map((_, i) => colRef(i));
  const last = (o.header ? 1 : 0) + rows.length;
  const name = sheetName(o.sheet);
  function cell(v, i, r) {
    const ref = refs[i] + r;
    if (v === null || v === undefined) return "";
    const c = cols[i];
    if (typeof v === "boolean" || (c.kind === "bool" && typeof v !== "string")) return `<c r="${ref}" t="b"><v>${truthy(v) ? 1 : 0}</v></c>`;
    if (typeof v === "number") return Number.isFinite(v) ? `<c r="${ref}"${styleOf[i] ? ` s="${styleOf[i]}"` : ""}><v>${v}</v></c>` : "";
    if (c.kind === "date" || c.kind === "datetime" || c.kind === "time") {
      const n = excelSerial(v, c.kind);
      if (n !== null) return `<c r="${ref}" s="${styleOf[i]}"><v>${+n.toFixed(10)}</v></c>`;
    }
    if (c.kind === "number" && NUM_RE.test(v) && String(v).replace(/\D/g, "").length <= 15) return `<c r="${ref}"${styleOf[i] ? ` s="${styleOf[i]}"` : ""}><v>${+v}</v></c>`;
    if (c.kind === "bool") return `<c r="${ref}" t="b"><v>${truthy(v) ? 1 : 0}</v></c>`;
    const s = String(v).slice(0, 32767);
    return `<c r="${ref}" t="inlineStr"><is><t xml:space="preserve">${xmlEsc(s)}</t></is></c>`;
  }
  async function* sheet() {
    yield `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">`;
    yield `<dimension ref="A1:${refs[refs.length - 1] || "A"}${Math.max(1, last)}"/>`;
    yield `<sheetViews><sheetView workbookViewId="0">${o.header && o.freeze ? '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/>' : ""}</sheetView></sheetViews>`;
    yield `<sheetFormatPr defaultRowHeight="15"/>`;
    if (cols.length) yield `<cols>${widths.map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join("")}</cols>`;
    yield "<sheetData>";
    let r = 1;
    if (o.header) { yield `<row r="1">${cols.map((c, i) => `<c r="${refs[i]}1" s="1" t="inlineStr"><is><t xml:space="preserve">${xmlEsc(c.name)}</t></is></c>`).join("")}</row>`; r = 2; }
    const CH = 2000;
    for (let k = 0; k < rows.length; k += CH) {
      const part = [];
      for (let j = k; j < Math.min(rows.length, k + CH); j++, r++) part.push(`<row r="${r}">${rows.at(j).map((v, i) => cell(v, i, r)).join("")}</row>`);
      yield part.join("");
      if (progress) { progress(Math.min(rows.length, k + CH), rows.length); await new Promise((res) => setTimeout(res, 0)); }
    }
    yield "</sheetData>";
    if (o.header && o.filter && cols.length) yield `<autoFilter ref="A1:${refs[refs.length - 1]}${Math.max(1, last)}"/>`;
    yield `<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/></worksheet>`;
  }
  const filterName = o.header && o.filter && cols.length
    ? `<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'${name.replace(/'/g, "''")}'!$A$1:$${refs[refs.length - 1]}$${Math.max(1, last)}</definedName></definedNames>` : "";
  const files = [
    { name: "[Content_Types].xml", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>`] },
    { name: "_rels/.rels", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>`] },
    { name: "docProps/core.xml", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>${xmlEsc(name)}</dc:title><dc:creator>Datakrator</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">${new Date().toISOString().slice(0, 19)}Z</dcterms:created></cp:coreProperties>`] },
    { name: "docProps/app.xml", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>Datakrator</Application></Properties>`] },
    { name: "xl/workbook.xml", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><bookViews><workbookView/></bookViews><sheets><sheet name="${xmlEsc(name)}" sheetId="1" r:id="rId1"/></sheets>${filterName}</workbook>`] },
    { name: "xl/_rels/workbook.xml.rels", chunks: [`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`] },
    { name: "xl/styles.xml", chunks: [styles] },
    { name: "xl/worksheets/sheet1.xml", chunks: sheet() },
  ];
  return zipFiles(files, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
}
