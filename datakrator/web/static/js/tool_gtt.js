// Firebird GTT mirror: the rows of a global temporary table of another connection. A trace session follows the
// connection and the mirror repeats its changes of the table in a connection of its own (see core/fbgtt.py).
// Steps: Database · Table · Connection · Mirror
import { h, api, toast, confirmDlg } from "./util.js";
import { fileDialog } from "./filedlg.js";
import { dbStep, sideName, sideConn, put, add, lead, fmtN, plural, badge } from "./wizard.js";

const qid = (n) => (/^[A-Z][A-Z0-9_$]*$/.test(n) ? n : `"${n.replace(/"/g, '""')}"`);
const progName = (p) => (p || "").split(/[\\/]/).pop();
const timeOf = (ts) => (ts || "").slice(11, 19);
const oneLine = (s) => (s || "").replace(/\s+/g, " ").trim();
const KIND = { preserve: "ON COMMIT PRESERVE ROWS", delete: "ON COMMIT DELETE ROWS" };
const KIND_HINT = { preserve: "rows of the connection – they stay until it closes", delete: "rows of the transaction – gone at its end" };

async function copy(text) {
  try { await navigator.clipboard.writeText(text || ""); toast("Copied", "ok", 1500); } catch { toast("The browser did not allow copying", "error"); }
}
function withParams(e) {
  if (!e.params?.length) return e.sql;
  return `${e.sql}\n\n/* parameters:\n${e.params.map((p) => "   " + p.replace(/\*\//g, "* /")).join("\n")}\n*/`;
}

export function gttTool(w) {
  w.setSteps([
    dbStep({
      single: true, intro: "Choose the Firebird database. The rows of a global temporary table belong to the connection (or transaction) that wrote them – no other connection can read them. The mirror follows one connection with a trace session and repeats its changes of the table in a connection of its own.",
      valid: (w) => (sideConn(w, "src")?.driver !== "firebird" ? "The GTT mirror is available for Firebird databases" : null),
    }),
    tableStep(),
    connStep(),
    mirrorStep(),
  ]);
  w.dispose = () => w.s.mirror?.stop(true);
}

