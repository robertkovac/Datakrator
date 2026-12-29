// DataView: data of a table or view in the Excel-like grid, with editing (pending changes that are
// written only on Commit), master–detail linking, positioning on a foreign key target and a
// table picker that switches the view to any other table.
import { h, api, toast, modal, contextMenu, debounce, iconEl, esc, iconSvg } from "./util.js";
import { DataGrid, lookupTable, lookupNames, addComputed } from "./grid.js";
import { blobViewer } from "./cellpickers.js";
import { SqlEditor } from "./editor.js";
import { App } from "./shared.js";

const fmt = (n) => Number(n).toLocaleString("en-US");

export class DataView {
  /** opts: {conn, obj, compact, onTitle(dirty), onOpenDetail(spec), onSwitchTable(obj), onUnlink} */
  constructor(host, opts) {
    this.opts = opts;
    this.conn = opts.conn;
    this.obj = opts.obj;
    this.isTable = opts.obj.type === "table";
    this.details = new Set();      // DataViews linked to this one as details
    this.link = null;              // {master: DataView, pairs: [[masterCol, detailCol]], match}
    this.jump = null;              // {match} – showing only the target of a foreign key jump
    this.rid = null;
    this.pending = 0;
    this.el = h("div.dataview" + (opts.compact ? ".compact" : ""));
    host.append(this.el);
    this._buildControls();
    this.banner = h("div.dv-banner");
    this.gridHost = h("div.grid-host");
    this.el.append(this.banner, this.gridHost);
    this.grid = new DataGrid(this.gridHost, {
      storageKey: `t:${this.conn}:${this.obj.schema || ""}.${this.obj.name}`,
      title: this.obj.name,
      exportInfo: () => ({ conn: this.conn, dialect: App.conn(this.conn)?.dialect, table: this.obj.name, schema: this.obj.schema || "", title: this.obj.name }),
      toolbarStart: this.picker || null,
      toolbarEdit: this.isTable ? this.editGroup : null,
      toolbarEnd: this.endGroup,
      statusStart: this.statusGroup,
      onLoadMore: (n) => this._fetchMore(n),
      onRowChange: (row) => this._rowChanged(row),
      onEditChange: (n) => this._editChanged(n),
      onFkJump: (fk, match) => App.fkJump(this.conn, fk, match, this.obj.schema),
      onInsertRow: () => this.addRow(),
      onRefresh: () => this.load(),
      fkLookup: (fk, args) => api("fk_lookup", { conn: this.conn, table: fk.table, schema: fk.schema || this.obj.schema || null, column: fk.column, limit: 100, ...args })
        .then((r) => addComputed(r, this.conn, fk.table, fk.schema || this.obj.schema || null)),    // + ƒx columns of that table
      onBlob: (col, row) => this.showBlob(col, row),
      lookupTable: (name) => lookupTable(this.conn, name, this.obj.schema),
      lookupNames: () => lookupNames(this.conn, this.obj.schema),
    });
    this._editChanged(0);
    this._notifyDetails = debounce((row) => { for (const d of this.details) d.masterRowChanged(row); }, 220);
    this.ready = opts.snapshot ? this.adopt(opts.snapshot) : this.load();
  }

  // ------------------------------------------------------------------ moved to another window
  /** the loaded data with its cursor on the server, how the grid shows it and the changes not committed yet */
  snapshot() {
    this.grid.commitEdit();
    const g = this.grid;
    const { rows, ...meta } = this.meta || {};
    return {
      meta, rid: this.rid, more: g.more, jump: this.jump, match: this.link?.match ?? null,
      rows: g.rows.filter((r) => r._st !== "new").map((r) => r.slice(0, g.nb)),
      view: g.viewState(), edits: g.editState(),
    };
  }

