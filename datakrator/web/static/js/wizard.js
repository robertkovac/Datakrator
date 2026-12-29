// Framework of the tools (Tools menu): a wizard in a tab with a stepper, pages and a footer, and the steps the tools
// share so that they look and work the same way everywhere:
//   dbStep       – source and target database (connection cards, schema, swap)
//   tableStep    – the tables (filter, all / none, counts, matching table in the target, details per table)
//   optionsStep  – option cards from a description
//   runStep      – progress of the run on the server (overall bar, one line per table / object, log, cancel)
// Tools: tool_schema.js, tool_datacmp.js, tool_pump.js, tool_search.js.
import { h, api, toast, storage, dbIcon, confirmDlg, download } from "./util.js";
import { fileDialog } from "./filedlg.js";

/** replace the children of el (null / false / nested arrays allowed) */
export function put(el, ...kids) {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
}
/** append children (null / false / nested arrays allowed) */
export function add(el, ...kids) {
  el.append(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
}
export const fmtN = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString("en-US"));
export const plural = (n, one, many) => `${fmtN(n)} ${n === 1 ? one : (many || one + "s")}`;

// ------------------------------------------------------------------ tool icons (own designs)
const TOOL_ART = {
  schema: ["#2563eb", '<rect x="5" y="7" width="9" height="12" rx="2"/><rect x="18" y="13" width="9" height="12" rx="2"/><path d="M8 11h3M8 14h3M21 17h3M21 20h3M14 11h2.5a1.5 1.5 0 011.5 1.5V14"/>'],
  datacmp: ["#0f766e", '<path d="M6 9h20M6 15h20M6 21h20"/><path d="M12 6v18M20 6v18" opacity=".55"/><circle cx="23.5" cy="21.5" r="4.2" fill="currentColor" stroke="none" opacity=".95"/><path d="M21.8 21.6l1.2 1.2 2.3-2.4" stroke="#0f766e"/>'],
  pump: ["#7c3aed", '<ellipse cx="10" cy="9" rx="5" ry="2"/><path d="M5 9v9c0 1.1 2.2 2 5 2s5-.9 5-2V9"/><ellipse cx="22" cy="14" rx="5" ry="2"/><path d="M17 14v9c0 1.1 2.2 2 5 2s5-.9 5-2v-9"/><path d="M12 24.5c2 1.6 4.5 1.6 6.5.2M16.6 22.8l2 1.9-2.4 1.2"/>'],
  backup: ["#15803d", '<ellipse cx="14" cy="8" rx="7" ry="2.6"/><path d="M7 8v11c0 1.4 3.1 2.6 7 2.6M21 8v5"/><path d="M7 13.5c0 1.4 3.1 2.6 7 2.6"/><rect x="18" y="16" width="9" height="10" rx="1.6"/><path d="M22.5 18.5v5M20.5 21.5l2 2 2-2"/>'],
  restore: ["#0369a1", '<ellipse cx="14" cy="8" rx="7" ry="2.6"/><path d="M7 8v11c0 1.4 3.1 2.6 7 2.6M21 8v5"/><path d="M7 13.5c0 1.4 3.1 2.6 7 2.6"/><rect x="18" y="16" width="9" height="10" rx="1.6"/><path d="M22.5 23.5v-5M20.5 20.5l2-2 2 2"/>'],
  structsearch: ["#9333ea", '<rect x="4" y="6" width="9" height="7" rx="1.5"/><rect x="4" y="17" width="9" height="7" rx="1.5"/><path d="M13 9.5h3v11h-3"/><circle cx="21.5" cy="18.5" r="4"/><path d="M24.5 21.5l3 3"/>'],
  gtt: ["#0e7490", '<rect x="3" y="5" width="10" height="14" rx="1.5" stroke-dasharray="2.2 1.6"/><path d="M3 10h10M3 14.5h10"/><rect x="15" y="9" width="10" height="14" rx="1.5"/><path d="M15 14h10M15 18.5h10"/><path d="M9 2.5c4-1.6 9-.8 11.5 3.5M20.5 6l.2-2.8M20.5 6l-2.7-.6"/>'],
  trace: ["#b45309", '<ellipse cx="11" cy="8" rx="6" ry="2.4"/><path d="M5 8v9c0 1.3 2.7 2.4 6 2.4M17 8v3"/><path d="M14 22h2.5l2-5 3 9 2-6 1.2 2H28"/>'],
  import: ["#2f9e44", '<path d="M8 4h9l5 5v6"/><path d="M17 4v5h5"/><path d="M8 4v18h6"/><path d="M11 12h6M11 16h4"/><ellipse cx="23" cy="20" rx="5" ry="2"/><path d="M18 20v5c0 1.1 2.2 2 5 2s5-.9 5-2v-5"/><path d="M13.5 26.5h3M15 25v3" opacity=".001"/>'],
  search: ["#c2410c", '<ellipse cx="13" cy="9" rx="7" ry="2.6"/><path d="M6 9v10c0 1.4 3.1 2.6 7 2.6M20 9v4"/><circle cx="21" cy="20" r="4.3"/><path d="M24.2 23.2l3.3 3.3"/>'],
};
export function toolIcon(id, size = 40) {
  const [color, art] = TOOL_ART[id] || TOOL_ART.schema;
  return h("span.tool-ico", {
    html: `<svg viewBox="0 0 32 32" width="${size}" height="${size}" aria-hidden="true"><rect width="32" height="32" rx="9" fill="${color}"/>` +
      `<g fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" color="#fff">${art}</g></svg>`,
  });
}