// ------------------------------------------------------------------ step: table
function tableStep() {
  return {
    id: "table", title: "Table",
    sub: (w) => w.s.table || "",
    render: async (page, w) => {
      const list = h("div.gt-tables"), anal = h("div.gt-anal");
      add(page, lead("The global temporary table to mirror. Below: what the mirror can repeat – a statement that would change something outside the mirror's own copy (generators, procedures, triggers that write to other tables) is not repeated, it is only reported."),
        h("div.gt-tablepick", list, anal));
      const drawAnal = async () => {
        if (!w.s.table) { put(anal, h("div.muted.tool-note", "Choose a table.")); return; }
        put(anal, h("div.muted.tool-note", "Reading the table…"));
        try { w.s.info = await api("gtt/analyze", { conn: w.s.src.cid, table: w.s.table }); }
        catch (e) { put(anal, h("div.tool-note.err", e.message)); w.s.info = null; w.refresh(); return; }
        const i = w.s.info;
        const unsafe = Object.entries(i.unsafe || {});
        put(anal, h("div.ex-card.wide",
          h("div.export-h", i.table, " ", badge(KIND[i.kind], "info")),
          h("div.muted.tool-note", KIND_HINT[i.kind]),
          h("div.tr-fields",
            h("div.tr-f", h("span.muted", "Columns"), h("span", i.columns.join(", "))),
            i.identity.length ? h("div.tr-f", h("span.muted", "Identity"), h("span", i.identity.join(", "), h("small.muted", " – an INSERT without a value for it is not repeated (it would take a value of the generator)"))) : null,
            h("div.tr-f", h("span.muted", "Triggers"), h("span", i.triggers.length ? i.triggers.map((t) => h("div.gt-trig", h("b", t.name), h("small.muted", ` ${t.when} ${t.actions.join(", ")}${t.inactive ? " · inactive" : ""}`),
              t.unsafe.length ? badge(t.unsafe.join(", "), "warn") : badge("repeated in the mirror", "ok"))) : "none"))),
          unsafe.length ? h("div.tool-note.warn.gt-unsafe", h("b", "Not repeated: "), unsafe.map(([a, why]) => `${a.toUpperCase()} (${why.join("; ")})`).join(" · "),
            " – such statements are listed as skipped and the picture may differ from the original.") : null,
          i.writers.length ? h("div.tool-note.gt-writers", h("b", "Also written by: "), i.writers.map((x) => `${x.type} ${x.name}${x.table ? ` (on ${x.table})` : ""}`).join(", "),
            " – the trace does not show the statements inside procedures and triggers; when they change the table, the mirror reports it (the statistics of the statement) but can not repeat it.") : null));
        w.refresh();
      };
      put(list, h("div.muted.tool-note", "Reading…"));
      let tables = [];
      try { tables = (await api("gtt/list", { conn: w.s.src.cid })).tables; }
      catch (e) { put(list, h("div.tool-note.err", e.message)); return; }
      if (!tables.length) { put(list, h("div.tool-empty", "The database has no global temporary tables")); return; }
      w.s.table ||= tables.find((t) => t.name === w.recall("table"))?.name || "";
      const draw = () => put(list, h("div.tool-rows", h("table.tool-grid.gt-tgrid",
        h("thead", h("tr", h("th", "Table"), h("th", "Rows belong to"), h("th", "Columns"))),
        h("tbody", tables.map((t) => h(`tr${w.s.table === t.name ? ".on" : ""}`, { on: { click: () => { w.s.table = t.name; w.remember("table", t.name); draw(); drawAnal(); w.refresh(); } } },
          h("td", h("b", t.name)), h("td", t.kind === "preserve" ? "the connection" : "the transaction"), h("td.num", String(t.columns))))))));
      draw();
      drawAnal();
    },
    valid: (w) => (!w.s.table ? "Choose a table" : !w.s.info ? "Reading the table…" : null),
  };
}

