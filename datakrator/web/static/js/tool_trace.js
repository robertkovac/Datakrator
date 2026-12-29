// Firebird trace & audit: the events of a database as they happen (a trace session of the server), and the system
// audit – the log the server itself writes (switched on in its configuration, takes effect after a restart).
// Steps: Database · Connections · Events · Live trace · Audit
import { h, api, toast, iconEl, storage, contextMenu, promptDlg, confirmDlg, modal, download } from "./util.js";
import { fileDialog } from "./filedlg.js";
import { dbStep, optionsStep, sideName, sideConn, put, add, lead, fmtN, plural, badge, chip } from "./wizard.js";
import { groupStats, sortStats, eventsCsv, statsCsv, compareStats, sortCompare, compareCsv, trendSeries, slowdowns, slowdownsVs, trendPoints } from "./tracestats.js";

const DEFAULTS = {
  connections: true, transactions: false, statements: true, prepare: false, procedures: true, functions: false,
  triggers: false, errors: true, warnings: false, sweep: false, context: false,
  plan: true, params: true, perf: false, include: "", exclude: "", time_threshold: 0,
};

/** the kind of an event (for the filter and the colour of the row) */
export function eventKind(ev) {
  const e = ev.event || "";
  if (/^(ERROR|FAILED|UNAUTHORIZED)/.test(e) || ev.error) return "error";
  if (/^WARNING/.test(e)) return "warning";
  if (/STATEMENT|CURSOR/.test(e)) return "statement";
  if (/DATABASE|ATTACH/.test(e)) return "connection";
  if (/TRANSACTION|COMMIT|ROLLBACK/.test(e)) return "transaction";
  if (/PROCEDURE|FUNCTION|TRIGGER/.test(e)) return "routine";
  return "other";
}
const KINDS = [["", "All events"], ["statement", "Statements"], ["connection", "Connections"], ["transaction", "Transactions"],
  ["routine", "Procedures, functions, triggers"], ["error", "Errors and warnings"]];
const NICE = {
  ATTACH_DATABASE: "Connect", DETACH_DATABASE: "Disconnect", START_TRANSACTION: "Start transaction", COMMIT_TRANSACTION: "Commit",
  COMMIT_RETAINING: "Commit retaining", ROLLBACK_TRANSACTION: "Rollback", ROLLBACK_RETAINING: "Rollback retaining",
  PREPARE_STATEMENT: "Prepare", EXECUTE_STATEMENT_START: "Execute (start)", EXECUTE_STATEMENT_FINISH: "Execute",
  FREE_STATEMENT: "Free statement", CLOSE_CURSOR: "Close cursor", EXECUTE_PROCEDURE_START: "Procedure (start)",
  EXECUTE_PROCEDURE_FINISH: "Procedure", EXECUTE_FUNCTION_FINISH: "Function", EXECUTE_FUNCTION_START: "Function (start)",
  EXECUTE_TRIGGER_FINISH: "Trigger", EXECUTE_TRIGGER_START: "Trigger (start)", SWEEP_START: "Sweep start", SWEEP_FINISH: "Sweep finish",
};
const nice = (e) => NICE[e] || (/^ERROR/.test(e) ? "Error" : /^WARNING/.test(e) ? "Warning" : e.replace(/_/g, " ").toLowerCase());
const progName = (p) => (p || "").split(/[\\/]/).pop();
const timeOf = (ts) => (ts || "").slice(11, 23);
const firstLine = (s) => (s || "").replace(/\s+/g, " ").trim();

const SCOPES = [
  ["all", "All connections of the database", "Every user and program (needs SYSDBA, the owner of the database or the TRACE_ANY_ATTACHMENT privilege – others see only their own connections)"],
  ["one", "One connection", "Chosen from the connections that are open now"],
  ["own", "Only this program", "The connection of Datakrator (e.g. to see what the editors and tools send)"],
];

export function traceTool(w) {
  w.setSteps([
    Object.assign(dbStep({
      single: true, intro: "Choose the Firebird database to watch. The server sends the events of the database to this program while the trace runs – nothing is written on the server and it needs no restart.",
      valid: (w) => (sideConn(w, "src")?.driver !== "firebird" ? "Trace and audit are available for Firebird databases" : null),
    }), { buttons: () => [h("button.btn.tr-cmpsessions", { type: "button", title: "Two baselines or saved logs side by side – no trace, no connection needed", on: { click: () => compareSessionsDialog() } }, "⇄ Compare saved sessions…")] }),
    scopeStep(),
    optionsStep({
      id: "events", title: "Events", key: "opts", defaults: DEFAULTS,
      sub: (o) => [o.statements && "statements", o.connections && "connections", o.transactions && "transactions", o.procedures && "procedures", o.errors && "errors"].filter(Boolean).slice(0, 3).join(", "),
      intro: "What the server reports. Less is lighter for a busy server; the filters on the SQL text and the minimum time are applied by the server, the user and program filters in the live view.",
      spec: () => [
        { title: "Events", items: [
          { key: "statements", type: "check", label: "Statements", hint: "SQL with its parameters, time, rows and reads, when it finishes" },
          { key: "prepare", type: "check", label: "Prepare of statements", hint: "also statements that fail to prepare" },
          { key: "connections", type: "check", label: "Connect / disconnect" },
          { key: "transactions", type: "check", label: "Transactions", hint: "start, commit, rollback" },
          { key: "procedures", type: "check", label: "Procedures" },
          { key: "functions", type: "check", label: "Functions" },
          { key: "triggers", type: "check", label: "Triggers" },
          { key: "errors", type: "check", label: "Errors" },
          { key: "warnings", type: "check", label: "Warnings" },
          { key: "sweep", type: "check", label: "Sweep" },
          { key: "context", type: "check", label: "Context variables", hint: "RDB$SET_CONTEXT" },
        ] },
        { title: "Details", items: [
          { key: "params", type: "check", label: "Parameter values" },
          { key: "plan", type: "check", label: "Plan of the statements" },
          { key: "perf", type: "check", label: "Reads per table", hint: "statistics of the tables a statement used" },
        ] },
        { title: "Server filters", items: [
          { key: "include", type: "text", label: "Only SQL that contains", placeholder: "e.g. INVOICE  (or a SIMILAR TO pattern with % _ |)" },
          { key: "exclude", type: "text", label: "Not SQL that contains", placeholder: "e.g. RDB$ or MON$" },
          { key: "time_threshold", type: "number", label: "Only statements that take at least (ms)", min: 0, max: 3600000 },
        ] },
      ],
    }),
    liveStep(),
    auditStep(),
  ]);
  // the trace on the server stops when the tab is closed
  w.dispose = () => { w.s.live?.stop(true); w.s.audit?.stop(); };
  if (w.s.attach?.trace) {                         // (a trace taken over from another window: straight to the live view)
    const jump = () => (w.moving ? setTimeout(jump, 50) : w.go(w.steps.findIndex((x) => x.id === "live"), true));
    setTimeout(jump, 0);
  }
}