export const TOOLS = {
  schema: { title: "Schema compare", desc: "Every difference between the structures of two databases, and the script that makes the target like the source." },
  datacmp: { title: "Data compare", desc: "Rows that are different, missing or extra in the tables of two databases – and their synchronisation." },
  pump: { title: "Data pump", desc: "Copy the data of tables to another database (also another database system), in the right order." },
  backup: { title: "Backup", desc: "Dump of a whole database (or chosen tables) into an SQL script, a ZIP file or a Firebird backup (.fbk)." },
  restore: { title: "Restore", desc: "Create the database again from a dump – into the same or (ZIP) another database system – or from a Firebird backup (.fbk)." },
  structsearch: { title: "Search in structure", desc: "Find tables, views, columns, indexes, keys, triggers, procedures … by their name." },
  gtt: { title: "Firebird GTT mirror", desc: "The rows of a global temporary table of another connection, built while the connection changes them." },
  trace: { title: "Firebird trace & audit", desc: "The statements, connections, transactions and errors of a Firebird database as they happen – and the audit log the server writes." },
  import: { title: "Import from a file", desc: "The sheets of an Excel / Calc workbook or a CSV file into tables of a database – new or existing, with the columns mapped." },
  search: { title: "Search in database", desc: "Find a text or a value in all tables and in the code of views, procedures and triggers." },
};

// ------------------------------------------------------------------ wizard
export class Wizard {
  /** host: element (the tab page); tool: key of TOOLS; ctx: {conns, connect, openQuery, openObject, setTitle} */
  constructor(host, tool, ctx) {
    this.host = host;
    this.tool = tool;
    this.ctx = ctx;
    this.s = {};                    // state of the tool (shared by the steps)
    this.steps = [];
    this.i = 0;
    this.reached = 0;
    this.busy = false;
    this.running = null;            // job id of a running tool
  }

  /** job id of a running tool – the tab shows that it works */
  get running() { return this._running || null; }
  set running(v) { this._running = v; this.ctx?.busy?.(!!v); }

  setSteps(steps) {
    this.steps = steps;
    const info = TOOLS[this.tool];
    this.el = h("div.tool");
    this.stepper = h("div.ex-stepper.tool-stepper");
    this.body = h("div.tool-body");
    this.msg = h("div.tool-msg");
    // the second click of a double click does not go one more step
    const once = (fn) => (e) => { if (e.detail > 1) return; fn(); };
    this.btnBack = h("button.btn", { type: "button", on: { click: once(() => this.back()) } }, "← Back");
    this.btnNext = h("button.btn.primary", { type: "button", on: { click: once(() => this.next()) } }, "Next →");
    this.extra = h("div.tool-extra");
    this.el.append(
      h("div.tool-head", toolIcon(this.tool, 38),
        h("div.tool-ht", h("b", info.title), h("small", info.desc)),
        h("div.tool-head-r", h("button.btn.sm", { type: "button", title: "Start again with the same databases", on: { click: () => this.restart() } }, "↺ Start over"))),
      this.stepper, this.body,
      h("div.tool-foot", this.msg, this.extra, this.btnBack, this.btnNext));
    put(this.host, this.el);
    this.pages = steps.map((st) => h("div.tool-page", { hidden: true, "data-step": st.id }));
    this.body.append(...this.pages);
    this.go(0);
  }

  restart() {
    if (this.running) { toast("The tool is still running", "info"); return; }
    for (const st of this.steps) st.reset?.(this);
    this.reached = 0;
    this.go(0);
  }

  /** a step that is not needed with the current choices (st.skip(w), e.g. the tables of a Firebird backup) */
  skipped(k) { try { return !!this.steps[k]?.skip?.(this); } catch { return false; } }
  /** from step i in direction dir: the first step that is not skipped */
  usable(i, dir) {
    while (i >= 0 && i < this.steps.length && this.skipped(i)) i += dir;
    return i;
  }

  async go(i, force = false) {
    if (i >= 0 && i < this.steps.length && this.skipped(i)) i = this.usable(i, i < this.i ? -1 : 1);
    if (i < 0 || i >= this.steps.length || this.busy || this.moving) return;
    this.moving = true;             // until the page is built: Next / Back / the stepper wait (a double click is one click)
    let err = null, at = i;
    try {
      if (i > this.i && !force) {
        for (let k = this.i; k < i; k++) {
          if (this.skipped(k)) continue;
          await this.build(k);      // a step not shown yet gets its defaults first (e.g. all tables chosen)
          err = await this.validate(k);
          if (err) { at = k; break; }
        }
      }
      if (at !== this.i) { try { this.steps[this.i]?.leave?.(this); } catch { /* */ } }   // e.g. a live trace stops
      this.i = at;
      this.reached = Math.max(this.reached, at);
      this.pages.forEach((p, k) => { p.hidden = k !== at; });
      this.status("");
      this.refresh();
      await this.build(at, true);
      await this.steps[at].enter?.(this.pages[at], this);
    } finally {
      this.moving = false;
    }
    this.refresh();
    if (err) this.status(err, "err");
    this.body.scrollTop = 0;
  }

  /** render a step page if it is not built (or always, for steps that show the current state) */
  async build(k, showing = false) {
    const st = this.steps[k], page = this.pages[k];
    if (st.render && (!page.dataset.built || (showing && st.always))) {
      page.dataset.built = "1";
      put(page, );
      await st.render(page, this);
    }
  }

  async validate(k) {
    const st = this.steps[k];
    try { return (await st.valid?.(this)) || null; } catch (e) { return e.message; }
  }

