// Visual query designer ("Design view" like Microsoft Access): tables on a canvas, joins drawn between
// columns, and a field grid (Field / Table / Alias / Total / Sort / Show / Criteria / Or).
// Every change regenerates the SQL text (querymodel.generateSql).
import { h, api, toast, modal, promptDlg, contextMenu, closeMenu, iconEl, ib, esc } from "./util.js";
import { App } from "./shared.js";
import * as Q from "./querymodel.js";

const BOX_W = 240;
// colours of the databases of a cross-database connection (one per alias)
const XDB_COLORS = ["#d9480f", "#3b5bdb", "#2b8a3e", "#ae3ec9", "#0c8599", "#c2255c", "#5f3dc4", "#e67700"];
/** the kind of a column type, to warn about a join of different kinds across databases */
const typeKind = (t) => {
  const x = (t || "").toUpperCase();
  if (/INT|DEC|NUM|FLOA|DOUB|REAL|MONEY|SERIAL/.test(x)) return "number";
  if (/TIMESTAMP|DATE|TIME/.test(x)) return "date";
  if (/BLOB|BYTEA|BINARY|IMAGE/.test(x)) return "binary";
  if (/BOOL/.test(x)) return "boolean";
  return "text";
};
/** a criterion the database can filter by itself (sent with the query of the table): comparison with a constant */
const LIT = String.raw`(?:-?\d+(?:\.\d+)?|'(?:[^']|'')*'|:[A-Za-z_]\w*|\?)`;
const PUSHABLE = new RegExp(String.raw`^\s*(?:(?:=|<=|>=|<|>)?\s*${LIT}|IS\s+(?:NOT\s+)?NULL|BETWEEN\s+${LIT}\s+AND\s+${LIT}|IN\s*\(\s*${LIT}(?:\s*,\s*${LIT})*\s*\))\s*$`, "i");

/** arguments in the box header: a left-out parameter (its default is used) is shown as "default" */
const argsLabel = (t) => {
  const a = [...(t.args || [])];
  while (a.length && (a[a.length - 1] === null || a[a.length - 1] === undefined)) a.pop();
  return a.map((x) => (x === null || x === undefined ? "default" : x)).join(", ");
};

export class QueryDesigner {
  /** opts: {conn, getSchema(), onChange(sql)} */
  constructor(host, opts) {
    this.opts = opts;
    this.conn = opts.conn;
    this.model = Q.emptyModel();
    this.meta = new Map();
    this.el = h("div.qd");
    host.append(this.el);
    this.build();
    this.loadObjectList();
  }

  get dialect() { return App.conn(this.conn)?.dialect || ""; }
  /** a cross-database connection: every table belongs to the database of its alias (the schema) */
  get xdb() { return App.conn(this.conn)?.driver === "xdb"; }
  aliasColor(a) {
    const i = (this.aliases || []).findIndex((x) => x.alias.toLowerCase() === (a || "").toLowerCase());
    return XDB_COLORS[(i < 0 ? 0 : i) % XDB_COLORS.length];
  }
  get q() { return Q.quoter(this.dialect); }
  get sql() { return Q.generateSql(this.model, { dialect: this.dialect, defaultSchema: this.xdb ? null : this.opts.getSchema?.() || null, joinIndent: this.opts.joinIndent?.() ?? true }); }

  changed(redrawGrid = true) {
    if (redrawGrid) this.renderGrid();
    this.syncChecks();
    this.updatePush();
    this.suggestJoins();
    this.drawLines();
    this.opts.onChange?.(this.sql);
  }