// ------------------------------------------------------------------ step: connections
function scopeStep() {
  return {
    id: "scope", title: "Connections",
    sub: (w) => (w.s.scope === "one" ? (w.s.att ? `#${w.s.att.id} ${w.s.att.user}` : "one connection") : w.s.scope === "own" ? "this program" : "all"),
    render: async (page, w) => {
      w.s.scope ||= w.recall("scope") || "all";
      const list = h("div.tr-atts");
      const radios = h("div.tool-radios", SCOPES.map(([v, label, hint]) => h(`label.tool-radio${w.s.scope === v ? ".on" : ""}`,
        h("input", { type: "radio", name: "tr-scope", value: v, checked: w.s.scope === v, on: { change: () => { w.s.scope = v; w.remember("scope", v); draw(); w.refresh(); } } }),
        h("span", h("b", label), h("small", hint)))));
      const draw = () => {
        radios.querySelectorAll(".tool-radio").forEach((x) => { const i = x.querySelector("input"); i.checked = i.value === w.s.scope; x.classList.toggle("on", i.checked); });
        list.hidden = w.s.scope !== "one" && !w.s.atts;
        put(list, h("div.tr-atts-h", h("b", "Open connections"), h("small.muted", w.s.atts ? ` ${w.s.atts.length}` : ""),
          h("button.btn.sm", { type: "button", on: { click: load } }, "↻ Refresh")),
        !w.s.atts ? h("div.muted.tool-note", "Reading…") : !w.s.atts.length ? h("div.tool-empty", "No other connections") :
          h("div.tool-rows", h("table.tool-grid.tr-attgrid",
            h("thead", h("tr", ["#", "User", "Role", "Program", "Address", "Connected", "Running"].map((x) => h("th", x)))),
            h("tbody", w.s.atts.map((a) => h(`tr${w.s.att?.id === a.id ? ".on" : ""}${w.s.scope === "one" ? "" : ".dim"}`, {
              title: w.s.scope === "one" ? "Watch this connection" : "", on: { click: () => { w.s.scope = "one"; w.s.att = a; w.remember("scope", "one"); draw(); w.refresh(); } },
            }, h("td.num", String(a.id)), h("td", a.user), h("td", a.role || ""), h("td", progName(a.process), a.main ? badge("this program", "info") : null, a.pid ? h("small.muted", ` pid ${a.pid}`) : null),
              h("td", a.remote), h("td", a.since), h("td.num", a.active ? String(a.active) : "")))))));
      };
      const load = async () => {
        w.s.atts = null; draw();
        try { const r = await api("trace/attachments", { conn: w.s.src.cid }); w.s.atts = r.attachments; }
        catch (e) { w.s.atts = []; w.status(e.message, "err"); }
        if (w.s.att) w.s.att = w.s.atts.find((a) => a.id === w.s.att.id) || null;
        draw();
      };
      add(page, lead("Whose events to show. A trace of all connections needs SYSDBA, the owner of the database or the TRACE_ANY_ATTACHMENT privilege; other users see the events of their own connections only."),
        h("div.ex-card.wide", radios), list);
      draw();
      load();
    },
    valid: (w) => (w.s.scope === "one" && !w.s.att ? "Choose the connection to watch" : null),
  };
}

// ------------------------------------------------------------------ the list of events (live trace and audit)
/** two saved sessions side by side (baselines or .log files) – no trace needed, no connection either */
export async function compareSessionsDialog(preA = "", preB = "") {
  let list = [];
  try { list = (await api("trace/baselines", {})).baselines; } catch (e) { toast(e.message, "error"); return; }
  const sides = { a: null, b: null };
  let by = "change", desc = true;
  const table = h("div.tr-cmpdlg-body", h("div.muted", "Choose the two sessions: the first one is the baseline (before), the second the one compared with it (after)."));
  const load = async (side, value, sel) => {
    sides[side] = null;
    if (!value) return draw();
    try {
      let r;
      if (value === "::file") {
        const p = await fileDialog({ mode: "open", title: "A saved trace / audit log", ext: [".log", ".txt"], recent: false });
        const path = p && typeof p === "object" ? p.path : p;
        if (!path || path === "upload") { sel.value = ""; return draw(); }
        r = await api("trace/parse_file", { path });
        const o = h("option", { value: `::path:${path}` }, r.name);
        sel.insertBefore(o, sel.lastChild);
        sel.value = o.value;
      } else if (value.startsWith("::path:")) {
        r = await api("trace/parse_file", { path: value.slice(7) });
      } else {
        r = await api("trace/baseline_open", { name: value });
      }
      sides[side] = { name: r.name, events: r.events };
    } catch (e) { toast(e.message, "error"); sel.value = ""; }
    draw();
  };
  const picker = (side, pre) => {
    const sel = h("select.input.tr-cmpdlg-sel", h("option", { value: "" }, side === "a" ? "— before (baseline) —" : "— after —"),
      ...list.map((b) => h("option", { value: b.name, selected: b.name === pre }, `${b.name}  (${new Date(b.saved).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" })})`)),
      h("option", { value: "::file" }, "A .log file…"));
    sel.addEventListener("change", () => load(side, sel.value, sel));
    if (pre) setTimeout(() => load(side, pre, sel), 0);
    return sel;
  };
  const csvBtn = h("button.btn.sm", { type: "button", disabled: true, on: { click: () => {
    const l = sortCompare(compareStats(sides.a.events, sides.b.events), by, desc);
    download(`compare-${sides.a.name}-${sides.b.name}.csv`.replace(/[^\w.-]+/g, "_"), compareCsv(l, sides.a.name, sides.b.name));
  } } }, "Save CSV…");
  const draw = () => {
    csvBtn.disabled = !(sides.a && sides.b);
    if (!sides.a || !sides.b) return;
    const A = sides.a.name, B = sides.b.name;
    const l = sortCompare(compareStats(sides.a.events, sides.b.events), by, desc);
    const avg = (g) => (g ? (Math.round(g.avg * 10) / 10).toLocaleString("en-US") : "–");
    const worse = l.filter((x) => x.change !== null && x.change > 10).length, better = l.filter((x) => x.change !== null && x.change < -10).length;
    const cols = [["sql", "Statement (values → ?)"], ["count", `Runs: ${A}`], [null, `Runs: ${B}`], [null, `Avg ms: ${A}`], [null, `Avg ms: ${B}`],
      ["change", "Change"], ["total", `Total ms: ${A}`], [null, `Total ms: ${B}`]];
    put(table, h("div.tr-cmpdlg-sum", h("b", `${plural(l.length, "statement")}`), h("span.tr-chg.worse", ` ${worse} slower`), " · ", h("span.tr-chg.better", `${better} faster`),
      h("span.muted", ` · ${fmtN(sides.a.events.length)} / ${fmtN(sides.b.events.length)} events`)),
    !l.length ? h("div.tool-empty", "No statements on either side") : h("table.tool-grid.tr-statsgrid.tr-cmpgrid",
      h("thead", h("tr", cols.map(([k, lab]) => h(`th${k && k === by ? ".sorted" : ""}${k === "sql" ? "" : ".num"}`, k ? {
        title: "Sort", on: { click: () => { desc = k === by ? !desc : k !== "sql"; by = k; draw(); } } } : {}, lab, k && k === by ? (desc ? " ▾" : " ▴") : "")))),
      h("tbody", l.slice(0, 1000).map((x) => h("tr", { title: x.sql },
        h("td.tr-sql", x.norm.slice(0, 300)), h("td.num", x.a ? fmtN(x.a.count) : "–"), h("td.num", x.b ? fmtN(x.b.count) : "–"),
        h("td.num", avg(x.a)), h("td.num", avg(x.b)),
        h(`td.num.tr-chg${x.change === null ? "" : x.change > 10 ? ".worse" : x.change < -10 ? ".better" : ""}`,
          x.change === null ? (x.a ? (x.b ? "" : `only in ${A}`) : `only in ${B}`) : `${x.change > 0 ? "+" : ""}${Math.round(x.change)} %`),
        h("td.num", x.a ? fmtN(x.a.total) : "–"), h("td.num", x.b ? fmtN(x.b.total) : "–"))))));
  };
  modal({ title: "Compare two saved sessions", width: "min(1100px, 94vw)", cls: "tr-cmpdlg",
    body: h("div", h("div.tr-cmpdlg-pick", picker("a", preA), h("span", "→"), picker("b", preB), csvBtn), table),
    buttons: [{ label: "Close" }] });
}