  async next() {
    if (this.moving || this.busy || this.running || this.nexting) return;
    this.nexting = true;
    try {
      const st = this.steps[this.i];
      const err = await this.validate(this.i);
      if (err) { this.status(err, "err"); return; }
      if (st.action) {
        const ok = await st.action(this);
        if (ok === false) return;
      }
    } finally {
      this.nexting = false;
    }
    const to = this.usable(this.i + 1, 1);
    if (to < this.steps.length) await this.go(to, true);
  }

  back() {
    const to = this.usable(this.i - 1, -1);
    if (to >= 0 && !this.running && !this.moving) this.go(to, true);
  }

  /** rebuild a step page the next time it is shown (its inputs changed) */
  dirty(...ids) {
    for (const id of ids) {
      const k = this.steps.findIndex((s) => s.id === id);
      if (k >= 0) { delete this.pages[k].dataset.built; this.reached = Math.min(this.reached, k); }
    }
    this.refresh();
  }

  refresh() {
    const nextUsable = this.usable(this.i + 1, 1);
    put(this.stepper, ...this.steps.map((st, k) => {
      let sub = "";
      const skip = this.skipped(k);
      try { sub = skip ? (st.skipText?.(this) || "not needed") : st.sub?.(this) || ""; } catch { sub = ""; }
      return h(`button.ex-step${k === this.i ? ".on" : ""}${skip ? ".skipped" : ""}${!skip && (k < this.i || k <= this.reached && k !== this.i) ? ".done" : ""}`, {
        type: "button", disabled: skip || !!this.running || (st.noJump && k !== this.i) || k > this.reached + (k === nextUsable ? k - this.i : 0),
        on: { click: () => this.go(k) },
      }, h("span.ex-num", skip ? "–" : k < this.i ? "✓" : String(k + 1)), h("span.ex-st", h("b", st.title), h("small", sub)));
    }));
    const st = this.steps[this.i];
    this.btnBack.hidden = this.usable(this.i - 1, -1) < 0 || st.noBack;
    this.btnBack.disabled = !!this.running;
    const last = this.i === this.steps.length - 1;
    this.btnNext.hidden = last || st.noNext;
    this.btnNext.textContent = st.next || "Next →";
    this.btnNext.disabled = this.busy || this.moving || !!this.running;
    put(this.extra, ...(st.buttons?.(this) || []));
  }

  status(text, kind = "") {
    this.msg.textContent = text || "";
    this.msg.className = "tool-msg" + (kind ? " " + kind : "");
  }

  async withBusy(text, fn) {
    this.busy = true;
    this.refresh();
    this.status(text, "busy");
    try { return await fn(); }
    catch (e) { this.status(e.message, "err"); throw e; }
    finally { this.busy = false; this.refresh(); if (this.msg.classList.contains("busy")) this.status(""); }
  }

  remember(key, value) {
    const all = storage("tools") || {};
    all[this.tool] = { ...(all[this.tool] || {}), [key]: value };
    storage("tools", all);
  }
  recall(key) { return (storage("tools") || {})[this.tool]?.[key]; }
}

// ------------------------------------------------------------------ helpers
/** a duration: under a minute in seconds (12.3 s), longer in minutes and seconds (3 min 05 s), then hours (1 h 02 min) */
export function fmtDur(sec, digits = 1) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "";
  sec = Number(sec);
  if (Number(sec.toFixed(digits)) < 60) return `${sec.toFixed(digits)} s`;
  const t = Math.round(sec);
  const hrs = Math.floor(t / 3600), min = Math.floor((t % 3600) / 60), s = t % 60;
  return hrs ? `${hrs} h ${String(min).padStart(2, "0")} min` : `${min} min ${String(s).padStart(2, "0")} s`;
}

export function card(title, ...kids) {
  return h("div.ex-card", title ? h("div.export-h", title) : null, ...kids);
}
export function lead(text) { return h("div.ex-lead", text); }
export function chip(label, n, kind, on, click) {
  return h(`button.tool-chip.${kind}${on ? ".on" : ""}`, { type: "button", on: { click } }, h("b", fmtN(n)), h("span", label));
}
export function stateIcon(st) {
  return h(`span.tool-st.${st || "wait"}`, { title: st || "" }, { ok: "✓", warn: "!", error: "✕", err: "−", new: "+", run: "", skip: "–", wait: "" }[st || "wait"] ?? "");
}
export function badge(text, kind = "") { return h(`span.tool-badge${kind ? "." + kind : ""}`, text); }

/** cache of the tables of a connection / schema (tools/tables) */
export async function catalog(wiz, cid, schema) {
  wiz.s.cat ||= {};
  const k = `${cid}|${schema || ""}`;
  if (!wiz.s.cat[k]) wiz.s.cat[k] = await api("tools/tables", { conn: cid, schema: schema || null });
  return wiz.s.cat[k];
}

/** the connection info of a side ("src" / "dst") */
export function sideConn(wiz, side) { return wiz.ctx.conns().find((c) => c.id === wiz.s[side]?.cid); }
export function sideName(wiz, side) {
  const c = sideConn(wiz, side);
  if (!c) return wiz.s[side]?.name || "";            // (e.g. the file of the import – not one of the connections)
  return c.name + (wiz.s[side]?.schema ? ` · ${wiz.s[side].schema}` : "");
}

/** what a side is, for people: a CSV file / an Excel workbook … for files (they are SQLite inside), else the dialect */
export function sideKind(wiz, side, dialect) {
  const c = sideConn(wiz, side);
  const byName = (n) => {
    const e = (String(n || "").match(/\.(\w+)$/) || [])[1]?.toLowerCase();
    return { csv: "CSV file", tsv: "CSV file", txt: "text file", xlsx: "Excel workbook", xlsm: "Excel workbook", xls: "Excel 97–2003 workbook", ods: "Calc workbook" }[e] || null;
  };
  if (!c) return byName(wiz.s[side]?.name) || dialect || "";
  if (c.driver === "csv") return "CSV files";
  if (c.driver === "excel") return byName(c.params?.path || c.params?.file) || "workbook";
  return dialect || c.driver || "";
}