// ------------------------------------------------------------------ step: connection
function connStep() {
  return {
    id: "conn", title: "Connection",
    sub: (w) => (w.s.scope === "own" ? "this program" : w.s.att ? `#${w.s.att.id} ${w.s.att.user}` : ""),
    render: async (page, w) => {
      w.s.scope ||= "one";
      const list = h("div.tr-atts");
      const radios = h("div.tool-radios");
      let draw = () => {
        put(radios, ...[["one", "A connection of the database", "Chosen from the connections that are open now"],
          ["own", "This program", "The connection of Datakrator (what its SQL editor writes to the table)"]].map(([v, label, hint]) =>
          h(`label.tool-radio${w.s.scope === v ? ".on" : ""}`, h("input", { type: "radio", name: "gt-scope", value: v, checked: w.s.scope === v, on: { change: () => { w.s.scope = v; draw(); w.refresh(); } } }),
            h("span", h("b", label), h("small", hint)))));
        put(list, h("div.tr-atts-h", h("b", "Open connections"), h("small.muted", w.s.atts ? ` ${w.s.atts.length}` : ""), h("button.btn.sm", { type: "button", on: { click: load } }, "↻ Refresh")),
          !w.s.atts ? h("div.muted.tool-note", "Reading…") : !w.s.atts.length ? h("div.tool-empty", "No other connections") :
            h("div.tool-rows", h("table.tool-grid.tr-attgrid",
              h("thead", h("tr", ["#", "User", "Role", "Program", "Address", "Connected", "Running"].map((x) => h("th", x)))),
              h("tbody", w.s.atts.map((a) => h(`tr${w.s.scope === "one" && w.s.att?.id === a.id ? ".on" : ""}${w.s.scope === "one" ? "" : ".dim"}`, {
                on: { click: () => { w.s.scope = a.main ? "own" : "one"; w.s.att = a.main ? null : a; draw(); w.refresh(); } },
              }, h("td.num", String(a.id)), h("td", a.user), h("td", a.role || ""), h("td", progName(a.process), a.main ? badge("this program", "info") : null, a.pid ? h("small.muted", ` pid ${a.pid}`) : null),
                h("td", a.remote), h("td", a.since), h("td.num", a.active ? String(a.active) : "")))))));
      };
      const load = async () => {
        w.s.atts = null; draw();
        try { w.s.atts = (await api("trace/attachments", { conn: w.s.src.cid })).attachments; }
        catch (e) { w.s.atts = []; w.status(e.message, "err"); }
        if (w.s.att) w.s.att = w.s.atts.find((a) => a.id === w.s.att.id) || null;
        draw(); w.refresh();
      };
      w.s.target ||= w.recall("target") || "workbench";
      if (w.s.clear === undefined) w.s.clear = w.recall("clear") !== "0";
      const target = h("div.ex-card.wide.gt-target");
      const drawTarget = () => {
        const own = w.s.scope === "own";
        const opt = (v, label, hint) => h(`label.tool-radio${w.s.target === v && !own ? ".on" : ""}${own ? ".dis" : ""}`,
          h("input", { type: "radio", name: "gt-target", value: v, checked: w.s.target === v && !own, disabled: own, on: { change: () => { w.s.target = v; w.remember("target", v); drawTarget(); } } }),
          h("span", h("b", label), h("small", hint)));
        put(target, h("div.export-h", "Mirrored rows go to"),
          own ? h("div.muted.tool-note", "The rows of this program's own connection are already in Datakrator – the mirror uses a connection of its own.") : null,
          h("div.tool-radios", opt("workbench", "The connection of Datakrator", `The SQL editor, the data of the table and the other tools see them – e.g. SELECT * FROM ${w.s.table || "the table"}${w.s.info?.kind === "delete" ? ". An ON COMMIT DELETE ROWS table keeps rows only inside a transaction: they can be queried in the mirror view (SQL on the picture)" : " (the committed rows)"}`),
            opt("separate", "A connection of its own", "Only in the mirror view – the data of Datakrator's connection is not touched")),
          w.s.target === "workbench" && !own ? h("label.tool-check.gt-clear", h("input", { type: "checkbox", checked: w.s.clear, on: { change: (e) => { w.s.clear = e.target.checked; w.remember("clear", e.target.checked ? "1" : "0"); } } }),
            h("span", "Delete the rows Datakrator's connection already has in the table when the mirror starts")) : null);
      };
      const draw0 = draw;
      draw = () => { draw0(); drawTarget(); };
      add(page, lead("The connection whose temporary rows to mirror. Following another user's connection needs SYSDBA, the owner of the database or the TRACE_ANY_ATTACHMENT privilege. The mirror starts empty: rows written before it starts are not known (it says so when the connection already wrote to the table)."),
        h("div.ex-card.wide", radios), list, target);
      draw();
      load();
    },
    valid: (w) => (w.s.scope === "one" && !w.s.att ? "Choose the connection to follow" : null),
  };
}