const SVGNS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
}
/** a small line of the times of the runs (in the statistics) */
function sparkline(values, slow) {
  const W = 90, H = 18;
  if (values.length < 2) return svgEl("svg", { width: W, height: H, class: "tr-spark" });
  const max = Math.max(...values) || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * (W - 2) + 1},${H - 1 - (v / max) * (H - 3)}`).join(" ");
  return svgEl("svg", { width: W, height: H, class: `tr-spark${slow ? " slow" : ""}`, viewBox: `0 0 ${W} ${H}` },
    svgEl("polyline", { points: pts, fill: "none", "stroke-width": "1.5" }));
}
/** the chart of one statement: every run (time on x, ms on y), the baseline dashed */
function trendChart(series, baseline) {
  const W = 760, H = 150, L = 46, B = 22, T = 8, R = 10;
  if (!series.length) return h("div.muted", "No runs with a time");
  const t = series.map((p) => Date.parse(p.ts.replace(" ", "T")) || 0);
  const t0 = Math.min(...t), t1 = Math.max(...t), span = t1 - t0 || 1;
  const max = Math.max(...series.map((p) => p.ms), baseline || 0, 1);
  const x = (i) => series.length === 1 ? L + (W - L - R) / 2 : L + ((t[i] - t0) / span) * (W - L - R);
  const y = (ms) => T + (1 - ms / max) * (H - T - B);
  const kids = [];
  for (const f of [0, 0.5, 1]) {
    const v = max * f;
    kids.push(svgEl("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" }),
      svgEl("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, `${Math.round(v)} ms`));
  }
  const fmt = (ms) => new Date(ms).toLocaleTimeString("en-GB");
  kids.push(svgEl("text", { x: L, y: H - 6 }, fmt(t0)), svgEl("text", { x: W - R, y: H - 6, "text-anchor": "end" }, fmt(t1)));
  if (baseline) kids.push(svgEl("line", { x1: L, x2: W - R, y1: y(baseline), y2: y(baseline), class: "base" }));
  kids.push(svgEl("polyline", { points: series.map((p, i) => `${x(i)},${y(p.ms)}`).join(" "), class: "line", fill: "none" }));
  for (let i = 0; i < series.length && i < 2000; i++) kids.push(svgEl("circle", { cx: x(i), cy: y(series[i].ms), r: 2.2 },
    svgEl("title", {}, `${series[i].ts} · ${series[i].ms} ms`)));
  return svgEl("svg", { class: "tr-chart", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" }, ...kids);
}

function eventList(w, { name, empty }) {
  const SHOW = 2000;                       // rows in the page (all events stay for the filter and saving)
  const MAX = 20000;
  let all = [], pause = false, held = [], current = null;
  const f = { text: "", user: "", prog: "", ms: 0, kind: "" };
  const body = h("tbody");
  const scroller = h("div.tool-rows.tr-scroll", h("table.tool-grid.tr-grid",
    h("thead", h("tr", ["Time", "Event", "Conn.", "User", "Program", "ms", "Rows", "SQL / object"].map((x) => h("th", x)))), body));
  const detail = h("div.tr-detail");
  const count = h("span.muted.tr-count");
  const match = (e) => {
    if (f.group && groupStats([e])[0]?.key !== f.group) return false;
    if (f.kind && eventKind(e) !== f.kind && !(f.kind === "error" && eventKind(e) === "warning")) return false;
    if (f.ms && !((e.ms || 0) >= f.ms)) return false;
    if (f.user && !(e.user || "").toLowerCase().includes(f.user.toLowerCase())) return false;
    if (f.prog && !(e.process || "").toLowerCase().includes(f.prog.toLowerCase())) return false;
    if (f.text) {
      const t = f.text.toLowerCase();
      if (![e.sql, e.object, e.error, e.event, e.plan].some((x) => (x || "").toLowerCase().includes(t))) return false;
    }
    return true;
  };
  const row = (e) => h(`tr.k-${eventKind(e)}${current === e ? ".on" : ""}`, { on: { click: (ev) => show(e, ev.currentTarget) } },
    h("td.tr-t", timeOf(e.ts)), h("td", nice(e.event)), h("td.num", e.att ? String(e.att) : ""), h("td", e.user || ""),
    h("td", progName(e.process)), h("td.num", e.ms === undefined ? "" : String(e.ms)), h("td.num", e.records === undefined ? "" : String(e.records)),
    h("td.tr-sql", firstLine(e.error && !e.sql ? e.error : e.sql || e.object || e.tra_info || e.remote || "").slice(0, 300)));
  const atBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 40;
  const redraw = () => {
    if (statsOn) drawStats();
    checkSlow(true);
    drawTrend();
    const rows = all.filter(match);
    put(body, ...rows.slice(-SHOW).map(row));
    counts(rows.length);
    scroller.scrollTop = scroller.scrollHeight;
  };
  const counts = (n) => { count.textContent = `${plural(all.length, "event")}${n !== all.length ? ` · ${fmtN(n)} shown` : ""}${pause ? ` · paused (${fmtN(held.length)} waiting)` : ""}`; };
  const push = (events) => {
    if (!events.length) return;
    if (fileName) {                       // a saved log is shown: the live events are kept for later
      liveAll.push(...events);
      if (liveAll.length > MAX) liveAll = liveAll.slice(-MAX);
      return;
    }
    if (pause) { held.push(...events); counts(all.filter(match).length); return; }
    const stick = atBottom();
    all.push(...events);
    if (all.length > MAX) all = all.slice(-MAX);
    const fresh = events.filter(match);
    if (fresh.length) {
      body.append(...fresh.slice(-SHOW).map(row));
      while (body.children.length > SHOW) body.firstChild.remove();
      if (stick) scroller.scrollTop = scroller.scrollHeight;
    }
    counts(all.filter(match).length);
    if (statsOn && !statsTimer) statsTimer = setTimeout(drawStats, 1000);
    if (!slowTimer) slowTimer = setTimeout(() => { checkSlow(); if (f.group) drawTrend(); }, 1000);
  };
  const show = (e, tr) => {
    current = e;
    body.querySelectorAll("tr.on").forEach((x) => x.classList.remove("on"));
    tr?.classList.add("on");
    const field = (k, v) => (v === undefined || v === null || v === "" ? null : h("div.tr-f", h("span.muted", k), h("span", String(v))));
    put(detail,
      h("div.tool-dhead", h("div", h("b", nice(e.event)), h("span.muted", `  ${e.ts}`)),
        h("div", e.sql ? h("button.btn.sm.primary", { type: "button", on: { click: () => w.ctx.openQuery(w.s.src.cid, withParams(e)) } }, "Open in SQL editor") : null, " ",
          h("button.btn.sm", { type: "button", on: { click: () => copy(e.raw) } }, "Copy"))),
      h("div.tr-fields", field("Connection", e.att), field("User", e.user), field("Role", e.role), field("Program", e.process ? `${e.process}${e.process_pid ? ` (pid ${e.process_pid})` : ""}` : ""),
        field("Address", e.remote), field("Transaction", e.tra ? `${e.tra} – ${e.tra_info}` : ""), field("Statement", e.stmt), field(e.object_kind || "Object", e.object),
        field("Time", e.ms === undefined ? "" : `${e.ms} ms`), field("Rows", e.records), field("Reads", e.reads), field("Writes", e.writes), field("Fetches", e.fetches), field("Marks", e.marks)),
      e.error ? h("div.tool-note.err", e.error) : null,
      e.sql ? h("pre.tr-code", e.sql) : null,
      e.params ? h("pre.tr-code.small", e.params.join("\n")) : null,
      e.plan ? h("pre.tr-code.small", e.plan) : null,
      h("details.tr-raw", h("summary", "Text from the server"), h("pre.tr-code.small", e.raw)));
  };
  const asText = () => all.filter(match).map((e) => e.raw).join("\n\n") + "\n";
  // the statistics: statements grouped by their text without the values
  let statsOn = false, statsBy = "total", statsDesc = true, statsTimer = null;
  const statsBox = h("div.tool-rows.tr-stats", { hidden: true });
  const drawStats = () => {
    clearTimeout(statsTimer); statsTimer = null;
    if (!statsOn) return;
    if (cmp) return drawCompare();
    const shown = all.filter(match);
    const list = sortStats(groupStats(shown), statsBy, statsDesc);
    const slow = new Map(slowList(shown).map((x) => [x.key, x]));
    const byKey = new Map();
    for (const e of shown) {
      if (typeof e.ms !== "number") continue;
      const k = groupStats([e])[0]?.key;
      if (k) { if (!byKey.has(k)) byKey.set(k, []); byKey.get(k).push(e); }
    }
    const spark = (g) => {
      const runs = (byKey.get(g.key) || []).slice().sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0)).map((e) => ({ ts: e.ts, ms: e.ms }));
      return sparkline(trendPoints(runs, 40), slow.has(g.key));
    };
    const cols = [["sql", "Statement (values → ?)"], ["count", "Runs"], ["total", "Total ms"], ["avg", "Avg ms"], ["max", "Max ms"],
      ["rows", "Rows"], ["reads", "Reads"], ["errors", "Errors"]];
    const fmt = (k, g) => (k === "avg" ? (Math.round(g.avg * 10) / 10).toLocaleString("en-US") : fmtN(g[k]));
    put(statsBox, !list.length ? h("div.tool-empty", "No statements yet (statement, procedure and function events with their time)") :
      h("table.tool-grid.tr-statsgrid",
        h("thead", h("tr", cols.map(([k, l]) => h(`th${k === statsBy ? ".sorted" : ""}${k === "sql" ? "" : ".num"}`, {
          title: "Sort", on: { click: () => { statsDesc = k === statsBy ? !statsDesc : k !== "sql"; statsBy = k; drawStats(); } },
        }, l, k === statsBy ? (statsDesc ? " ▾" : " ▴") : "")), h("th", { title: "The times of the runs, from the first to the last" }, "Trend"))),
        h("tbody", list.slice(0, 500).map((g) => {
          const sd = slow.get(g.key);
          return h(`tr${g.errors ? ".k-error" : ""}${sd ? ".tr-slow" : ""}`, {
            title: `${g.sql}\n\n${g.users.length ? "Users: " + g.users.join(", ") + "\n" : ""}${g.first} … ${g.last}\n` +
              (sd ? `Slower: the last runs ${Math.round(sd.recent)} ms on average, ${sd.against ? "in " + cmp.name : "the first ones"} ${Math.round(sd.baseline)} ms (+${Math.round(sd.change)} %)\n` : "") +
              "Click: show these runs in the list, with the chart of their times",
            on: { click: () => { textInput.value = g.norm.replace(/\?/g, "").replace(/\s+/g, " ").trim().slice(0, 40); f.text = ""; setStats(false); showGroup(g); } },
          }, h("td.tr-sql", sd ? h("span.tr-warn", { title: `+${Math.round(sd.change)} %` }, "⚠ ") : null, g.norm.slice(0, 300)),
          ...cols.slice(1).map(([k]) => h("td.num", fmt(k, g))), h("td.tr-trend", spark(g)));
        }))));
  };
  // comparison of the statistics with a saved log (e.g. before and after a change of an index)
  let cmp = null, cmpBy = "change", cmpDesc = true;
  const drawCompare = () => {
    const list = sortCompare(compareStats(cmp.events.filter(match), all.filter(match)), cmpBy, cmpDesc);
    const avg = (g) => (g ? (Math.round(g.avg * 10) / 10).toLocaleString("en-US") : "–");
    const cols = [["sql", "Statement (values → ?)"], ["count", `Runs: ${cmp.name}`], [null, "Runs: this list"], [null, `Avg ms: ${cmp.name}`],
      [null, "Avg ms: this list"], ["change", "Change"], ["total", `Total ms: ${cmp.name}`], [null, "Total ms: this list"]];
    put(statsBox, !list.length ? h("div.tool-empty", "No statements on either side") : h("table.tool-grid.tr-statsgrid.tr-cmpgrid",
      h("thead", h("tr", cols.map(([k, l]) => h(`th${k && k === cmpBy ? ".sorted" : ""}${k === "sql" ? "" : ".num"}`, k ? {
        title: "Sort", on: { click: () => { cmpDesc = k === cmpBy ? !cmpDesc : k !== "sql"; cmpBy = k; drawCompare(); } } } : {}, l, k && k === cmpBy ? (cmpDesc ? " ▾" : " ▴") : "")))),
      h("tbody", list.slice(0, 500).map((x) => h("tr", { title: x.sql },
        h("td.tr-sql", x.norm.slice(0, 300)), h("td.num", x.a ? fmtN(x.a.count) : "–"), h("td.num", x.b ? fmtN(x.b.count) : "–"),
        h("td.num", avg(x.a)), h("td.num", avg(x.b)),
        h(`td.num.tr-chg${x.change === null ? "" : x.change > 10 ? ".worse" : x.change < -10 ? ".better" : ""}`,
          x.change === null ? (x.a ? (x.b ? "" : "only before") : "new") : `${x.change > 0 ? "+" : ""}${Math.round(x.change)} %`),
        h("td.num", x.a ? fmtN(x.a.total) : "–"), h("td.num", x.b ? fmtN(x.b.total) : "–"))))));
  };
  const compareWith = async (given) => {
    const r = given || await pickLog("Compare the statistics with a saved log (.log of the trace or of the audit)");
    if (!r) return;
    cmp = { name: r.name, events: r.events };
    alerted.clear();
    checkSlow(true);
    cmpChip.hidden = false;
    cmpChip.firstChild.textContent = `Compared with ${r.name} `;
    setStats(true);
  };
  const pickLog = async (title) => {
    const p = await fileDialog({ mode: "open", title, ext: [".log", ".txt"], recent: false });
    const path = p && typeof p === "object" ? p.path : p;
    if (!path || path === "upload") return null;
    try {
      const r = await api("trace/parse_file", { path });
      if (r.truncated) toast(`The first ${fmtN(r.events.length)} of ${fmtN(r.total)} events`, "warn", 6000);
      return r;
    } catch (e) { toast(e.message, "error", 7000); return null; }
  };
  // a saved log in the list (the live events wait meanwhile)
  let fileName = null, liveAll = null;
  const openFile = async () => {
    const r = await pickLog("Open a saved log (.log of the trace or of the audit)");
    if (!r) return;
    if (!fileName) liveAll = all;
    all = r.events;
    fileName = r.name;
    held = [];
    current = null;
    fileChip.hidden = false;
    fileChip.firstChild.textContent = `File ${r.name} (${plural(r.total, "event")}) `;
    put(detail, h("div.muted.tool-note", empty));
    redraw();
  };
  const closeFile = () => {
    all = liveAll || [];
    liveAll = null; fileName = null;
    fileChip.hidden = true;
    current = null;
    put(detail, h("div.muted.tool-note", empty));
    redraw();
  };
  const showGroup = (g) => {
    // the runs of one statement: the list filtered by the statement, the longest run shown
    f.group = g.key;
    groupChip.hidden = false;
    groupChip.firstChild.textContent = `${g.norm.slice(0, 50)}${g.norm.length > 50 ? "…" : ""} `;
    textInput.value = "";
    redraw();
    const longest = all.filter(match).sort((a, b) => (b.ms || 0) - (a.ms || 0))[0];
    if (longest) show(longest, null);
    drawTrend();
  };
  // the chart of the chosen statement (above the list) and the warnings when a statement becomes slower
  const trendBox = h("div.tr-trendbox", { hidden: true });
  const drawTrend = () => {
    if (!f.group) { trendBox.hidden = true; return; }
    const shown = all.filter(match);
    const ser = trendSeries(shown, f.group);
    const sd = slowList(shown).find((x) => x.key === f.group);
    const fileSer = cmp ? trendSeries(cmp.events.filter(match), f.group) : [];
    const base = fileSer.length ? fileSer.reduce((s0, p) => s0 + p.ms, 0) / fileSer.length
      : ser.length ? ser.slice(0, 5).reduce((s0, p) => s0 + p.ms, 0) / Math.min(5, ser.length) : 0;
    trendBox.hidden = false;
    put(trendBox, h("div.tr-trendhead", h("b", "Times of the runs"), h("span.muted", `  ${plural(ser.length, "run")} · dashed: ` +
      (fileSer.length ? `the average in ${cmp.name} (${plural(fileSer.length, "run")})` : `the average of the first ${Math.min(5, ser.length)}`)),
      sd ? h("span.tr-warn", `  ⚠ the last runs ${Math.round(sd.recent)} ms, ${sd.against ? "in " + cmp.name : "the first"} ${Math.round(sd.baseline)} ms (+${Math.round(sd.change)} %)`) : null),
    trendChart(ser, base));
  };
  const slowInp = h("input.input.sm.tr-slowpct", { type: "number", min: 1, step: 10, value: storage("traceSlowPct") ?? 50,
    title: "Warn when a statement becomes slower: the average of its last 5 runs against its first 5 runs – or against its runs in the saved session of Compare with… – by more than this % (and at least 5 ms)",
    on: { change: () => { storage("traceSlowPct", slowPct()); alerted.clear(); checkSlow(true); if (statsOn) drawStats(); drawTrend(); } } });
  const slowPct = () => Math.max(1, Number(slowInp.value) || 50);
  // the baseline: the first runs of each statement – or, while a saved session is compared, its runs in that file
  const slowList = (shown) => (cmp ? slowdownsVs(cmp.events.filter(match), shown, { pct: slowPct() }) : slowdowns(shown, { pct: slowPct() }));
  const alerted = new Set();
  let slowTimer = null;
  const checkSlow = (quiet = false) => {
    clearTimeout(slowTimer); slowTimer = null;
    const sd = slowList(all.filter(match));
    btnStats.textContent = sd.length ? `Σ Statistics ⚠ ${sd.length}` : "Σ Statistics";
    btnStats.classList.toggle("warn", sd.length > 0);
    for (const x of sd) {
      if (alerted.has(x.key)) continue;
      alerted.add(x.key);
      if (!quiet && !fileName) toast(`Slower: ${x.norm.slice(0, 70)} – ${Math.round(x.baseline)} → ${Math.round(x.recent)} ms (+${Math.round(x.change)} %)`, "warn", 8000);
    }
  };
  const setStats = (on) => {
    statsOn = on;
    statsBox.hidden = !on;
    split.hidden = on;
    btnStats.classList.toggle("on", on);
    if (on) drawStats();
  };
  const save = async () => {
    const stamp = new Date().toISOString().slice(0, 19).replace(/[T:]/g, "");
    const db = (sideName(w, "src") || "db").replace(/[^\w.-]+/g, "_");
    const def = statsOn ? `${name}-${cmp ? "comparison" : "statistics"}-${db}-${stamp}.csv` : `${name}-${db}-${stamp}.log`;
    const p = await fileDialog({ mode: "save", title: statsOn ? "Save the statistics (CSV)" : "Save the events (.log = the text of the server, .csv = a table)",
      ext: statsOn ? [".csv", ".log"] : [".log", ".csv", ".txt"], name: def, recent: false });
    const target = p && typeof p === "object" ? p.path : p;
    if (!target || target === "upload") return;
    const csv = /\.csv$/i.test(target);
    // .log = the events as the server wrote them (can be opened again); .csv = the statistics / comparison shown, else the events
    const text = statsOn && csv ? (cmp ? compareCsv(sortCompare(compareStats(cmp.events.filter(match), all.filter(match)), cmpBy, cmpDesc), cmp.name, "this list")
      : statsCsv(sortStats(groupStats(all.filter(match)), statsBy, statsDesc))) : csv ? eventsCsv(all.filter(match)) : asText();
    try { const r = await api("files/write", { kind: "log", path: target, text, overwrite: true }); toast(`Saved ${r.path}`, "ok", 3000); }
    catch (e) { toast(e.message, "error", 6000); }
  };
  const inp = (key, ph, type = "text", width = "") => {
    const x = h("input.input.tr-fi", { type, placeholder: ph, value: f[key] || "", style: width ? `width:${width}` : "", min: 0 });
    x.addEventListener("input", () => { f[key] = type === "number" ? Number(x.value || 0) : x.value.trim(); redraw(); });
    return x;
  };
  const kindSel = h("select.input.tr-fi", KINDS.map(([v, l]) => h("option", { value: v }, l)));
  kindSel.addEventListener("change", () => { f.kind = kindSel.value; redraw(); });
  const btnPause = h("button.btn.sm.tr-pause", { type: "button", title: "Hold the list still (the events keep arriving)", on: { click: () => {
    pause = !pause;
    btnPause.textContent = pause ? "▶ Continue" : "❚❚ Pause";
    if (!pause) { const x = held; held = []; push(x); } else counts(all.filter(match).length);
  } } }, "❚❚ Pause");
  const textInput = inp("text", "SQL, object, error…", "search", "15em");
  const groupChip = h("span.tr-group", { hidden: true }, h("span", ""), h("button.btn.xs", { type: "button", title: "Show all statements again",
    on: { click: () => { f.group = null; groupChip.hidden = true; redraw(); } } }, "✕"));
  const fileChip = h("span.tr-group.tr-filechip", { hidden: true }, h("span", ""), h("button.btn.xs", { type: "button", title: "Back to the live events", on: { click: closeFile } }, "✕"));
  const cmpChip = h("span.tr-group.tr-cmpchip", { hidden: true }, h("span", ""), h("button.btn.xs", { type: "button", title: "End the comparison",
    on: { click: () => { cmp = null; cmpChip.hidden = true; alerted.clear(); checkSlow(true); drawStats(); drawTrend(); } } }, "✕"));
  const btnOpen = h("button.btn.sm.tr-open", { type: "button", title: "Open a saved log – the .log of this tool (Save…) or the log of the audit – and look at it with the same filters and statistics", on: { click: openFile } }, "Open…");
  const btnCompare = h("button.btn.sm.tr-compare", { type: "button", title: "Compare the statistics of this list with a saved log – e.g. before and after a new index", on: { click: () => compareWith() } }, "Compare with…");
  // named baselines: the list kept under a name (e.g. "before the upgrade") and compared with later in one click
  const baselineMenu = async (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    let list = [];
    try { list = (await api("trace/baselines", {})).baselines; } catch (err) { toast(err.message, "error"); return; }
    const when = (ms) => new Date(ms).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" });
    contextMenu(r.left, r.bottom + 2, [
      { label: "Keep this list as a baseline…", icon: "＋", disabled: !all.filter(match).length, click: async () => {
        const name = await promptDlg("Keep as a baseline", "Name of the baseline (e.g. before the upgrade)", fileName ? fileName.replace(/\.log$/i, "") : "");
        if (!name) return;
        const text = asText();
        try { await api("trace/baseline_save", { name, text }); }
        catch (err) {
          if (!/exists already/.test(err.message) || !(await confirmDlg("Keep as a baseline", `${err.message}. Replace it?`, "Replace", true))) { if (!/exists already/.test(err.message)) toast(err.message, "error"); return; }
          await api("trace/baseline_save", { name, text, replace: true });
        }
        toast(`Baseline "${name}" kept (${plural(all.filter(match).length, "event")})`, "ok");
      } },
      { label: "Compare two saved sessions…", icon: "⇄", click: () => compareSessionsDialog() },
      list.length ? "-" : null,
      ...list.map((b) => ({ label: b.name, kbd: when(b.saved), title: "Compare this list with the baseline", click: async () => {
        try { const x = await api("trace/baseline_open", { name: b.name }); compareWith({ ...x, name: `baseline ${x.name}` }); }
        catch (err) { toast(err.message, "error"); }
      } })),
      list.length ? "-" : null,
      ...list.map((b) => ({ label: `Delete ${b.name}`, icon: "✕", click: async () => {
        if (await confirmDlg("Delete the baseline", `Delete the baseline "${b.name}"?`, "Delete", true)) { await api("trace/baseline_delete", { name: b.name }); toast("Deleted", "ok"); }
      } })),
      !list.length ? { label: "(no baselines yet)", disabled: true } : null,
    ].filter(Boolean));
  };
  const btnBase = h("button.btn.sm.tr-baselines", { type: "button", title: "Baselines: lists of events kept under a name – compare with one in a click (also as the baseline of the warnings)", on: { click: baselineMenu } }, "Baselines ▾");
  const btnStats = h("button.btn.sm.tr-statsbtn", { type: "button", title: "Statistics: the statements grouped by their text without the values – runs, total / average / longest time, rows, reads",
    on: { click: () => setStats(!statsOn) } }, "Σ Statistics");
  const bar = h("div.tr-bar", kindSel, textInput, groupChip, fileChip, cmpChip, inp("user", "User", "text", "8em"), inp("prog", "Program", "text", "9em"),
    h("label.tr-ms", inp("ms", "0", "number", "5.5em"), h("span.muted", "ms or more")),
    h("label.tr-ms", { title: slowInp.title }, h("span.muted", "⚠ slower by"), slowInp, h("span.muted", "%")),
    h("span.tr-sp"), count, btnStats, btnCompare, btnBase, btnOpen, btnPause,
    h("button.btn.sm", { type: "button", title: "Empty the list", on: { click: () => { all = []; held = []; current = null; put(detail, h("div.muted.tool-note", empty)); redraw(); } } }, "Clear"),
    h("button.btn.sm", { type: "button", title: "Save the events in the list (with the filter): .log = the text the server sent, .csv = a table – or the statistics", on: { click: save } }, "Save…"));
  put(detail, h("div.muted.tool-note", empty));
  counts(0);
  const split = h("div.tr-split", scroller, detail);
  return { el: h("div.tr-events", bar, trendBox, split, statsBox), push, all: () => all };
}

function withParams(e) {
  if (!e.params?.length) return e.sql;
  return `${e.sql}\n\n/* parameters:\n${e.params.map((p) => "   " + p.replace(/\*\//g, "* /")).join("\n")}\n*/`;
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text || ""); toast("Copied", "ok", 1500); } catch { toast("The browser did not allow copying", "error"); }
}

// ------------------------------------------------------------------ step: live trace
function liveStep() {
  return {
    id: "live", title: "Live trace", next: "Audit →", always: true,
    sub: (w) => (w.s.live?.running ? "running" : w.s.live?.total ? plural(w.s.live.total, "event") : ""),
    render: (page, w) => {
      w.s.live?.stop();
      const list = eventList(w, { name: "trace", empty: "Choose an event to see its details." });
      const state = h("div.tr-state");
      const cfgBox = h("details.tr-cfg", h("summary", "Trace configuration"), h("pre.tr-code.small", ""));
      const live = w.s.live = { running: false, total: 0, trace: null, since: 0, timer: null };
      const btnStop = h("button.btn.sm.danger.tr-stop", { type: "button", on: { click: () => (live.running ? live.stop() : start()) } }, "■ Stop");
      const t0 = { at: 0 };
      const drawState = (err) => {
        btnStop.textContent = live.running ? "■ Stop" : "▶ Start again";
        btnStop.classList.toggle("danger", live.running);
        btnStop.classList.toggle("primary", !live.running);
        const secs = live.running ? Math.round((Date.now() - t0.at) / 1000) : live.secs || 0;
        const scope = w.s.scope === "one" ? `connection #${w.s.att?.id} (${w.s.att?.user})` : w.s.scope === "own" ? "the connection of this program" : "all connections";
        put(state, h(`span.tr-dot${live.running ? ".on" : ""}`), h("b", live.running ? "Tracing" : live.error ? "Stopped with an error" : live.trace ? "Stopped" : "Starting…"),
          h("span.muted", ` · ${sideName(w, "src")} · ${scope}${live.trace ? ` · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : ""}${live.session ? ` · session ${live.session}` : ""}`),
          live.dropped ? badge(`${fmtN(live.dropped)} early events no longer kept`, "warn") : null, btnStop);
        if (err) w.status(err, "err");
        w.ctx.busy?.(live.running);
        w.refresh();
      };
      const poll = async () => {
        if (!live.trace || !page.isConnected && !live.running) return;
        try {
          const r = await api("trace/events", { trace: live.trace, since: live.since }, { raw: true });
          if (r.events?.length) { live.since = r.events[r.events.length - 1].n; list.push(r.events); }
          live.total = r.total || 0;
          live.dropped = r.dropped || 0;
          if (!r.running && live.running) {
            live.running = false; live.secs = Math.round((Date.now() - t0.at) / 1000);
            live.error = r.error;
            drawState(r.error ? `The trace stopped: ${r.error}` : "");
          } else if (live.running) drawState();
          if (r.events?.length >= 2000) { live.timer = setTimeout(poll, 50); return; }
        } catch (e) { /* the next poll tries again */ }
        if (live.running) live.timer = setTimeout(poll, 700);
      };
      const start = async () => {
        clearTimeout(live.timer);
        live.error = null; live.trace = null; live.since = 0;
        drawState();
        try {
          const r = await api("trace/start", { conn: w.s.src.cid, scope: w.s.scope, connection_id: w.s.att?.id, opts: w.s.opts });
          live.trace = r.trace; live.session = r.session_id; live.running = true; t0.at = Date.now();
          cfgBox.querySelector("pre").textContent = r.config;
          w.status("");
          drawState();
          poll();
        } catch (e) { live.error = e.message; drawState(e.message); }
      };
      live.stop = (quiet) => {
        clearTimeout(live.timer);
        if (live.trace && live.running) api("trace/stop", { trace: live.trace }).catch(() => {});
        if (live.running) { live.running = false; live.secs = Math.round((Date.now() - t0.at) / 1000); }
        // the last events that were already sent
        if (!quiet && live.trace) setTimeout(() => api("trace/events", { trace: live.trace, since: live.since }, { raw: true })
          .then((r) => { if (r.events?.length) { live.since = r.events[r.events.length - 1].n; list.push(r.events); } }).catch(() => {}), 600);
        if (!quiet && page.isConnected) drawState(); else w.ctx.busy?.(false);
      };
      // another window takes the running trace over (Open in a new window): the server goes on sending its events there
      live.handoff = () => ({ trace: live.trace, session: live.session, t0: t0.at, config: cfgBox.querySelector("pre").textContent,
        running: live.running, secs: live.secs || 0, error: live.error || null });
      live.detach = () => { clearTimeout(live.timer); live.running = false; live.detached = true; };
      add(page, h("div.tr-live", state, list.el, cfgBox));
      const at = w.s.attach;
      if (at?.trace) {
        delete w.s.attach;
        live.trace = at.trace; live.session = at.session; live.running = at.running !== false; t0.at = at.t0 || Date.now();
        live.secs = at.secs || 0; live.error = at.error || null;
        cfgBox.querySelector("pre").textContent = at.config || "";
        drawState();
        poll().then(() => drawState());              // (all its events the server still keeps – also of a stopped trace)
      } else start();
    },
    // leaving the step stops the trace (the events stay in the list)
    leave: (w) => { if (w.s.live?.running) w.s.live.stop(); },
  };
}

// ------------------------------------------------------------------ step: audit
function auditStep() {
  return {
    id: "audit", title: "Audit", noNext: true, always: true,
    sub: (w) => (w.s.auditSt ? (w.s.auditSt.enabled ? "on" : "off") : ""),
    leave: (w) => { w.s.audit?.stop(); },
    render: async (page, w) => {
      w.s.audit?.stop();
      const host = h("div.tr-audit");
      add(page, lead("The system audit: the Firebird server itself writes the events of the database to a log file, from its start on – also when this program is not running. It is switched on in the server's configuration (firebird.conf) and takes effect when the Firebird server is started again. The log is shown here as it grows."), host);
      const tail = w.s.audit = { timer: null, key: null, since: 0, stop() { clearTimeout(this.timer); this.timer = null; } };
      let list = null, logInput = null;
      const status = async () => {
        put(host, h("div.muted.tool-note", "Reading the configuration of the server…"));
        let st;
        try { st = w.s.auditSt = await api("audit/status", { conn: w.s.src.cid, opts: w.s.opts }); }
        catch (e) { put(host, h("div.tool-note.err", e.message)); return; }
        w.refresh();
        draw(st);
      };
      const act = async (path, body, msg) => {
        try {
          const r = await w.withBusy(msg, () => api(path, { conn: w.s.src.cid, ...body }));
          w.s.auditDone = r;
          toast(path.endsWith("enable") ? "The audit is switched on in the configuration – restart the Firebird server" : "The audit is switched off in the configuration – restart the Firebird server", "ok", 6000);
          await status();
        } catch (e) { w.s.auditErr = e.message; await status(); }
      };
      const draw = (st) => {
        tail.stop();
        const setup = st.setup_text ? h("details.tr-setup", { open: !!w.s.auditErr || !st.writable }, h("summary", "Configuration to add by hand"),
          h("pre.tr-code.small", st.setup_text), h("button.btn.sm", { type: "button", on: { click: () => copy(st.setup_text) } }, "Copy")) : null;
        if (!st.local) {
          put(host, h("div.ex-card.wide", h("div.export-h", "Audit"),
            h("div.tool-note.warn", "The server is on another computer: its configuration and log can be changed and read only there. Put this in the server's configuration and restart it:"),
            h("pre.tr-code.small", st.setup_text || ""), h("button.btn.sm", { type: "button", on: { click: () => copy(st.setup_text) } }, "Copy"),
            h("div.muted.tool-note", "The live trace (previous step) works without it.")));
          return;
        }
        logInput = h("input.input.tr-logpath", { value: w.s.auditLog || st.logs?.[0]?.path || st.default_log, spellcheck: false });
        logInput.addEventListener("input", () => { w.s.auditLog = logInput.value; });
        const restartNote = w.s.auditDone ? h("div.tool-note.warn.tr-restart", "⟳ The change takes effect when the Firebird server is started again (Windows: the service “Firebird Server” in Services; Linux: e.g. sudo systemctl restart firebird).") : null;
        const ours = st.ours;
        put(host,
          h("div.ex-card.wide.tr-auditcard",
            h("div.export-h", "Audit of the server ", st.enabled ? badge("on", "ok") : badge("off", "muted")),
            h("div.tr-fields",
              h("div.tr-f", h("span.muted", "firebird.conf"), h("span", st.firebird_conf, st.writable ? null : badge("read only", "warn"))),
              st.enabled ? h("div.tr-f", h("span.muted", "Audit configuration"), h("span", st.config_file, ours ? null : badge("not made by Datakrator", "info"))) : null,
              ...(st.logs || []).map((l) => h("div.tr-f", h("span.muted", "Log"), h("span", l.path, " ",
                l.exists ? h("small.muted", `${fmtN(l.size)} bytes · ${l.modified || ""}`) : h("span.tr-wait", badge("not written yet – the server was not restarted?", "warn")))))),
            w.s.auditErr ? h("div.tool-note.err", w.s.auditErr) : null,
            restartNote,
            h("div.tr-auditact",
              h("label.field.tool-field", h("span", "Log file"), logInput),
              h("button.btn.primary.tr-enable", { type: "button", title: "Writes dbw_audit.conf next to firebird.conf (with the events chosen in the step Events) and sets AuditTraceConfigFile; firebird.conf is copied to firebird.conf.dbw-backup first",
                on: { click: () => { w.s.auditErr = null; act("audit/enable", { opts: w.s.opts, log: logInput.value }, "Writing the configuration…"); } } }, st.enabled ? "Write the configuration again" : "Switch on for this database"),
              st.enabled ? h("button.btn.danger.tr-disable", { type: "button", on: { click: () => { w.s.auditErr = null; act("audit/disable", {}, "Writing the configuration…"); } } }, "Switch off") : null,
              h("button.btn", { type: "button", on: { click: () => { w.s.auditErr = null; status(); } } }, "↻ Refresh")),
            h("div.muted.tool-note", "The events of the step Events are written in the log. The server may change its configuration only as the administrator (root / Administrator); without that permission copy the configuration below and let the administrator add it.")),
          setup);
        const readable = st.logs || [];          // a log that is not there yet is shown when the server writes it
        if (st.enabled && readable.length) {
          list = eventList(w, { name: "audit", empty: "The last part of the log and new events as the server writes them." });
          const info = h("div.tr-state", h("span.tr-dot.on"), h("b", "Log"), h("span.muted", ` · ${readable[0].path}`),
            readable[0].exists ? null : h("small.muted.tr-wait", " – waiting for the server to write it (after its restart)"));
          add(host, h("div.tr-live.tr-auditlive", info, list.el));
          tail.path = readable[0].path; tail.key = null; tail.since = 0;
          const poll = async () => {
            if (!page.isConnected || !tail.path) return;
            try {
              const r = await api("audit/read", { conn: w.s.src.cid, path: tail.path, tail: tail.key, since: tail.since }, { raw: true });
              if (r.error && !r.events) throw new Error(r.error);
              tail.key = r.tail;
              if (r.events?.length) { tail.since = r.events[r.events.length - 1].n; list.push(r.events); host.querySelectorAll(".tr-wait, .tr-restart").forEach((x) => x.remove()); }
              if (r.error) put(info, h("span.tr-dot"), h("span.tool-note.err", r.error));
            } catch (e) { put(info, h("span.tr-dot"), h("span.tool-note.err", e.message)); return; }
            tail.timer = setTimeout(poll, 1000);
          };
          poll();
        }
      };
      await status();
    },
  };
}