  // ------------------------------------------------------------------ layout
  build() {
    this.totBtn = h("button.btn.xs", { title: "Show the Total row (GROUP BY, SUM, COUNT …)", on: { click: () => { this.model.totals = !this.model.totals; this.totBtn.classList.toggle("on", this.model.totals); this.changed(); } } }, "Σ Totals");
    this.distChk = h("input", { type: "checkbox", on: { change: () => { this.model.distinct = this.distChk.checked; this.changed(false); } } });
    const tb = h("div.qd-toolbar",
      this.totBtn,
      h("label.chk", this.distChk, "Distinct"),
      h("span.sep"),
      h("button.btn.xs", { title: "Arrange the tables", on: { click: () => { this.arrange(); this.renderBoxes(); this.drawLines(); } } }, "⤢ Arrange"),
      h("button.btn.xs", { title: "Remove all tables and fields", on: { click: () => this.clear() } }, ib("remove", "Clear")),
      h("span.spacer"),
      h("span.muted.small.qd-hint", "Double-click or drag a table from the list · drag a column onto a column of another table to join · double-click a column to add it to the grid · criteria in one row are AND, rows are OR"));
    this.side = h("div.qd-side");
    this.canvas = h("div.qd-canvas");
    this.svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    this.svg.classList.add("qd-lines");
    this.canvas.append(this.svg);
    this.canvasWrap = h("div.qd-canvas-wrap", this.canvas);
    this.canvasWrap.addEventListener("scroll", () => this.drawLines());
    this.canvasWrap.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("text/dbw-object")) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
    this.canvasWrap.addEventListener("drop", (e) => {
      const d = e.dataTransfer.getData("text/dbw-object");
      if (!d) return;
      e.preventDefault();
      const r = this.canvas.getBoundingClientRect();
      this.addTable(JSON.parse(d), e.clientX - r.left - 40, e.clientY - r.top - 10);
    });
    const top = h("div.qd-top", this.side, this.canvasWrap);
    const handle = h("div.qd-handle");
    this.gridWrap = h("div.qd-grid-wrap");
    const bottom = h("div.qd-bottom", this.gridWrap);
    this.el.append(tb, top, handle, bottom);
    handle.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const y0 = e.clientY, h0 = top.offsetHeight;
      const move = (ev) => { bottom.style.height = Math.max(110, Math.min(this.el.clientHeight - 180, this.el.clientHeight - (h0 + ev.clientY - y0) - 40)) + "px"; this.drawLines(); };
      const up = () => { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
    });
    this.ro = new ResizeObserver(() => this.drawLines());
    this.renderGrid();
  }

  // ------------------------------------------------------------------ object list (left)
  async loadObjectList() {
    this.side.innerHTML = "";
    const search = h("input.input.xs", { placeholder: "Filter tables…", type: "search" });
    const list = h("div.qd-objlist", h("div.muted.pad-s", "loading…"));
    this.side.append(search, list);
    let schemas = [this.opts.getSchema?.() || null];
    if (this.xdb) {
      // the databases of the connection: a list per alias, or all of them
      if (!this.aliases) {
        try { this.aliases = (await api("tree", { conn: this.conn, node: { kind: "conn" } })).map((n) => ({ alias: n.schema, label: n.label })); }
        catch { this.aliases = []; }
      }
      const pick = h("select.input.xs.qd-alias-pick", { title: "The database whose tables are listed", on: { change: () => { this.objAlias = pick.value; this.loadObjectList(); } } },
        h("option", { value: "" }, "All databases"), this.aliases.map((a) => h("option", { value: a.alias, selected: this.objAlias === a.alias }, a.label)));
      if (search.isConnected) this.side.insertBefore(pick, search);
      schemas = this.objAlias ? [this.objAlias] : this.aliases.map((a) => a.alias);
    }
    const out = [];
    const sel = this.xdb ? [] : App.conn(this.conn)?.selectable_types || [];
    for (const schema of schemas) {
      for (const otype of ["table", "view", "materialized view", ...sel]) {
        if (this.xdb && otype === "materialized view") continue;
        try {
          const r = await api("tree", { conn: this.conn, node: { kind: "folder", otype, schema } });
          out.push(...r.map((x) => x.obj));
        } catch { /* type not supported */ }
      }
    }
    if (!list.isConnected && this.objects) return;     // (a newer list replaced this one)
    this.objects = out;
    const draw = () => {
      const f = search.value.trim().toLowerCase();
      list.innerHTML = "";
      for (const o of out.filter((x) => !f || x.name.toLowerCase().includes(f) || (this.xdb && `${x.schema}.${x.name}`.toLowerCase().includes(f))).slice(0, 500)) {
        const it = h("div.qd-obj", { draggable: true, title: `${o.type} – double-click or drag onto the canvas` }, iconEl(o.type),
          this.xdb && o.schema ? h("span.qd-objalias", { style: { background: this.aliasColor(o.schema) } }, o.schema) : null, h("span", o.name),
          this.isRoutineType(o.type) ? h("span.qd-objtype", o.type === "procedure" ? "proc" : "func") : null);
        it.addEventListener("dblclick", () => this.addTable(o));
        it.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/dbw-object", JSON.stringify(o)); e.dataTransfer.effectAllowed = "copy"; });
        list.append(it);
      }
      if (!list.children.length) list.append(h("div.muted.pad-s", out.length ? "no match" : "no tables"));
    };
    search.addEventListener("input", draw);
    draw();
  }

  // ------------------------------------------------------------------ metadata
  structure(t) {
    const key = `${t.schema || ""}|${t.name}`;
    if (!this.meta.has(key)) {
      const known = (this.objects || []).find((o) => o.name.toLowerCase() === t.name.toLowerCase() && (!t.schema || !o.schema || o.schema.toLowerCase() === t.schema.toLowerCase())
        && (!this.xdb || (o.schema || "").toLowerCase() === (t.schema || "").toLowerCase()));
      const obj = known ? { ...known } : { name: t.name, type: "table", schema: t.schema || this.opts.getSchema?.() || null };
      this.meta.set(key, api("structure", { conn: this.conn, obj }).then((s) => ({ ...s, obj })).catch((e) => { this.meta.delete(key); throw e; }));
    }
    return this.meta.get(key);
  }

  isRoutineType(type) { return (App.conn(this.conn)?.selectable_types || []).includes(type); }

  /** output columns + input parameters of a selectable procedure / table function */
  async loadRoutine(t) {
    const type = (App.conn(this.conn)?.selectable_types || [])[0] || "procedure";
    const r = await api("routine_columns", { conn: this.conn, obj: { name: t.name, type: t.type && this.isRoutineType(t.type) ? t.type : type, schema: t.schema || this.opts.getSchema?.() || null } });
    if (!r.selectable) throw new Error(`${t.name} is not a selectable procedure (it returns no rows – no SUSPEND)`);
    t.proc = true;
    t.type = t.type && this.isRoutineType(t.type) ? t.type : type;
    // a parameter with a default value can be left out of the call (null); when a later argument is given, the
    // left-out one is written as its default value (SQL Server: DEFAULT)
    const mssql = App.conn(this.conn)?.dialect === "mssql";
    t.inputs = r.inputs.map((p) => ({ ...p, fill: p.default !== null && p.default !== undefined ? (mssql ? "DEFAULT" : p.default) : null }));
    t.cols = r.outputs.map((c) => ({ name: c.name, type: c.type }));
    const initial = (p) => (p.fill !== null ? null : ":" + p.name);
    if (!Array.isArray(t.args)) t.args = t.inputs.map(initial);
    while (t.args.length < t.inputs.length) t.args.push(initial(t.inputs[t.args.length]));
  }

  /** replace the design with the parsed SQL (throws a readable Error when it can't be shown) */
  async loadSql(sql) {
    if (!sql.trim()) { this.setModel(Q.emptyModel()); return; }
    const m = Q.parseSql(sql, { threePart: this.xdb });
    if (this.xdb) {
      const bad = m.tables.find((t) => !t.proc && !t.schema);
      if (bad) throw new Error(`Table ${bad.name}: in a cross-database query every table has the alias of its database (e.g. fb.${bad.name})`);
    }
    if (!this.objects) await this.loadObjectList();
    await Promise.all(m.tables.map(async (t) => {
      try {
        const known = (this.objects || []).find((o) => o.name.toLowerCase() === t.name.toLowerCase() && (!this.xdb || (o.schema || "").toLowerCase() === (t.schema || "").toLowerCase()));
        if (this.xdb && t.schema) t.schema = this.aliases?.find((a) => a.alias.toLowerCase() === t.schema.toLowerCase())?.alias || t.schema;
        if (t.proc || (known && this.isRoutineType(known.type))) {
          if (known) { t.name = known.name; t.type = known.type; }
          await this.loadRoutine(t);
          return;
        }
        const s = await this.structure(t);
        t.cols = s.columns.map((c) => ({ name: c.name, type: c.type, pk: c.pk }));
        t.type = s.obj.type;
        t.name = s.obj.name.toLowerCase() === t.name.toLowerCase() ? s.obj.name : t.name;
      } catch (e) { throw new Error(`Table ${t.name}: ${e.message}`); }
    }));
    Q.resolveModel(m);
    this.arrange(m);
    this.setModel(m);
  }

  setModel(m) {
    this.model = m;
    this.totBtn.classList.toggle("on", !!m.totals);
    this.distChk.checked = !!m.distinct;
    this.renderBoxes();
    this.renderGrid();
    this.syncChecks();
    requestAnimationFrame(() => this.drawLines());
  }

  /** table positions (saved with the workspace) */
  layout() { return this.model.tables.map((t) => ({ name: t.name, alias: t.alias || "", x: t.x, y: t.y, z: t.z || 0 })); }
  applyLayout(list) {
    if (!Array.isArray(list)) return;
    for (const t of this.model.tables) {
      const l = list.find((x) => x.name === t.name && (x.alias || "") === (t.alias || ""));
      if (l) { t.x = l.x; t.y = l.y; if (l.z) t.z = l.z; }
    }
    this.renderBoxes();
    requestAnimationFrame(() => this.drawLines());
  }

  clear() {
    this.model = Q.emptyModel();
    this.setModel(this.model);
    this.opts.onChange?.(this.sql);
  }

  arrange(m = this.model) {
    const perRow = Math.max(2, Math.floor(((this.canvasWrap.clientWidth || 900) - 20) / (BOX_W + 50)));
    m.tables.forEach((t, i) => { t.x = 20 + (i % perRow) * (BOX_W + 50); t.y = 16 + Math.floor(i / perRow) * 250 + (i % 2) * 18; });
  }

  // ------------------------------------------------------------------ tables
  async addTable(o, x, y) {
    const m = this.model;
    const same = m.tables.filter((t) => t.name.toLowerCase() === o.name.toLowerCase());
    const t = { id: Q.newId("t"), name: o.name, schema: o.schema || null, type: o.type, alias: same.length ? `${o.name}_${same.length}` : "",
      x: x ?? 20 + (m.tables.length % 4) * (BOX_W + 50), y: y ?? 16 + Math.floor(m.tables.length / 4) * 250 + (m.tables.length % 2) * 18, cols: null };
    m.tables.push(t);
    this.renderBoxes();
    if (this.isRoutineType(o.type)) {
      try { await this.loadRoutine(t); } catch (e) { toast(e.message, "error"); m.tables = m.tables.filter((x) => x !== t); }
      this.renderBoxes();
      this.changed();
      return;
    }
    try {
      const s = await this.structure(t);
      t.cols = s.columns.map((c) => ({ name: c.name, type: c.type, pk: c.pk }));
      t._fks = s.fks || [];
      await this.autoJoin(t);
    } catch (e) { toast(`${t.name}: ${e.message}`, "error"); t.cols = []; }
    this.renderBoxes();
    this.changed();
  }

  /** joins from foreign keys between the new table and the tables already on the canvas */
  async autoJoin(t) {
    const m = this.model;
    const eq = (a, b) => (a || "").toLowerCase() === (b || "").toLowerCase();
    if (t.proc) return;
    for (const o of m.tables) {
      if (o === t || o.proc || m.joins.some((j) => (j.a.t === o.id && j.b.t === t.id) || (j.a.t === t.id && j.b.t === o.id))) continue;
      let ofks = o._fks;
      if (!ofks) { try { ofks = (await this.structure(o)).fks || []; o._fks = ofks; } catch { ofks = []; } }
      const sameDb = !this.xdb || eq(o.schema, t.schema);
      if (!sameDb) continue;                        // (no foreign keys between databases)
      for (const fk of t._fks || []) if (eq(fk.ref_table, o.name))
        fk.columns.forEach((c, k) => m.joins.push({ id: Q.newId("j"), a: { t: o.id, col: fk.ref_columns[k] }, b: { t: t.id, col: c }, type: "INNER" }));
      if (!m.joins.some((j) => (j.a.t === o.id && j.b.t === t.id) || (j.a.t === t.id && j.b.t === o.id)))
        for (const fk of ofks) if (eq(fk.ref_table, t.name))
          fk.columns.forEach((c, k) => m.joins.push({ id: Q.newId("j"), a: { t: t.id, col: fk.ref_columns[k] }, b: { t: o.id, col: c }, type: "INNER" }));
    }
  }

  /** tables linked with t by a foreign key (both directions) */
  async relatedTables(t) {
    let s;
    try { s = await this.structure(t); } catch { return []; }
    const out = [];
    for (const fk of s.fks || []) out.push({ table: fk.ref_table, schema: fk.ref_schema, dir: "→ refers to", label: `${fk.ref_table}  (${fk.columns.join(", ")} → ${fk.ref_columns.join(", ")})` });
    for (const r of s.referencing || []) out.push({ table: r.table, schema: r.schema, dir: "← referenced by", label: `${r.table}  (${r.columns.join(", ")} → ${r.ref_columns.join(", ")})` });
    const seen = new Set();
    return out.filter((r) => { const k = r.table + r.label; if (seen.has(k)) return false; seen.add(k); return true; });
  }

  /** arguments of a selectable procedure: values, :parameters or expressions */
  argsDialog(t) {
    const inputs = (t.inputs || []).map((p, i) => {
      const hasDef = p.fill !== null && p.fill !== undefined;
      const omitted = hasDef && (t.args?.[i] === null || t.args?.[i] === undefined);
      const inp = h("input.input.sm.mono.qd-arg", { value: omitted ? "" : t.args?.[i] ?? "", spellcheck: false, disabled: omitted,
        placeholder: omitted ? `default: ${p.default}` : `e.g. 10, 'text', :${p.name}` });
      const def = hasDef ? h("input.qd-argdef", { type: "checkbox", checked: omitted, title: `Leave the parameter out – the procedure uses its default value (${p.default})` }) : null;
      def?.addEventListener("change", () => {
        inp.disabled = def.checked;
        inp.placeholder = def.checked ? `default: ${p.default}` : `e.g. 10, 'text', :${p.name}`;
        if (!def.checked && !inp.value) { inp.value = ":" + p.name; inp.focus(); inp.select(); }
        if (def.checked) inp.value = "";
      });
      return { p, inp, def, el: h("tr", h("td.mono", p.name), h("td.muted.small", p.type || ""),
        h("td.center", def ? h("label.qd-defl", def, h("span.small", "default")) : h("span.muted.small", "–")), h("td", inp)) };
    });
    modal({
      title: `Arguments of ${t.name}`, width: 640,
      body: h("div", h("p.muted.small", "A value, an expression or a :parameter (asked for when the query runs). A parameter with a default value can be left out – the procedure then uses its default."),
        h("table.p-table", h("thead", h("tr", h("th", "Parameter"), h("th", "Type"), h("th", "Use default"), h("th", "Argument"))), h("tbody", inputs.map((x) => x.el)))),
      buttons: [{ label: "Cancel" }, { label: "OK", primary: true, click: () => {
        t.args = inputs.map((x) => (x.def?.checked ? null : x.inp.value.trim()));
        this.renderBoxes();
        this.changed(false);
      } }],
    });
    setTimeout(() => { if (!inputs.some((x) => x.inp === document.activeElement)) inputs[0]?.inp.focus(); }, 30);
  }

  removeTable(t) {
    const m = this.model;
    m.tables = m.tables.filter((x) => x !== t);
    m.joins = m.joins.filter((j) => j.a.t !== t.id && j.b.t !== t.id);
    m.fields = m.fields.filter((f) => f.kind !== "col" || f.t !== t.id);
    this.renderBoxes();
    this.changed();
  }

  async aliasTable(t) {
    const v = await promptDlg("Table alias", `Alias of ${t.name} (empty = none):`, t.alias || "");
    if (v === null) return;
    const a = v.trim();
    if (a && this.model.tables.some((x) => x !== t && (x.alias || x.name).toLowerCase() === a.toLowerCase())) { toast("This alias is already used", "error"); return; }
    t.alias = a;
    this.renderBoxes();
    this.changed();
  }

  renderBoxes() {
    this.ro.disconnect();
    this.canvas.querySelectorAll(".qd-table").forEach((b) => b.remove());
    let maxX = 0, maxY = 0;
    for (const t of this.model.tables) {
      const head = h("div.qd-thead", { title: `${t.schema ? t.schema + "." : ""}${t.name} – drag to move, double-click for the alias` },
        iconEl(t.type || "table"), this.xdb && t.schema ? h("span.qd-dbalias", { style: { background: this.aliasColor(t.schema) }, title: this.aliases?.find((a) => a.alias === t.schema)?.label || t.schema }, t.schema) : null,
        h("span.qd-tname", t.name), t.alias ? h("span.qd-talias", t.alias) : null,
        t.proc ? h("span.qd-targs", { title: "Arguments – double-click to change" }, `(${argsLabel(t)})`) : null,
        h("button.ibtn.tiny.qd-close", { title: "Remove the table from the query", on: { click: (e) => { e.stopPropagation(); this.removeTable(t); } } }, "✕"));
      const body = h("div.qd-tbody");
      if (!t.cols) body.append(h("div.muted.pad-s", "loading…"));
      else for (const c of [{ name: "*" }, ...t.cols]) {
        const cb = h("input", { type: "checkbox", title: c.name === "*" ? "All columns" : "Show in the query" });
        cb.addEventListener("change", () => this.toggleField(t, c.name, cb.checked));
        const row = h("div.qd-col", { "data-col": c.name, title: c.type ? `${c.name}  ${c.type}` : "all columns" }, cb,
          c.pk ? iconEl("pk") : h("span.qd-nokey"), h("span.qd-cname", c.name === "*" ? "* (all columns)" : c.name),
          c.type ? h("span.qd-ctype", c.type.toLowerCase()) : null);
        row.addEventListener("dblclick", (e) => { if (e.target !== cb) this.addField(t, c.name); });
        row.addEventListener("pointerdown", (e) => { if (e.target !== cb && e.button === 0) this.dragColumn(e, t, c.name, row); });
        body.append(row);
      }
      body.addEventListener("scroll", () => this.drawLines());
      const box = h("div.qd-table", { "data-id": t.id, style: { left: t.x + "px", top: t.y + "px", width: (t.w || BOX_W) + "px", height: t.h ? t.h + "px" : "",
        zIndex: String(t.z || 1), ...(this.xdb && t.schema ? { borderTopColor: this.aliasColor(t.schema) } : {}) } }, head,
        this.xdb && !t.proc ? h("div.qd-push") : null, body);
      if (this.xdb && !t.proc && t._est === undefined && t.schema) {
        t._est = null;
        api("xdb/estimate", { conn: this.conn, table: t.name, schema: t.schema }).then((r) => { t._est = r.rows; this.updatePush(); }).catch(() => {});
      }
      head.addEventListener("pointerdown", (e) => { if (e.button === 0 && !e.target.closest("button")) this.dragBox(e, t, box); });
      head.addEventListener("dblclick", () => (t.proc && t.inputs?.length ? this.argsDialog(t) : this.aliasTable(t)));
      const menu = async (e) => {
        e.preventDefault();
        const x = e.clientX, y = e.clientY;
        const related = t.proc ? [] : await this.relatedTables(t);
        contextMenu(x, y, [
          t.proc && t.inputs?.length ? { label: "Arguments…", click: () => this.argsDialog(t) } : null,
          { label: "Alias…", click: () => this.aliasTable(t) },
          { label: "Add all columns to the grid", click: () => { t.cols?.forEach((c) => this.addField(t, c.name, false)); this.changed(); } },
          { label: "Remove all columns from the grid", disabled: !this.model.fields.some((f) => f.kind === "col" && f.t === t.id),
            click: () => this.removeAllFields(t) },
          "-",
          { label: "Bring to front", disabled: this.isTop(t), click: () => this.zOrder(t, true) },
          { label: "Send to back", disabled: this.isBottom(t), click: () => this.zOrder(t, false) },
          "-",
          !t.proc ? { label: "Add related table", icon: iconEl("fk"), sub: related.length ? related.map((r) => ({
            label: r.label, icon: iconEl("table"), kbd: r.dir, click: () => this.addTable({ name: r.table, type: "table", schema: r.schema || t.schema || null }, t.x + (t.w || BOX_W) + 60, t.y + 20),
          })) : [{ label: "no tables linked by a foreign key", disabled: true }] } : null,
          { label: t.proc ? "Remove procedure" : "Remove table", danger: true, click: () => this.removeTable(t) },
        ].filter(Boolean));
      };
      head.addEventListener("contextmenu", menu);
      box.addEventListener("contextmenu", (e) => { if (!e.target.closest(".qd-thead")) menu(e); });
      this.canvas.append(box);
      this.ro.observe(box);
      maxX = Math.max(maxX, t.x + (t.w || BOX_W));
      maxY = Math.max(maxY, t.y + 260);
    }
    this.canvas.style.width = Math.max(maxX + 200, 400) + "px";
    this.canvas.style.height = Math.max(maxY + 60, 200) + "px";
    this.updatePush();
    this.suggestJoins();
    if (!this.model.tables.length) this.canvas.append(h("div.qd-table.qd-empty", h("div.muted", "Add tables from the list on the left (double-click or drag).")));
    this.syncChecks();
  }

  dragBox(e, t, box) {
    e.preventDefault();
    closeMenu();                                  // pointerdown is prevented, so the menu would not see a click
    box.style.zIndex = "100000";
    const x0 = e.clientX, y0 = e.clientY, tx = t.x, ty = t.y;
    box.classList.add("dragging");
    const move = (ev) => {
      t.x = Math.max(0, tx + ev.clientX - x0);
      t.y = Math.max(0, ty + ev.clientY - y0);
      box.style.left = t.x + "px";
      box.style.top = t.y + "px";
      this.drawLines();
    };
    const up = () => {
      box.classList.remove("dragging");
      box.style.zIndex = String(t.z || 1);
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      this.canvas.style.width = Math.max(parseInt(this.canvas.style.width), t.x + BOX_W + 200) + "px";
      this.canvas.style.height = Math.max(parseInt(this.canvas.style.height), t.y + 300) + "px";
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }

  /** drag a column: onto a column of another table = join, onto the grid = new field */
  dragColumn(e, t, col, row) {
    closeMenu();
    const x0 = e.clientX, y0 = e.clientY;
    let ghost = null, target = null;
    const clearTarget = () => { target?.el.classList.remove("drop"); target = null; };
    const move = (ev) => {
      if (!ghost && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 5) return;
      if (!ghost) { ghost = h("div.qd-ghost", `${t.alias || t.name}.${col}`); document.body.append(ghost); row.classList.add("dragsrc"); }
      ghost.style.left = ev.clientX + 12 + "px";
      ghost.style.top = ev.clientY + 6 + "px";
      const el = document.elementFromPoint(ev.clientX, ev.clientY);
      clearTarget();
      const colEl = el?.closest(".qd-col");
      const boxEl = colEl?.closest(".qd-table");
      if (colEl && boxEl && boxEl.dataset.id !== t.id && col !== "*" && colEl.dataset.col !== "*") {
        target = { kind: "join", el: colEl, t: boxEl.dataset.id, col: colEl.dataset.col };
      } else if (el?.closest(".qd-grid-wrap")) {
        const th = el.closest("[data-fi]");
        target = { kind: "field", el: th || this.gridWrap, index: th ? +th.dataset.fi : null };
      }
      target?.el.classList.add("drop");
    };
    const up = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      ghost?.remove();
      row.classList.remove("dragsrc");
      if (!target) return;
      const tg = target;
      clearTarget();
      if (tg.kind === "join") {
        const m = this.model;
        if (m.joins.some((j) => (j.a.t === t.id && j.a.col === col && j.b.t === tg.t && j.b.col === tg.col) || (j.b.t === t.id && j.b.col === col && j.a.t === tg.t && j.a.col === tg.col))) return;
        m.joins.push({ id: Q.newId("j"), a: { t: t.id, col }, b: { t: tg.t, col: tg.col }, type: "INNER" });
        const other = m.tables.find((x) => x.id === tg.t);
        if (this.xdb && other) {
          const ta = t.cols?.find((c) => c.name === col)?.type, tb = other.cols?.find((c) => c.name === tg.col)?.type;
          if (ta && tb && typeKind(ta) !== typeKind(tb))
            toast(`${t.alias || t.name}.${col} (${ta.toLowerCase()}) and ${other.alias || other.name}.${tg.col} (${tb.toLowerCase()}) are of different kinds – ` +
              "SQLite compares the values as they are; use CAST in the SQL if the join finds no rows", "warn", 9000);
        }
        this.changed(false);
      } else this.addField(t, col, true, tg.index);
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }

  // ------------------------------------------------------------------ fields
  /** Z-order of the boxes (what is drawn over what); kept as 1…n, saved with the layout */
  zOrder(t, front) {
    const others = this.model.tables.filter((x) => x !== t).sort((a, b) => (a.z || 0) - (b.z || 0));
    const order = front ? [...others, t] : [t, ...others];
    order.forEach((x, i) => { x.z = i + 1; });
    for (const x of this.model.tables) {
      const box = this.canvas.querySelector(`.qd-table[data-id="${CSS.escape(x.id)}"]`);
      if (box) box.style.zIndex = String(x.z);
    }
    this.opts.onLayout?.();
  }
  isTop(t) { return this.model.tables.length < 2 || this.model.tables.every((x) => x === t || (x.z || 0) < (t.z || 0)); }
  isBottom(t) { return this.model.tables.length < 2 || this.model.tables.every((x) => x === t || (x.z || 0) > (t.z || 0)); }

  /** remove every column of this table from the grid (with its criteria and sorting) */
  removeAllFields(t) {
    const n = this.model.fields.filter((f) => f.kind === "col" && f.t === t.id).length;
    this.model.fields = this.model.fields.filter((f) => !(f.kind === "col" && f.t === t.id));
    this.changed();
    toast(`${n} column${n === 1 ? "" : "s"} of ${t.alias || t.name} removed from the grid`, "info", 1800);
  }

  addField(t, col, notify = true, index = null) {
    const f = Q.newField({ kind: "col", t: t.id, col });
    if (index === null || index >= this.model.fields.length) this.model.fields.push(f);
    else this.model.fields.splice(index, 0, f);
    if (notify) this.changed();
  }

  toggleField(t, col, on) {
    const m = this.model;
    if (on) {
      const hidden = m.fields.find((f) => f.kind === "col" && f.t === t.id && f.col === col && !f.show);
      if (hidden) hidden.show = true; else this.addField(t, col, false);
    } else {
      // keep fields that carry criteria / sorting / grouping as hidden, drop the plain ones
      m.fields = m.fields.filter((f) => !(f.kind === "col" && f.t === t.id && f.col === col && f.show && !f.crit.some((c) => c.trim()) && !f.sort));
      m.fields.filter((f) => f.kind === "col" && f.t === t.id && f.col === col).forEach((f) => { f.show = false; });
    }
    this.changed();
  }

  /** cross-database: what each database filters itself (criteria with constants on its own columns are sent with
   *  its query), what is left to SQLite, and how many rows the table has */
  updatePush() {
    if (!this.xdb || !this.canvas) return;
    const m = this.model;
    const rowsUsed = new Set();
    for (const f of m.fields) (f.crit || []).forEach((c, i) => { if ((c || "").trim()) rowsUsed.add(i); });
    const orRows = rowsUsed.size > 1;
    for (const t of m.tables) {
      const el = this.canvas.querySelector(`.qd-table[data-id="${CSS.escape(t.id)}"] .qd-push`);
      if (!el) continue;
      let pushed = 0, local = 0;
      for (const f of m.fields) {
        if (f.t !== t.id || f.kind !== "col") continue;
        for (const c of f.crit || []) {
          if (!(c || "").trim()) continue;
          if (!orRows && PUSHABLE.test(c)) pushed++; else local++;
        }
      }
      const joined = m.joins.some((j) => j.a.t === t.id || j.b.t === t.id);
      const est = t._est;
      const estTxt = est === null || est === undefined ? "" : `≈ ${est >= 1e6 ? (est / 1e6).toFixed(1) + " M" : est >= 1e4 ? Math.round(est / 1000) + " k" : est} rows`;
      const big = !pushed && !joined && est > 100000;
      el.className = `qd-push${pushed ? " on" : ""}${big ? " warn" : ""}`;
      el.title = (pushed ? `${pushed} condition(s) with constants are sent to the database with the query of the table – it returns only the rows that match. ` : "") +
        (local ? `${local} condition(s) ${orRows ? "(rows of Or)" : "(expressions, other tables, LIKE, <>)"} are checked by SQLite after the rows are read. ` : "") +
        (joined ? "A join by a column can read the table by key (WHERE col = ?), row by row – or whole once when it is used many times. " : "") +
        (!pushed && !joined ? "Without a condition the whole table is read. " : "") + (estTxt ? `The table has ${estTxt} (statistics of the database).` : "");
      el.replaceChildren(...[
        h("span", pushed ? `⇣ ${pushed} in the database` : joined ? "⇄ by key / whole" : big ? "⚠ whole table" : "whole table"),
        local ? h("span.qd-push-l", `· ${local} in SQLite`) : null,
        estTxt ? h("span.qd-push-e", estTxt) : null].filter(Boolean));
    }
  }

  syncChecks() {
    for (const box of this.canvas.querySelectorAll(".qd-table[data-id]")) {
      for (const row of box.querySelectorAll(".qd-col")) {
        const on = this.model.fields.some((f) => f.kind === "col" && f.t === box.dataset.id && f.col === row.dataset.col && f.show);
        row.querySelector("input").checked = on;
        row.classList.toggle("on", on);
      }
    }
  }

  qual(t) { return t.alias || t.name; }

  fieldLabel(f) {
    if (f.kind === "expr") return f.expr;
    const t = this.model.tables.find((x) => x.id === f.t);
    return t ? `${this.qual(t)}.${f.col}` : f.col || "";
  }

  /** text typed in the Field cell → field */
  applyFieldText(f, text) {
    const v = text.trim();
    const m = v.match(/^([^.\s()]+)\.([^.\s()]+|\*)$/);
    const t = m && this.model.tables.find((x) => this.qual(x).toLowerCase() === m[1].toLowerCase());
    const c = t && (m[2] === "*" ? "*" : t.cols?.find((x) => x.name.toLowerCase() === m[2].toLowerCase())?.name);
    if (c) Object.assign(f, { kind: "col", t: t.id, col: c, expr: "" });
    else {
      // a bare column name of exactly one table
      const hits = this.model.tables.filter((x) => x.cols?.some((cc) => cc.name.toLowerCase() === v.toLowerCase()));
      if (hits.length === 1 && /^[^.\s()]+$/.test(v)) Object.assign(f, { kind: "col", t: hits[0].id, col: hits[0].cols.find((cc) => cc.name.toLowerCase() === v.toLowerCase()).name, expr: "" });
      else Object.assign(f, { kind: "expr", t: null, col: null, expr: v });
    }
  }

  renderGrid() {
    const m = this.model;
    const wrapScroll = this.gridWrap.scrollLeft;
    this.gridWrap.innerHTML = "";
    const dl = h("datalist", { id: "qd-dl-" + this.conn.replace(/\W/g, "") + (this._dlid ||= Math.random().toString(36).slice(2, 7)) });
    for (const t of m.tables) for (const c of [{ name: "*" }, ...(t.cols || [])]) dl.append(h("option", { value: `${this.qual(t)}.${c.name}` }));
    const cols = [...m.fields, null];        // last column: empty, for a new field
    const rowsDef = [
      ["Field", (f, i) => {
        const inp = h("input.input.xs.mono", { value: f ? this.fieldLabel(f) : "", list: dl.id, placeholder: f ? "" : "column or expression", spellcheck: false });
        inp.addEventListener("change", () => {
          if (!inp.value.trim()) { if (f) { m.fields.splice(i, 1); this.changed(); } return; }
          if (f) this.applyFieldText(f, inp.value);
          else { const nf = Q.newField(); this.applyFieldText(nf, inp.value); m.fields.push(nf); }
          this.changed();
        });
        return inp;
      }],
      ["Table", (f) => {
        const sel = h("select.input.xs", { disabled: !f || f.kind !== "col" },
          h("option", { value: "" }, f && f.kind === "expr" ? "(expression)" : ""),
          m.tables.map((t) => h("option", { value: t.id, selected: f?.t === t.id }, this.qual(t))));
        sel.addEventListener("change", () => {
          const t = m.tables.find((x) => x.id === sel.value);
          if (!t) return;
          f.t = t.id;
          if (f.col !== "*" && !t.cols?.some((c) => c.name === f.col)) f.col = t.cols?.find((c) => c.name.toLowerCase() === (f.col || "").toLowerCase())?.name || "*";
          this.changed();
        });
        return sel;
      }],
      ["Alias", (f) => {
        const inp = h("input.input.xs", { value: f?.alias || "", disabled: !f, spellcheck: false });
        inp.addEventListener("change", () => { f.alias = inp.value.trim(); this.changed(false); });
        return inp;
      }],
      m.totals ? ["Total", (f) => {
        const sel = h("select.input.xs", { disabled: !f }, Q.TOTALS.map((x) => h("option", { selected: f?.total === x }, x)));
        sel.addEventListener("change", () => { f.total = sel.value; if (f.total === "Where") f.show = false; this.changed(); });
        return sel;
      }] : null,
      ["Sort", (f) => {
        const sel = h("select.input.xs", { disabled: !f }, [["", ""], ["ASC", "Ascending"], ["DESC", "Descending"]].map(([v, l]) => h("option", { value: v, selected: (f?.sort || "") === v }, l)));
        sel.addEventListener("change", () => { f.sort = sel.value; this.changed(false); });
        return sel;
      }],
      ["Show", (f) => {
        const cb = h("input", { type: "checkbox", checked: !!f?.show, disabled: !f || (m.totals && f.total === "Where") });
        cb.addEventListener("change", () => { f.show = cb.checked; this.changed(false); });
        return cb;
      }],
      ...Array.from({ length: Math.max(Q.CRIT_ROWS, ...m.fields.map((f) => f.crit.length)) }, (_, r) => [r === 0 ? "Criteria" : "Or", (f) => {
        const inp = h("input.input.xs.mono", { value: f?.crit[r] || "", disabled: !f, spellcheck: false, placeholder: f && r === 0 ? "e.g. >10, Ljubljana, Lj*" : "" });
        inp.addEventListener("change", () => { while (f.crit.length <= r) f.crit.push(""); f.crit[r] = inp.value; this.changed(false); });
        return inp;
      }]),
    ].filter(Boolean);
    const table = h("table.qd-grid");
    const head = h("tr", h("th.qd-rowlbl", ""), cols.map((f, i) => h(`th.qd-fh${f ? "" : ".new"}`, { "data-fi": i },
      f ? [
        h("button.ibtn.tiny", { title: "Move left", disabled: i === 0, on: { click: () => { [m.fields[i - 1], m.fields[i]] = [m.fields[i], m.fields[i - 1]]; this.changed(); } } }, "◀"),
        h("button.ibtn.tiny", { title: "Move right", disabled: i === m.fields.length - 1, on: { click: () => { [m.fields[i + 1], m.fields[i]] = [m.fields[i], m.fields[i + 1]]; this.changed(); } } }, "▶"),
        h("button.ibtn.tiny.danger", { title: "Remove this field", on: { click: () => { m.fields.splice(i, 1); this.changed(); } } }, ib("remove")),
      ] : h("span.muted.small", "new"))));
    table.append(head);
    for (const [label, mk] of rowsDef) table.append(h("tr", h("th.qd-rowlbl", label), cols.map((f, i) => h(`td${f && !f.show ? ".hid" : ""}`, mk(f, i)))));
    this.gridWrap.append(dl, table);
    this.gridWrap.scrollLeft = wrapScroll;
  }

  // ------------------------------------------------------------------ join lines
  drawLines() {
    const svg = this.svg;
    const m = this.model;
    svg.setAttribute("width", this.canvas.offsetWidth);
    svg.setAttribute("height", this.canvas.offsetHeight);
    svg.innerHTML = `<defs><marker id="qd-arr-${this._dlid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>`;
    const cr = this.canvas.getBoundingClientRect();
    const anchor = (end) => {
      const box = this.canvas.querySelector(`.qd-table[data-id="${end.t}"]`);
      if (!box) return null;
      const row = [...box.querySelectorAll(".qd-col")].find((r) => r.dataset.col === end.col);
      const body = box.querySelector(".qd-tbody");
      const br = box.getBoundingClientRect(), bod = body.getBoundingClientRect();
      let y = row ? row.getBoundingClientRect().top + row.offsetHeight / 2 : bod.top + 10;
      y = Math.max(bod.top + 4, Math.min(bod.bottom - 4, y));
      return { l: br.left - cr.left, r: br.right - cr.left, y: y - cr.top, cx: (br.left + br.right) / 2 - cr.left };
    };
    for (const j of m.joins) {
      const a = anchor(j.a), b = anchor(j.b);
      if (!a || !b) continue;
      const aLeft = a.cx <= b.cx;
      const x1 = aLeft ? a.r : a.l, x2 = aLeft ? b.l : b.r;
      const d1 = aLeft ? 14 : -14, d2 = aLeft ? -14 : 14;
      const path = `M${x1} ${a.y} L${x1 + d1} ${a.y} L${x2 + d2} ${b.y} L${x2} ${b.y}`;
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.classList.add("qd-join", "t-" + (j.type || "INNER").toLowerCase());
      const mk = `url(#qd-arr-${this._dlid})`;
      const start = j.type === "RIGHT" || j.type === "FULL" ? ` marker-start="${mk}"` : "";
      const end = j.type === "LEFT" || j.type === "FULL" ? ` marker-end="${mk}"` : "";
      g.innerHTML = `<path class="hit" d="${path}"/><path class="ln" d="${path}"${start}${end}/>`
        + (start ? "" : `<circle cx="${x1}" cy="${a.y}" r="2.6"/>`) + (end ? "" : `<circle cx="${x2}" cy="${b.y}" r="2.6"/>`)
        + `<title>${esc(this.joinText(j))} – click to edit</title>`;
      g.addEventListener("click", (e) => this.joinDialog(j, e));
      g.addEventListener("contextmenu", (e) => { e.preventDefault(); this.joinDialog(j, e); });
      svg.append(g);
    }
    // cross-database: suggested joins (dashed) – click = join, right click = not this one
    for (const sg of this.suggestions || []) {
      const a = anchor(sg.a), b = anchor(sg.b);
      if (!a || !b) continue;
      const aLeft = a.cx <= b.cx;
      const x1 = aLeft ? a.r : a.l, x2 = aLeft ? b.l : b.r;
      const d1 = aLeft ? 14 : -14, d2 = aLeft ? -14 : 14;
      const path = `M${x1} ${a.y} L${x1 + d1} ${a.y} L${x2 + d2} ${b.y} L${x2} ${b.y}`;
      const mx = (x1 + d1 + x2 + d2) / 2, my = (a.y + b.y) / 2;
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.classList.add("qd-suggest");
      const ta = m.tables.find((t) => t.id === sg.a.t), tb = m.tables.find((t) => t.id === sg.b.t);
      g.innerHTML = `<path class="hit" d="${path}"/><path class="ln" d="${path}"/><circle class="pl" cx="${mx}" cy="${my}" r="8"/>` +
        `<text x="${mx}" y="${my + 4}" text-anchor="middle">+</text>` +
        `<title>Suggested join: ${esc(this.qual(ta))}.${esc(sg.a.col)} = ${esc(this.qual(tb))}.${esc(sg.b.col)} (${esc(sg.why)}) – click to join, right click to dismiss</title>`;
      g.addEventListener("click", () => this.acceptSuggestion(sg));
      g.addEventListener("contextmenu", (e) => { e.preventDefault(); this.dismissed.add(this.sugKey(sg)); this.suggestJoins(); this.drawLines(); });
      svg.append(g);
    }
  }

  // ------------------------------------------------------------------ suggested joins between databases
  sugKey(sg) { return [`${sg.a.t}.${sg.a.col}`, `${sg.b.t}.${sg.b.col}`].sort().join("|"); }

  /** tables of different databases without a join between them: a join by the names and kinds of the columns –
   *  kupec_id ↔ kupci.id, SKUPINA ↔ skupine.id, the same name and kind (ID_ARTIKLA ↔ id_artikla) */
  suggestJoins() {
    const m = this.model;
    this.dismissed ||= new Set();
    const out = [];
    if (!this.xdb) { this.suggestions = out; return; }
    const base = (n) => n.toLowerCase().replace(/^(.*\.)/, "").replace(/^[a-z]{1,3}_/, "");     // (schema., short prefixes like xa_)
    const stem = (n) => base(n).replace(/(_?id|_?sifra|_?code|_?key)$/, "").replace(/_/g, "");
    const like = (a, b) => {
      if (!a || !b) return false;
      let k = 0;
      while (k < a.length && k < b.length && a[k] === b[k]) k++;
      return k >= Math.min(4, a.length, b.length) && k >= 3;
    };
    for (const t of m.tables) for (const o of m.tables) {
      if (t === o || t.proc || o.proc || !t.cols || !o.cols || t.id > o.id) continue;
      if ((t.schema || "").toLowerCase() === (o.schema || "").toLowerCase()) continue;
      if (m.joins.some((j) => (j.a.t === t.id && j.b.t === o.id) || (j.a.t === o.id && j.b.t === t.id))) continue;
      let best = null;
      const consider = (x, cx, y, cy, score, why) => {
        if (typeKind(cx.type) !== typeKind(cy.type) || typeKind(cx.type) === "binary") return;
        const sg = { a: { t: x.id, col: cx.name }, b: { t: y.id, col: cy.name }, why, score };
        if (this.dismissed.has(this.sugKey(sg))) return;
        if (!best || score > best.score) best = sg;
      };
      for (const [x, y] of [[t, o], [o, t]]) {
        const pk = y.cols.filter((c) => c.pk);
        for (const cx of x.cols) {
          // a column named after the other table → its primary key
          if (pk.length === 1 && like(stem(cx.name), stem(y.name)) && stem(cx.name) !== "") consider(x, cx, y, pk[0], 3, `${cx.name} names the table ${y.name}`);
          for (const cy of y.cols) {
            if (cx.name.toLowerCase() === cy.name.toLowerCase() && (cx.pk || cy.pk || /id$|sifra$|code$|key$/i.test(cx.name)))
              consider(x, cx, y, cy, cx.name.toLowerCase() === "id" ? 1 : 2, "the same name");
          }
        }
      }
      if (best) out.push(best);
    }
    this.suggestions = out;
  }

  acceptSuggestion(sg) {
    this.model.joins.push({ id: Q.newId("j"), a: { ...sg.a }, b: { ...sg.b }, type: "INNER" });
    this.changed(false);
  }

  joinText(j) {
    const ta = this.model.tables.find((t) => t.id === j.a.t), tb = this.model.tables.find((t) => t.id === j.b.t);
    return `${j.type || "INNER"} JOIN: ${this.qual(ta)}.${j.a.col} = ${this.qual(tb)}.${j.b.col}`;
  }

  joinDialog(j) {
    const ta = this.model.tables.find((t) => t.id === j.a.t), tb = this.model.tables.find((t) => t.id === j.b.t);
    const A = this.qual(ta), B = this.qual(tb);
    const opts = [
      ["INNER", `Only rows where the joined fields from both tables are equal (INNER JOIN).`],
      ["LEFT", `ALL rows from “${A}” and only those rows from “${B}” where the joined fields are equal (LEFT OUTER JOIN).`],
      ["RIGHT", `ALL rows from “${B}” and only those rows from “${A}” where the joined fields are equal (RIGHT OUTER JOIN).`],
      ["FULL", `ALL rows from both tables (FULL OUTER JOIN).`],
    ];
    let type = j.type || "INNER";
    const body = h("div.qd-joindlg",
      h("div.qd-joincols", h("div", h("b", A), h("div.mono", j.a.col)), h("span", "="), h("div", h("b", B), h("div.mono", j.b.col))),
      opts.map(([v, txt]) => {
        const r = h("input", { type: "radio", name: "jt", checked: type === v });
        r.addEventListener("change", () => { type = v; });
        return h("label.qd-jopt", r, h("span", txt));
      }));
    modal({
      title: "Join properties", width: 520, body,
      buttons: [
        { label: "Delete join", danger: true, click: () => { this.model.joins = this.model.joins.filter((x) => x !== j); this.changed(false); } },
        { label: "Cancel" },
        { label: "OK", primary: true, click: () => { j.type = type; this.changed(false); } },
      ],
    });
  }
}