// ------------------------------------------------------------------ step: mirror
function mirrorStep() {
  return {
    id: "mirror", title: "Mirror", noNext: true, always: true,
    sub: (w) => (w.s.mirror?.running ? "running" : ""),
    leave: (w) => { if (w.s.mirror?.running) w.s.mirror.stop(); },
    render: (page, w) => {
      w.s.mirror?.stop(true);
      const M = w.s.mirror = { running: false, id: null, since: 0, view: null, have: null, timer: null, log: [], prev: new Map(), shownView: null };
      const state = h("div.tr-state");
      const tras = h("div.gt-tras");
      const dataHead = h("div.gt-datahead");
      const dataBody = h("div.tool-rows.gt-data");
      const logBody = h("tbody");
      const logBox = h("div.tool-rows.gt-log", h("table.tool-grid.gt-loggrid", h("thead", h("tr", ["Time", "Tra.", "", "Statement / event", "Original", "Mirror"].map((x) => h("th", x)))), logBody));
      const detail = h("div.gt-detail.muted.tool-note", "Choose a line of the log to see the statement.");
      const btn = h("button.btn.sm.tr-stop", { type: "button", on: { click: () => (M.running ? M.stop() : start()) } });
      const t0 = { at: 0 };
      let last = {};
      const drawState = () => {
        btn.textContent = M.running ? "■ Stop" : "▶ Start again";
        btn.classList.toggle("danger", M.running); btn.classList.toggle("primary", !M.running);
        const who = w.s.scope === "own" ? "this program" : `#${w.s.att?.id} ${w.s.att?.user || ""} ${progName(w.s.att?.process)}`;
        const secs = M.running ? Math.round((Date.now() - t0.at) / 1000) : M.secs || 0;
        put(state, h(`span.tr-dot${M.running ? ".on" : ""}`), h("b", M.running ? "Mirroring" : last.closed ? "The connection was closed" : M.error ? "Stopped with an error" : M.id ? "Stopped" : "Starting…"),
          h("span.muted", ` · ${w.s.table} · connection ${who} · ${KIND[w.s.info?.kind] || ""}${M.id ? ` · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : ""}`),
          M.id ? (last.differs ? badge(`${plural(last.differs, "difference")} – the picture may differ`, "warn") : badge("matches the original", "ok")) : null,
          M.shared ? badge("in Datakrator's connection", "info") : null,
          M.shared && (last.kind || w.s.info?.kind) === "preserve" ? h("button.btn.sm.gt-sqled", { type: "button", title: "The committed rows of the mirror in a SQL editor of this connection",
            on: { click: () => w.ctx.openQuery(w.s.src.cid, `SELECT * FROM ${qid(w.s.table)}`) } }, "Open in SQL editor") : null, btn);
        w.ctx.busy?.(M.running);
      };
      const drawTras = () => {
        const list = last.transactions || [];
        const kind = last.kind || w.s.info?.kind;
        const item = (key, label, sub, cls = "") => h(`button.gt-tra${cls}${last.view === key ? ".on" : ""}`, { type: "button", on: { click: () => { M.view = key; M.have = null; poll(true); } } }, h("b", label), sub ? h("small", sub) : null);
        put(tras, h("div.gt-trash", "Picture of"),
          kind === "preserve" ? item("committed", "Committed rows", "what the connection keeps") : null,
          ...list.slice().reverse().map((t) => item(String(t.id), `Transaction ${t.id}`, `${t.state}${t.changes ? ` · ${plural(t.changes, "change")}` : ""} · ${t.since}`, t.state === "active" ? ".gt-act" : ".done")),
          !list.length && kind === "delete" ? h("div.muted.tool-note", "No transaction yet – the rows of a transaction are shown while it is open.") : null);
        tras.querySelectorAll(".gt-tra.done").forEach((b) => { b.disabled = true; b.title = "A finished transaction – its changes are in the committed rows or were rolled back"; });
      };
      const sqlText = h("textarea.input.gt-sqltext", { rows: 3, spellcheck: false, placeholder: "SELECT … FROM table JOIN …   (Ctrl+Enter)" });
      const sqlOut = h("div.tool-rows.gt-sqlout");
      const sqlRun = async () => {
        const sql = sqlText.value.trim();
        if (!sql) return;
        put(sqlOut, h("div.muted.tool-note", "Running…"));
        try {
          const r = await api("gtt/query", { mirror: M.id, view: M.view || last.view, sql });
          put(sqlOut, h("div.gt-sqlinfo.muted", `${plural(r.rows.length, "row")}${r.more ? " (first 1000)" : ""} · in ${r.view === "committed" ? "the committed rows" : `transaction ${r.view}`}`),
            !r.rows.length ? h("div.tool-empty", "No rows") : h("table.tool-grid.gt-grid", h("thead", h("tr", r.columns.map((c) => h("th", c)))),
              h("tbody", r.rows.map((row) => h("tr", row.map((v) => (v === null ? h("td.null", "NULL") : h("td", v.length > 200 ? v.slice(0, 200) + "…" : v))))))));
        } catch (e) { put(sqlOut, h("div.tool-note.err", e.message)); }
      };
      sqlText.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sqlRun(); } });
      if (!sqlText.value) sqlText.value = `SELECT * FROM ${qid(w.s.table)}`;
      const sqlBox = h("div.gt-sqlbox", { hidden: true }, h("div.gt-sqlrow", sqlText,
        h("div.gt-sqlbtns", h("button.btn.sm.primary", { type: "button", on: { click: sqlRun } }, "▶ Run"),
          h("button.btn.sm", { type: "button", title: "The same query in a SQL editor of Datakrator's connection (it sees only the committed rows)", on: { click: () => w.ctx.openQuery(w.s.src.cid, sqlText.value) } }, "To SQL editor"))),
        h("div.muted.gt-sqlnote", "Read only: one SELECT, run in the transaction of the picture shown above."), sqlOut);
      const clearRows = async () => {
        if (!await confirmDlg("Delete rows", `Delete the committed rows of ${w.s.table} in Datakrator's connection? The original is not changed.`, "Delete", true)) return;
        try { const r = await api("gtt/clear", { mirror: M.id }); toast(`Deleted ${plural(r.deleted, "row")}`, "ok", 2500); M.have = null; poll(); }
        catch (e) { toast(e.message, "error", 6000); }
      };
      const drawData = (r) => {
        const cols = r.columns || [];
        const now = new Map(r.rows.map((x) => [x.key, JSON.stringify(x.values)]));
        const sameView = M.shownView === r.view;
        const viewName = r.view === "committed" ? "committed rows" : r.view === "none" ? "no open transaction" : `transaction ${r.view}`;
        put(dataHead, h("b", viewName), h("span.muted", ` · ${plural(r.rows.length, "row")}${r.more ? " (first 2000)" : ""}`), h("span.tr-sp"),
          h(`button.btn.sm.gt-sqlbtn${M.sqlOn ? ".on" : ""}`, { type: "button", title: "Run a SELECT in this picture – also on rows that are not committed and on ON COMMIT DELETE ROWS tables, joined with any table",
            on: { click: (ev) => { M.sqlOn = !M.sqlOn; sqlBox.hidden = !M.sqlOn; ev.currentTarget.classList.toggle("on", M.sqlOn); if (M.sqlOn) sqlText.focus(); } } }, "SQL on the picture"),
          M.shared ? h("button.btn.sm.gt-clearbtn", { type: "button", title: "Delete the committed rows of the table in Datakrator's connection", on: { click: clearRows } }, "Delete rows") : null);
        if (r.view === "none") { put(dataBody, h("div.tool-empty", "The rows of an ON COMMIT DELETE ROWS table exist only inside a transaction – they appear when the connection starts writing.")); M.shownView = r.view; return; }
        put(dataBody, !r.rows.length ? h("div.tool-empty", "No rows") : h("table.tool-grid.gt-grid",
          h("thead", h("tr", cols.map((c) => h("th", c)))),
          h("tbody", r.rows.map((x) => h(`tr${sameView && !M.prev.has(x.key) ? ".gt-new" : sameView && M.prev.get(x.key) !== now.get(x.key) ? ".gt-chg" : ""}`,
            x.values.map((v) => (v === null ? h("td.null", "NULL") : h("td", v.length > 200 ? v.slice(0, 200) + "…" : v))))))));
        M.prev = now; M.shownView = r.view;
      };
      const ICON = { forced: ["▶", "ok"], ok: ["✓", "ok"], skipped: ["⤼", "warn"], error: ["✕", "err"], differs: ["≠", "warn"], missed: ["!", "warn"] };
      const addLog = (entries) => {
        const stick = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 40;
        for (const e of entries) {
          M.log.push(e);
          const ic = e.kind === "note" ? (e.level === "warn" ? ["!", "warn"] : e.level === "err" ? ["✕", "err"] : e.level === "tra" ? ["↵", "muted"] : ["i", "muted"]) : ICON[e.status] || ["", ""];
          const tr = h(`tr.gl-${e.kind === "note" ? e.level : e.status}`, { on: { click: () => show(e, tr) } },
            h("td.tr-t", timeOf(e.ts)), h("td.num", e.tra ? String(e.tra) : ""), h(`td.gt-ic.${ic[1]}`, ic[0]),
            h("td.tr-sql", oneLine(e.kind === "note" ? e.text : e.sql).slice(0, 240), e.kind !== "note" && e.text ? h("small.gt-why", ` – ${e.text}`) : null),
            h("td.num", e.orig === null || e.orig === undefined ? "" : String(e.orig)), h("td.num", e.mirror === null || e.mirror === undefined ? "" : String(e.mirror)));
          e.row = tr;
          logBody.append(tr);
          // a statement run on request: its original line is done
          const orig = e.ref ? M.log.find((x) => x.n === e.ref) : null;
          if (orig && (e.status === "forced" || e.status === "differs")) {
            orig.done = true;
            orig.row?.classList.add("gl-done");
            if (orig.row?.classList.contains("on")) show(orig, orig.row);
          }
        }
        while (logBody.children.length > 3000) logBody.firstChild.remove();
        if (stick) logBox.scrollTop = logBox.scrollHeight;
      };
      const show = (e, tr) => {
        logBody.querySelectorAll("tr.on").forEach((x) => x.classList.remove("on")); tr.classList.add("on");
        detail.classList.remove("muted", "tool-note");
        put(detail, e.kind === "note" ? h("div", e.text) : [
          h("div.tool-dhead", h("div", h("b", { skipped: "Not repeated", error: "Failed in the mirror", differs: "Repeated – a different number of rows", missed: "Not seen by the mirror", ok: "Repeated", forced: "Run on request" }[e.status] || ""),
            e.text ? h("span.muted", ` · ${e.text}`) : null),
          h("div.gt-dbtns", e.runnable && !e.done ? h("button.btn.sm.gt-run", { type: "button", disabled: !M.running,
            title: M.running ? "Run the statement in the mirror anyway" : "Start the mirror again to run statements", on: { click: () => runIt(e) } }, e.status === "error" ? "▶ Run again" : "▶ Run") : null,
          e.done ? badge("run on request", "ok") : null,
          e.sql ? h("button.btn.sm.primary", { type: "button", on: { click: () => w.ctx.openQuery(w.s.src.cid, withParams(e)) } }, "Open in SQL editor") : null,
            h("button.btn.sm", { type: "button", on: { click: () => copy(withParams(e)) } }, "Copy"))),
          h("pre.tr-code", e.sql || ""), e.params?.length ? h("pre.tr-code.small", e.params.join("\n")) : null]);
      };
      const runIt = async (e) => {
        const why = e.status === "skipped" ? `It was not repeated because ${e.text}. Running it can change data outside the mirror – such changes are real and are committed with the transaction.`
          : e.status === "missed" ? `The table was changed inside this statement (a procedure or a trigger) – the mirror could not repeat it. Running the whole statement in the mirror repeats everything it does – also outside the table, e.g. in permanent tables.`
          : `It failed in the mirror: ${e.text}.`;
        const later = M.log.some((x) => x.n > e.n && x.kind === "stmt" && x.status === "ok") ? " Statements that came after it were already repeated, so the order differs from the original." : "";
        if (!await confirmDlg("Run in the mirror", `${why}${later} Run the statement in the mirror (transaction ${e.tra})?`, "Run", e.status !== "error")) return;
        try {
          const r = await api("gtt/run", { mirror: M.id, n: e.n });
          toast(`Run in the mirror: ${r.rows === null ? "done" : plural(r.rows, "row")}${r.match ? "" : " – a different number of rows than in the original"}`, r.match ? "ok" : "warn", 4000);
          M.have = null;
          poll();
        } catch (ex) { toast(ex.message, "error", 7000); poll(); }
      };
      const poll = async (now) => {
        clearTimeout(M.timer);
        if (!M.id) return;
        try {
          const r = await api("gtt/state", { mirror: M.id, since: M.since, view: M.view, have: M.have }, { raw: true });
          if (r.log?.length) { M.since = r.log[r.log.length - 1].n; addLog(r.log); }
          last = r;
          if (!r.same && r.columns) { drawData(r); M.have = [r.version, r.view]; }
          drawTras();
          if (r.error) { M.error = r.error; w.status(r.error, "err"); }
          if (!r.running && M.running) { M.running = false; M.secs = Math.round((Date.now() - t0.at) / 1000); }
          drawState();
        } catch (e) { /* the next poll tries again */ }
        if (M.running && page.isConnected) M.timer = setTimeout(poll, 800);
        else if (now && page.isConnected) drawTras();
      };
      const start = async () => {
        M.id = null; M.shared = false; M.sqlOn = false; M.error = null; M.since = 0; M.have = null; M.view = null; M.prev = new Map(); M.shownView = null; M.log = [];
        put(logBody); last = {};
        drawState();
        try {
          const r = await api("gtt/start", { conn: w.s.src.cid, table: w.s.table, scope: w.s.scope, connection_id: w.s.att?.id, target: w.s.target, clear: w.s.clear });
          M.id = r.mirror; M.shared = r.shared; M.running = true; t0.at = Date.now();
          w.status("");
          drawState();
          poll();
        } catch (e) { M.error = e.message; w.status(e.message, "err"); drawState(); }
      };
      M.stop = (quiet) => {
        clearTimeout(M.timer);
        if (M.id && M.running) api("gtt/stop", { mirror: M.id }).catch(() => {});
        if (M.running) { M.running = false; M.secs = Math.round((Date.now() - t0.at) / 1000); }
        if (!quiet && page.isConnected) drawState(); else w.ctx.busy?.(false);
      };
      const save = async () => {
        const def = `gtt-${w.s.table}-${new Date().toISOString().slice(0, 19).replace(/[T:]/g, "")}.log`;
        const p = await fileDialog({ mode: "save", title: "Save the log of the mirror", ext: [".log", ".txt"], name: def, recent: false });
        const target = p && typeof p === "object" ? p.path : p;
        if (!target || target === "upload") return;
        const text = M.log.map((e) => e.kind === "note" ? `${e.ts}  ${e.text}` :
          `${e.ts}  TRA ${e.tra || "-"}  ${e.status}${e.text ? ` – ${e.text}` : ""}  original ${e.orig ?? "?"} / mirror ${e.mirror ?? "-"}\n${e.sql}${e.params?.length ? "\n" + e.params.join("\n") : ""}`).join("\n\n") + "\n";
        try { const r = await api("files/write", { kind: "log", path: target, text, overwrite: true }); toast(`Saved ${r.path}`, "ok", 3000); }
        catch (e) { toast(e.message, "error", 6000); }
      };
      add(page, h("div.gt-mirror", state,
        h("div.gt-main", tras, h("div.gt-datawrap", dataHead, sqlBox, dataBody)),
        h("div.gt-logwrap", h("div.gt-loghead", h("b", "Changes"), h("span.muted", " – every statement of the connection that changed the table: repeated (✓), not repeated (⤼), failed (✕), different row count (≠), not seen (!), run on request (▶) – a statement that was not repeated can be run from its details"),
          h("span.tr-sp"), h("button.btn.sm", { type: "button", on: { click: save } }, "Save…")),
        h("div.gt-logsplit", logBox, detail))));
      start();
    },
  };
}