  async adopt(snap) {
    this.jump = snap.jump || null;
    this.rid = snap.rid || null;
    this.meta = { ...snap.meta, rows: snap.rows, more: snap.more };
    this.grid.setData(this.meta);
    this.editGroup.style.display = this.meta.editable ? "" : "none";
    this._banner();
    if (this.isTable && this.meta.editable && !this.meta.pk?.length) this.banner.append(h("span.warn", " ⚠ The table has no primary key – rows are identified by all their values when editing."));
    if (this.banner.childNodes.length) this.banner.style.display = "";
    this.grid.applyViewState(snap.view);
    if (snap.edits?.length) this.grid.applyEdits(snap.edits);
    this.opts.onLoaded && this.opts.onLoaded(this.meta);
  }

  // ------------------------------------------------------------------ controls (injected into the grid)
  _buildControls() {
    const b = (label, title, fn, cls = "") => h(`button.btn.xs${cls}`, { title, on: { click: fn } }, label);
    // edit group – merged into the grid toolbar
    this.commitBtn = b("✔ Commit", "Write all changes to the database (in one transaction)", () => this.commit(), ".primary");
    this.rollbackBtn = b("↺ Rollback", "Discard all unsaved changes", () => this.rollback());
    this.pendingEl = h("span.pending");
    this.editGroup = h("span.bgroup.edit",
      b("✚ Row", "New row (Insert)", () => this.addRow()),
      b("✖ Delete", "Mark the selected rows for deletion (Ctrl+Delete)", () => this.grid.deleteRows()),
      b("∅ NULL", "Set the selected cells to NULL (Delete)", () => this.grid.setNull()),
      this.commitBtn, this.rollbackBtn,
      b("SQL", "Show the SQL statements of the unsaved changes", () => this.showChangesSql()),
      this.pendingEl);
    this.detailBtn = b("⇲ Detail ▾", "Show a related (child) table that is filtered by the current row", (e) => this.detailMenu(e), ".detail-btn");
    this.endGroup = h("span.dv-end",
      this.isTable && !this.opts.compact ? this.detailBtn : null,
      this.opts.compact ? null : b("SQL ↗", "Open the SELECT in the SQL editor", () => this.toSql()));
    // bottom bar – refresh, server side WHERE, row limit, count
    this.where = h("input.input.xs.mono.where", {
      placeholder: "SQL WHERE (server side), e.g. ORDER_DATE >= '2025-01-01'",
      on: { keydown: (e) => { if (e.key === "Enter") this.load(); } },
    });
    this.limitSel = h("select.input.xs", { title: "Maximum number of rows loaded at once", on: { change: () => this.load() } },
      ["1000", "5000", "20000", "100000"].map((v) => h("option", { value: v, selected: v === (this.opts.compact ? "1000" : "5000") }, fmt(v))));
    this.statusGroup = h("span.dv-status",
      b("↻", "Refresh – reload the data (F5)", () => this.load()),
      h("span.lbl-inline", "WHERE"), this.where,
      h("label.lbl-inline", "Rows", this.limitSel),
      b("Σ Count", "Count the rows on the server", () => this.count()));
    if (this.opts.onSwitchTable) this.picker = this._buildPicker();
  }

  // ------------------------------------------------------------------ table picker
  _buildPicker() {
    const btn = h("button.table-picker", { title: "Switch to another table or view" },
      iconEl(this.obj.type), h("span.tp-name", this.obj.name), h("span.tp-arrow", "▾"));
    btn.addEventListener("click", (e) => { e.stopPropagation(); this._openPicker(btn); });
    return btn;
  }

