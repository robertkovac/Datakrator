// Excel-like data grid: virtual scrolling, autofilter, multi-column sort, drag & drop column order,
// column resize, cell selection with statistics, formula bar, computed (display only) columns,
// in-place editing with pending changes (written by the owner on Commit) and foreign key links.
import { h, esc, api, modal, toast, download, storage, debounce, contextMenu } from "./util.js";
import { DEFAULT_DISPLAY, formatCell } from "./numfmt.js";
import { datePicker, lookupList, rowPreview } from "./cellpickers.js";
import { exportDialog } from "./export.js";

const truthy = (v) => v === true || v === 1 || v === "1" || (typeof v === "string" && /^(true|t|y|yes)$/i.test(v));
const DATE_KINDS = new Set(["date", "datetime", "time"]);

// display of numbers / dates / timestamps (File ▸ Settings ▸ Data display) – read once, again when it is changed
let DISPLAY = null;
export function displaySettings() {
  if (!DISPLAY) {
    const st = storage("display") || {};
    DISPLAY = { ...DEFAULT_DISPLAY, ...st };
    if (st.thousandSep !== undefined) {          // 1.23.0 had one character for whole and decimal numbers
      if (st.intThousandSep === undefined) DISPLAY.intThousandSep = st.thousandSep;
      if (st.decThousandSep === undefined) DISPLAY.decThousandSep = st.thousandSep;
    }
  }
  return DISPLAY;
}
// the grids to draw again when the display settings change – held weakly, so a closed grid can be freed
const LIVE_GRIDS = new Set();
const LOAD_ALL_CHUNK = 20000;
window.addEventListener("dbw-display-changed", () => {
  DISPLAY = null;
  for (const ref of [...LIVE_GRIDS]) {
    const g = ref.deref();
    if (!g || !g.host.isConnected) { LIVE_GRIDS.delete(ref); continue; }
    g._renderRows?.(true);
  }
});

/** rows of another table for lookups in computed columns (XLOOKUP(…, kupci[id], kupci[naziv]) …) */
/** computed columns saved for a table (the ƒx columns of its data view) */
export function savedComputed(conn, table, schema = null) {
  return (savedGrid(conn, table, schema).computed || []).filter((c) => c && c.name && c.formula);
}

/** the saved layout of a table's data view: {order, computed, widths, hidden} */
export function savedGrid(conn, table, schema = null) {
  let v = storage(`grid:t:${conn}:${schema || ""}.${table}`);
  if (!v) {
    // names may differ in case (KUPCI / kupci) or the schema may be given only on one side
    try {
      const pre = `dbw:grid:t:${conn}:`.toLowerCase();
      const want = String(table).toLowerCase();
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i), kl = k.toLowerCase();
        if (!kl.startsWith(pre)) continue;
        const rest = kl.slice(pre.length);                   // "schema.table" or ".table"
        const [sch, tbl] = [rest.slice(0, rest.lastIndexOf(".")), rest.slice(rest.lastIndexOf(".") + 1)];
        if (tbl === want && (!schema || !sch || sch === String(schema).toLowerCase())) { v = JSON.parse(localStorage.getItem(k)); break; }
      }
    } catch { /* storage unavailable */ }
  }
  return v || {};
}

/** column order of the data view: computed columns where they were inserted (saved order, else after their column) */
function viewOrder(names, computed, saved) {
  const order = (saved.order || []).map((n) => String(n).toLowerCase());
  if (order.length) {
    const pos = (n) => { const i = order.indexOf(n.toLowerCase()); return i < 0 ? Infinity : i; };
    return names.map((n, i) => ({ n, i, p: pos(n) })).sort((a, b) => (a.p === b.p ? a.i - b.i : a.p - b.p)).map((x) => x.i);
  }
  const out = names.map((_, i) => i).filter((i) => !computed.has(i));
  for (const i of [...computed]) {
    const c = saved.computed?.find((x) => x.name === names[i]);
    const at = c?.after ? out.findIndex((j) => names[j].toLowerCase() === String(c.after).toLowerCase()) : -1;
    if (c && c.after === null) out.unshift(i);
    else if (at >= 0) out.splice(at + 1, 0, i);
    else out.push(i);
  }
  return out;
}

const lookupCache = new Map();     // conn|table → {t, p} – tables used by lookups inside computed columns of lists
/**
 * rows of a referenced table (fk_lookup result) with the computed columns that table has in its data view;
 * the computed values are formatted as in the grid. Columns whose formula can not be computed here are left out.
 */
export async function addComputed(r, conn, table, schema = null) {
  const saved = savedGrid(conn, table, schema);
  const comp = (saved.computed || []).filter((c) => c && c.name && c.formula);
  if (!comp.length || !r || !Array.isArray(r.rows)) return r;
  const base = r.columns.map((n) => ({ name: n }));
  const ok = comp.filter((c, i) => !compile(c.formula, [...base, ...comp.slice(0, i), ...comp.slice(i + 1)].map((x) => ({ name: x.name }))).error);
  if (!ok.length) return r;
  const data = new Map();
  for (const t of formulaTables(base, ok)) {
    const k = `${conn}|${t.toLowerCase()}`;
    let e = lookupCache.get(k);
    if (!e || Date.now() - e.t > 60000) {
      e = { t: Date.now(), p: lookupTable(conn, t, schema).catch((err) => ({ error: err.message })) };
      lookupCache.set(k, e);
    }
    data.set(t.toLowerCase(), await e.p);
  }
  const rows = r.rows.map((x) => x.slice());
  const st = computeAll(base, r.kinds || base.map(() => "text"), rows, ok, (n) => data.get(n.toLowerCase()) ?? { error: `${n} is not loaded` });
  const nb = base.length;
  const keep = ok.map((c, j) => (st[j] ? -1 : j)).filter((j) => j >= 0);
  if (!keep.length) return r;
  const all = rows.map((x) => [...x.slice(0, nb), ...keep.map((j) => {
    const v = x[nb + j];
    return v === null || v === undefined ? null : fdisplay(v, ok[j].format || "");
  })]);
  const names = [...r.columns, ...keep.map((j) => ok[j].name)];
  // the same column order as in the data view of that table
  const ord = viewOrder(names, new Set(keep.map((_, k) => nb + k)), saved);
  return {
    ...r, columns: ord.map((i) => names[i]), rows: all.map((x) => ord.map((i) => x[i])),
    computedCols: ord.map((i, k) => (i >= nb ? k : -1)).filter((k) => k >= 0),
  };
}