// ------------------------------------------------------------------ step: databases
/** source and target database (single = only one, for the search) */
export function dbStep({ single = false, side = null, title = single || side ? "Database" : "Databases", sameOk = true, onChange, labels, hints, intro, extra, valid } = {}) {
  const sides = side ? [side] : single ? ["src"] : ["src", "dst"];
  if (side) single = true;
  const label = { src: single ? "Database" : "Source", dst: "Target", ...(labels || {}) };
  const hint = { src: single ? "Where to search" : "Read from this database", dst: "Compared with / written to this database", ...(hints || {}) };
  return {
    id: "db", title,
    sub: (w) => sides.map((s) => sideName(w, s) || "—").join(" → "),
    reset: () => {},
    render: async (page, w) => {
      for (const s of sides) {
        if (!w.s[s]) {
          const saved = w.recall(s);
          if (saved && w.ctx.conns().some((c) => c.id === saved.cid)) w.s[s] = { ...saved };
        }
      }
      const cols = {};
      const draw = () => {
        put(page, lead(intro || (single ? "Choose the database. A connection that is not open is connected when you choose it."
          : "Choose the source and the target. Connections that are not open are connected when you choose them; the tool works on its own connections, so your open tabs are not disturbed.")),
          h(`div.tool-dbs${single ? ".single" : ""}`, ...sides.flatMap((s, k) => [
            k === 1 ? h("div.tool-swap", h("button.btn.sm", { type: "button", title: "Swap source and target", on: { click: () => { [w.s.src, w.s.dst] = [w.s.dst, w.s.src]; changed(); } } }, "⇄")) : null,
            cols[s] = h("div.tool-dbcol",
              h("div.tool-dbcol-h", h("span.tool-side." + s, label[s]), h("small.muted", hint[s])),
              h("div.tool-dbcards", w.ctx.conns().map((c) => {
                const on = w.s[s]?.cid === c.id;
                const busy = on && w.s[s]?.loading;
                return h(`button.tool-db${on ? ".on" : ""}${c.connected ? ".conn" : ""}`, { type: "button", on: { click: () => pick(s, c) } },
                  dbIcon(c.driver, 30), h("span.tool-dbt", h("b", c.name), h("small", c.driver_name || c.driver),
                    busy ? h("small.tool-dbload", h("span.tool-dbspin"), " reading the tables…")
                      : h("small.muted", c.params?.database || c.params?.folder || c.params?.dsn || c.params?.host || "")),
                  h("span.dot"));
              }), extra ? extra(w, async (cid) => { await w.ctx.reloadConns?.(); const c = w.ctx.conns().find((x) => x.id === cid); if (c) await pick(s, c); }) : null),
              schemaPicker(s)),
          ])));
      };
      const schemaPicker = (s) => {
        const st = w.s[s];
        if (!st?.cat?.schemas?.list?.length) return null;
        const sel = h("select.input", st.cat.schemas.list.map((x) => h("option", { value: x, selected: x === (st.schema || st.cat.schemas.default) }, x)));
        sel.addEventListener("change", async () => { st.schema = sel.value; await load(s); changed(); });
        return h("label.tool-schema", h("span", "Schema"), sel);
      };
      const load = async (s) => {
        const st = w.s[s];
        st.cat = await catalog(w, st.cid, st.schema);
        if (st.cat.schemas && !st.schema) st.schema = st.cat.schemas.default || null;
      };
      /** the tables are read in the background: the step is usable at once, Next waits for them if needed */
      const loadLater = (s, after) => {
        const st = w.s[s];
        st.loading = (async () => {
          try { await load(s); st.error = null; }
          catch (e) { st.error = e.message; }
          finally {
            st.loading = null;
            if (w.s[s] === st && page.isConnected) { after?.(); draw(); w.refresh(); }
          }
        })();
        return st.loading;
      };
      const changed = () => {
        for (const s of sides) if (w.s[s]) w.remember(s, { cid: w.s[s].cid, schema: w.s[s].schema || null });
        onChange?.(w);
        w.dirty(...w.steps.slice(w.steps.findIndex((x) => x.id === "db") + 1).map((x) => x.id));
        draw();
        w.refresh();
      };
      const pick = async (s, c) => {
        if (w.busy || w.moving) return;                               // e.g. the second click of a double click
        if (w.s[s]?.cid === c.id && (w.s[s]?.cat || w.s[s]?.loading) && c.connected) return; // already chosen: the following steps keep their choices
        try {
          if (!c.connected) {
            await w.withBusy(`Connecting ${c.name}…`, async () => {
              await w.ctx.connect(c.id);
              const cc = w.ctx.conns().find((x) => x.id === c.id);
              if (!cc?.connected) throw new Error(`${c.name} is not connected`);
            });
          }
        } catch { return; }
        w.s[s] = { cid: c.id, schema: null };
        loadLater(s);
        changed();
      };
      // remembered choices: shown at once, their tables are read in the background
      for (const s of sides) {
        const st = w.s[s];
        if (!st) continue;
        const c = w.ctx.conns().find((x) => x.id === st.cid);
        if (!c?.connected) { w.s[s] = null; continue; }
        if (!st.cat && !st.loading) loadLater(s);
      }
      draw();
    },
    valid: async (w) => {
      for (const s of sides) if (!w.s[s]?.cid) return `Choose the ${label[s].toLowerCase()} database`;
      for (const s of sides) {
        if (w.s[s]?.loading) await w.withBusy(`Reading the tables of ${sideName(w, s)}…`, () => w.s[s].loading);
        if (w.s[s]?.error) return `${sideName(w, s)}: ${w.s[s].error}`;
        if (!w.s[s]?.cat) return `The tables of ${sideName(w, s)} could not be read`;
      }
      if (!single && !sameOk && w.s.src.cid === w.s.dst.cid && (w.s.src.schema || "") === (w.s.dst.schema || "")) return "Source and target are the same database";
      return valid?.(w) || null;
    },
  };
}