  async _openPicker(btn) {
    document.querySelectorAll(".tp-pop").forEach((p) => p.remove());
    const pop = h("div.tp-pop");
    const search = h("input.input.sm", { placeholder: "Type to filter tables and views…", type: "search" });
    const list = h("div.tp-list", h("div.muted.pad-s", "loading…"));
    pop.append(search, list);
    document.body.append(pop);
    const r = btn.getBoundingClientRect();
    pop.style.left = r.left + "px";
    pop.style.top = r.bottom + 3 + "px";
    const close = () => { pop.remove(); document.removeEventListener("mousedown", outside, true); };
    const outside = (e) => { if (!pop.contains(e.target) && !btn.contains(e.target)) close(); };
    setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
    search.focus();
    let items = [];
    try {
      const key = `${this.conn}|${this.obj.schema || ""}`;
      App.pickerCache ||= new Map();
      if (!App.pickerCache.has(key)) {
        const out = [];
        for (const otype of ["table", "view", "materialized view"]) {
          try {
            const r2 = await api("tree", { conn: this.conn, node: { kind: "folder", otype, schema: this.obj.schema || null } });
            out.push(...r2.map((x) => x.obj));
          } catch { /* type not supported */ }
        }
        App.pickerCache.set(key, out);
      }
      items = App.pickerCache.get(key);
    } catch (e) { list.innerHTML = ""; list.append(h("div.errbox.pad-s", e.message)); return; }
    let sel = 0, shown = [];
    const render = () => {
      const q = search.value.trim().toLowerCase();
      shown = items.filter((o) => !q || o.name.toLowerCase().includes(q)).slice(0, 300);
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      list.innerHTML = "";
      shown.forEach((o, i) => {
        const nm = q ? esc(o.name).replace(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "i"), "<mark>$1</mark>") : esc(o.name);
        list.append(h(`div.tp-item${i === sel ? ".sel" : ""}${o.name === this.obj.name ? ".cur" : ""}`,
          { on: { mousedown: (e) => { e.preventDefault(); pick(o); } } },
          h("span", { html: `<span class="ico k-${o.type.replace(/\s/g, "_")}">${iconSvg(o.type)}</span>` }), h("span.tp-label", { html: nm }), h("span.tp-type", o.type)));
      });
      if (!shown.length) list.append(h("div.muted.pad-s", "no match"));
    };
    const pick = (o) => { close(); if (o.name !== this.obj.name || o.type !== this.obj.type) this.opts.onSwitchTable(o); };
    search.addEventListener("input", () => { sel = 0; render(); });
    search.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        sel = Math.max(0, Math.min(shown.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
        render();
        list.children[sel]?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter" && shown[sel]) pick(shown[sel]);
      else if (e.key === "Escape") close();
    });
    render();
  }

  // ------------------------------------------------------------------ loading
  async load(extra = {}) {
    if (this.pending && !extra.force && !(await App.confirm("Unsaved changes", `${this.obj.name} has ${this.pending} unsaved changes. Discard them?`))) return;
    App.status(`Loading ${this.obj.name}…`, "busy");
    this.grid?.clearLookupTables?.();          // lookups in computed columns read the other tables again
    const t0 = performance.now();
    this._closeRid();
    let match = null;
    let where = this.where.value;
    if (this.jump) match = this.jump.match;
    else if (this.link) {
      match = this.link.match;
      if (!match || Object.values(match).every((v) => v === null)) { match = null; where = "1 = 0"; }   // no master row
    }
    try {
      const r = await api("open", { conn: this.conn, obj: this.obj, where, limit: +this.limitSel.value, match });
      this.rid = r.rid;
      this.meta = r;
      this.grid.setData(r);
      this.editGroup.style.display = r.editable ? "" : "none";
      this._banner();
      App.status(`${this.obj.name}: ${fmt(r.rows.length)}${r.more ? "+" : ""} rows in ${((performance.now() - t0) / 1000).toFixed(2)} s`, "ok");
      if (this.isTable && r.editable && !r.pk?.length) this.banner.append(h("span.warn", " ⚠ The table has no primary key – rows are identified by all their values when editing."));
      if (this.banner.childNodes.length) this.banner.style.display = "";
      this.opts.onLoaded && this.opts.onLoaded(r);
    } catch (e) { toast(e.message, "error"); App.status(e.message, "error"); }
  }

  /** content of a BLOB cell: the row is found by its primary key (or by its other non-BLOB values) */
  async showBlob(col, row) {
    if (row._st === "new") { toast("Save the row first", "info"); return; }
    const cols = this.grid.cols.slice(0, this.grid.nb);
    const vals = row._orig || row;
    const pk = this.meta?.pk?.length ? this.meta.pk : cols.filter((c) => c.kind !== "blob").map((c) => c.name);
    const key = {};
    for (const name of pk) {
      const i = cols.findIndex((c) => c.name === name);
      if (i < 0) { toast("The row cannot be identified", "error"); return; }
      key[name] = vals[i];
    }
    try {
      const info = await api("blob", { conn: this.conn, obj: this.obj, key, column: col.name });
      blobViewer(`${this.obj.name}.${col.name}`, info);
    } catch (e) { toast(e.message, "error"); }
  }

  async _fetchMore(n) {
    if (!this.rid) return { rows: [], more: false };
    const r = await api("fetch", { conn: this.conn, rid: this.rid, n });
    if (!r.more) this.rid = null;
    return r;
  }

  _closeRid() {
    if (this.rid) { api("close_result", { conn: this.conn, rids: [this.rid] }).catch(() => {}); this.rid = null; }
  }

  async count() {
    try {
      const match = this.jump?.match || this.link?.match || null;
      const r = await api("count", { conn: this.conn, obj: this.obj, where: this.where.value, match });
      toast(`${this.obj.name}: ${fmt(r.count)} rows on the server`, "ok");
    } catch (e) { toast(e.message, "error"); }
  }

  async toSql() {
    const r = await api("generate", { conn: this.conn, obj: this.obj, kind: "SELECT" });
    App.openQuery(this.conn, r.sql + (this.where.value.trim() ? `\nWHERE ${this.where.value}` : ""));
  }

  _banner() {
    this.banner.innerHTML = "";
    if (this.link) {
      const m = this.link.match;
      const txt = m && !Object.values(m).every((v) => v === null)
        ? Object.entries(m).map(([k, v]) => `${k} = ${v === null ? "NULL" : v}`).join(", ") : "(no row selected in the master table)";
      this.banner.append(h("span.badge", "DETAIL"), ` of ${this.link.master.obj.name}: `, h("b", txt),
        h("button.ibtn", { title: "Remove the master–detail link", on: { click: () => this.unlink() } }, "✕"));
    } else if (this.jump) {
      this.banner.append(h("span.badge.fk", this.jump.label || "↗ RELATED ROW"), " ", h("b", Object.entries(this.jump.match).map(([k, v]) => `${k} = ${v}`).join(", ")),
        h("button.btn.xs", { on: { click: () => { this.jump = null; this.load(); } } }, "Show all rows"));
    }
    this.banner.style.display = this.banner.childNodes.length ? "" : "none";
  }

  // ------------------------------------------------------------------ editing
  _editChanged(n) {
    this.pending = n;
    this.commitBtn.disabled = this.rollbackBtn.disabled = !n;
    this.pendingEl.textContent = n ? `${n} unsaved` : "";
    this.el.classList.toggle("dirty", n > 0);
    this.opts.onTitle && this.opts.onTitle(n > 0);
  }

  addRow() {
    if (!this.grid.editable) { toast("This data cannot be edited", "error"); return; }
    const defaults = {};
    if (this.link?.match) Object.assign(defaults, this.link.match);   // detail rows get the master key
    this.grid.addRow(defaults);
  }

  async commit() {
    this.grid.commitEdit();
    const changes = this.grid.changes();
    if (!changes.length) return;
    try {
      const r = await api("apply_edits", { conn: this.conn, obj: this.obj, changes });
      toast(`Saved: ${r.count} changes in ${this.obj.name}`, "ok");
      this.grid.revertAll();     // local state is replaced by the fresh data
      await this.load({ force: true });
      for (const d of this.details) if (!d.pending) d.load({ force: true });
    } catch (e) {
      modal({ title: "Commit failed – nothing was saved", body: h("pre.errbox", e.message), buttons: [{ label: "Close", primary: true }] });
    }
  }

  async rollback() {
    if (!this.pending) return;
    if (!(await App.confirm("Rollback", `Discard ${this.pending} unsaved changes in ${this.obj.name}?`))) return;
    this.grid.revertAll();
    toast("Changes discarded", "ok", 1500);
  }

  async showChangesSql() {
    this.grid.commitEdit();
    const changes = this.grid.changes();
    if (!changes.length) { toast("There are no unsaved changes", "info"); return; }
    try {
      const r = await api("edits_sql", { conn: this.conn, obj: this.obj, changes });
      const host = h("div.preview-ed");
      modal({
        title: `Unsaved changes – ${this.obj.name}`, width: 860,
        body: h("div.preview-body", h("p.muted", "These statements are executed in one transaction when you click Commit (values are sent as parameters)."), host),
        buttons: [{ label: "Close" }, { label: "✔ Commit", primary: true, click: () => { this.commit(); } }],
      });
      const ed = new SqlEditor(host, { value: r.statements.join("\n"), readOnly: true });
      App.words(this.conn).then((w) => ed.setWords(w.keywords, w.functions));
    } catch (e) { modal({ title: "Error in the changes", body: h("pre.errbox", e.message), buttons: [{ label: "Close" }] }); }
  }

  // ------------------------------------------------------------------ foreign key target
  /** go to the row with these column values; a row that is not loaded is shown alone (with "Show all rows") */
  async locate(match, label = null) {
    await this.ready;
    if (this.grid.locate(match)) return true;
    if (this.pending) { toast("The row is not among the loaded rows and the table has unsaved changes", "error"); return false; }
    this.jump = { match, label };
    await this.load({ force: true });
    if (!this.grid.locate(match)) { toast(label ? "The row was not found (changed meanwhile?)" : "The related row was not found", "error"); return false; }
    return true;
  }

  // ------------------------------------------------------------------ master–detail
  _rowChanged(row) {
    this.currentRow = row;
    if (this.details.size) this._notifyDetails(row);
  }

  /** a detail moved from another window: linked to its master as it was, with its own rows (not read again) */
  linkAs(master, pairs, match) {
    this.unlink(true);
    this.link = { master, pairs, match };
    master.details.add(this);
    this.jump = null;
    this._banner();
  }

  linkTo(master, pairs) {
    this.unlink(true);
    this.link = { master, pairs, match: null };
    master.details.add(this);
    this.jump = null;
    const cur = master.grid.currentRow;
    this.masterRowChanged(cur ? master.grid.rowObject(cur) : null, true);
  }

  unlink(silent) {
    if (!this.link) return;
    this.link.master.details.delete(this);
    this.link = null;
    if (!silent) { this._banner(); this.load({ force: !this.pending }); }
    this.opts.onUnlink && this.opts.onUnlink();
  }

  masterRowChanged(row, force) {
    if (!this.link) return;
    if (this.pending) {
      this.banner.querySelector(".pending-warn")?.remove();
      this.banner.append(h("span.warn.pending-warn", " ⚠ the detail has unsaved changes – Commit or Rollback first"));
      return;
    }
    const match = row ? Object.fromEntries(this.link.pairs.map(([m, d]) => [d, row[m] === undefined ? null : row[m]])) : null;
    if (!force && JSON.stringify(match) === JSON.stringify(this.link.match)) return;
    this.link.match = match;
    this.load({ force: true });
  }

  /** menu of tables that reference this table (to open as detail) */
  async detailMenu(e) {
    const r0 = e.currentTarget.getBoundingClientRect();
    let refs = [];
    try { refs = (await api("referencing", { conn: this.conn, obj: this.obj })).referencing; } catch (err) { toast(err.message, "error"); }
    const items = refs.map((r) => ({
      icon: "⇲", label: `${r.table}   (${r.columns.join(", ")} → ${r.ref_columns.join(", ")})`,
      click: () => this.opts.onOpenDetail && this.opts.onOpenDetail({ table: r.table, schema: r.schema || this.obj.schema, pairs: r.ref_columns.map((c, i) => [c, r.columns[i]]) }),
    }));
    if (!items.length) items.push({ label: "No tables reference this table", disabled: true });
    items.push("-", { icon: "⧉", label: "Link an open tab as detail…", click: () => App.linkTabDialog(this) });
    contextMenu(r0.left, r0.bottom + 2, items);
  }

  destroy() {
    this.unlink(true);
    for (const d of [...this.details]) d.unlink();
    this._closeRid();
    this.grid.destroy();
  }
}
