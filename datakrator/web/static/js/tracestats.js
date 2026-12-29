// Statistics of trace / audit events: the statements grouped by their text without the values (literals → ?), with
// the number of runs, total / average / longest time, rows and reads – and CSV of events and of the statistics.
// Pure functions (no DOM) – tested with Node (tests/js/tracestats.test.mjs).

/** the text of a statement without its values: comments removed, strings and numbers → ?, spaces collapsed */
export function normalizeSql(sql) {
  return String(sql || "")
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/--[^\n]*/g, " ")
    .replace(/'(?:[^']|'')*'/g, "?")
    .replace(/(?<![\w$"])-?\d+(?:\.\d+)?(?:e[+-]?\d+)?(?![\w$])/gi, "?")
    .replace(/\s+/g, " ")
    .replace(/\(\s*\?(?:\s*,\s*\?)+\s*\)/g, "(?, …)")          // IN (?, ?, ?) of any length
    .trim();
}

const STATEMENT_EVENT = /^(EXECUTE_STATEMENT_FINISH|EXECUTE_PROCEDURE_FINISH|EXECUTE_FUNCTION_FINISH)/;

/** groups of statements: [{key, sql, kind, count, total, avg, max, rows, reads, fetches, errors, first, last}] */
export function groupStats(events) {
  const groups = new Map();
  for (const e of events) {
    const isStmt = STATEMENT_EVENT.test(e.event || "") || (/^ERROR/.test(e.event || "") && e.sql);
    if (!isStmt) continue;
    const text = e.sql || (e.object ? `${e.object_kind || "procedure"} ${e.object}` : "");
    if (!text) continue;
    const key = normalizeSql(text).toUpperCase();
    let g = groups.get(key);
    if (!g) {
      g = { key, sql: text, norm: normalizeSql(text), kind: e.sql ? "statement" : e.object_kind || "procedure", count: 0, total: 0, max: 0,
        rows: 0, reads: 0, fetches: 0, errors: 0, timed: 0, first: e.ts || "", last: e.ts || "", users: new Set() };
      groups.set(key, g);
    }
    g.count++;
    if (/^ERROR/.test(e.event || "") || e.error) g.errors++;
    if (typeof e.ms === "number") { g.total += e.ms; g.timed++; if (e.ms > g.max) { g.max = e.ms; g.sql = text; } }
    g.rows += e.records || 0;
    g.reads += e.reads || 0;
    g.fetches += e.fetches || 0;
    if (e.user) g.users.add(e.user);
    if ((e.ts || "") > g.last) g.last = e.ts;
    if (e.ts && (!g.first || e.ts < g.first)) g.first = e.ts;
  }
  return [...groups.values()].map((g) => ({ ...g, avg: g.timed ? g.total / g.timed : 0, users: [...g.users].sort() }));
}

/** sorted by a column ("total", "count", "avg", "max", "rows", "reads", "errors", "sql") */
export function sortStats(list, by = "total", desc = true) {
  const k = by === "sql" ? (g) => g.norm.toLowerCase() : (g) => g[by] || 0;
  return [...list].sort((a, b) => {
    const x = k(a), y = k(b);
    return (x < y ? -1 : x > y ? 1 : 0) * (desc ? -1 : 1) || b.total - a.total;
  });
}

const csvCell = (v) => {
  const s = v === null || v === undefined ? "" : String(v);
  return /[";\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
/** CSV with ; between the columns (Excel in Europe opens it directly) and a BOM for UTF-8 */
export function toCsv(head, rows) {
  return "\ufeff" + [head, ...rows].map((r) => r.map(csvCell).join(";")).join("\r\n") + "\r\n";
}

export function eventsCsv(events) {
  return toCsv(["time", "event", "connection", "user", "role", "program", "address", "transaction", "ms", "rows", "reads", "writes", "fetches", "sql", "parameters", "plan", "error"],
    events.map((e) => [e.ts, e.event, e.att, e.user, e.role, e.process, e.remote, e.tra, e.ms, e.records, e.reads, e.writes, e.fetches,
      e.sql || e.object || "", (e.params || []).join("\n"), e.plan, e.error]));
}

export function statsCsv(list) {
  const num = (x) => String(Math.round(x * 100) / 100).replace(".", ",");
  return toCsv(["statement", "count", "total ms", "average ms", "longest ms", "rows", "reads", "fetches", "errors", "users", "first", "last", "example"],
    list.map((g) => [g.norm, g.count, g.total, num(g.avg), g.max, g.rows, g.reads, g.fetches, g.errors, g.users.join(", "), g.first, g.last, g.sql]));
}

/** two sets of events side by side: [{key, norm, sql, a, b, change}] – a / b: the group of the statement (or null),
 *  change: the average time of b against a in % (null when one side has no time) */
export function compareStats(eventsA, eventsB) {
  const A = new Map(groupStats(eventsA).map((g) => [g.key, g]));
  const B = new Map(groupStats(eventsB).map((g) => [g.key, g]));
  const out = [];
  for (const key of new Set([...A.keys(), ...B.keys()])) {
    const a = A.get(key) || null, b = B.get(key) || null;
    const change = a && b && a.timed && b.timed && a.avg > 0 ? ((b.avg - a.avg) / a.avg) * 100 : null;
    out.push({ key, norm: (a || b).norm, sql: (b || a).sql, a, b, change });
  }
  return out;
}

/** sorted: "change" (biggest slow-down first), "total" (the larger total of both), "count", "sql" */
export function sortCompare(list, by = "change", desc = true) {
  const k = {
    change: (x) => (x.change === null ? (desc ? -Infinity : Infinity) : x.change),
    total: (x) => Math.max(x.a?.total || 0, x.b?.total || 0),
    count: (x) => Math.max(x.a?.count || 0, x.b?.count || 0),
    sql: (x) => x.norm.toLowerCase(),
  }[by] || ((x) => x.change);
  return [...list].sort((x, y) => { const p = k(x), q = k(y); return (p < q ? -1 : p > q ? 1 : 0) * (desc ? -1 : 1); });
}

export function compareCsv(list, nameA = "A", nameB = "B") {
  const num = (x) => (x === null || x === undefined ? "" : String(Math.round(x * 10) / 10).replace(".", ","));
  return toCsv(["statement", `runs ${nameA}`, `runs ${nameB}`, `avg ms ${nameA}`, `avg ms ${nameB}`, "change %", `total ms ${nameA}`, `total ms ${nameB}`],
    list.map((x) => [x.norm, x.a?.count || 0, x.b?.count || 0, num(x.a?.avg), num(x.b?.avg), num(x.change), x.a?.total || 0, x.b?.total || 0]));
}

/** the times of the runs of one statement group in time order: [{ts, ms}] */
export function trendSeries(events, key) {
  const out = [];
  for (const e of events) {
    if (typeof e.ms !== "number") continue;
    const g = groupStats([e])[0];
    if (g && g.key === key) out.push({ ts: e.ts || "", ms: e.ms });
  }
  return out.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
}

/** statements that became slower: the average of the last `recent` runs against the average of the first `base`
 *  runs (the baseline) – more than `pct` % and at least `minMs` ms slower. [{key, norm, sql, baseline, recent, change, runs}] */
export function slowdowns(events, { pct = 50, base = 5, recent = 5, minMs = 5 } = {}) {
  const runs = new Map();
  for (const e of events) {
    if (typeof e.ms !== "number") continue;
    const g = groupStats([e])[0];
    if (!g) continue;
    let r = runs.get(g.key);
    if (!r) { r = { key: g.key, norm: g.norm, sql: g.sql, list: [] }; runs.set(g.key, r); }
    r.list.push(e);
  }
  const out = [];
  for (const r of runs.values()) {
    if (r.list.length < base + recent) continue;
    const list = r.list.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
    const avg = (xs) => xs.reduce((s, e) => s + e.ms, 0) / xs.length;
    const b = avg(list.slice(0, base)), n = avg(list.slice(-recent));
    const change = b > 0 ? ((n - b) / b) * 100 : (n > 0 ? Infinity : 0);
    if (change > pct && n - b >= minMs) out.push({ key: r.key, norm: r.norm, sql: r.sql, baseline: b, recent: n, change, runs: list.length });
  }
  return out.sort((x, y) => y.change - x.change);
}

/** points of a small chart: the runs in time order reduced to at most `max` points (the average of each part) */
export function trendPoints(series, max = 60) {
  if (series.length <= max) return series.map((p) => p.ms);
  const out = [];
  const step = series.length / max;
  for (let i = 0; i < max; i++) {
    const part = series.slice(Math.floor(i * step), Math.floor((i + 1) * step));
    out.push(part.reduce((s, p) => s + p.ms, 0) / (part.length || 1));
  }
  return out;
}

/** statements slower than in a saved session (the baseline): the average of their last `recent` runs against their
 *  average in `base` – more than `pct` % and at least `minMs` ms slower. Same shape as slowdowns(), with against: "file". */
export function slowdownsVs(base, events, { pct = 50, recent = 5, minRuns = 3, minMs = 5 } = {}) {
  const avgOf = new Map(groupStats(base).filter((g) => g.timed > 0).map((g) => [g.key, g.avg]));
  const runs = new Map();
  for (const e of events) {
    if (typeof e.ms !== "number") continue;
    const g = groupStats([e])[0];
    if (!g || !avgOf.has(g.key)) continue;
    let r = runs.get(g.key);
    if (!r) { r = { key: g.key, norm: g.norm, sql: g.sql, list: [] }; runs.set(g.key, r); }
    r.list.push(e);
  }
  const out = [];
  for (const r of runs.values()) {
    if (r.list.length < minRuns) continue;
    const list = r.list.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0)).slice(-recent);
    const b = avgOf.get(r.key), n = list.reduce((s, e) => s + e.ms, 0) / list.length;
    const change = b > 0 ? ((n - b) / b) * 100 : (n > 0 ? Infinity : 0);
    if (change > pct && n - b >= minMs) out.push({ key: r.key, norm: r.norm, sql: r.sql, baseline: b, recent: n, change, runs: r.list.length, against: "file" });
  }
  return out.sort((x, y) => y.change - x.change);
}