// ------------------------------------------------------------------ step: tables
/**
 * list of the tables of the source with a check box each.
 * opts: {title, sub, intro, columns: [{head, cell(t, row) → node, cls}], detail(t) → node (shown when a row is opened),
 *        filterExtra: [{label, test(t)}], key: state key of the chosen names, defaultAll}
 */
export function tableStep(opts) {
  /** the tables chosen when the step is shown the first time: those chosen the last time, otherwise all */
  const defaults = (w) => {
    const list = (w.s.src?.cat?.tables || []).filter((t) => !t.error);
    const remembered = new Set(w.recall("tables:" + (w.s.src.cid + (w.s.src.schema || ""))) || []);
    const known = list.filter((t) => remembered.has(t.name));
    return list.filter((t) => (known.length ? remembered.has(t.name) : opts.defaultAll !== false)).map((t) => t.name);
  };
  return {
    id: "tables", title: opts.title || "Tables", skip: opts.skip, skipText: opts.skipText,
    sub: (w) => { const n = (w.s[opts.key || "tables"] || []).length; return n ? plural(n, "table") : "none"; },
    render: async (page, w) => {
      const cat = w.s.src.cat;
      const list = cat.tables.filter((t) => !t.error);
      const key = opts.key || "tables";
      if (!w.s[key]) w.s[key] = defaults(w);
      const chosen = new Set(w.s[key]);
      const open = new Set();
      let filter = "", only = null;
      const rows = h("div.tool-tlist");
      rows.style.setProperty("--tool-cols", String((opts.columns || []).length));
      const counter = h("span.muted");
      const save = () => {
        w.s[key] = list.filter((t) => chosen.has(t.name)).map((t) => t.name);
        w.remember("tables:" + (w.s.src.cid + (w.s.src.schema || "")), w.s[key]);
        counter.textContent = `${chosen.size} of ${list.length} chosen`;
        opts.onChange?.(w);
        w.refresh();
      };
      const visible = () => list.filter((t) => (!filter || t.name.toLowerCase().includes(filter)) && (!only || only.test(t, w)));
      const cols = opts.columns || [];
      const draw = () => {
        const vis = visible();
        put(rows, 
          h("div.tool-trow.head", h("span"), h("span", "Table"), ...cols.map((c) => h(`span${c.cls ? "." + c.cls : ""}`, c.head)), h("span")),
          ...vis.map((t) => {
            const cb = h("input", { type: "checkbox", checked: chosen.has(t.name), on: { change: () => { cb.checked ? chosen.add(t.name) : chosen.delete(t.name); row.classList.toggle("off", !cb.checked); save(); } } });
            const isOpen = open.has(t.name);
            const tog = opts.detail ? h("button.ibtn.tool-open", { type: "button", title: "Details", on: { click: () => { isOpen ? open.delete(t.name) : open.add(t.name); draw(); } } }, isOpen ? "▾" : "▸") : h("span");
            const row = h(`div.tool-trow${chosen.has(t.name) ? "" : ".off"}${isOpen ? ".open" : ""}`,
              cb, h("span.tool-tname", h("b", t.name), t.pk?.length ? null : badge("no key", "warn")),
              ...cols.map((c) => h(`span${c.cls ? "." + c.cls : ""}`, c.cell(t, w) ?? "")), tog);
            return isOpen ? [row, h("div.tool-tdetail", opts.detail(t, w, draw))] : row;
          }).flat(),
          vis.length ? null : h("div.tool-empty", "No tables"));
      };
      const fin = h("input.input.sm", { placeholder: "Filter tables…", on: { input: () => { filter = fin.value.trim().toLowerCase(); draw(); } } });
      const filterBtns = (opts.filterExtra || []).map((f) => {
        const b = h("button.btn.sm.tool-ftog", { type: "button", on: { click: () => { only = only === f ? null : f; filterBtns.forEach((x) => x.classList.toggle("on", x === b && only === f)); draw(); } } }, f.label);
        return b;
      });
      add(page, 
        opts.intro ? lead(opts.intro) : null,
        h("div.tool-tbar", fin,
          h("button.btn.sm", { type: "button", on: { click: () => { visible().forEach((t) => chosen.add(t.name)); save(); draw(); } } }, "All"),
          h("button.btn.sm", { type: "button", on: { click: () => { visible().forEach((t) => chosen.delete(t.name)); save(); draw(); } } }, "None"),
          h("button.btn.sm", { type: "button", on: { click: () => { visible().forEach((t) => chosen.has(t.name) ? chosen.delete(t.name) : chosen.add(t.name)); save(); draw(); } } }, "Invert"),
          ...filterBtns, h("span.tool-grow"), counter),
        rows);
      save();
      draw();
      opts.after?.(w, draw);
      // number of rows, after the list
      if (opts.counts !== false) {
        api("tools/count", { conn: w.s.src.cid, schema: w.s.src.schema, tables: list.map((t) => t.name) }).then((r) => {
          for (const t of list) t.rows = r.counts[t.name];
          draw();
        }).catch(() => {});
      }
    },
    valid: (w) => {
      const key = opts.key || "tables";
      if (!w.s[key] && w.s.src?.cat) w.s[key] = defaults(w);
      if (!(w.s.src?.cat?.tables || []).some((t) => !t.error)) return "The database has no tables";
      return (w.s[key] || []).length ? opts.valid?.(w) || null : "Choose at least one table";
    },
  };
}