export async function lookupNames(conn, schema = null) {
  const text = "select * from ";
  const r = await api("complete", { conn, text, pos: text.length, schema });
  return (r.items || []).filter((it) => it.kind === "table" || it.kind === "view" || it.kind === "materialized view").map((it) => it.text.replace(/^["`[]|["`\]]$/g, ""));
}

export async function lookupTable(conn, name, schema = null) {
  const r = await api("lookup_table", { conn, table: name, schema });
  if (r.truncated) toast(`Lookup: only the first ${r.limit.toLocaleString("en-US")} rows of ${r.table} are used`, "info", 6000);
  return r;
}
import {
  computeAll, compile, display as fdisplay, colLetter, FUNCTIONS, isErr, cmp, FErr, parseDate, formulaTables,
} from "./formula.js";

const RH = 21;          // row height
const RN_W = 46;        // row-number column width
const FORMATS = [
  ["general", "General"], ["num0", "Integer"], ["num2", "Number (2 decimals)"], ["pct", "Percent"],
  ["eur", "Currency (€)"], ["date", "Date"], ["text", "Text"],
];
const OPS = [
  ["", "— no condition —"], ["eq", "equals"], ["ne", "does not equal"], ["contains", "contains"], ["ncontains", "does not contain"],
  ["starts", "begins with"], ["ends", "ends with"], ["gt", "is greater than"], ["ge", "is greater than or equal to"],
  ["lt", "is less than"], ["le", "is less than or equal to"], ["between", "is between"], ["blank", "is empty"], ["nblank", "is not empty"],
];
const KIND_LABEL = { number: "number", text: "text", date: "date", datetime: "date/time", time: "time", bool: "boolean", blob: "binary" };

const keyOf = (v) => (v === null || v === undefined || v === "" ? "" : v instanceof Date ? fdisplay(v) : isErr(v) ? v.code : String(v));
const same = (a, b) => (a === null || a === undefined ? b === null || b === undefined : String(a) === String(b));

export class DataGrid {
  constructor(host, opts = {}) {
    this.opts = opts;
    this.host = host;
    LIVE_GRIDS.add(new WeakRef(this));
    this.cols = [];        // [{name, kind, width, computed:{formula, format}|null, hidden, base, meta}]
    this.order = [];       // display order: indexes into this.cols
    this.rows = [];        // data arrays: base values, then computed values; edit state in row._st/_orig/_chg
    this.nb = 0;
    this.view = [];
    this.filters = new Map();
    this.sort = [];
    this.search = "";
    this.more = false;
    this.editable = false;
    this.anchor = { r: 0, c: 0 };
    this.focus = { r: 0, c: 0 };
    this.status = [];
    this._lastRow = undefined;
    this._build();
  }

  // ================================================================== DOM
  _build() {
    this.el = h("div.grid-wrap");
    const ib = (icon, title, fn, cls = "") => h(`button.ibtn${cls}`, { title, on: { click: fn } }, icon);
    const o = this.opts;
    const tb = h("div.grid-toolbar",
      o.toolbarStart || null,
      h("span.bgroup",
        ib("⏮", "Go to the first row (Ctrl+Home)", () => this.goRow("first")),
        ib("⏭", "Go to the last row (Ctrl+End) – also fetches the remaining rows from the server", () => this.goRow("last"))),
      o.toolbarEdit || null,
      h("span.bgroup",
        ib("A↓", "Sort the current column ascending", () => this.sortCurrent("asc")),
        ib("Z↓", "Sort the current column descending", () => this.sortCurrent("desc")),
        ib("⧩", "Filter by the selected value", () => this.filterBySelection(false)),
        ib("⧩̸", "Exclude the selected value", () => this.filterBySelection(true)),
        this.btnClear = ib("⊘", "Clear all filters and sorting", () => this.clearFilters())),
      h("span.bgroup",
        ib("⇔", "Auto-fit all columns", () => this.autofitAll()),
        this.btnHidden = ib("👁", "Show hidden columns", () => this.showHidden())),
      h("button.btn.xs.accent", { title: "Add a computed column with a formula (like in Excel)", on: { click: () => this.formulaDialog() } },
        h("b", "ƒx"), " New column"),
      this.colFindWrap = h("span.colfind",
        this.colFind = h("input.input.xs", { placeholder: "Find col…", type: "search", title: "Type part of a column name (Ctrl+G)" }),
        this.colFindPop = h("div.ac-pop")),
      this.searchInp = h("input.input.xs.search", {
        placeholder: "Search rows…", type: "search",
        on: { input: debounce((e) => { this.search = e.target.value.trim().toLowerCase(); this.refresh(); }, 180) },
      }),
      h("span.spacer"),
      o.toolbarEnd || null,
      h("button.btn.export-btn", { title: "Export data – SQL, Excel, CSV, fixed width, XML, JSON, HTML, Markdown (Ctrl+Shift+E)", on: { click: () => this.exportData() } },
        h("span.ex-i", "⇩"), "Export"),
    );
    this._initColFind();
    this.nameBox = h("div.namebox", "A1");
    this.fbar = h("div.fbar-content");
    const fb = h("div.formula-bar", this.nameBox, h("span.fx", "ƒx"), this.fbar);
    this.scroll = h("div.grid-scroll", { tabindex: 0 });
    this.header = h("div.grid-header");
    this.body = h("div.grid-body");
    this.rowsEl = h("div.grid-rows");
    this.body.append(this.rowsEl);
    this.scroll.append(this.header, this.body);
    this.empty = h("div.grid-empty", "No data");
    this.info = h("span.grid-info");
    this.btnMore = h("button.btn.xs", { on: { click: () => this.loadMore(5000) } }, "Load more");
    this.btnAll = h("button.btn.xs", { on: { click: () => this.loadMore(null) } }, "Load all");
    this.statEl = h("span.grid-stats");
    this.stat = h("div.grid-status", o.statusStart || null, this.info, this.btnMore, this.btnAll, h("span.spacer"), this.statEl);
    this.el.append(tb, fb, this.scroll, this.stat);
    this.host.append(this.el);

    this.scroll.addEventListener("scroll", () => { this._renderRows(); this._placeEditor(); });
    new ResizeObserver(() => this._renderRows()).observe(this.scroll);
    this.rowsEl.addEventListener("mousedown", (e) => this._mouseDown(e));
    this.rowsEl.addEventListener("contextmenu", (e) => this._cellMenu(e));
    this.header.addEventListener("mousedown", (e) => this._headerDown(e));
    this.header.addEventListener("contextmenu", (e) => e.preventDefault());
    this.header.addEventListener("dblclick", (e) => {
      const rs = e.target.closest(".rs");
      if (rs) this.autofit(+rs.dataset.c);
    });
    this.scroll.addEventListener("keydown", (e) => this._key(e));
    // hover over a foreign key cell: preview of the referenced row
    this.rowsEl.addEventListener("mousemove", (e) => this._hover(e));
    this.rowsEl.addEventListener("mouseleave", () => this._hidePreview());
    this.scroll.addEventListener("scroll", () => this._hidePreview());
  }

  // ================================================================== data
  /** payload: {columns, kinds, rows, more, col_meta, editable} */
  setData(p) {
    this.cancelEdit();
    const prev = new Map(this.cols.map((c) => [c.name, c]));
    const prevOrder = this.order.length ? this.order.map((i) => this.cols[i].name) : null;
    const saved = this._saved();
    const meta = new Map((p.col_meta || []).map((m) => [m.name, m]));
    const base = p.columns.map((name, i) => {
      const old = prev.get(name);
      return {
        name, kind: p.kinds?.[i] || "text", base: i, computed: null, scale: p.scales?.[i] ?? old?.scale,
        width: old?.width || saved.widths?.[name] || this._guessWidth(name, p.kinds?.[i], p.rows, i, meta.get(name)),
        hidden: old ? old.hidden : (saved.hidden || []).includes(name),
        meta: meta.get(name),
      };
    });
    const comp = this.cols.filter((c) => c.computed).map((c) => ({ ...c, after: this._afterName(c) }));
    const restore = comp.length ? comp : (saved.computed || []).map((c) => ({
      name: c.name, kind: "computed", computed: { formula: c.formula, format: c.format || "general" },
      width: c.width || 140, after: c.after, hidden: false,
    }));
    this.nb = base.length;
    this.cols = [...base, ...restore.map((c) => ({ name: c.name, kind: "computed", computed: c.computed, width: c.width, hidden: c.hidden }))];
    this.order = base.map((_, i) => i);
    restore.forEach((c, k) => this._insertOrder(this.nb + k, c.after));
    this._applyOrderNames(prevOrder || saved.order);
    this.rows = p.rows || [];
    this.more = !!p.more;
    this.editable = !!(p.editable && this.opts.editable !== false);
    const valid = new Set(this.cols.map((_, i) => i));
    this.sort = this.sort.filter((s) => valid.has(s.col) && this.cols[s.col].name === s.name);
    for (const [k, f] of [...this.filters]) if (!valid.has(k) || this.cols[k].name !== f.name) this.filters.delete(k);
    this.anchor = { r: 0, c: 0 };
    this.focus = { r: 0, c: 0 };
    this._lastRow = undefined;
    this.recompute();
    this._notifyRow();
    this._notifyEdit();
  }

  _applyOrderNames(names) {
    if (!names || !names.length) return;
    const pos = new Map(names.map((n, i) => [n, i]));
    const known = this.order.filter((i) => pos.has(this.cols[i].name)).sort((a, b) => pos.get(this.cols[a].name) - pos.get(this.cols[b].name));
    const slots = this.order.map((i) => pos.has(this.cols[i].name));
    let k = 0;
    this.order = this.order.map((i, j) => (slots[j] ? known[k++] : i));
  }

  appendRows(rows, more) {
    const pending = this.rows.filter((r) => r._st === "new");
    this.rows = this.rows.filter((r) => r._st !== "new");
    // no push(...rows): with hundreds of thousands of rows the spread exceeds the argument limit of the browser
    for (const r of rows) this.rows.push(r);
    for (const r of pending) this.rows.push(r);
    this.more = more;
    this.recompute();
  }

  async loadMore(n) {
    if (!this.opts.onLoadMore || !this.more) return;
    this.btnMore.disabled = this.btnAll.disabled = true;
    const label = this.btnAll.textContent;
    try {
      if (n === null) {
        // "Load all" in chunks: neither the server nor the browser has to build one huge response
        while (this.more && this.host.isConnected) {
          const r = await this.opts.onLoadMore(LOAD_ALL_CHUNK);
          if (!r) break;
          this.appendRows(r.rows, r.more);
          if (r.more) this.btnAll.textContent = `Loading… ${this.rows.length.toLocaleString("en-US")}`;
        }
      } else {
        const r = await this.opts.onLoadMore(n);
        if (r) this.appendRows(r.rows, r.more);
      }
    } catch (e) { toast(e.message, "error"); }
    finally { this.btnAll.textContent = label; this.btnMore.disabled = this.btnAll.disabled = false; }
  }

  _afterName(c) {
    const i = this.cols.indexOf(c);
    const pos = this.order.indexOf(i);
    return pos > 0 ? this.cols[this.order[pos - 1]].name : null;
  }

  _insertOrder(colIdx, afterName) {
    this.order = this.order.filter((i) => i !== colIdx);
    const pos = afterName == null ? -1 : this.order.findIndex((i) => this.cols[i].name === afterName);
    if (afterName !== undefined && afterName !== null && pos >= 0) this.order.splice(pos + 1, 0, colIdx);
    else if (afterName === null) this.order.unshift(colIdx);
    else this.order.push(colIdx);
  }

  _guessWidth(name, kind, rows, i, meta) {
    let len = 0;
    for (let r = 0; r < Math.min(rows?.length || 0, 60); r++) {
      const v = rows[r][i];
      if (v !== null && v !== undefined) len = Math.max(len, String(v).length);
    }
    const head = Math.max(name.length * 7.6, (meta?.type || KIND_LABEL[kind] || "").length * 6.2) + 58;
    return Math.round(Math.min(380, Math.max(head, len * 7.4 + 22, kind === "number" ? 70 : 90)));
  }

  // ================================================================== computed columns
  get computed() { return this.cols.slice(this.nb).map((c) => ({ name: c.name, formula: c.computed.formula, format: c.computed.format })); }

  recompute() {
    if (this.cols.length > this.nb) {
      const kinds = this.cols.slice(0, this.nb).map((c) => c.kind);
      this.status = computeAll(this.cols.slice(0, this.nb), kinds, this.rows, this.computed, this._tables());
      this.cols.slice(this.nb).forEach((c, k) => {
        c.error = this.status[k]?.error || null;
        const first = this.rows.find((r) => r[this.nb + k] !== null && r[this.nb + k] !== undefined && !isErr(r[this.nb + k]));
        const v = first ? first[this.nb + k] : null;
        c.rkind = typeof v === "number" ? "number" : v instanceof Date ? "date" : typeof v === "boolean" ? "bool" : "text";
      });
    } else {
      for (const r of this.rows) r.length = this.nb;
    }
    this.refresh();
  }

  /** data of the other tables used by lookups (Table[Column]); loaded once per grid, then the columns are computed again */
  _tables(onLoaded = () => this.recompute(), computed = this.computed) {
    if (!this.opts.lookupTable) return null;
    this._ext ||= new Map();
    const need = formulaTables(this.cols.slice(0, this.nb), computed);
    for (const name of need) {
      const key = name.toLowerCase();
      if (this._ext.has(key)) continue;
      this._ext.set(key, null);
      this.opts.lookupTable(name)
        .then((r) => { this._ext.set(key, r); onLoaded(); })
        .catch((e) => { this._ext.set(key, { error: e.message }); onLoaded(); });
    }
    return (name) => (this._ext.has(name.toLowerCase()) ? this._ext.get(name.toLowerCase()) : null);
  }

  /** forget the loaded lookup tables (Refresh) */
  clearLookupTables() { this._ext = new Map(); }

  _save() {
    if (!this.opts.storageKey) return;
    const widths = {};
    for (const c of this.cols) widths[c.name] = Math.round(c.width);
    storage("grid:" + this.opts.storageKey, {
      widths, hidden: this.cols.filter((c) => c.hidden).map((c) => c.name),
      order: this.order.map((i) => this.cols[i].name),
      computed: this.cols.slice(this.nb).map((c) => ({ name: c.name, formula: c.computed.formula, format: c.computed.format, width: c.width, after: this._afterName(c) })),
    });
  }

  _saved() { return (this.opts.storageKey && storage("grid:" + this.opts.storageKey)) || {}; }

  addComputed(name, formula, format = "general", after) {
    if (this.cols.some((c) => c.name.toLowerCase() === name.toLowerCase())) throw new Error(`Column "${name}" already exists`);
    this.cols.push({ name, kind: "computed", computed: { formula, format }, width: 150, hidden: false });
    this._insertOrder(this.cols.length - 1, after === undefined ? undefined : after);
    this.recompute();
    this._save();
  }

  updateComputed(idx, name, formula, format, after) {
    const c = this.cols[idx];
    const oldName = c.name;
    if (name !== oldName && this.cols.some((x) => x !== c && x.name.toLowerCase() === name.toLowerCase())) throw new Error(`Column "${name}" already exists`);
    if (name !== oldName) {
      const re = new RegExp(`\\[(@?)${oldName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\]`, "gi");
      for (const o of this.cols.slice(this.nb)) if (o !== c) o.computed.formula = o.computed.formula.replace(re, `[$1${name}]`);
    }
    c.name = name;
    c.computed = { formula, format };
    if (after !== undefined) this._insertOrder(idx, after);
    this.recompute();
    this._save();
  }

  removeComputed(idx) {
    const c = this.cols[idx];
    if (!c || !c.computed) return;
    const k = idx - this.nb;
    this.cols.splice(idx, 1);
    for (const r of this.rows) r.splice(this.nb + k, 1);
    this.order = this.order.filter((i) => i !== idx).map((i) => (i > idx ? i - 1 : i));
    this.sort = this.sort.filter((s) => s.col !== idx).map((s) => ({ ...s, col: s.col > idx ? s.col - 1 : s.col }));
    const nf = new Map();
    for (const [i, f] of this.filters) if (i !== idx) nf.set(i > idx ? i - 1 : i, f);
    this.filters = nf;
    this.recompute();
    this._save();
  }

  // ================================================================== filter / sort pipeline
  _fkey(v, ci) {
    if (v === null || v === undefined || v === "") return "";
    if (isErr(v)) return v.code;
    return this.cols[ci].computed ? this._text(v, ci) : keyOf(v);
  }

  _passes(row, colIdx, f) {
    const v = row[colIdx];
    const key = this._fkey(v, colIdx);
    if (f.values && !f.values.has(key)) return false;
    const c = f.cond;
    if (!c || !c.op) return true;
    const blank = key === "";
    if (c.op === "blank") return blank;
    if (c.op === "nblank") return !blank;
    const s = key.toLowerCase(), t = String(c.v ?? "").toLowerCase();
    switch (c.op) {
      case "contains": return s.includes(t);
      case "ncontains": return !s.includes(t);
      case "starts": return s.startsWith(t);
      case "ends": return s.endsWith(t);
    }
    const val = this._typed(v, colIdx);
    const tv = this._parseTarget(c.v, colIdx);
    if (c.op === "eq") return blank ? t === "" : cmp(val, tv) === 0;
    if (c.op === "ne") return blank ? t !== "" : cmp(val, tv) !== 0;
    if (blank) return false;
    const r = cmp(val, tv);
    switch (c.op) {
      case "gt": return r > 0;
      case "ge": return r >= 0;
      case "lt": return r < 0;
      case "le": return r <= 0;
      case "between": return r >= 0 && cmp(val, this._parseTarget(c.v2, colIdx)) <= 0;
    }
    return true;
  }

  _kindOf(colIdx) { const c = this.cols[colIdx]; return c.computed ? c.rkind : c.kind; }

  _typed(v, colIdx) {
    const k = this._kindOf(colIdx);
    if (typeof v === "string" && (k === "date" || k === "datetime")) return parseDate(v) || v;
    return v;
  }

  _parseTarget(t, colIdx) {
    const k = this._kindOf(colIdx);
    const s = String(t ?? "").trim();
    if (k === "number") { const n = parseFloat(s.replace(/\s/g, "").replace(",", ".")); return isNaN(n) ? s : n; }
    if (k === "date" || k === "datetime") return parseDate(s) || s;
    return s;
  }

  refresh() {
    const active = [...this.filters].filter(([, f]) => f.values || (f.cond && f.cond.op));
    const visibleCols = this.order.filter((i) => !this.cols[i].hidden);
    const q = this.search;
    let view = [];
    const added = [];
    for (let i = 0; i < this.rows.length; i++) {
      const r = this.rows[i];
      if (r._st === "new") { added.push(i); continue; }   // new rows are always visible, at the end
      let ok = true;
      for (const [ci, f] of active) if (!this._passes(r, ci, f)) { ok = false; break; }
      if (ok && q) {
        ok = false;
        for (const ci of visibleCols) {
          const v = r[ci];
          if (v !== null && v !== undefined && this._text(v, ci).toLowerCase().includes(q)) { ok = true; break; }
        }
      }
      if (ok) view.push(i);
    }
    if (this.sort.length) {
      const keys = this.sort.map((s) => ({ ...s, kind: this._kindOf(s.col) }));
      view.sort((a, b) => {
        for (const s of keys) {
          const x = this.rows[a][s.col], y = this.rows[b][s.col];
          const xe = x === null || x === undefined || x === "" || isErr(x), ye = y === null || y === undefined || y === "" || isErr(y);
          if (xe || ye) { if (xe && ye) continue; return xe ? 1 : -1; }
          let r;
          if (typeof x === "number" && typeof y === "number") r = x - y;
          else if (typeof x === "string" && typeof y === "string") r = x.localeCompare(y, "sl", { numeric: true, sensitivity: "base" });
          else r = cmp(x, y);
          if (r) return s.dir === "asc" ? r : -r;
        }
        return a - b;
      });
    }
    this.view = view.concat(added);
    this.focus.r = Math.min(this.focus.r, Math.max(0, this.view.length - 1));
    this.anchor.r = Math.min(this.anchor.r, Math.max(0, this.view.length - 1));
    this._renderHeader();
    this._renderRows(true);
    this._updateInfo();
    this._updateFormulaBar();
    this._updateStats();
    this._notifyRow();
  }

  clearFilters() {
    this.filters.clear();
    this.sort = [];
    this.search = "";
    this.searchInp.value = "";
    this.refresh();
  }

  showHidden() { this.cols.forEach((c) => (c.hidden = false)); this._save(); this.refresh(); }

  _updateInfo() {
    const total = this.rows.length;
    const shown = this.view.length;
    const filtered = this.filters.size || this.search;
    this.info.innerHTML = filtered
      ? `Showing <b>${shown.toLocaleString("en-US")}</b> of ${total.toLocaleString("en-US")} rows`
      : `<b>${total.toLocaleString("en-US")}</b> rows`;
    if (this.more) this.info.innerHTML += ` <span class="warn" title="The server has more rows. Filters and sorting work on the loaded rows.">· only the first ${total.toLocaleString("en-US")} are loaded</span>`;
    this.btnMore.style.display = this.btnAll.style.display = this.more ? "" : "none";
    this.btnClear.disabled = !(this.filters.size || this.sort.length || this.search);
    this.btnHidden.style.display = this.cols.some((c) => c.hidden) ? "" : "none";
  }

  // ================================================================== rendering
  get visibleOrder() { return this.order.filter((i) => !this.cols[i].hidden); }

  _text(v, ci) {
    const c = this.cols[ci];
    if (c.computed) return fdisplay(v, c.computed.format);
    if (v === null || v === undefined) return "";
    if (typeof v === "boolean") return v ? "true" : "false";
    return String(v);
  }

  _typeLabel(c) {
    if (c.computed) return "ƒx " + ({ general: c.rkind ? KIND_LABEL[c.rkind] || "" : "", num0: "number", num2: "number", pct: "percent", eur: "currency", date: "date", text: "text" }[c.computed.format] || "");
    return c.meta?.type || KIND_LABEL[c.kind] || c.kind;
  }

  _colX(pos) {
    const vo = this.visibleOrder;
    let x = RN_W;
    for (let p = 0; p < pos; p++) x += this.cols[vo[p]].width;
    return x;
  }

  _renderHeader() {
    const vo = this.visibleOrder;
    const total = RN_W + vo.reduce((s, i) => s + this.cols[i].width, 0);
    this.totalWidth = total;
    let l = `<div class="hrow letters" style="width:${total}px"><div class="hc corner" style="width:${RN_W}px" title="Select all"></div>`;
    let n = `<div class="hrow names" style="width:${total}px"><div class="hc corner" style="width:${RN_W}px"></div>`;
    const c0 = Math.min(this.anchor.c, this.focus.c), c1 = Math.max(this.anchor.c, this.focus.c);
    vo.forEach((ci, pos) => {
      const c = this.cols[ci];
      const w = c.width;
      const inSel = pos >= c0 && pos <= c1;
      l += `<div class="hc letter${inSel ? " hl" : ""}${c.computed ? " comp" : ""}" style="width:${w}px" data-c="${pos}">${colLetter(pos)}</div>`;
      const si = this.sort.findIndex((s) => s.col === ci);
      const sortMark = si >= 0 ? `<span class="sortmark">${this.sort[si].dir === "asc" ? "▲" : "▼"}${this.sort.length > 1 ? `<sub>${si + 1}</sub>` : ""}</span>` : "";
      const f = this.filters.get(ci);
      const filt = f && (f.values || f.cond?.op) ? `<span class="filtmark" title="Filtered">⧩</span>` : "";
      const m = c.meta;
      const title = c.computed
        ? `Computed column\n=${c.computed.formula.replace(/^=/, "")}${c.error ? "\n⚠ " + c.error : ""}`
        : `${c.name}\n${this._typeLabel(c)}${m?.pk ? " · primary key" : ""}${m?.nullable === false ? " · NOT NULL" : ""}${m?.fk ? `\n↗ foreign key → ${m.fk.table}.${m.fk.column}` : ""}\nDrag to move the column`;
      n += `<div class="hc name${c.computed ? " comp" : ""}${c.error ? " err" : ""}${inSel ? " hl" : ""}" style="width:${w}px" data-c="${pos}" title="${esc(title)}">`
        + `<div class="hline">${c.computed ? '<span class="fxb">ƒx</span>' : ""}${m?.pk ? '<span class="pkb" title="Primary key">🔑</span>' : ""}${m?.fk ? '<span class="fkb">↗</span>' : ""}<span class="nm">${esc(c.name)}</span>${sortMark}${filt}</div>`
        + `<div class="htype">${esc(this._typeLabel(c))}${m?.nullable === false && !m?.pk ? " · NN" : ""}</div>`
        + `<button class="dd" data-c="${pos}" tabindex="-1" title="Sort and filter">▾</button><span class="rs" data-c="${pos}" title="Drag to resize, double-click to auto-fit"></span></div>`;
    });
    this.header.innerHTML = l + "</div>" + n + "</div>";
    this.body.style.height = this.view.length * RH + "px";
    this.body.style.width = total + "px";
    if (!this.view.length) {
      if (!this.empty.parentNode) this.scroll.append(this.empty);
      this.empty.textContent = this.rows.length ? "No rows match the filters" : "No data";
    } else this.empty.remove();
  }

  _renderRows(force) {
    const ds = displaySettings();
    const st = this.scroll.scrollTop;
    const hh = this.header.offsetHeight || 50;
    const first = Math.max(0, Math.floor((st - hh) / RH) - 8);
    const count = Math.ceil((this.scroll.clientHeight || 600) / RH) + 16;
    const last = Math.min(this.view.length, first + count);
    if (!force && this._range && this._range[0] === first && this._range[1] === last) return;
    this._range = [first, last];
    const vo = this.visibleOrder;
    const r0 = Math.min(this.anchor.r, this.focus.r), r1 = Math.max(this.anchor.r, this.focus.r);
    const c0 = Math.min(this.anchor.c, this.focus.c), c1 = Math.max(this.anchor.c, this.focus.c);
    const parts = [];
    for (let vr = first; vr < last; vr++) {
      const row = this.rows[this.view[vr]];
      const rsel = vr >= r0 && vr <= r1;
      const stc = row._st ? ` st-${row._st}` : "";
      const mark = row._st === "new" ? "✚" : row._st === "del" ? "✖" : row._st === "mod" ? "✎" : vr + 1;
      parts.push(`<div class="row${vr % 2 ? " odd" : ""}${stc}" style="top:${vr * RH}px;width:${this.totalWidth}px"><div class="rn${rsel ? " hl" : ""}" style="width:${RN_W}px" data-r="${vr}">${mark}</div>`);
      for (let p = 0; p < vo.length; p++) {
        const ci = vo[p];
        const c = this.cols[ci];
        const v = row[ci];
        let cls = "c";
        let text, title = "", extra = "";
        if (c.computed) {
          cls += " comp";
          if (isErr(v)) { cls += " err"; text = v.code; title = v.msg; }
          else { text = fdisplay(v, c.computed.format); if (typeof v === "number" || (c.computed.format !== "general" && c.computed.format !== "text")) cls += " num"; }
        } else if (v === null || v === undefined) { cls += " null"; text = "NULL"; }
        else {
          text = typeof v === "boolean" ? (v ? "✓" : "✗") : (c.kind === "number" || c.kind === "date" || c.kind === "datetime") ? formatCell(v, c.kind, c.scale, ds) : String(v);
          if (c.kind === "number") cls += " num";
          else if (c.kind === "bool") {
            cls += " bool";
            extra = `<span class="cbx${truthy(v) ? " on" : ""}${this._canEdit(ci, row) ? "" : " ro"}" title="${truthy(v) ? "true" : "false"}"></span>`;
            text = "";
          } else if (c.kind === "blob" && text.startsWith("(BLOB")) {
            extra = `<span class="blobv" title="Show the content (double-click)">⊙</span>`;
          }
          if (text.length > 60) title = text.length > 2000 ? text.slice(0, 2000) + "…" : text;
          if (c.meta?.fk) { cls += " fkc"; extra += `<span class="fk" title="Jump to the related row in ${esc(c.meta.fk.table)} (Ctrl+click)">↗</span>`; }
        }
        if (row._chg && row._chg.has(ci)) cls += " mod";
        if (rsel && p >= c0 && p <= c1) cls += " sel";
        if (vr === this.focus.r && p === this.focus.c) cls += " active";
        parts.push(`<div class="${cls}" style="width:${c.width}px" data-r="${vr}" data-c="${p}"${title ? ` title="${esc(title)}"` : ""}>${extra}${esc(text.length > 500 ? text.slice(0, 500) + "…" : text)}</div>`);
      }
      parts.push("</div>");
    }
    this.rowsEl.innerHTML = parts.join("");
  }

  // ================================================================== selection
  _cellFromEvent(e) {
    const c = e.target.closest(".c");
    if (c) return { r: +c.dataset.r, c: +c.dataset.c };
    const rn = e.target.closest(".rn");
    if (rn) return { r: +rn.dataset.r, c: -1 };
    return null;
  }

  _mouseDown(e) {
    if (e.button !== 0) return;
    const cell = this._cellFromEvent(e);
    if (!cell) return;
    if (this._editor && e.target.closest(".cell-editor")) return;
    this.commitEdit();
    this.scroll.focus({ preventScroll: true });
    e.preventDefault();
    this._hidePreview();
    // double click (detected here: the rows are re-rendered between the clicks, so "dblclick" never reaches a cell)
    const now = performance.now();
    const dbl = this._lastDown && now - this._lastDown.t < 450 && this._lastDown.r === cell.r && this._lastDown.c === cell.c && cell.c >= 0;
    this._lastDown = dbl ? null : { t: now, r: cell.r, c: cell.c };
    if (dbl && !e.target.classList.contains("cbx") && !e.target.classList.contains("blobv")) {
      const ci = this.visibleOrder[cell.c];
      const col = this.cols[ci];
      if (col?.computed) this.formulaDialog(ci);
      else if (col?.kind === "blob") this.showBlob(ci, this.view[cell.r]);
      else if (col?.kind !== "bool") this.beginEdit();
      return;
    }
    if (cell.c >= 0 && e.target.classList.contains("cbx")) {
      const ci = this.visibleOrder[cell.c];
      this.anchor = { ...cell }; this.focus = { ...cell }; this._selChanged();
      this.toggleBool(ci, this.view[cell.r]);
      return;
    }
    if (cell.c >= 0 && e.target.classList.contains("blobv")) {
      this.anchor = { ...cell }; this.focus = { ...cell }; this._selChanged();
      this.showBlob(this.visibleOrder[cell.c], this.view[cell.r]);
      return;
    }
    if (cell.c >= 0 && (e.target.classList.contains("fk") || (e.ctrlKey || e.metaKey))) {
      const ci = this.visibleOrder[cell.c];
      if (this.cols[ci].meta?.fk) { this.anchor = { ...cell }; this.focus = { ...cell }; this._selChanged(); this.jumpFk(ci, this.view[cell.r]); return; }
    }
    const maxC = this.visibleOrder.length - 1;
    if (cell.c === -1) {
      if (!e.shiftKey) this.anchor = { r: cell.r, c: 0 };
      this.focus = { r: cell.r, c: maxC };
      this.anchor.c = 0;
      this._selChanged();
      return;
    }
    if (e.shiftKey) this.focus = cell; else { this.anchor = { ...cell }; this.focus = { ...cell }; }
    this._selChanged();
    const move = (ev) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY)?.closest?.(".c");
      if (el && this.rowsEl.contains(el)) {
        const f = { r: +el.dataset.r, c: +el.dataset.c };
        if (f.r !== this.focus.r || f.c !== this.focus.c) { this.focus = f; this._selChanged(); }
      }
    };
    const up = () => { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  }

  _headerDown(e) {
    const dd = e.target.closest(".dd");
    const rs = e.target.closest(".rs");
    if (dd) { e.preventDefault(); e.stopPropagation(); this.columnMenu(+dd.dataset.c, dd); return; }
    if (rs) { this._resize(e, +rs.dataset.c); return; }
    if (e.target.closest(".corner")) { this.selectAll(); return; }
    const hc = e.target.closest(".hc[data-c]");
    if (!hc) return;
    this.commitEdit();
    if (e.button === 2) { e.preventDefault(); this.columnMenu(+hc.dataset.c, hc); return; }
    if (e.button !== 0) return;
    const p = +hc.dataset.c;
    if (e.shiftKey) this.focus = { r: this.view.length - 1, c: p };
    else { this.anchor = { r: 0, c: p }; this.focus = { r: Math.max(0, this.view.length - 1), c: p }; }
    this.scroll.focus({ preventScroll: true });
    this._selChanged();
    if (hc.classList.contains("name")) this._dragColumn(e, p);
  }

  // drag & drop column reordering (Excel-like: drag the column header)
  _dragColumn(e, pos) {
    const x0 = e.clientX;
    let ghost = null, marker = null, target = null;
    const vo = this.visibleOrder;
    const move = (ev) => {
      if (!ghost && Math.abs(ev.clientX - x0) < 6) return;
      if (!ghost) {
        ghost = h("div.col-ghost", this.cols[vo[pos]].name);
        marker = h("div.col-marker");
        document.body.append(ghost, marker);
        document.body.classList.add("dragging-col");
      }
      ghost.style.left = ev.clientX + 12 + "px";
      ghost.style.top = ev.clientY + 8 + "px";
      const hr = this.header.getBoundingClientRect();
      const x = ev.clientX - hr.left;
      let acc = RN_W, t = vo.length;
      for (let p = 0; p < vo.length; p++) {
        const w = this.cols[vo[p]].width;
        if (x < acc + w / 2) { t = p; break; }
        acc += w;
      }
      target = t;
      const sr = this.scroll.getBoundingClientRect();
      const mx = hr.left + this._colX(t);
      marker.style.left = Math.max(sr.left, Math.min(sr.right, mx)) - 1 + "px";
      marker.style.top = sr.top + "px";
      marker.style.height = sr.height + "px";
      // auto scroll near the edges
      if (ev.clientX > sr.right - 30) this.scroll.scrollLeft += 20;
      if (ev.clientX < sr.left + RN_W + 20) this.scroll.scrollLeft -= 20;
    };
    const up = () => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      if (!ghost) return;
      ghost.remove(); marker.remove();
      document.body.classList.remove("dragging-col");
      if (target === null || target === pos || target === pos + 1) return;
      this.moveColumn(pos, target);
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  }

  /** move visible column at position `from` so that it lands before visible position `to` */
  moveColumn(from, to) {
    const vo = this.visibleOrder;
    const ci = vo[from];
    const beforeCi = vo[to];   // undefined = move to the end
    this.order = this.order.filter((i) => i !== ci);
    const at = beforeCi === undefined ? this.order.length : this.order.indexOf(beforeCi);
    this.order.splice(at, 0, ci);
    const np = this.visibleOrder.indexOf(ci);
    this.anchor = { r: 0, c: np };
    this.focus = { r: Math.max(0, this.view.length - 1), c: np };
    this._save();
    this.refresh();
  }

  selectAll() {
    this.anchor = { r: 0, c: 0 };
    this.focus = { r: Math.max(0, this.view.length - 1), c: Math.max(0, this.visibleOrder.length - 1) };
    this._selChanged();
  }

  _selChanged(scrollTo) {
    this._renderRows(true);
    this._renderHeader();
    this._updateFormulaBar();
    this._updateStats();
    if (scrollTo) this._ensureVisible();
    this._notifyRow();
  }

  _notifyRow() {
    if (!this.opts.onRowChange) return;
    const ri = this.view[this.focus.r];
    const row = ri === undefined ? null : this.rows[ri];
    if (row === this._lastRow) return;
    this._lastRow = row;
    this.opts.onRowChange(row ? this.rowObject(row) : null, row);
  }

  /** {columnName: value} of the base columns of a row */
  rowObject(row) {
    const o = {};
    for (let i = 0; i < this.nb; i++) o[this.cols[i].name] = row[i] === undefined ? null : row[i];
    return o;
  }

  get currentRow() { const ri = this.view[this.focus.r]; return ri === undefined ? null : this.rows[ri]; }

  _ensureVisible() {
    const hh = this.header.offsetHeight;
    const top = this.focus.r * RH + hh;
    const s = this.scroll;
    if (top - hh < s.scrollTop) s.scrollTop = top - hh;
    else if (top + RH > s.scrollTop + s.clientHeight) s.scrollTop = top + RH - s.clientHeight;
    const x = this._colX(this.focus.c);
    const w = this.cols[this.visibleOrder[this.focus.c]]?.width || 0;
    if (x - RN_W < s.scrollLeft) s.scrollLeft = x - RN_W;
    else if (x + w > s.scrollLeft + s.clientWidth) s.scrollLeft = x + w - s.clientWidth;
  }

  // ================================================================== navigation & toolbar actions
  async goRow(where) {
    this.commitEdit();
    if (where === "last" && this.more) await this.loadMore(null);
    const n = this.view.length;
    if (!n) return;
    let r = this.focus.r;
    if (where === "first") r = 0;
    else if (where === "last") r = n - 1;
    else if (where === "prev") r = Math.max(0, r - 1);
    else if (where === "next") r = Math.min(n - 1, r + 1);
    this.focus = { r, c: this.focus.c };
    this.anchor = { ...this.focus };
    this._selChanged(true);
    this.scroll.focus({ preventScroll: true });
  }

  goToCell(viewRow, pos) {
    this.focus = { r: Math.max(0, Math.min(this.view.length - 1, viewRow)), c: pos };
    this.anchor = { ...this.focus };
    this._selChanged(true);
  }

  sortCurrent(dir) {
    const ci = this.visibleOrder[this.focus.c];
    if (ci === undefined) return;
    this.sort = [{ col: ci, dir, name: this.cols[ci].name }];
    this.refresh();
  }

  filterBySelection(exclude) {
    const ci = this.visibleOrder[this.focus.c];
    const row = this.currentRow;
    if (ci === undefined || !row) return;
    const key = this._fkey(row[ci], ci);
    const cur = this.filters.get(ci);
    let values;
    if (exclude) {
      const all = new Set(this.rows.map((r) => this._fkey(r[ci], ci)));
      if (cur?.values) for (const v of [...all]) if (!cur.values.has(v)) all.delete(v);
      all.delete(key);
      values = all;
    } else values = new Set([key]);
    this.filters.set(ci, { name: this.cols[ci].name, values, cond: cur?.cond || null });
    this.refresh();
  }

  autofitAll() {
    this.visibleOrder.forEach((_, p) => this.autofit(p, true));
    this._save();
    this.refresh();
  }

  // ---- find column by part of its name
  _initColFind() {
    let items = [], sel = 0;
    const render = () => {
      const q = this.colFind.value.trim().toLowerCase();
      const vo = this.order;
      items = q ? vo.filter((i) => this.cols[i].name.toLowerCase().includes(q)) : [];
      items.sort((a, b) => this.cols[a].name.toLowerCase().indexOf(q) - this.cols[b].name.toLowerCase().indexOf(q));
      sel = 0;
      this.colFindPop.innerHTML = "";
      items.slice(0, 40).forEach((ci, k) => {
        const c = this.cols[ci];
        const nm = esc(c.name).replace(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "i"), "<mark>$1</mark>");
        this.colFindPop.append(h(`div.ac-item${k === 0 ? ".sel" : ""}`, {
          on: { mousedown: (e) => { e.preventDefault(); sel = k; pick(); } },
        }, h("span.ac-kind.k-column", c.computed ? "ƒ" : colLetter(Math.max(0, this.visibleOrder.indexOf(ci))).slice(0, 2)),
        h("span.ac-label", { html: nm }), h("span.ac-hint", (c.hidden ? "skrit · " : "") + this._typeLabel(c))));
      });
      this.colFindPop.style.display = items.length ? "block" : "none";
    };
    const pick = () => {
      const ci = items[sel];
      if (ci === undefined) return;
      this.colFindPop.style.display = "none";
      this.goToColumn(ci);
      this.colFind.value = "";
    };
    this.colFind.addEventListener("input", render);
    this.colFind.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        sel = Math.max(0, Math.min(items.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
        [...this.colFindPop.children].forEach((c, k) => c.classList.toggle("sel", k === sel));
      } else if (e.key === "Enter") { e.preventDefault(); pick(); }
      else if (e.key === "Escape") { this.colFindPop.style.display = "none"; this.colFind.value = ""; this.scroll.focus(); }
    });
    this.colFind.addEventListener("blur", () => setTimeout(() => (this.colFindPop.style.display = "none"), 150));
  }

  /** scroll to a column (by column index) and select it */
  goToColumn(ci) {
    const c = this.cols[ci];
    if (c.hidden) { c.hidden = false; this._save(); this.refresh(); }
    const pos = this.visibleOrder.indexOf(ci);
    const r = Math.min(this.anchor.r, this.focus.r);
    this.focus = { r, c: pos };
    this.anchor = { r, c: pos };
    this._selChanged();
    const x = this._colX(pos);
    const s = this.scroll;
    s.scrollLeft = Math.max(0, x - RN_W - (s.clientWidth - RN_W - c.width) / 2);
    this.scroll.focus({ preventScroll: true });
    requestAnimationFrame(() => {
      const hc = this.header.querySelector(`.hc.name[data-c="${pos}"]`);
      if (hc) { hc.classList.add("flash"); setTimeout(() => hc.classList.remove("flash"), 1200); }
    });
  }

  _key(e) {
    if (this._editor) return;
    const n = this.view.length, m = this.visibleOrder.length;
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && e.key.toLowerCase() === "g") { e.preventDefault(); this.colFind.focus(); return; }
    if (ctrl && e.altKey && e.shiftKey && e.key.toLowerCase() === "e") { e.preventDefault(); this.quickExport(); return; }
    if (ctrl && e.shiftKey && e.key.toLowerCase() === "e") { e.preventDefault(); this.exportData(); return; }
    if (e.key === "F5" && this.opts.onRefresh) { e.preventDefault(); this.opts.onRefresh(); return; }
    if (!n || !m) return;
    if (ctrl && e.key.toLowerCase() === "c") { e.preventDefault(); this.copy(); return; }
    if (ctrl && e.key.toLowerCase() === "a") { e.preventDefault(); this.selectAll(); return; }
    if (this.editable) {
      const fci = this.visibleOrder[this.focus.c];
      const fc = this.cols[fci];
      if (e.key === " " && !ctrl && fc?.kind === "bool") { e.preventDefault(); this.toggleBool(fci, this.view[this.focus.r]); return; }
      // the list shows only the rows that match the value of the cell
      if (e.key === " " && ctrl && fc?.meta?.fk) { e.preventDefault(); this.beginEdit(); this._openLookup(this._editor?.inp.value ?? "", false); return; }
      if ((e.key === "F4" || (e.altKey && e.key === "ArrowDown")) && DATE_KINDS.has(fc?.kind)) { e.preventDefault(); this.beginEdit(); this._openDatePicker(); return; }
      if (e.key === "F2") { e.preventDefault(); this.beginEdit(); return; }
      if (e.key === "Delete" && ctrl) { e.preventDefault(); this.deleteRows(); return; }
      if (e.key === "Delete" || (ctrl && e.key === "0")) { e.preventDefault(); this.setNull(); return; }
      if (e.key === "Insert") { e.preventDefault(); this.opts.onInsertRow ? this.opts.onInsertRow() : this.addRow(); return; }
      if (e.key.length === 1 && !ctrl && !e.altKey) { e.preventDefault(); this.beginEdit(e.key); return; }
    }
    const page = Math.max(1, Math.floor(this.scroll.clientHeight / RH) - 2);
    let { r, c } = this.focus;
    switch (e.key) {
      case "ArrowDown": r = ctrl ? n - 1 : r + 1; break;
      case "ArrowUp": r = ctrl ? 0 : r - 1; break;
      case "ArrowRight": c = ctrl ? m - 1 : c + 1; break;
      case "ArrowLeft": c = ctrl ? 0 : c - 1; break;
      case "PageDown": r += page; break;
      case "PageUp": r -= page; break;
      case "Home": c = 0; if (ctrl) r = 0; break;
      case "End": c = m - 1; if (ctrl) r = n - 1; break;
      case "Tab": c += e.shiftKey ? -1 : 1; break;
      case "Enter": r += e.shiftKey ? -1 : 1; break;
      default: return;
    }
    e.preventDefault();
    this.focus = { r: Math.max(0, Math.min(n - 1, r)), c: Math.max(0, Math.min(m - 1, c)) };
    if (!e.shiftKey || e.key === "Tab" || e.key === "Enter") this.anchor = { ...this.focus };
    this._selChanged(true);
  }

  _selRange() {
    return [Math.min(this.anchor.r, this.focus.r), Math.max(this.anchor.r, this.focus.r),
      Math.min(this.anchor.c, this.focus.c), Math.max(this.anchor.c, this.focus.c)];
  }

  _updateFormulaBar() {
    const vo = this.visibleOrder;
    const { r, c } = this.focus;
    this.nameBox.textContent = vo.length && this.view.length ? `${colLetter(c)}${r + 1}` : "";
    const ci = vo[c];
    const col = this.cols[ci];
    if (!col || !this.view.length) { this.fbar.textContent = ""; this.fbar.className = "fbar-content"; return; }
    const row = this.rows[this.view[r]];
    const v = row?.[ci];
    if (col.computed) {
      this.fbar.className = "fbar-content formula";
      this.fbar.innerHTML = `<span class="f">=${esc(col.computed.formula.replace(/^\s*=/, ""))}</span><span class="res">→ ${esc(isErr(v) ? v.code + " – " + v.msg : fdisplay(v, col.computed.format))}</span>`;
    } else {
      this.fbar.className = "fbar-content" + (v === null || v === undefined ? " null" : "");
      let t = v === null || v === undefined ? "NULL" : String(v);
      if (row?._chg?.has(ci) && row._orig) t += `      (was: ${row._orig[ci] === null || row._orig[ci] === undefined ? "NULL" : row._orig[ci]})`;
      this.fbar.textContent = t;
    }
  }

  _updateStats() {
    const [r0, r1, c0, c1] = this._selRange();
    const vo = this.visibleOrder;
    const cells = (r1 - r0 + 1) * (c1 - c0 + 1);
    if (!this.view.length || cells <= 1) { this.statEl.innerHTML = this._statHint(); return; }
    let count = 0, ncount = 0, sum = 0, min = Infinity, max = -Infinity;
    if (cells <= 2_000_000) {
      for (let r = r0; r <= r1; r++) {
        const row = this.rows[this.view[r]];
        for (let p = c0; p <= c1; p++) {
          const v = row[vo[p]];
          if (v === null || v === undefined || v === "" || isErr(v)) continue;
          count++;
          if (typeof v === "number") { ncount++; sum += v; if (v < min) min = v; if (v > max) max = v; }
        }
      }
    }
    const f = (x) => x.toLocaleString("en-US", { maximumFractionDigits: 4 });
    let s = `<span>Selected: <b>${(r1 - r0 + 1).toLocaleString("en-US")}</b> × <b>${c1 - c0 + 1}</b></span><span>Count: <b>${f(count)}</b></span>`;
    if (ncount) s += `<span>Sum: <b>${f(sum)}</b></span><span>Average: <b>${f(sum / ncount)}</b></span><span>Min: <b>${f(min)}</b></span><span>Max: <b>${f(max)}</b></span>`;
    this.statEl.innerHTML = s;
  }

  _statHint() {
    return this.editable
      ? `<span class="hint">Edit: double-click, F2 or just type · Delete = NULL · Insert = new row · Ctrl+Delete = delete row · changes are saved only on Commit</span>`
      : `<span class="hint">Tip: drag a column header to move it · ▾ to sort and filter · select cells for sum and average · Ctrl+G find column</span>`;
  }

  // ================================================================== editing
  _canEdit(ci, row) {
    const c = this.cols[ci];
    return this.editable && c && !c.computed && c.kind !== "blob" && row && row._st !== "del" && !c.meta?.autoinc_readonly;
  }

  beginEdit(initial) {
    const row = this.currentRow;
    const ci = this.visibleOrder[this.focus.c];
    if (!this._canEdit(ci, row)) {
      if (this.editable && row?._st === "del") toast("The row is marked for deletion", "info", 1500);
      return;
    }
    this.cancelEdit();
    this._ensureVisible();
    const v = row[ci];
    const long = typeof v === "string" && (v.length > 80 || v.includes("\n"));
    const inp = h(long ? "textarea.cell-editor" : "input.cell-editor", { spellcheck: false });
    inp.value = initial !== undefined ? initial : v === null || v === undefined ? "" : String(v);
    this._editor = { inp, ri: this.view[this.focus.r], ci, wasNull: v === null || v === undefined, long };
    this.body.append(inp);
    const col = this.cols[ci];
    if (DATE_KINDS.has(col.kind)) {
      const btn = h("button.cell-pick", { type: "button", title: "Calendar / clock (F4, Alt+↓)", tabindex: -1 }, col.kind === "time" ? "◷" : "▦");
      btn.addEventListener("mousedown", (e) => { e.preventDefault(); this._openDatePicker(); });
      this._editor.btn = btn;
      this.body.append(btn);
    } else if (col.meta?.fk && this.opts.fkLookup && col.meta.fk.columns.length === 1) {
      const btn = h("button.cell-pick", { type: "button", title: `Choose from ${col.meta.fk.table} (Ctrl+Space; again: search in all columns / in one column)`, tabindex: -1 }, "▾");
      btn.addEventListener("mousedown", (e) => { e.preventDefault(); this._toggleLookup(); });
      this._editor.btn = btn;
      this._editor.fk = true;
      this.body.append(btn);
      // typing and Ctrl+Space open the list searched in the key column only; Ctrl+Space / ▾ in the open list
      // switches between searching in all columns and in the key column
      inp.addEventListener("input", debounce(() => {
        if (this._editor?.inp !== inp) return;
        this._openLookup(inp.value, this._editor.lookup?.isOpen() ? this._editor.lookupAll : false);
      }, 200));
      if (initial !== undefined) setTimeout(() => { if (this._editor?.inp === inp) this._openLookup(inp.value, false); }, 0);
    }
    this._placeEditor();
    inp.focus();
    if (initial === undefined) inp.select(); else inp.setSelectionRange(inp.value.length, inp.value.length);
    inp.addEventListener("keydown", (e) => {
      e.stopPropagation();   // keys typed in the editor must not reach the grid's own keyboard handler
      const lk = this._editor?.lookup;
      if (lk && lk.isOpen()) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); lk.move(e.key === "ArrowDown" ? 1 : -1); return; }
        if (e.key === "PageDown" || e.key === "PageUp") { e.preventDefault(); lk.move(e.key === "PageDown" ? 10 : -10); return; }
        if (e.key === "Enter" && (lk.hasSelection() || lk.isLoading()) && !(long && e.shiftKey)) {
          e.preventDefault();
          const sh = e.shiftKey;
          lk.pickOr(() => { if (this._editor?.inp !== inp) return; this.commitEdit(); this._move(sh ? -1 : 1, 0); });
          return;
        }
        if (e.key === "Escape") { e.preventDefault(); lk.close(); return; }
      }
      if (e.key === " " && (e.ctrlKey || e.metaKey) && this._editor?.fk) { e.preventDefault(); this._toggleLookup(); return; }
      if ((e.key === "F4" || (e.altKey && e.key === "ArrowDown")) && DATE_KINDS.has(this.cols[ci].kind)) { e.preventDefault(); this._openDatePicker(); return; }
      if (e.key === "Escape") { e.preventDefault(); this.cancelEdit(); this.scroll.focus(); return; }
      if (e.key === "Enter" && !(long && e.shiftKey)) { e.preventDefault(); this.commitEdit(); this._move(e.shiftKey ? -1 : 1, 0); return; }
      if (e.key === "Tab") { e.preventDefault(); this.commitEdit(); this._move(0, e.shiftKey ? -1 : 1); return; }
      if ((e.ctrlKey || e.metaKey) && e.key === "0") { e.preventDefault(); inp.value = ""; this._editor.forceNull = true; this.commitEdit(); this.scroll.focus(); return; }
      if (!long && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); this.commitEdit(); this._move(e.key === "ArrowDown" ? 1 : -1, 0); }
    });
    inp.addEventListener("input", () => { if (this._editor) this._editor.forceNull = false; });
    inp.addEventListener("blur", () => setTimeout(() => { if (this._editor && this._editor.inp === inp && !this._editor.picking) this.commitEdit(); }, 0));
  }

  _placeEditor() {
    if (!this._editor) return;
    const vr = this.view.indexOf(this._editor.ri);
    const pos = this.visibleOrder.indexOf(this._editor.ci);
    if (vr < 0 || pos < 0) { this.cancelEdit(); return; }
    const s = this._editor.inp.style;
    s.top = vr * RH + "px";
    s.left = this._colX(pos) + "px";
    s.width = Math.max(this.cols[this._editor.ci].width, this._editor.long ? 320 : 0) + "px";
    s.height = this._editor.long ? RH * 4 + "px" : RH + "px";
    if (this._editor.btn) {
      const b = this._editor.btn.style;
      b.top = vr * RH + 1 + "px";
      b.left = this._colX(pos) + Math.max(this.cols[this._editor.ci].width, 0) - 20 + "px";
      s.paddingRight = "22px";
    }
  }

  // ------------------------------------------------------------------ pickers while editing
  _editorRect() {
    const r = this._editor.inp.getBoundingClientRect();
    return { left: r.left, top: r.top, bottom: r.bottom, right: r.right };
  }

  _openDatePicker() {
    const ed = this._editor;
    if (!ed) return;
    ed.picking = true;
    datePicker({
      rect: this._editorRect(), value: ed.inp.value, kind: this.cols[ed.ci].kind,
      onPick: (t) => { if (this._editor !== ed) return; ed.picking = false; ed.inp.value = t; ed.forceNull = false; this.commitEdit(); this.scroll.focus({ preventScroll: true }); },
      onNull: this.cols[ed.ci].meta?.nullable === false ? null : () => { if (this._editor !== ed) return; ed.picking = false; ed.inp.value = ""; ed.forceNull = true; this.commitEdit(); this.scroll.focus({ preventScroll: true }); },
      onClose: () => { if (this._editor === ed) { ed.picking = false; ed.inp.focus(); } },
    });
  }

  /**
   * list of rows of the referenced table (all its columns). all = false: typing – searched in the key column only, a row is
   * selected only when its key equals the text, so Enter keeps the typed value; all = true: Ctrl+Space / ▾ – searched in all columns
   */
  /** Ctrl+Space / ▾: open the list (searched in the key column) or, when it is open, switch all columns ↔ key column */
  _toggleLookup() {
    const ed = this._editor;
    if (!ed) { this.beginEdit(); this._openLookup(this._editor?.inp.value ?? "", false); return; }
    const open = ed.lookup?.isOpen();
    this._openLookup(ed.inp.value, open ? !ed.lookupAll : false);
  }

  _openLookup(q, all = false) {
    const ed = this._editor;
    if (!ed || !this.opts.fkLookup) return;
    const fk = this.cols[ed.ci].meta?.fk;
    if (!fk || fk.columns.length !== 1) return;
    ed.lookupAll = !!all;
    const title = () => (ed.lookupAll
      ? `${fk.table} – search in all columns · Ctrl+Space: search in ${fk.column} only · ↑↓ Enter to choose · Esc to close`
      : `${fk.table} – search in ${fk.column} only · Ctrl+Space: search in all columns · ↓ Enter to choose · Esc to close`);
    if (!ed.lookup || !ed.lookup.isOpen()) {
      ed.lookup = lookupList({
        rect: this._editorRect(), wide: true,
        load: (text) => this.opts.fkLookup(fk, { q: text, all: true, key_only: !ed.lookupAll }),
        select: (rows, keyIdx) => {
          if (ed.lookupAll) return rows.length ? 0 : -1;
          const t = ed.inp.value.trim().toLowerCase();
          return rows.findIndex((r) => String(r[keyIdx] ?? "").toLowerCase() === t);
        },
        onPick: (v) => { if (this._editor !== ed) return; ed.inp.value = v === null ? "" : String(v); ed.forceNull = v === null; this.commitEdit(); this.scroll.focus({ preventScroll: true }); },
      });
    }
    ed.lookup.setTitle(title(), ed.lookupAll ? null : fk.column);
    ed.lookup.update(q);
  }

  toggleBool(ci, ri) {
    const row = this.rows[ri];
    if (!this._canEdit(ci, row)) return;
    const v = row[ci];
    const nv = typeof v === "number" ? (truthy(v) ? 0 : 1) : !truthy(v);
    this.setCell(ri, ci, nv);
  }

  showBlob(ci, ri) {
    const row = this.rows[ri];
    if (!row || row[ci] === null || row[ci] === undefined) return;
    if (!this.opts.onBlob) { toast("Open the table to see the content of BLOB values", "info"); return; }
    this.opts.onBlob(this.cols[ci], row);
  }

  _hover(e) {
    if (!this.opts.fkLookup || this._editor) return;
    const el = e.target.closest(".c");
    const key = el ? el.dataset.r + ":" + el.dataset.c : null;
    if (key === this._hoverKey) return;
    this._hidePreview();
    this._hoverKey = key;
    if (!el) return;
    const ci = this.visibleOrder[+el.dataset.c];
    const c = this.cols[ci];
    const row = this.rows[this.view[+el.dataset.r]];
    if (!c?.meta?.fk || c.meta.fk.columns.length !== 1 || !row || row[ci] === null || row[ci] === undefined) return;
    this._hoverTimer = setTimeout(async () => {
      try {
        const data = await this.opts.fkLookup(c.meta.fk, { value: row[ci] });
        if (this._hoverKey !== key || !document.body.contains(el)) return;
        const r = el.getBoundingClientRect();
        this._preview = rowPreview({ left: r.left, top: r.top, bottom: r.bottom, right: r.right }, `${c.meta.fk.table} · ${c.meta.fk.column} = ${row[ci]}`, data);
      } catch { /* ignore */ }
    }, 650);
  }

  _hidePreview() {
    clearTimeout(this._hoverTimer);
    this._hoverKey = null;
    if (this._preview) { this._preview.remove(); this._preview = null; }
  }

  _move(dr, dc) {
    const n = this.view.length, m = this.visibleOrder.length;
    this.focus = { r: Math.max(0, Math.min(n - 1, this.focus.r + dr)), c: Math.max(0, Math.min(m - 1, this.focus.c + dc)) };
    this.anchor = { ...this.focus };
    this._selChanged(true);
    this.scroll.focus({ preventScroll: true });
  }

  cancelEdit() {
    if (!this._editor) return;
    const { inp, btn, lookup } = this._editor;
    this._editor = null;
    inp.remove();
    btn?.remove();
    lookup?.close();
    document.querySelectorAll(".dp-pop").forEach((p) => p._close?.());
  }

  commitEdit() {
    if (!this._editor) return;
    const { inp, ri, ci, wasNull, forceNull, btn, lookup } = this._editor;
    this._editor = null;
    inp.remove();
    btn?.remove();
    lookup?.close();
    let v = inp.value;
    if (forceNull || (v === "" && wasNull)) v = null;
    this.setCell(ri, ci, v);
  }

  /** change a base cell value (the change stays local until the owner commits it) */
  setCell(ri, ci, v) {
    const row = this.rows[ri];
    const c = this.cols[ci];
    if (!row || !c || c.computed) return;
    if (typeof v === "string" && c.kind === "number" && /^\s*[-+]?\d+([.,]\d+)?\s*$/.test(v)) v = parseFloat(v.replace(",", "."));
    if (typeof v === "string" && c.kind === "bool") {
      const t = v.trim().toLowerCase();
      if (["1", "true", "da", "d", "t", "yes", "✓"].includes(t)) v = true; else if (["0", "false", "ne", "n", "f", "no", "✗"].includes(t)) v = false;
    }
    if (same(row[ci], v) && (row[ci] === null) === (v === null)) return;
    if (!row._st) { row._orig = row.slice(0, this.nb); row._st = "mod"; row._chg = new Set(); }
    row._chg ||= new Set();
    row[ci] = v;
    row._chg.add(ci);
    if (row._st === "mod" && same(row._orig[ci], v) && (row._orig[ci] === null) === (v === null)) {
      row._chg.delete(ci);
      if (!row._chg.size) { delete row._st; delete row._orig; delete row._chg; }
    }
    this.recompute();
    this._notifyEdit();
  }

  setNull() {
    if (!this.editable) return;
    const [r0, r1, c0, c1] = this._selRange();
    const vo = this.visibleOrder;
    if ((r1 - r0 + 1) * (c1 - c0 + 1) > 5000) { toast("The selection is too large", "error"); return; }
    for (let r = r0; r <= r1; r++) {
      const ri = this.view[r];
      for (let p = c0; p <= c1; p++) if (this._canEdit(vo[p], this.rows[ri])) this.setCell(ri, vo[p], null);
    }
  }

  addRow(defaults = {}) {
    if (!this.editable) return;
    this.commitEdit();
    const row = new Array(this.cols.length).fill(null);
    row._st = "new";
    row._chg = new Set();
    for (const [k, v] of Object.entries(defaults)) {
      const i = this.cols.findIndex((c, j) => j < this.nb && c.name === k);
      if (i >= 0) { row[i] = v; row._chg.add(i); }
    }
    this.rows.push(row);
    this.recompute();
    const vr = this.view.indexOf(this.rows.length - 1);
    const firstEditable = this.visibleOrder.findIndex((ci) => !this.cols[ci].computed && !this.cols[ci].meta?.autoinc && row[ci] === null);
    this.goToCell(vr, Math.max(0, firstEditable));
    this.scroll.focus({ preventScroll: true });
    this._notifyEdit();
  }

  deleteRows() {
    if (!this.editable) return;
    this.commitEdit();
    const [r0, r1] = this._selRange();
    const ris = [];
    for (let r = r0; r <= r1; r++) ris.push(this.view[r]);
    const remove = new Set();
    for (const ri of ris) {
      const row = this.rows[ri];
      if (row._st === "new") remove.add(row);
      else if (row._st === "del") { row._st = row._chg && row._chg.size ? "mod" : undefined; if (!row._st) { delete row._st; delete row._orig; } }
      else { row._orig ||= row.slice(0, this.nb); row._st = "del"; }
    }
    if (remove.size) this.rows = this.rows.filter((r) => !remove.has(r));
    this.recompute();
    this._notifyEdit();
  }

  get pendingCount() { return this.rows.reduce((n, r) => n + (r._st ? 1 : 0), 0); }

  /** pending changes in the format expected by the server (/api/apply_edits) */
  changes() {
    const out = [];
    const obj = (arr) => { const o = {}; for (let i = 0; i < this.nb; i++) o[this.cols[i].name] = arr[i] === undefined ? null : arr[i]; return o; };
    for (const r of this.rows) {
      if (r._st === "del") out.push({ op: "delete", orig: obj(r._orig || r) });
      else if (r._st === "new") {
        const v = {};
        for (let i = 0; i < this.nb; i++) if (r[i] !== null && r[i] !== undefined) v[this.cols[i].name] = r[i];
        out.push({ op: "insert", values: v });
      } else if (r._st === "mod") {
        const v = {};
        for (const i of r._chg) v[this.cols[i].name] = r[i];
        out.push({ op: "update", orig: obj(r._orig), values: v });
      }
    }
    return out;
  }

  /** Rollback: forget all local changes */
  revertAll() {
    this.cancelEdit();
    this.rows = this.rows.filter((r) => r._st !== "new");
    for (const r of this.rows) {
      if (r._orig) for (let i = 0; i < this.nb; i++) r[i] = r._orig[i];
      delete r._st; delete r._orig; delete r._chg;
    }
    this.recompute();
    this._notifyEdit();
  }

  _notifyEdit() { this.opts.onEditChange && this.opts.onEditChange(this.pendingCount); }

  // ================================================================== state for another window (JSON)
  /** how the grid shows its data: widths, hidden and order of columns, computed columns, sorting, filters, search, cell */
  viewState() {
    const name = (i) => this.cols[i]?.name;
    return {
      widths: Object.fromEntries(this.cols.map((c) => [c.name, Math.round(c.width)])),
      hidden: this.cols.filter((c) => c.hidden).map((c) => c.name),
      order: this.order.map(name),
      computed: this.cols.slice(this.nb).map((c) => ({ name: c.name, formula: c.computed.formula, format: c.computed.format, width: c.width, after: this._afterName(c) })),
      sort: this.sort.map((s) => ({ name: name(s.col), dir: s.dir })),
      filters: [...this.filters].map(([ci, f]) => ({ name: name(ci), values: f.values ? [...f.values] : null, cond: f.cond || null })),
      search: this.search,
      focus: { ...this.focus },
      scroll: [this.scroll.scrollLeft, this.scroll.scrollTop],
    };
  }

  applyViewState(vs) {
    if (!vs) return;
    for (const c of this.cols.slice(this.nb)) if (!(vs.computed || []).some((x) => x.name === c.name)) this.removeComputed(this.cols.indexOf(c));
    for (const c of vs.computed || []) {
      if (this.cols.some((x) => x.name === c.name)) continue;
      try { this.addComputed(c.name, c.formula, c.format, c.after); } catch { /* a name of a column of the data */ }
    }
    const idx = (n) => this.cols.findIndex((c) => c.name === n);
    for (const c of this.cols) {
      if (vs.widths?.[c.name]) c.width = vs.widths[c.name];
      c.hidden = (vs.hidden || []).includes(c.name);
    }
    this._applyOrderNames(vs.order);
    this.sort = (vs.sort || []).map((s) => ({ col: idx(s.name), dir: s.dir, name: s.name })).filter((s) => s.col >= 0);
    this.filters = new Map();
    for (const f of vs.filters || []) {
      const ci = idx(f.name);
      if (ci >= 0) this.filters.set(ci, { name: f.name, values: f.values ? new Set(f.values) : null, cond: f.cond });
    }
    this.search = vs.search || "";
    this.searchInp.value = this.search;
    this.refresh();
    if (vs.focus) { this.anchor = { ...vs.focus }; this.focus = { ...vs.focus }; this._selChanged(false); }
    if (vs.scroll) requestAnimationFrame(() => { this.scroll.scrollLeft = vs.scroll[0]; this.scroll.scrollTop = vs.scroll[1]; this._renderRows(true); });
  }

  /** the changes not committed yet: rows by their index in the data, new rows with their values */
  editState() {
    const out = [];
    this.rows.forEach((r, ri) => {
      if (!r._st) return;
      out.push({ ri: r._st === "new" ? null : ri, st: r._st, vals: r.slice(0, this.nb), orig: r._orig || null, chg: r._chg ? [...r._chg] : [] });
    });
    return out;
  }

  applyEdits(list) {
    for (const e of list || []) {
      let row;
      if (e.st === "new") { row = new Array(this.cols.length).fill(null); this.rows.push(row); } else row = this.rows[e.ri];
      if (!row) continue;
      for (let i = 0; i < this.nb; i++) row[i] = e.vals[i];
      row._st = e.st;
      if (e.orig) row._orig = e.orig;
      row._chg = new Set(e.chg);
    }
    this.recompute();
    this._notifyEdit();
  }

  /** find and select the row whose base values match {col: value}; returns true if found */
  locate(match) {
    const idx = Object.entries(match).map(([k, v]) => [this.cols.findIndex((c, i) => i < this.nb && c.name.toLowerCase() === k.toLowerCase()), v]);
    if (idx.some(([i]) => i < 0)) return false;
    const ri = this.rows.findIndex((r) => idx.every(([i, v]) => same(r[i], v)));
    if (ri < 0) return false;
    let vr = this.view.indexOf(ri);
    if (vr < 0) { this.filters.clear(); this.search = ""; this.searchInp.value = ""; this.refresh(); vr = this.view.indexOf(ri); }
    const pos = Math.max(0, this.visibleOrder.indexOf(idx[0][0]));
    this.goToCell(vr, pos);
    const s = this.scroll;
    s.scrollTop = Math.max(0, vr * RH - s.clientHeight / 2);
    requestAnimationFrame(() => this.rowsEl.querySelector(`.row .c[data-r="${vr}"]`)?.parentElement.classList.add("flash"));
    return true;
  }

  jumpFk(ci, ri) {
    const c = this.cols[ci];
    const fk = c.meta?.fk;
    const row = this.rows[ri];
    if (!fk || !row || row[ci] === null || row[ci] === undefined) return;
    const match = {};
    fk.columns.forEach((col, k) => {
      const i = this.cols.findIndex((x, j) => j < this.nb && x.name === col);
      match[fk.ref_columns[k]] = i >= 0 ? row[i] : null;
    });
    this.opts.onFkJump && this.opts.onFkJump(fk, match);
  }

  // ================================================================== context menu on cells
  _cellMenu(e) {
    e.preventDefault();
    const cell = this._cellFromEvent(e);
    if (!cell || cell.c < 0) return;
    const [r0, r1, c0, c1] = this._selRange();
    if (!(cell.r >= r0 && cell.r <= r1 && cell.c >= c0 && cell.c <= c1)) { this.anchor = { ...cell }; this.focus = { ...cell }; this._selChanged(); }
    const ci = this.visibleOrder[cell.c];
    const col = this.cols[ci];
    const row = this.rows[this.view[cell.r]];
    const [s0, s1, s2, s3] = this._selRange();
    const multiSel = s1 > s0 || s3 > s2;
    const items = [
      { icon: "⧉", label: "Copy", kbd: "Ctrl+C", click: () => this.copy() },
      { icon: "⇩", label: multiSel ? "Export the selection…" : "Export…", kbd: "Ctrl+Shift+E", click: () => this.exportData(multiSel) },
      { icon: "⚡", label: "Quick export (the last format, to its folder)", kbd: "Ctrl+Alt+Shift+E", click: () => this.quickExport() },
      "-",
      { icon: "⧩", label: "Filter by this value", click: () => this.filterBySelection(false) },
      { icon: "⧩", label: "Exclude this value", click: () => this.filterBySelection(true) },
      { icon: "↑", label: "Sort ascending", click: () => this.sortCurrent("asc") },
      { icon: "↓", label: "Sort descending", click: () => this.sortCurrent("desc") },
    ];
    if (col.meta?.fk && row[ci] !== null && row[ci] !== undefined) items.push("-", { icon: "↗", label: `Jump to the row in ${col.meta.fk.table}`, kbd: "Ctrl+click", click: () => this.jumpFk(ci, this.view[cell.r]) });
    if (this.editable) {
      items.push("-",
        { icon: "✎", label: "Edit cell", kbd: "F2", disabled: !this._canEdit(ci, row), click: () => this.beginEdit() },
        { icon: "∅", label: "Set NULL", kbd: "Delete", click: () => this.setNull() },
        { icon: "✚", label: "New row", kbd: "Insert", click: () => (this.opts.onInsertRow ? this.opts.onInsertRow() : this.addRow()) },
        { icon: "✖", label: row._st === "del" ? "Undo delete" : "Delete rows", kbd: "Ctrl+Del", danger: row._st !== "del", click: () => this.deleteRows() });
    }
    if (col.computed) items.push("-", { icon: "ƒx", label: "Edit formula…", click: () => this.formulaDialog(ci) });
    contextMenu(e.clientX, e.clientY, items);
  }

  // ================================================================== copy / export
  copy() {
    const [r0, r1, c0, c1] = this._selRange();
    const vo = this.visibleOrder;
    if (!this.view.length) return;
    const lines = [];
    if (r0 === 0 && r1 === this.view.length - 1) lines.push(vo.slice(c0, c1 + 1).map((ci) => this.cols[ci].name).join("\t"));
    for (let r = r0; r <= r1; r++) {
      const row = this.rows[this.view[r]];
      lines.push(vo.slice(c0, c1 + 1).map((ci) => this._text(row[ci], ci).replace(/[\t\n\r]+/g, " ")).join("\t"));
    }
    const text = lines.join("\n");
    (navigator.clipboard?.writeText(text) || Promise.reject()).then(
      () => toast(`Copied: ${(r1 - r0 + 1).toLocaleString("en-US")} rows`, "ok", 1800),
      () => { const ta = h("textarea", { value: text }); document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove(); });
  }

  /** export dialog; selection = start with the selected cells */
  exportData(selection = false) {
    this.commitEdit?.();
    return exportDialog(this, displaySettings(), { selection });
  }

  /** the last export again, to its folder, without the dialog (Ctrl+Alt+Shift+E) */
  quickExport() {
    this.commitEdit?.();
    return exportDialog(this, displaySettings(), { quick: true });
  }

  // ================================================================== column resize / autofit
  _resize(e, pos) {
    e.preventDefault();
    e.stopPropagation();
    const ci = this.visibleOrder[pos];
    const col = this.cols[ci];
    const x0 = e.clientX, w0 = col.width;
    document.body.classList.add("resizing");
    const move = (ev) => { col.width = Math.max(40, w0 + ev.clientX - x0); this._renderHeader(); this._renderRows(true); this._placeEditor(); };
    const up = () => {
      document.body.classList.remove("resizing");
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      this._save();
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  }

  autofit(pos, silent) {
    const ci = this.visibleOrder[pos];
    const col = this.cols[ci];
    const ctx = (this._canvas ||= document.createElement("canvas")).getContext("2d");
    ctx.font = getComputedStyle(this.rowsEl).font || "13px sans-serif";
    let w = Math.max(ctx.measureText(col.name).width + 64, ctx.measureText(this._typeLabel(col)).width * 0.85 + 40);
    for (let r = 0; r < Math.min(this.view.length, 400); r++) {
      const v = this.rows[this.view[r]][ci];
      w = Math.max(w, ctx.measureText(v === null || v === undefined ? "NULL" : this._text(v, ci).slice(0, 200)).width + (col.meta?.fk ? 36 : 22));
    }
    col.width = Math.min(600, Math.ceil(w));
    if (!silent) { this._save(); this.refresh(); }
  }

  // ================================================================== column menu (Excel autofilter)
  columnMenu(pos, anchorEl) {
    document.querySelectorAll(".filter-pop").forEach((p) => p.remove());
    const ci = this.visibleOrder[pos];
    const col = this.cols[ci];
    const kind = this._kindOf(ci);
    const cur = this.filters.get(ci) || {};
    const sortIdx = this.sort.findIndex((s) => s.col === ci);
    const pop = h("div.filter-pop");
    const close = () => { pop.remove(); document.removeEventListener("mousedown", outside, true); };
    const outside = (e) => { if (!pop.contains(e.target)) close(); };
    const lblAsc = kind === "number" ? "Sort smallest to largest" : kind === "date" || kind === "datetime" ? "Sort oldest to newest" : "Sort A to Z";
    const lblDesc = kind === "number" ? "Sort largest to smallest" : kind === "date" || kind === "datetime" ? "Sort newest to oldest" : "Sort Z to A";
    const doSort = (dir, e) => {
      const entry = { col: ci, dir, name: col.name };
      if (e.shiftKey) { this.sort = this.sort.filter((s) => s.col !== ci); this.sort.push(entry); } else this.sort = [entry];
      close(); this.refresh();
    };
    const item = (icon, label, fn, cls = "") => h(`div.fp-item${cls}`, { on: { click: fn } }, h("span.ico", icon), label);

    const others = [...this.filters].filter(([k, f]) => k !== ci && (f.values || f.cond?.op));
    const counts = new Map();
    for (const r of this.rows) {
      let ok = true;
      for (const [k, f] of others) if (!this._passes(r, k, f)) { ok = false; break; }
      if (!ok) continue;
      const key = this._fkey(r[ci], ci);
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    const values = [...counts.keys()];
    const tv = (k) => (kind === "number" ? parseFloat(k) : k);
    values.sort((a, b) => (a === "" ? 1 : b === "" ? -1 : kind === "number" ? tv(a) - tv(b) : a.localeCompare(b, "sl", { numeric: true })));
    const selected = new Set(cur.values ? [...cur.values] : values);
    const LIMIT = 1500;

    const listEl = h("div.fp-list");
    const search = h("input.input.sm", { placeholder: "Search…", type: "search" });
    const renderList = () => {
      const q = search.value.trim().toLowerCase();
      const shown = q ? values.filter((v) => (v === "" ? "(blank)" : v).toLowerCase().includes(q)) : values;
      listEl.innerHTML = "";
      const all = h("input", { type: "checkbox" });
      all.checked = shown.every((v) => selected.has(v));
      all.indeterminate = !all.checked && shown.some((v) => selected.has(v));
      all.addEventListener("change", () => { shown.forEach((v) => (all.checked ? selected.add(v) : selected.delete(v))); renderList(); applyLive(); });
      listEl.append(h("label.fp-check.all", all, q ? "(Select all search results)" : "(Select all)"));
      for (const v of shown.slice(0, LIMIT)) {
        const cb = h("input", { type: "checkbox" });
        cb.checked = selected.has(v);
        cb.addEventListener("change", () => { cb.checked ? selected.add(v) : selected.delete(v); renderList(); applyLive(); });
        listEl.append(h("label.fp-check", cb, h("span.v" + (v === "" ? ".blank" : ""), v === "" ? "(blank)" : v), h("span.cnt", counts.get(v))));
      }
      if (shown.length > LIMIT) listEl.append(h("div.fp-more", `… showing ${LIMIT} of ${shown.length} values – narrow down with search`));
    };
    search.addEventListener("input", debounce(renderList, 120));
    renderList();

    const opSel = h("select.input.sm", OPS.map(([v, l]) => h("option", { value: v, selected: cur.cond?.op === v }, l)));
    const v1 = h("input.input.sm", { value: cur.cond?.v ?? "", placeholder: "value" });
    const v2 = h("input.input.sm", { value: cur.cond?.v2 ?? "", placeholder: "and" });
    const syncOp = () => {
      v1.style.display = ["", "blank", "nblank"].includes(opSel.value) ? "none" : "";
      v2.style.display = opSel.value === "between" ? "" : "none";
    };
    opSel.addEventListener("change", syncOp);
    syncOp();

    const original = this.filters.get(ci);
    // the value filter is applied immediately when a value is (un)checked – like Excel's live preview
    const setFilter = () => {
      const allSel = values.every((v) => selected.has(v));
      const f = { name: col.name, values: allSel ? null : new Set(selected), cond: opSel.value ? { op: opSel.value, v: v1.value, v2: v2.value } : null };
      if (!f.values && !(f.cond && f.cond.op)) this.filters.delete(ci); else this.filters.set(ci, f);
      this.refresh();
    };
    const applyLive = debounce(setFilter, 60);
    const apply = () => { setFilter(); close(); };
    const cancel = () => {
      if (original) this.filters.set(ci, original); else this.filters.delete(ci);
      this.refresh();
      close();
    };
    [v1, v2, search].forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter") apply(); if (e.key === "Escape") cancel(); }));
    opSel.addEventListener("change", () => { if (["", "blank", "nblank"].includes(opSel.value)) applyLive(); });

    pop.append(...[
      h("div.fp-title", col.computed ? h("span.fxb", "ƒx") : null, col.name, h("span.fp-kind", this._typeLabel(col))),
      item("↑", lblAsc, (e) => doSort("asc", e), sortIdx >= 0 && this.sort[sortIdx].dir === "asc" ? ".on" : ""),
      item("↓", lblDesc, (e) => doSort("desc", e), sortIdx >= 0 && this.sort[sortIdx].dir === "desc" ? ".on" : ""),
      sortIdx >= 0 ? item("✕", "Remove sorting", () => { this.sort.splice(sortIdx, 1); close(); this.refresh(); }) : null,
      h("div.fp-sep"),
      item("⊘", `Clear filter from "${col.name}"`, () => { this.filters.delete(ci); close(); this.refresh(); }, this.filters.has(ci) ? "" : ".disabled"),
      h("div.fp-sec", "Filter by condition"),
      h("div.fp-cond", opSel, v1, v2),
      h("div.fp-sec", "Filter by values"),
      search, listEl,
      h("div.fp-sep"),
      col.computed ? item("ƒx", "Edit formula…", () => { close(); this.formulaDialog(ci); }) : null,
      item("＋", "Insert computed column to the right…", () => { close(); this.formulaDialog(null, col.name); }),
      item("⇤", "Move to the beginning", () => { close(); this.moveColumn(pos, 0); }),
      item("⇥", "Move to the end", () => { close(); this.moveColumn(pos, this.visibleOrder.length); }),
      item("⇔", "Auto-fit width", () => { close(); this.autofit(pos); }),
      item("◌", "Hide column", () => { col.hidden = true; this._save(); close(); this.refresh(); }),
      col.computed ? item("🗑", "Remove column", () => { close(); this.removeComputed(ci); }, ".danger") : null,
      h("div.fp-buttons", h("span.fp-live", "filter is applied as you select"), h("button.btn.sm", { on: { click: cancel } }, "Cancel"), h("button.btn.sm.primary", { on: { click: apply } }, "OK")),
    ].filter(Boolean));
    document.body.append(pop);
    const r = anchorEl.getBoundingClientRect();
    pop.style.left = Math.max(4, Math.min(innerWidth - pop.offsetWidth - 6, r.right - pop.offsetWidth + 20)) + "px";
    pop.style.top = Math.min(r.bottom + 2, Math.max(4, innerHeight - pop.offsetHeight - 6)) + "px";
    setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
    search.focus();
  }

  // ================================================================== formula dialog
  formulaDialog(editIdx = null, afterName) {
    const editing = editIdx !== null && editIdx !== undefined;
    const col = editing ? this.cols[editIdx] : null;
    // new columns go to the end unless inserted from a column menu ("Insert … to the right")
    const defAfter = editing ? this._afterName(col) : afterName;
    let n = 1;
    while (this.cols.some((c) => c.name === `Column${n}`)) n++;
    const name = h("input.input", { value: col ? col.name : `Column${n}` });
    const fx = h("input.input.mono.formula-input", { value: col ? "=" + col.computed.formula.replace(/^\s*=/, "") : "=", spellcheck: false, autocomplete: "off", autofocus: true });
    const fmt = h("select.input", FORMATS.map(([v, l]) => h("option", { value: v, selected: (col?.computed.format || "general") === v }, l)));
    const others = this.order.filter((i) => i !== editIdx).map((i) => this.cols[i].name);
    const after = h("select.input", h("option", { value: "\u0000start" }, "(at the beginning)"),
      others.map((nm) => h("option", { value: nm, selected: nm === defAfter }, nm)),
      h("option", { value: "\u0000end", selected: defAfter === undefined }, "(at the end)"));
    const sig = h("div.fx-sig");
    const msg = h("div.fx-msg");
    const preview = h("div.fx-preview");
    const pop = h("div.ac-pop.fx-ac");
    let acItems = [], acSel = 0, acRange = null;

    // available names for formulas
    const formulaCols = () => this.cols.filter((c, i) => i !== editIdx).map((c) => c.name);

    // ---- function browser (Excel "Insert function")
    const fsearch = h("input.input.sm", { placeholder: "Find a function…", type: "search" });
    const flist = h("div.fn-list");
    const renderFns = () => {
      const q = fsearch.value.trim().toLowerCase();
      flist.innerHTML = "";
      for (const [nm, f] of Object.entries(FUNCTIONS)) {
        if (q && !nm.toLowerCase().includes(q) && !f.d.toLowerCase().includes(q)) continue;
        flist.append(h("div.fn-item", { title: f.d, on: { click: () => insertText(nm + "(") } },
          h("div.fn-name", nm), h("div.fn-desc", f.sig), h("div.fn-desc2", f.d)));
      }
    };
    fsearch.addEventListener("input", renderFns);
    renderFns();
    const colList = h("div.col-chips", formulaCols().map((nm) => h("button.chip", { on: { click: () => insertText(`[@${nm}]`) }, title: "Insert a column reference" }, nm)));

    const insertText = (t) => {
      const s = fx.selectionStart, e = fx.selectionEnd;
      fx.value = fx.value.slice(0, s) + t + fx.value.slice(e);
      fx.focus();
      fx.selectionStart = fx.selectionEnd = s + t.length;
      update();
    };

    // ---- completion inside the formula box
    let tableNames = [];
    this.opts.lookupNames?.().then((n) => { tableNames = n; }).catch(() => {});
    const tableCols = (tname) => {
      const t = this._ext?.get(tname.toLowerCase());
      if (t === undefined && this.opts.lookupTable) {          // load the table, then offer its columns
        this._ext ||= new Map();
        this._ext.set(tname.toLowerCase(), null);
        this.opts.lookupTable(tname).then((r) => { this._ext.set(tname.toLowerCase(), r); if (document.activeElement === fx) showAc(); })
          .catch((e) => this._ext.set(tname.toLowerCase(), { error: e.message }));
      }
      return t && t.names ? t.names : [];
    };
    const hideAc = () => { pop.style.display = "none"; acItems = []; };
    const showAc = () => {
      const v = fx.value, pos = fx.selectionStart;
      const before = v.slice(0, pos);
      let m = before.match(/([A-Za-z_À-ɏ][\w.À-ɏ$#]*)\[(\[?)([^\]\[]*)$/);
      let items = [];
      if (m && !/"[^"]*$/.test(before.replace(/"[^"]*"/g, ""))) {
        // Table[Column of another table
        const q = m[3].toLowerCase();
        const inner = m[2] === "[";
        acRange = [pos - m[3].length - (inner ? 1 : 0), pos + (v.slice(pos).match(/^[^\]\[]*\]?/)?.[0].length || 0)];
        items = tableCols(m[1]).filter((c) => c.toLowerCase().includes(q)).map((c) => ({ label: c, ins: inner ? `[${c}]` : `${c}]`, kind: "column", hint: m[1] }));
      } else if ((m = before.match(/\[@?([^\]\[]*)$/))) {
        const q = m[1].toLowerCase();
        acRange = [pos - m[0].length, pos + (v.slice(pos).match(/^[^\]\[]*\]?/)?.[0].length || 0)];
        items = formulaCols().filter((c) => c.toLowerCase().includes(q)).map((c) => ({ label: c, ins: `[@${c}]`, kind: "column" }));
      } else if ((m = before.match(/([A-Za-zČŠŽčšž_][\wČŠŽčšž]*)$/)) && !/"[^"]*$/.test(before.replace(/"[^"]*"/g, ""))) {
        const q = m[1].toLowerCase();
        acRange = [pos - m[1].length, pos];
        items = [
          ...Object.keys(FUNCTIONS).filter((f) => f.toLowerCase().startsWith(q)).map((f) => ({ label: f, ins: f + "(", kind: "function_builtin", hint: FUNCTIONS[f].sig })),
          ...formulaCols().filter((c) => c.toLowerCase().startsWith(q)).map((c) => ({ label: c, ins: `[@${c}]`, kind: "column" })),
          ...tableNames.filter((t) => t.toLowerCase().startsWith(q)).map((t) => ({ label: t, ins: `${t}[`, kind: "table", hint: "table – Table[Column] for lookups" })),
        ];
      }
      acItems = items.slice(0, 50);
      acSel = 0;
      if (!acItems.length) return hideAc();
      pop.innerHTML = "";
      acItems.forEach((it, i) => pop.append(h(`div.ac-item${i === 0 ? ".sel" : ""}`, { on: { mousedown: (e) => { e.preventDefault(); acSel = i; pickAc(); } } },
        h(`span.ac-kind.k-${it.kind}`, it.kind === "column" ? "c" : it.kind === "table" ? "T" : "ƒ"), h("span.ac-label", it.label), it.hint ? h("span.ac-hint", it.hint) : null)));
      pop.style.display = "block";
    };
    const pickAc = () => {
      const it = acItems[acSel];
      if (!it) return;
      fx.value = fx.value.slice(0, acRange[0]) + it.ins + fx.value.slice(acRange[1]);
      fx.selectionStart = fx.selectionEnd = acRange[0] + it.ins.length;
      hideAc();
      update();
      if (it.ins.endsWith("[")) showAc();
    };
    fx.addEventListener("keydown", (e) => {
      if (pop.style.display === "block" && acItems.length) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          acSel = (acSel + (e.key === "ArrowDown" ? 1 : -1) + acItems.length) % acItems.length;
          [...pop.children].forEach((c, i) => c.classList.toggle("sel", i === acSel));
          pop.children[acSel]?.scrollIntoView({ block: "nearest" });
          return;
        }
        if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); pickAc(); return; }
        if (e.key === "Escape") { e.preventDefault(); hideAc(); return; }
      }
      if (e.key === "Enter") { e.preventDefault(); submit(); }
      if (e.ctrlKey && e.key === " ") { e.preventDefault(); showAc(); }
    });
    fx.addEventListener("input", () => { showAc(); update(); });
    fx.addEventListener("click", () => updateSig());
    fx.addEventListener("keyup", (e) => { if (e.key.startsWith("Arrow")) updateSig(); });
    fx.addEventListener("blur", () => setTimeout(hideAc, 150));

    const updateSig = () => {
      // innermost unclosed function call before the cursor
      const before = fx.value.slice(0, fx.selectionStart).replace(/"[^"]*"/g, '""');
      let depth = 0;
      for (let i = before.length - 1; i >= 0; i--) {
        const ch = before[i];
        if (ch === ")") depth++;
        else if (ch === "(") {
          if (depth === 0) {
            const m = before.slice(0, i).match(/([A-Za-z_][\w.]*)\s*$/);
            const f = m && FUNCTIONS[m[1].toUpperCase()];
            if (f) {
              const argIdx = (before.slice(i + 1).replace(/\([^()]*\)/g, "").match(/[;,]/g) || []).length;
              const parts = f.sig.replace(/^[^(]*\(|\)$/g, "").split(";");
              sig.innerHTML = `<b>${esc(m[1].toUpperCase())}</b>(${parts.map((p, k) => (k === argIdx ? `<u>${esc(p.trim())}</u>` : esc(p.trim()))).join("; ")}) — ${esc(f.d)}`;
              return;
            }
            break;
          }
          depth--;
        }
      }
      sig.innerHTML = 'Examples: <code>=[@Price]*[@Quantity]</code> · <code>=IF([@Stock]&lt;10,"Order","OK")</code> · <code>=[@Price]/SUM([Price])</code> · <code>=TEXT([@Date],"mm.yyyy")</code> · lookup: <code>=XLOOKUP([@kupec_id],kupci[id],kupci[naziv])</code>';
    };

    // ---- live preview (Excel-like: formula result for the first rows of the current view)
    const update = debounce(() => {
      updateSig();
      const formula = fx.value.replace(/^\s*=/, "");
      const nm = name.value.trim() || "New column";
      if (!formula.trim()) { msg.textContent = "Enter a formula, e.g. =[@Price]*1.22"; msg.className = "fx-msg"; preview.innerHTML = ""; return; }
      const comp = this.computed.map((c, k) => (this.nb + k === editIdx ? { name: nm, formula, format: fmt.value } : c));
      if (!editing) comp.push({ name: nm, formula, format: fmt.value });
      const all = [...this.cols.slice(0, this.nb).map((c) => ({ name: c.name })), ...comp.map((c) => ({ name: c.name }))];
      const cc = compile(formula, all);
      if (cc.error) { msg.textContent = "⚠ " + cc.error; msg.className = "fx-msg err"; preview.innerHTML = ""; return; }
      const sampleIdx = this.view.slice(0, 12);
      const big = this.rows.length > 200000;
      const rows = (big ? sampleIdx.map((i) => this.rows[i]) : this.rows).map((r) => r.slice(0, this.nb));
      const kinds = this.cols.slice(0, this.nb).map((c) => c.kind);
      const st = computeAll(this.cols.slice(0, this.nb), kinds, rows, comp, this._tables(() => update(), comp));
      const k = editing ? editIdx - this.nb : comp.length - 1;
      if (st[k]) { msg.textContent = "⚠ " + st[k].error; msg.className = "fx-msg err"; preview.innerHTML = ""; return; }
      const deps = [...cc.deps].filter((d) => d !== this.nb + k).slice(0, 4);
      const pick = big ? rows : sampleIdx.map((i) => rows[i]);
      let errs = 0;
      const tbl = h("table.fx-table",
        h("thead", h("tr", h("th", "#"), deps.map((d) => h("th", all[d].name)), h("th.res", "ƒx " + nm))),
        h("tbody", pick.map((r, i) => {
          const v = r[this.nb + k];
          if (isErr(v)) errs++;
          return h("tr", h("td.rn", i + 1), deps.map((d) => h("td", r[d] === null || r[d] === undefined ? "NULL" : fdisplay(r[d]))),
            h(`td.res${isErr(v) ? ".err" : ""}`, { title: isErr(v) ? v.msg : "" }, isErr(v) ? `${v.code}` : fdisplay(v, fmt.value)));
        })));
      preview.innerHTML = "";
      preview.append(tbl);
      msg.className = "fx-msg " + (errs ? "warn" : "ok");
      msg.textContent = errs ? `⚠ ${errs} of ${pick.length} preview rows return an error (hover a cell for details)` : `✓ The formula is valid – preview of the first ${pick.length} rows`;
    }, 120);
    name.addEventListener("input", update);
    fmt.addEventListener("change", update);

    const submit = () => {
      const nm = name.value.trim();
      const formula = fx.value.replace(/^\s*=/, "").trim();
      if (!nm) { toast("Enter a column name", "error"); return false; }
      if (!formula) { toast("Enter a formula", "error"); return false; }
      const a = after.value === "\u0000end" ? undefined : after.value === "\u0000start" ? null : after.value;
      try {
        if (editing) this.updateComputed(editIdx, nm, formula, fmt.value, a);
        else this.addComputed(nm, formula, fmt.value, a);
      } catch (e) { toast(e.message, "error"); return false; }
      dlg.close();
      return true;
    };

    const body = h("div.fx-dialog",
      h("div.fx-main",
        h("div.fx-row", h("label.field", h("span", "Column name"), name), h("label.field", h("span", "Display format"), fmt), h("label.field", h("span", "Insert after column"), after)),
        h("label.field", h("span", "Formula"), h("div.fx-input-wrap", h("span.fx", "ƒx"), fx, pop)),
        sig, msg,
        h("div.fx-sec", "Columns (click inserts a reference)"), colList,
        h("div.fx-sec", "Preview"), preview),
      h("div.fx-side", h("div.fx-sec", "Functions"), fsearch, flist));
    const dlg = modal({
      title: editing ? `Edit computed column "${col.name}"` : "New computed column", body, width: 980, cls: "wide",
      buttons: [
        editing ? { label: "Remove column", danger: true, click: () => { this.removeComputed(editIdx); } } : null,
        { label: "Cancel" },
        { label: editing ? "Save" : "Add column", primary: true, click: () => (submit() ? undefined : false) },
      ].filter(Boolean),
    });
    update();
    setTimeout(() => {
      if (document.activeElement === fx || !dlg.el.contains(document.activeElement)) { fx.focus(); fx.selectionStart = fx.selectionEnd = fx.value.length; }
    }, 50);
  }

  destroy() { this.cancelEdit(); this.el.remove(); document.querySelectorAll(".filter-pop").forEach((p) => p.remove()); }
}

export { FErr };