// ------------------------------------------------------------------ step: options
/** spec: [{title, wide, items: [{key, type: radio|check|number|text|select, label, hint, options: [[value, label, hint]], min, max, show(o)}]}] */
export function optionsStep({ id = "options", title = "Options", spec, defaults, key = "options", sub, intro }) {
  return {
    id, title,
    sub: (w) => sub?.(w.s[key] || {}, w) || "",
    render: (page, w) => {
      w.s[key] ||= { ...defaults, ...(w.recall(key) || {}) };
      const o = w.s[key];
      const host = h("div.ex-options.tool-options");
      const draw = () => {
        put(host, ...spec(w).map((sec) => h(`div.ex-card${sec.wide ? ".wide" : ""}`, h("div.export-h", sec.title),
          sec.note ? h("div.muted.tool-note", sec.note) : null,
          ...sec.items.filter((it) => !it.show || it.show(o, w)).map((it) => optionItem(it, o, () => { w.remember(key, o); w.refresh(); it.redraw && draw(); sec.onChange?.(w); })))));
      };
      add(page, intro ? lead(intro) : null, host);
      draw();
    },
  };
}

function optionItem(it, o, changed) {
  if (it.type === "radio") {
    return h("div.tool-radios", it.label ? h("div.tool-ol", it.label) : null, it.options.map(([v, label, hint]) =>
      h(`label.tool-radio${o[it.key] === v ? ".on" : ""}`,
        h("input", { type: "radio", name: it.key + Math.random(), checked: o[it.key] === v, on: { change: (e) => { o[it.key] = v; e.target.closest(".tool-radios").querySelectorAll(".tool-radio").forEach((x) => x.classList.toggle("on", x.contains(e.target))); changed(); } } }),
        h("span", h("b", label), hint ? h("small", hint) : null))));
  }
  if (it.type === "check") {
    return h("label.cd-bool.tool-check", h("input", { type: "checkbox", checked: !!o[it.key], on: { change: (e) => { o[it.key] = e.target.checked; changed(); } } }),
      h("span", h("b", it.label), it.hint ? h("span.cd-help", it.hint) : null));
  }
  if (it.type === "select") {
    const sel = h("select.input", it.options.map(([v, label]) => h("option", { value: v, selected: o[it.key] === v }, label)));
    sel.addEventListener("change", () => { o[it.key] = sel.value; changed(); });
    return h("label.field.tool-field", h("span", it.label), sel, it.hint ? h("span.cd-help", it.hint) : null);
  }
  const inp = h("input.input", { type: it.type === "number" ? "number" : "text", value: o[it.key] ?? "", min: it.min, max: it.max, placeholder: it.placeholder || "" });
  inp.addEventListener("input", () => { o[it.key] = it.type === "number" ? Number(inp.value) : inp.value; changed(); });
  return h("label.field.tool-field", h("span", it.label), inp, it.hint ? h("span.cd-help", it.hint) : null);
}

// ------------------------------------------------------------------ step: run
/**
 * progress of a server job. opts: {title, start(w) → job id (api tools/start), done(w, result, snapshot), intro, label}
 * The step starts the job when it is shown; the results step follows automatically.
 */
export function runStep(opts) {
  return {
    id: "run", title: opts.title || "Run", noBack: true, noNext: true, noJump: true, always: true,
    sub: (w) => w.s.runState || "",
    render: (page, w) => {
      const pv = progressView({ openLog: opts.openLog?.(w) });
      add(page, pv.el);
      w.s.runState = "running";
      // the run is followed on its own: the page is built, the wizard moves on to the result when the run ends
      (async () => {
      let jid;
      try {
        if (w.s.attachJob) { jid = w.s.attachJob; delete w.s.attachJob; }    // (a job taken over from another window)
        else jid = await opts.start(w);
      } catch (e) {
        pv.fail(e.message);
        w.s.runState = "failed";
        w.status(e.message, "err");
        w.refresh();
        pv.back(() => w.go(w.i - 1, true));
        return;
      }
      w.running = jid;
      w.refresh();
      const snap = await pv.follow(jid, () => api("tools/cancel", { job: jid }), () => !w.detached);
      if (snap.detached) return;                 // (moved to another window, which follows the job now)
      w.running = null;
      w.s.runState = snap.error ? (snap.cancelled ? "cancelled" : "failed") : "done";
      w.refresh();
      if (!snap.error && !snap.result) {      // asked once more – then it is an error that is shown, not an empty report
        try { const r = await api("tools/result", { job: jid }); snap.result = r.result; snap.error = r.error; } catch { /* below */ }
        if (!snap.error && !snap.result) snap.error = "The tool ended without a result – see the log above";
      }
      // a failure is shown here; a cancel shows what was done until then (the partial result)
      if (snap.error && (!snap.result || !snap.cancelled)) {
        pv.fail(snap.error);
        w.status(snap.error, "err");
        pv.back(() => w.go(w.i - 1, true));
        return;
      }
      if (snap.error) w.status(snap.error, "err");
      w.s.runLog = pv.logLines();
      await opts.done(w, snap.result, snap);
      w.reached = w.i + 1;
      while (w.moving) await new Promise((r) => setTimeout(r, 30));
      w.go(w.i + 1, true);
      })();
    },
  };
}

/** progress display of a job (also used inline, e.g. for the synchronisation of a data compare) */
export function progressView({ openLog = false } = {}) {
  const bar = h("div.tool-bar-fill");
  const pct = h("b.tool-pct", "0 %");
  const phase = h("div.tool-phase", "Starting…");
  const stats = h("div.tool-stats.muted");
  const items = h("div.tool-items");
  const log = h("div.tool-log");
  // not a <details>: its content can not be laid out to fill the height that is left (the log would grow endlessly)
  const logBox = h("div.tool-logbox.big",
    h("div.tool-logsum", { role: "button", tabindex: 0, on: { click: () => setOpen(!logBox.hasAttribute("open")),
      keydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!logBox.hasAttribute("open")); } } } },
    openLog ? "Messages of the server" : "Log"), log);
  const setOpen = (on) => { logBox.toggleAttribute("open", on); if (on) log.scrollTop = log.scrollHeight; };
  setOpen(true);                // open from the start in every tool (it can be closed)
  const cancel = h("button.btn.sm.danger", { type: "button" }, "Cancel");
  const foot = h("div.tool-runfoot", cancel);
  const el = h("div.tool-run",
    h("div.tool-runhead", h("div.tool-spin"), h("div.tool-runt", phase, stats), pct),
    h("div.tool-bar", bar), items, logBox, foot);
  let logCount = 0;
  const lines = [];             // the whole log, for the result step
  const update = (s) => {
    phase.textContent = s.done ? (s.error ? (s.cancelled ? "Cancelled" : "Stopped: " + s.error) : "Finished") : (s.phase || "Working…");
    const p = s.total ? Math.min(100, Math.round((s.total_done / s.total) * 100)) : (s.done ? 100 : null);
    if (p !== null) { bar.style.width = p + "%"; pct.textContent = p + " %"; } else { bar.classList.add("indet"); pct.textContent = ""; }
    if (s.done) {
      bar.classList.remove("indet");
      el.classList.remove("stopping");
      if (!s.cancelled) bar.style.width = "100%";            // cancelled: the bar stays where the work stopped
      el.classList.add(s.cancelled ? "cancelled" : s.error ? "failed" : "finished");
    } else if (el.classList.contains("stopping")) phase.textContent = "Stopping…";
    const rate = s.elapsed > 0.5 && s.total_done ? ` · ${fmtN(Math.round(s.total_done / s.elapsed))} / s` : "";
    stats.textContent = fmtDur(s.elapsed) + (s.total ? ` · ${fmtN(s.total_done)} of ${fmtN(s.total)}` : "") + rate;
    put(items, ...s.items.map((it) => {
      const p2 = it.total ? Math.min(100, Math.round(((it.done || 0) / it.total) * 100)) : (it.state === "ok" ? 100 : 0);
      return h(`div.tool-item.${it.state}`, stateIcon(it.state),
        h("span.tool-iname", it.name, it.target && it.target !== it.name ? h("small.muted", ` → ${it.target}`) : null),
        h("span.tool-ibar", h("span", { style: { width: p2 + "%" } })),
        h("span.tool-icount.muted", it.total ? `${fmtN(it.done || 0)} / ${fmtN(it.total)}` : ""),
        h("span.tool-imsg", it.msg || ""));
    }));
    for (const [t, lvl, text] of s.log) {
      lines.push([t, lvl, text]);
      log.append(h(`div.tool-logl.${lvl}`, h("span.muted", fmtDur(t)), h("span", text)));
      if (lvl !== "info") setOpen(true);
    }
    // a large Firebird backup sends hundreds of thousands of messages: the page shows the last ones (all are kept)
    while (log.childElementCount > 3000) log.firstElementChild.remove();
    logCount = s.log_count;
    log.scrollTop = log.scrollHeight;
  };
  return {
    el,
    logLines: () => lines,
    fail(msg) { phase.textContent = msg; el.classList.add("failed"); cancel.hidden = true; },
    back(fn) { put(foot, h("button.btn", { type: "button", on: { click: fn } }, "← Back to the settings")); },
    async follow(jid, onCancel, alive = () => true) {
      cancel.onclick = async () => {
        if (await confirmDlg("Cancel", "Stop the tool? Work that is done stays done (rows already written are committed).", "Stop", true)) {
          cancel.disabled = true;
          el.classList.add("stopping");          // nothing looks busy any more while the statement is interrupted
          phase.textContent = "Stopping…";
          onCancel();
        }
      };
      for (;;) {
        if (!alive()) return { detached: true };
        let s;
        // raw: the status of a failed / cancelled tool carries its error (and the partial result) – it is shown, not thrown
        try { s = await api("tools/status", { job: jid, since: logCount, result: true }, { raw: true }); }
        catch (e) { this.fail(e.message); return { error: e.message, done: true }; }
        update(s);
        if (s.done) { cancel.hidden = true; return s; }
        await new Promise((r) => setTimeout(r, 400));
      }
    },
  };
}

/** the log of the run (for a Firebird backup: the messages of the server), shown in the result with Save / Copy */
export function logCard(w, { title, path, fallback = [], open = true }) {
  const lines = (w.s.runLog || []).length ? w.s.runLog.map(([t, lvl, text]) => ({ t, lvl, text }))
    : fallback.map((text) => ({ t: null, lvl: "info", text }));
  if (!lines.length) return null;
  const asText = () => lines.map((l) => (l.t === null ? "" : `${fmtDur(l.t).padStart(12)}  `) + (l.lvl !== "info" ? `[${l.lvl}] ` : "") + l.text).join("\n") + "\n";
  const save = async () => {
    const p = await fileDialog({ mode: "save", title: `Save the ${title.toLowerCase()}`, ext: [".log", ".txt"], name: path.split(/[\\/]/).pop(), path, recent: false });
    const target = p && typeof p === "object" ? p.path : p;
    if (!target || target === "upload") return;
    try {
      const r = await api("files/write", { kind: "log", path: target, text: asText(), overwrite: true });
      toast(`Saved ${r.path}`, "ok", 3000);
    } catch (e) { toast(e.message, "error", 6000); }
  };
  const SHOW = 3000;            // all lines are saved / copied; the page shows the last ones
  const shown = lines.length > SHOW ? [...lines.filter((l) => l.lvl !== "info").slice(-50), ...lines.slice(-SHOW)] : lines;
  const box = h("div.tool-log.tool-resultlog",
    lines.length > SHOW ? h("div.tool-logl.warn", h("span"), h("span", `${fmtN(lines.length - SHOW)} earlier messages are not shown – “Save to a file…” saves all of them`)) : null,
    shown.map((l) => h(`div.tool-logl.${l.lvl}`, h("span.muted", l.t === null ? "" : fmtDur(l.t)), h("span", l.text))));
  // not a <details>: its content could not fill the height that is left in the window
  const head = h("div.export-h.tool-logcard-h", { role: "button", tabindex: 0 }, `${title} (${fmtN(lines.length)})`);
  const el = h("div.ex-card.tool-srvmsg.tool-logcard", head, box,
    h("div.tool-actions",
      h("button.btn.sm.primary.tool-savelog", { type: "button", on: { click: save } }, "Save to a file…"),
      h("button.btn.sm", { type: "button", on: { click: async () => { try { await navigator.clipboard.writeText(asText()); toast("Copied", "ok", 1500); } catch { toast("The browser did not allow copying", "error"); } } } }, "Copy")));
  const setOpen = (on) => { el.toggleAttribute("open", on); if (on) requestAnimationFrame(() => { box.scrollTop = box.scrollHeight; }); };
  head.addEventListener("click", () => setOpen(!el.hasAttribute("open")));
  head.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!el.hasAttribute("open")); } });
  setOpen(!!open);
  return el;
}

// ------------------------------------------------------------------ text diff (side by side)
/** lines of two texts side by side: [{a, b, kind: same|del|add|mod}] (LCS on lines; long texts: simple fallback) */
export function lineDiff(a, b) {
  const A = (a || "").replace(/\r\n/g, "\n").split("\n"), B = (b || "").replace(/\r\n/g, "\n").split("\n");
  const n = A.length, m = B.length;
  if (n * m > 4e6) return A.map((x, i) => ({ a: x, b: B[i] ?? "", kind: x === (B[i] ?? "") ? "same" : "mod" })).concat(B.slice(n).map((y) => ({ a: "", b: y, kind: "add" })));
  // names of constraints do not count as a change of the line (the compare ignores them too, by default)
  const norm = (s) => s.trim().replace(/\s+/g, " ").replace(/^CONSTRAINT\s+("[^"]+"|\S+)\s+/i, "");
  const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = norm(A[i]) === norm(B[j]) ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = [];
  let i = 0, j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && norm(A[i]) === norm(B[j])) { out.push({ a: A[i], b: B[j], kind: "same" }); i++; j++; }
    else if (j < m && (i === n || L[i][j + 1] >= L[i + 1][j])) { out.push({ a: null, b: B[j], kind: "add" }); j++; }
    else { out.push({ a: A[i], b: null, kind: "del" }); i++; }
  }
  // pair a deletion with the following addition as a modified line
  const res = [];
  for (let k = 0; k < out.length; k++) {
    const x = out[k];
    if (x.kind === "del" && out[k + 1]?.kind === "add") { res.push({ a: x.a, b: out[k + 1].b, kind: "mod" }); k++; }
    else res.push(x);
  }
  return res;
}

export function diffView(a, b, la = "Source", lb = "Target") {
  const rows = lineDiff(a, b);
  const same = rows.every((r) => r.kind === "same");
  return h("div.tool-diff",
    h("div.tool-diff-h", h("span", la), h("span", lb)),
    h("div.tool-diff-b", rows.map((r, k) => h(`div.tool-dl.${r.kind}`,
      h("span.n", r.a === null ? "" : String(k + 1)), h("code", r.a ?? ""),
      h("span.n", r.b === null ? "" : String(k + 1)), h("code", r.b ?? "")))),
    same ? h("div.muted.tool-note", "The texts are the same (apart from spaces).") : null);
}

/** a simple HTML report (download) */
export function htmlReport(title, sections) {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const body = sections.map(([h2, rows, head]) => `<h2>${esc(h2)}</h2>` + (rows.length ? `<table>${head ? `<tr>${head.map((x) => `<th>${esc(x)}</th>`).join("")}</tr>` : ""}${rows.map((r) => `<tr>${r.map((x) => `<td>${esc(x)}</td>`).join("")}</tr>`).join("")}</table>` : "<p>—</p>")).join("\n");
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${esc(title)}</title><style>body{font:14px system-ui,sans-serif;margin:24px;color:#1f2937}h1{font-size:20px}h2{font-size:15px;margin-top:22px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d1d5db;padding:3px 7px;text-align:left;vertical-align:top;font-size:12.5px}th{background:#f3f4f6}</style></head><body><h1>${esc(title)}</h1><p>${esc(new Date().toLocaleString())} – Datakrator</p>${body}</body></html>`;
}
export function saveText(name, text, mime = "text/plain;charset=utf-8") { download(name, text, mime); }
