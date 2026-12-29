// Structure editor: columns (type / length / scale, domains, identity, order), primary key, indexes,
// foreign keys, triggers, references and a live DDL tab with only the pending changes.
// Also the new-table designer and the SQL preview dialog shared by all DDL operations.
import { h, api, toast, modal, debounce, iconEl, ib, contextMenu } from "./util.js";
import { SqlEditor } from "./editor.js";
import { App } from "./shared.js";
import { migrationDialog } from "./migration.js";

/** Show a generated script (editable) and run it on confirmation. Resolves true when it ran without errors. */
export function sqlPreview(conn, script, title = "SQL preview") {
  return new Promise((resolve) => {
    if (!script || !script.trim()) { toast("There are no changes", "info"); resolve(false); return; }
    const host = h("div.preview-ed");
    const err = h("pre.errbox");
    let done = false;
    let ed;
    modal({
      title, width: 860, cls: "preview",
      body: h("div.preview-body", h("p.muted", "These statements will be executed on the server. You can edit them before running."), host, err),
      onClose: () => resolve(done),
      buttons: [
        { label: "Cancel" },
        { label: "▶ Execute", primary: true, click: async () => {
          err.textContent = "";
          try {
            const r = await api("query", { conn, sql: ed.value, mode: "all" });
            const bad = r.statements.find((s) => s.error);
            if (bad) {
              const ok = r.statements.filter((s) => !s.error).length;
              err.textContent = `✖ ${bad.error}\n\nStatement: ${bad.sql.slice(0, 300)}${ok ? `\n\n(${ok} statements before the error were executed)` : ""}`;
              return false;
            }
            done = true;
            toast(`Executed ${r.statements.length} statement${r.statements.length === 1 ? "" : "s"}`, "ok");
          } catch (e) { err.textContent = "✖ " + e.message; return false; }
        } },
      ],
    });
    ed = new SqlEditor(host, { value: script });
    App.words(conn).then((w) => ed.setWords(w.keywords, w.functions));
  });
}

// ------------------------------------------------------------------ type helpers
const TYPE_RE = /^(.*?)\s*\(\s*([^,()]+?)\s*(?:,\s*([^()]+?)\s*)?\)\s*(.*)$/s;
const norm = (t) => String(t || "").replace(/\s+/g, "").toUpperCase();
const RULES = ["", "CASCADE", "SET NULL", "SET DEFAULT", "NO ACTION", "RESTRICT"];

/** split a full type text into {name, len, scale, suffix, kind: type|domain|custom} */
export function parseType(text, catalog, domains) {
  const t = String(text || "").trim();
  if (/^(COMPUTED\s+BY|AS\s*\(|GENERATED\s+ALWAYS)/i.test(t)) return { name: t, len: "", scale: "", suffix: "", kind: "custom" };
  const find = (n) => catalog.find((c) => c.name.toLowerCase() === n.toLowerCase());
  const dom = domains.find((d) => d.toLowerCase() === t.toLowerCase());
  if (dom) return { name: dom, len: "", scale: "", suffix: "", kind: "domain" };
  const m = t.match(TYPE_RE);
  if (m) {
    const full = (m[1] + (m[4] ? " " + m[4] : "")).trim();
    if (find(full) && m[4]) return { name: find(full).name, len: m[2], scale: m[3] || "", suffix: "", kind: "type", insertAfter: m[1] };
    if (find(m[1])) return { name: find(m[1]).name, len: m[2], scale: m[3] || "", suffix: m[4] || "", kind: "type" };
    return { name: m[1], len: m[2], scale: m[3] || "", suffix: m[4] || "", kind: "custom" };
  }
  if (find(t)) return { name: find(t).name, len: "", scale: "", suffix: "", kind: "type" };
  return { name: t, len: "", scale: "", suffix: "", kind: t ? "custom" : "type" };
}

export function composeType(p, catalog) {
  if (p.kind === "domain") return p.name;
  const c = catalog.find((x) => x.name.toLowerCase() === p.name.toLowerCase());
  const params = c ? c.params : (p.len ? (p.scale ? "PS" : "L") : "");
  let args = "";
  if (params === "L" && p.len) args = `(${p.len})`;
  else if ((params === "PS" || params === "P") && p.len) args = `(${p.len}${params === "PS" && p.scale !== "" && p.scale !== undefined ? "," + p.scale : ""})`;
  if (p.insertAfter && p.len) {   // e.g. "timestamp(3) with time zone"
    return `${p.insertAfter}(${p.len}) ${p.name.slice(p.insertAfter.length).trim()}`;
  }
  return `${p.name}${args}${p.suffix ? " " + p.suffix : ""}`;
}

const colDict = (c, catalog) => ({ name: c.name.trim(), type: composeType(c.t, catalog), nullable: c.computed ? true : c.nullable,
  default: c.computed ? null : (c.default || null), pk: !!c.pk, autoinc: c.computed ? false : !!c.autoinc, comment: c.comment || null,
  computed: (c.computed || "").trim() || null, charset: c.charset || null, collation: c.collation || null });

/** type category used to offer context variables as defaults */
function typeCategory(t) {
  const s = String(t || "").toUpperCase();
  if (/UUID|UNIQUEIDENTIFIER/.test(s)) return "uuid";
  if (/TIMESTAMP|DATETIME/.test(s)) return "timestamp";
  if (/^DATE\b/.test(s)) return "date";
  if (/^TIME\b/.test(s)) return "time";
  if (/CHAR|TEXT|CLOB|STRING|SUB_TYPE\s+(TEXT|1)\b/.test(s)) return "text";
  if (/INT|SERIAL/.test(s)) return "integer";
  return null;
}
const TEXT_RE = /^\s*(N?VAR)?CHAR|^\s*CHARACTER|^\s*NCHAR|^\s*NATIONAL|^\s*BLOB\s+SUB_TYPE\s+(TEXT|1)\b/i;
const normExpr = (e) => String(e || "").replace(/\s+/g, "").replace(/^\((.*)\)$/s, "$1").toLowerCase();

// =====================================================================================
export class StructureEditor {
  /** opts: {conn, obj (null = new table), schema, onApplied(newName?), onCreated(name)} */
  constructor(host, opts) {
    this.opts = opts;
    this.conn = opts.conn;
    this.obj = opts.obj;
    this.isNew = !opts.obj;
    this.isTable = this.isNew || opts.obj.type === "table";
    this.el = h("div.struct-ed");
    host.append(this.el);
    this.activeTab = "Columns";
    this._ddl = debounce(() => this.updateDdl(), 250);
    this.load();
  }

  /** table name / schema – for a new table the name being typed */
  get tname() { return this.isNew ? (this.nameInp?.value.trim() || "new_table") : this.obj.name; }
  get tschema() { return this.isNew ? (this.opts.schema || null) : this.obj.schema; }

  // ------------------------------------------------------------------ loading
  async load() {
    this.el.innerHTML = "";
    this.el.append(h("div.muted.pad", "loading structure…"));
    try {
      if (this.isNew) {
        const info = await api("type_info", { conn: this.conn, schema: this.opts.schema });
        this.data = { columns: [], indexes: [], fks: [], triggers: [], referencing: [], tables: [], ...info };
      } else {
        this.data = await api("structure", { conn: this.conn, obj: this.obj });
      }
      this.catalog = this.data.type_catalog || [];
      this.domains = this.data.domains || [];
      const mk = (c) => ({ name: c.name, t: parseType(c.type, this.catalog, this.domains), nullable: c.nullable, default: c.default,
        pk: c.pk, autoinc: c.autoinc, comment: c.comment, computed: c.computed || "", charset: c.charset || "", collation: c.collation || "" });
      if (this.isNew) {
        const up = ["firebird", "oracle"].includes(App.conn(this.conn)?.dialect);
        const intT = this.catalog.find((t) => /^(integer|int|long)$/i.test(t.name)) || this.catalog.find((t) => /^number$/i.test(t.name)) || { name: "INTEGER" };
        const chT = this.catalog.find((t) => /^(varchar|varchar2|character varying|text)$/i.test(t.name)) || { name: "VARCHAR", params: "L" };
        this.cols = [
          { orig: null, cur: { name: up ? "ID" : "id", t: { name: intT.name, len: "", scale: "", suffix: "", kind: "type" }, nullable: false, pk: true, autoinc: !!this.data.identity } },
          { orig: null, cur: { name: up ? "NAME" : "name", t: { name: chT.name, len: chT.params === "L" ? "100" : "", scale: "", suffix: "", kind: "type" }, nullable: true } },
        ];
      } else {
        this.cols = this.data.columns.map((c) => ({ orig: c, base: mk(c), cur: mk(c) }));
      }
      this.idx = (this.data.indexes || []).map((i) => ({ orig: i, cur: { ...i, columns: [...i.columns] } }));
      this.fks = (this.data.fks || []).map((f) => ({ orig: f, cur: { ...f, columns: [...f.columns], ref_columns: [...f.ref_columns] } }));
      this.trg = (this.data.triggers || []).map((t) => ({ obj: t, name: t.name, source: null, origSource: null }));
      this.uq = (this.data.uniques || []).map((u) => ({ orig: u, cur: { name: u.name, columns: [...u.columns] } }));
      this.ck = (this.data.checks || []).map((c) => ({ orig: c, cur: { name: c.name, expr: c.expr } }));
      this.extras = new Set(this.data.column_extras || []);
      this.selTrigger = this.trg[0] || null;
      this.render();
    } catch (e) {
      this.el.innerHTML = "";
      this.el.append(h("pre.errbox.pad", e.message));
    }
  }

  // ------------------------------------------------------------------ change detection
  _colChanged(r) {
    if (!r.orig) return false;
    const a = r.orig, b = r.cur;
    return a.name !== b.name.trim() || norm(a.type) !== norm(composeType(b.t, this.catalog)) || !!a.nullable !== !!b.nullable
      || (a.default || "") !== (b.default || "") || !!a.autoinc !== !!b.autoinc || normExpr(a.computed) !== normExpr(b.computed)
      || (this.extras.has("charset") && ((a.charset || "") !== (b.charset || "") || (a.collation || "") !== (b.collation || "")))
      || (this.extras.has("comment") && (a.comment || "") !== (b.comment || ""));
  }

  _uqChanged(r) { return !!r.orig && (r.orig.name !== r.cur.name || r.orig.columns.join(",") !== r.cur.columns.join(",")); }
  _ckChanged(r) { return !!r.orig && (r.orig.name !== r.cur.name || normExpr(r.orig.expr) !== normExpr(r.cur.expr)); }

  _pkChanged() {
    if (this.isNew) return false;
    // the same columns form the key (a renamed key column is not a key change – the rename keeps the key)
    const a = this.cols.filter((r) => r.orig?.pk).map((r) => r.orig.name).join(",");
    const b = this.cols.filter((r) => r.cur.pk && !r.deleted).map((r) => (r.orig ? r.orig.name : "\u0000new:" + r.cur.name)).join(",");
    return a !== b;
  }

  _orderChanged() {
    if (this.isNew) return false;
    const live = this.cols.filter((r) => !r.deleted);
    const kept = new Set(live.filter((r) => r.orig).map((r) => r.orig.name));
    const origOrder = this.data.columns.map((c) => c.name).filter((n) => kept.has(n));
    const cur = live.filter((r) => r.orig).map((r) => r.orig.name);
    if (cur.join("\u0001") !== origOrder.join("\u0001")) return true;
    const firstNew = live.findIndex((r) => !r.orig);      // new columns must all be at the end
    return firstNew >= 0 && live.slice(firstNew).some((r) => r.orig);
  }

  _idxChanged(r) {
    if (!r.orig) return false;
    return r.orig.name !== r.cur.name || !!r.orig.unique !== !!r.cur.unique || r.orig.columns.join(",") !== r.cur.columns.join(",");
  }

  _fkChanged(r) {
    if (!r.orig) return false;
    const a = r.orig, b = r.cur;
    return a.name !== b.name || a.ref_table !== b.ref_table || a.columns.join(",") !== b.columns.join(",")
      || a.ref_columns.join(",") !== b.ref_columns.join(",") || (a.on_delete || "") !== (b.on_delete || "") || (a.on_update || "") !== (b.on_update || "");
  }

  changes() {
    const live = this.cols.filter((r) => !r.deleted);
    const cd = (r) => colDict(r.cur, this.catalog);
    const ch = {
      columns: [
        ...this.cols.filter((r) => r.deleted && r.orig).map((r) => ({ op: "drop", old: r.orig })),
        ...this.cols.filter((r) => !r.deleted && r.orig && this._colChanged(r)).map((r) => ({ op: "alter", old: r.orig, new: cd(r) })),
        ...this.cols.filter((r) => !r.deleted && !r.orig).map((r) => ({ op: "add", new: cd(r) })),
      ],
      pk: this._pkChanged() ? live.filter((r) => r.cur.pk).map((r) => r.cur.name.trim()) : null,
      order: this._orderChanged() ? live.map(cd) : null,
      drop_indexes: this.idx.filter((r) => r.orig && (r.deleted || this._idxChanged(r))).map((r) => r.orig.name),
      add_indexes: this.idx.filter((r) => !r.deleted && (!r.orig || this._idxChanged(r))).map((r) => r.cur),
      drop_fks: this.fks.filter((r) => r.orig && (r.deleted || this._fkChanged(r))).map((r) => r.orig.name),
      drop_constraints: [...this.uq.filter((r) => r.orig && (r.deleted || this._uqChanged(r))), ...this.ck.filter((r) => r.orig && (r.deleted || this._ckChanged(r)))].map((r) => r.orig.name),
      add_uniques: this.uq.filter((r) => !r.deleted && (!r.orig || this._uqChanged(r)) && r.cur.columns.length).map((r) => r.cur),
      add_checks: this.ck.filter((r) => !r.deleted && (!r.orig || this._ckChanged(r)) && r.cur.expr.trim()).map((r) => r.cur),
      add_fks: this.fks.filter((r) => !r.deleted && (!r.orig || this._fkChanged(r))).map((r) => ({ ...r.cur, on_delete: r.cur.on_delete || null, on_update: r.cur.on_update || null })),
      drop_triggers: this.trg.filter((t) => t.obj && t.deleted).map((t) => t.obj),
      triggers: this.trg.filter((t) => !t.deleted && t.source !== null && (!t.obj || t.source !== t.origSource))
        .map((t) => ({ obj: t.obj, source: t.source, schema: this.tschema })),
      rename: !this.isNew && this.nameInp && this.nameInp.value.trim() !== this.obj.name ? this.nameInp.value.trim() : null,
    };
    return ch;
  }

  changeCount() {
    if (this.isNew || !this.isTable) return 0;
    const c = this.changes();
    return c.columns.length + (c.pk ? 1 : 0) + (c.order ? 1 : 0) + new Set([...c.drop_indexes, ...c.add_indexes.map((i) => i.name)]).size
      + new Set([...c.drop_fks, ...c.add_fks.map((f) => f.name)]).size + c.drop_triggers.length + c.triggers.length + (c.rename ? 1 : 0)
      + new Set([...c.drop_constraints, ...c.add_uniques.map((u) => u.name), ...c.add_checks.map((x) => x.name)]).size;
  }

  get dirty() { return this.changeCount() > 0; }

  _changed() {
    const n = this.changeCount();
    if (this.countEl) {
      this.countEl.textContent = n ? `${n} pending change${n === 1 ? "" : "s"}` : "";
      this.countEl.className = n ? "warn" : "muted";
    }
    for (const b of this.tabBar?.children || []) {
      const t = b.dataset.tab;
      const cnt = this._tabCount(t);
      b.querySelector(".cnt")?.remove();
      if (cnt) b.append(h("span.cnt", String(cnt)));
    }
    this._ddl();
  }

  _tabCount(t) {
    if (this.isNew && (t === "Columns" || t === "DDL")) return 0;
    if (t === "Columns") return this.cols.filter((r) => r.deleted || !r.orig || this._colChanged(r)).length + (this._orderChanged() ? 1 : 0);
    if (t === "Indexes") return this.idx.filter((r) => r.deleted || !r.orig || this._idxChanged(r)).length;
    if (t === "Foreign keys") return this.fks.filter((r) => r.deleted || !r.orig || this._fkChanged(r)).length;
    if (t === "Triggers") return this.trg.filter((r) => r.deleted || !r.obj || (r.source !== null && r.source !== r.origSource)).length;
    if (t === "Constraints") return this.uq.filter((r) => r.deleted || !r.orig || this._uqChanged(r)).length + this.ck.filter((r) => r.deleted || !r.orig || this._ckChanged(r)).length;
    return 0;
  }

  // ------------------------------------------------------------------ layout
  render() {
    this.el.innerHTML = "";
    const editable = this.isTable;
    this.nameInp = h("input.input.sm", { value: this.isNew ? (["firebird", "oracle"].includes(App.conn(this.conn)?.dialect) ? "NEW_TABLE" : "new_table") : this.obj.name, disabled: !editable });
    this.nameInp.addEventListener("input", () => this._changed());
    this.countEl = h("span.muted");
    const tb = h("div.toolbar.st-toolbar",
      this.opts.toolbarStart ? this.opts.toolbarStart() : null,
      this.opts.toolbarStart ? h("span.sep") : null,
      editable ? h("button.btn.primary.sm", { on: { click: () => this.apply() } }, this.isNew ? "✔ Create table…" : "✔ Apply changes…") : null,
      editable && !this.isNew ? h("button.btn.sm", { title: "Discard all pending structure changes", on: { click: () => this.load() } }, "↺ Discard") : null,
      h("span.sep"),
      h("label.lbl-inline", this.isNew ? "Table name" : "Name", this.nameInp),
      this.isNew && this.opts.schema ? h("span.muted", `schema ${this.opts.schema}`) : null,
      h("span.spacer"), this.countEl);
    const cons = this.data.constraint_editor ? ["Constraints"] : [];
    const tabs = this.isNew ? ["Columns", "Indexes", "Foreign keys", ...cons, "Triggers", "DDL"] : this.isTable
      ? ["Columns", "Indexes", "Foreign keys", ...cons, "Triggers", "References", "DDL"] : ["Columns"];
    this.tabBar = h("div.subtabs.st-tabs");
    this.pageEl = h("div.st-page");
    for (const t of tabs) {
      const b = h("div.subtab", { "data-tab": t }, t === "DDL" ? (this.isNew ? "DDL" : "DDL (changes)") : t);
      b.addEventListener("click", () => { this.activeTab = t; this.renderPage(); });
      this.tabBar.append(b);
    }
    if (!tabs.includes(this.activeTab)) this.activeTab = "Columns";
    this.el.append(tb, this.tabBar, this.pageEl);
    this.renderPage();
    this._changed();
  }

  renderPage() {
    for (const b of this.tabBar.children) b.classList.toggle("active", b.dataset.tab === this.activeTab);
    this.pageEl.innerHTML = "";
    const t = this.activeTab;
    if (t === "Columns") this.pageEl.append(this.columnsPage());
    else if (t === "Indexes") this.pageEl.append(this.indexPage());
    else if (t === "Foreign keys") this.pageEl.append(this.fkPage());
    else if (t === "Triggers") this.pageEl.append(this.triggerPage());
    else if (t === "Constraints") this.pageEl.append(this.constraintsPage());
    else if (t === "References") this.pageEl.append(this.refPage());
    else if (t === "DDL") this.pageEl.append(this.ddlPage());
  }

  // ------------------------------------------------------------------ columns
  typeSelect(cur, disabled) {
    const sel = h("select.input.xs.mono", { disabled });
    const og1 = h("optgroup", { label: "Data types" }, this.catalog.map((c) => h("option", { value: "t:" + c.name, selected: cur.kind === "type" && c.name === cur.name }, c.name)));
    sel.append(og1);
    if (this.domains.length) sel.append(h("optgroup", { label: "Domains" }, this.domains.map((d) => h("option", { value: "d:" + d, selected: cur.kind === "domain" && d === cur.name }, d))));
    if (cur.kind === "custom" && cur.name) sel.append(h("optgroup", { label: "Other" }, h("option", { value: "c:" + cur.name, selected: true }, cur.name)));
    return sel;
  }

  columnsPage() {
    const editable = this.isTable;
    const tbody = h("tbody");
    const live = this.cols;
    live.forEach((r, i) => {
      const c = r.cur;
      const state = r.deleted ? "del" : !r.orig ? "new" : this._colChanged(r) ? "mod" : "";
      const dis = !editable || r.deleted;
      const name = h("input.input.xs", { value: c.name, disabled: dis, placeholder: "column name" });
      name.addEventListener("input", () => { c.name = name.value; mark(); });
      const tsel = this.typeSelect(c.t, dis);
      const cat = () => this.catalog.find((x) => x.name === c.t.name);
      const params = () => (c.t.kind === "domain" ? "" : cat()?.params ?? (c.t.len ? "L" : ""));
      const len = h("input.input.xs.num", { value: c.t.len || "", disabled: dis, placeholder: "" });
      const scale = h("input.input.xs.num", { value: c.t.scale || "", disabled: dis });
      const syncParams = () => {
        const p = params();
        len.disabled = dis || !p;
        len.placeholder = p === "L" ? "length" : p === "PS" ? "precision" : p === "P" ? "precision" : "";
        scale.disabled = dis || p !== "PS";
        scale.placeholder = p === "PS" ? "scale" : "";
        if (!p) { len.value = ""; c.t.len = ""; }
        if (p !== "PS") { scale.value = ""; c.t.scale = ""; }
      };
      // a column of a foreign key gets its type from the referenced column: changed there, it follows here
      const fk = r.orig ? this.fkOfColumn(r.orig.name) : null;
      const blockFk = (undo) => {
        if (!fk) return false;
        undo();
        this.fkColumnDialog(r.orig.name, fk);
        return true;
      };
      if (fk) {
        const hint = `Linked by foreign key ${fk.name} to ${fk.ref_table}.${fk.ref} – change the type there`;
        for (const el of [tsel, len, scale]) { el.title = hint; el.classList.add("fk-locked"); }
      }
      tsel.addEventListener("change", () => {
        if (blockFk(() => { tsel.value = (c.t.kind === "domain" ? "d:" : c.t.kind === "custom" ? "c:" : "t:") + c.t.name; })) return;
        const [k, ...rest] = tsel.value.split(":");
        const nm = rest.join(":");
        c.t = { name: nm, len: c.t.len, scale: c.t.scale, suffix: "", kind: k === "d" ? "domain" : k === "c" ? "custom" : "type" };
        if (k === "t" && cat()?.params === "L" && !c.t.len) { c.t.len = "50"; len.value = "50"; }
        syncParams(); mark();
      });
      len.addEventListener("input", () => { if (blockFk(() => { len.value = c.t.len || ""; len.blur(); })) return; c.t.len = len.value.trim(); mark(); });
      scale.addEventListener("input", () => { if (blockFk(() => { scale.value = c.t.scale || ""; scale.blur(); })) return; c.t.scale = scale.value.trim(); mark(); });
      syncParams();
      const chk = (key, inv, enabled = editable) => {
        const el = h("input", { type: "checkbox", checked: inv ? !c[key] : !!c[key], disabled: !enabled || r.deleted });
        el.addEventListener("change", () => {
          c[key] = inv ? !el.checked : el.checked;
          if (key === "pk" && el.checked) { c.nullable = false; this.renderPage(); }
          if (key === "autoinc" && el.checked) { c.nullable = false; this.renderPage(); }
          mark();
        });
        return el;
      };
      const isComp = () => !!(c.computed || "").trim();
      const dflt = h("input.input.xs.mono", { value: c.default ?? "", placeholder: "SQL expression" });
      dflt.addEventListener("input", () => { c.default = dflt.value === "" ? null : dflt.value; mark(); });
      const dbtn = h("button.ibtn.tiny.in-btn", { title: "Context variables and functions for this type", on: { click: (e) => {
        const rr = e.currentTarget.getBoundingClientRect();
        const opts = this.defaultOptions(c);
        contextMenu(rr.left, rr.bottom + 2, opts.length ? opts.map((v) => ({ label: v, click: () => { dflt.value = v; c.default = v; mark(); } }))
          : [{ label: "no context variables for this type", disabled: true }]);
      } } }, "▾");
      const comp = h("input.input.xs.mono", { value: c.computed || "", disabled: dis || c.autoinc,
        placeholder: c.autoinc ? "" : "expression", title: "Computed / generated column: the value is calculated from this expression" });
      const cbtn = h("button.ibtn.tiny.in-btn", { title: "Edit the expression in a larger window (code completion, validation)", on: { click: async () => {
        const v = await this.exprDialog(`Computed by – ${c.name || "column"}`, c.computed || "", c.name);
        if (v === null) return;
        c.computed = v; comp.value = v; syncComp(); if (syncCs) syncCs(); mark();
      } } }, "…");
      // Firebird: character set, collation, description
      let csSel = null, coSel = null, desc = null, syncCs = null;
      if (this.extras.has("charset")) {
        const cat = this.data.charsets || { charsets: [] };
        const textual = () => c.t.kind !== "domain" && TEXT_RE.test(composeType(c.t, this.catalog)) && !isComp();
        csSel = h("select.input.xs", h("option", { value: "" }, cat.default ? `(default: ${cat.default})` : "(default)"),
          cat.charsets.map((x) => h("option", { value: x.name, selected: x.name === c.charset }, x.name)));
        if (c.charset && !cat.charsets.some((x) => x.name === c.charset)) csSel.append(h("option", { value: c.charset, selected: true }, c.charset));
        coSel = h("select.input.xs");
        const fillCo = () => {
          const csName = c.charset || cat.default;
          const list = cat.charsets.find((x) => x.name === csName)?.collations || [];
          coSel.innerHTML = "";
          coSel.append(h("option", { value: "" }, "(default)"), ...list.filter((x) => x !== csName).map((x) => h("option", { value: x, selected: x === c.collation }, x)));
          if (c.collation && !list.includes(c.collation)) coSel.append(h("option", { value: c.collation, selected: true }, c.collation));
        };
        fillCo();
        syncCs = () => { const ok = !dis && textual(); csSel.disabled = !ok || c.t.kind === "domain"; coSel.disabled = !(!dis && (textual() || c.t.kind === "domain")); };
        csSel.addEventListener("change", () => { c.charset = csSel.value; c.collation = ""; fillCo(); mark(); });
        coSel.addEventListener("change", () => { c.collation = coSel.value; mark(); });
        tsel.addEventListener("change", syncCs);
        syncCs();
      }
      if (this.extras.has("comment")) {
        const dInp = h("input.input.xs", { value: c.comment || "", disabled: dis, placeholder: "description" });
        dInp.addEventListener("input", () => { c.comment = dInp.value; mark(); });
        const dBtn = h("button.ibtn.tiny.in-btn", { title: "Edit the description in a larger window", disabled: dis, on: { click: async () => {
          const v = await this.textDialog(`Description – ${c.name || "column"}`, c.comment || "");
          if (v === null) return;
          c.comment = v; dInp.value = v; dInp.title = v; mark();
        } } }, "…");
        dInp.title = c.comment || "";
        desc = h("div.in-wrap", dInp, dBtn);
      }
      const nn = chk("nullable", true);
      const ident = chk("autoinc", false, editable && this.data.identity !== false);
      const syncComp = () => {
        const cp = isComp();
        dflt.disabled = dis || c.autoinc || cp;
        dbtn.disabled = dflt.disabled;
        cbtn.disabled = dis || c.autoinc;
        dflt.placeholder = c.autoinc ? "identity" : cp ? "computed" : "SQL expression";
        nn.disabled = !editable || r.deleted || cp;
        ident.disabled = !editable || r.deleted || cp || this.data.identity === false;
      };
      comp.addEventListener("input", () => { c.computed = comp.value; syncComp(); if (syncCs) syncCs(); mark(); });
      syncComp();
      const tr = h(`tr${state ? "." + state : ""}`,
        h("td.muted.rnum", i + 1),
        h("td.mv", editable ? [
          h("button.ibtn.tiny", { title: "Move up", disabled: i === 0, on: { click: () => this.moveCol(i, -1) } }, "▲"),
          h("button.ibtn.tiny", { title: "Move down", disabled: i === live.length - 1, on: { click: () => this.moveCol(i, 1) } }, "▼")] : null),
        h("td.center.pkcell", chk("pk")),
        h("td.center.c-ident", ident),
        h("td.c-name", name),
        h("td.c-type", tsel),
        h("td.c-len", len), h("td.c-scale", scale),
        h("td.center.c-nn", nn),
        h("td.c-def", h("div.in-wrap", dflt, dbtn)),
        h("td.c-comp", h("div.in-wrap", comp, cbtn)),
        csSel ? h("td.c-cs", csSel) : null, coSel ? h("td.c-co", coSel) : null,
        desc ? h("td.c-desc", desc) : null,
        h("td.act", editable ? (r.deleted
          ? h("button.ibtn.undo", { title: "Undo delete", on: { click: () => { r.deleted = false; this.renderPage(); this._changed(); } } }, ib("undo"))
          : h("button.ibtn.danger", { title: r.orig ? "Mark the column for deletion" : "Remove", on: { click: () => { if (r.orig) r.deleted = true; else this.cols.splice(i, 1); this.renderPage(); this._changed(); } } }, ib("remove"))) : null));
      const mark = () => { tr.className = r.deleted ? "del" : !r.orig ? "new" : this._colChanged(r) ? "mod" : ""; this._changed(); };
      tbody.append(tr);
    });
    const page = h("div.st-scroll.sticky-actions",
      editable ? h("div.st-actions.sticky", h("button.btn.xs", { on: { click: () => this.addColumn() } }, "+ Column"),
        h("span.muted", "Order: ▲ ▼. Length is the size of character types, precision/scale apply to numeric types. Identity = auto-generated value. Computed by = expression of a computed (generated) column.")) : null,
      h("table.st-table.cols",
        h("thead", h("tr", ["#", "", h("span", { title: "Primary key" }, iconEl("pk")), "Identity", "Name", "Type / domain", "Length / prec.", "Scale",
          "Not null", "Default", "Computed by", ...(this.extras.has("charset") ? ["Character set", "Collation"] : []),
          ...(this.extras.has("comment") ? ["Description"] : []), ""].map((x) => h("th", x)))),
        tbody),
      !this.isTable ? h("p.muted.pad", "The columns of a view come from its query – change them on the »Definition« tab.") : null);
    // the "+ Column" bar stays on top while scrolling; the column header sticks right under it
    const bar = page.querySelector(".st-actions.sticky");
    if (bar) new ResizeObserver(() => page.style.setProperty("--act-h", bar.offsetHeight + "px")).observe(bar);
    return page;
  }

  /** context variables / functions offered as defaults for the column type */
  defaultOptions(c) {
    const cd = this.data.context_defaults || {};
    const cat = c.t.kind === "domain" ? null : typeCategory(composeType(c.t, this.catalog));
    const list = cat ? cd[cat] || [] : c.t.kind === "domain" ? Object.entries(cd).filter(([k]) => k !== "any").flatMap(([, v]) => v) : [];
    return [...new Set([...list, ...(cd.any || [])])];
  }

  /** larger editor for an expression (computed column, CHECK) with code completion and validation; resolves the text or null */
  exprDialog(title, value, selfName = null, isCheck = false) {
    return new Promise((resolve) => {
      const host = h("div.expr-ed");
      const result = h("div.expr-result.muted", "Ctrl+Space: columns, functions and keywords. »Validate« lets the database check the expression.");
      const others = this.cols.filter((r) => !r.deleted && r.cur.name.trim() && r.cur.name.trim() !== selfName);
      const ed = new SqlEditor(host, {
        value, allColumns: false,
        complete: async (text, pos) => {
          const prefix = (text.slice(0, pos).match(/[\w$#]*$/) || [""])[0];
          const w = await App.words(this.conn);
          return { prefix, items: [
            ...others.map((r) => ({ text: r.cur.name.trim(), kind: "column" })),
            ...(w.functions || []).map((f) => ({ text: f, kind: "function_builtin" })),
            ...(w.keywords || []).map((k) => ({ text: k, kind: "keyword" })),
          ] };
        },
      });
      App.words(this.conn).then((w) => ed.setWords(w.keywords, w.functions));
      const validate = async () => {
        result.className = "expr-result muted";
        result.textContent = "checking…";
        try {
          const r = await api("check_expr", { conn: this.conn, expr: ed.value, columns: others.map((x) => colDict(x.cur, this.catalog)).map((cd) => ({ ...cd, computed: null })) });
          result.className = "expr-result " + (r.ok ? "ok" : "err");
          result.textContent = r.ok ? "✔ The expression is valid." : "✖ " + r.error;
          return r.ok;
        } catch (e) { result.className = "expr-result err"; result.textContent = "✖ " + e.message; return false; }
      };
      let done = false;
      modal({
        title, width: 820, cls: "expr-dlg",
        body: h("div", h("div.muted.small", isCheck ? "Condition the rows must satisfy, e.g. PRICE >= 0 AND QTY > 0" : "Expression calculated from the other columns of the row, e.g. PRICE * QTY"), host, result),
        onClose: () => resolve(done ? ed.value.trim() : null),
        buttons: [
          { label: "Validate", click: async () => { await validate(); return false; } },
          { label: "Cancel" },
          { label: "OK", primary: true, click: () => { done = true; } },
        ],
      });
      setTimeout(() => ed.focus(), 30);
    });
  }

  /** larger window for a plain text (description); resolves the text or null */
  textDialog(title, value) {
    return new Promise((resolve) => {
      const ta = h("textarea.input.text-dlg-ta", { spellcheck: true }, value);
      let done = false;
      modal({
        title, width: 640, body: h("div", ta),
        onClose: () => resolve(done ? ta.value.replace(/\s+$/, "") : null),
        buttons: [{ label: "Cancel" }, { label: "OK", primary: true, click: () => { done = true; } }],
      });
      setTimeout(() => { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }, 30);
    });
  }

  // ------------------------------------------------------------------ UNIQUE / CHECK constraints (Firebird)
  constraintsPage() {
    const editable = this.isTable;
    const rowCls = (r, changed) => (r.deleted ? "del" : !r.orig ? "new" : changed ? "mod" : "");
    const delBtn = (r, arr, i) => (r.deleted
      ? h("button.ibtn.undo", { title: "Undo delete", on: { click: () => { r.deleted = false; this.renderPage(); this._changed(); } } }, ib("undo"))
      : h("button.ibtn.danger", { title: "Drop the constraint", on: { click: () => { if (r.orig) r.deleted = true; else arr.splice(i, 1); this.renderPage(); this._changed(); } } }, ib("remove")));
    const nameInp = (r, changed) => {
      const inp = h("input.input.xs.mono", { value: r.cur.name, disabled: !editable || r.deleted });
      inp.addEventListener("input", () => { r.cur.name = inp.value.trim(); inp.closest("tr").className = rowCls(r, changed(r)); this._changed(); });
      return inp;
    };
    const uqRows = this.uq.map((r, i) => h(`tr.${rowCls(r, this._uqChanged(r)) || "x"}`,
      h("td", nameInp(r, (x) => this._uqChanged(x))),
      h("td", h("span.chips", r.cur.columns.map((x) => h("span.chip-s", x))), editable && !r.deleted ? h("button.ibtn.tiny", { title: "Choose columns", on: { click: async () => {
        const cols = await this.pickColumns(`${r.cur.name} – columns`, this.columnNames, r.cur.columns);
        if (cols && cols.length) { r.cur.columns = cols; this.renderPage(); this._changed(); }
      } } }, "…") : null),
      h("td.act", editable ? delBtn(r, this.uq, i) : null)));
    const ckRows = this.ck.map((r, i) => {
      const ex = h("input.input.xs.mono", { value: r.cur.expr, disabled: !editable || r.deleted });
      ex.addEventListener("input", () => { r.cur.expr = ex.value; ex.closest("tr").className = rowCls(r, this._ckChanged(r)); this._changed(); });
      return h(`tr.${rowCls(r, this._ckChanged(r)) || "x"}`,
        h("td", nameInp(r, (x) => this._ckChanged(x))),
        h("td", h("div.in-wrap", ex, editable && !r.deleted ? h("button.ibtn.tiny.in-btn", { title: "Edit in a larger window (code completion, validation)", on: { click: async () => {
          const v = await this.exprDialog(`Check – ${r.cur.name}`, r.cur.expr, null, true);
          if (v !== null) { r.cur.expr = v; this.renderPage(); this._changed(); }
        } } }, "…") : null)),
        h("td.act", editable ? delBtn(r, this.ck, i) : null));
    });
    const up = ["firebird", "oracle"].includes(App.conn(this.conn)?.dialect);
    const nm = (p, extra) => { const n = `${p}_${this.tname}_${extra}`.replace(/\W/g, "_").slice(0, 31); return up ? n.toUpperCase() : n; };
    return h("div.st-scroll",
      h("h4.st-h", "Unique constraints"),
      h("table.st-table.cons", h("thead", h("tr", h("th", "Name"), h("th", "Columns"), h("th", ""))), h("tbody", uqRows.length ? uqRows : h("tr", h("td.muted", { colspan: 3 }, "no unique constraints")))),
      editable ? h("div.st-actions", h("button.btn.xs", { on: { click: async () => {
        const cols = await this.pickColumns("New unique constraint – columns", this.columnNames, []);
        if (!cols || !cols.length) return;
        this.uq.push({ orig: null, cur: { name: nm("UQ", cols.join("_")), columns: cols } });
        this.renderPage(); this._changed();
      } } }, "+ Unique")) : null,
      h("h4.st-h", "Check constraints"),
      h("table.st-table.cons", h("thead", h("tr", h("th", "Name"), h("th", "Condition"), h("th", ""))), h("tbody", ckRows.length ? ckRows : h("tr", h("td.muted", { colspan: 3 }, "no check constraints")))),
      editable ? h("div.st-actions", h("button.btn.xs", { on: { click: async () => {
        const v = await this.exprDialog("New check constraint", "", null, true);
        if (!v) return;
        this.ck.push({ orig: null, cur: { name: nm("CK", this.ck.length + 1), expr: v } });
        this.renderPage(); this._changed();
      } } }, "+ Check")) : null);
  }

  moveCol(i, d) {
    const j = i + d;
    if (j < 0 || j >= this.cols.length) return;
    [this.cols[i], this.cols[j]] = [this.cols[j], this.cols[i]];
    this.renderPage();
    this._changed();
  }

  addColumn() {
    const chT = this.catalog.find((t) => /^(varchar|varchar2|character varying|text)$/i.test(t.name)) || this.catalog[0] || { name: "VARCHAR", params: "L" };
    this.cols.push({ orig: null, cur: { name: "", t: { name: chT.name, len: chT.params === "L" ? "50" : "", scale: "", suffix: "", kind: "type" }, nullable: true, default: null, pk: false, autoinc: false } });
    this.renderPage();
    this._changed();
    this.pageEl.querySelector(".st-table tbody tr:last-child input")?.focus();
  }

  get columnNames() { return this.cols.filter((r) => !r.deleted && r.cur.name.trim()).map((r) => r.cur.name.trim()); }

  /** dialog to choose (and order) columns */
  pickColumns(title, available, current) {
    return new Promise((resolve) => {
      let order = [...current, ...available.filter((c) => !current.includes(c))];
      const sel = new Set(current);
      const list = h("div.colpick");
      const draw = () => {
        list.innerHTML = "";
        order.forEach((c, i) => {
          const cb = h("input", { type: "checkbox", checked: sel.has(c) });
          cb.addEventListener("change", () => { cb.checked ? sel.add(c) : sel.delete(c); });
          list.append(h("div.colpick-row", cb, h("span", c),
            h("button.ibtn.tiny", { disabled: i === 0, on: { click: () => { [order[i - 1], order[i]] = [order[i], order[i - 1]]; draw(); } } }, "▲"),
            h("button.ibtn.tiny", { disabled: i === order.length - 1, on: { click: () => { [order[i + 1], order[i]] = [order[i], order[i + 1]]; draw(); } } }, "▼")));
        });
      };
      draw();
      let ok = false;
      modal({
        title, width: 380, body: h("div", h("p.muted", "Tick the columns; ▲ ▼ set their order."), list),
        onClose: () => resolve(ok ? order.filter((c) => sel.has(c)) : null),
        buttons: [{ label: "Cancel" }, { label: "OK", primary: true, click: () => { ok = true; } }],
      });
    });
  }

  // ------------------------------------------------------------------ indexes
  indexPage() {
    const tbody = h("tbody");
    this.idx.forEach((r, i) => {
      const c = r.cur;
      const state = r.deleted ? "del" : !r.orig ? "new" : this._idxChanged(r) ? "mod" : "";
      const ro = c.primary || r.deleted;
      const name = h("input.input.xs.mono", { value: c.name, disabled: ro });
      name.addEventListener("input", () => { c.name = name.value.trim(); this._changed(); tr.className = this._idxState(r); });
      const uniq = h("input", { type: "checkbox", checked: !!c.unique, disabled: ro });
      uniq.addEventListener("change", () => { c.unique = uniq.checked; this._changed(); tr.className = this._idxState(r); });
      const tr = h(`tr${state ? "." + state : ""}`,
        h("td", name),
        h("td", h("span.chips", c.columns.map((x) => h("span.chip-s", x))),
          ro ? null : h("button.ibtn.tiny", { title: "Choose columns", on: { click: async () => {
            const cols = await this.pickColumns(`Index ${c.name} – columns`, this.columnNames, c.columns);
            if (cols && cols.length) { c.columns = cols; this.renderPage(); this._changed(); }
          } } }, "✎")),
        h("td.center", uniq),
        h("td.center", c.primary ? iconEl("pk") : ""),
        h("td.act", c.primary ? h("span.muted.small", "via PK") : r.deleted
          ? h("button.ibtn.undo", { title: "Undo delete", on: { click: () => { r.deleted = false; this.renderPage(); this._changed(); } } }, ib("undo"))
          : h("button.ibtn.danger", { title: "Drop index", on: { click: () => { if (r.orig) r.deleted = true; else this.idx.splice(i, 1); this.renderPage(); this._changed(); } } }, ib("remove"))));
      tbody.append(tr);
    });
    return h("div.st-scroll",
      h("div.st-actions", h("button.btn.xs", { on: { click: () => this.addIndex() } }, "+ Index"),
        h("span.muted", "Changing an existing index drops and recreates it.")),
      h("table.st-table", h("thead", h("tr", ["Name", "Columns", "Unique", "Primary", ""].map((x) => h("th", x)))), tbody),
      !this.idx.length ? h("p.muted.pad", "No indexes.") : null);
  }

  _idxState(r) { return r.deleted ? "del" : !r.orig ? "new" : this._idxChanged(r) ? "mod" : ""; }

  async addIndex() {
    const cols = await this.pickColumns("New index – columns", this.columnNames, []);
    if (!cols || !cols.length) return;
    this.idx.push({ orig: null, cur: { name: `IX_${this.tname}_${cols.join("_")}`.slice(0, 31), columns: cols, unique: false, primary: false } });
    this.renderPage();
    this._changed();
  }

  // ------------------------------------------------------------------ foreign keys
  async _refColumns(table) {
    this._refCache ||= new Map();
    if (!this._refCache.has(table)) {
      const items = await api("tree", { conn: this.conn, node: { kind: "object", obj: { name: table, type: "table", schema: this.tschema } } });
      this._refCache.set(table, items.map((x) => ({ name: x.label, pk: x.pk })));
    }
    return this._refCache.get(table);
  }

  fkPage() {
    const tbody = h("tbody");
    const tables = this.data.tables || [];
    this.fks.forEach((r, i) => {
      const c = r.cur;
      const state = r.deleted ? "del" : !r.orig ? "new" : this._fkChanged(r) ? "mod" : "";
      const ro = r.deleted;
      const upd = () => { tr.className = r.deleted ? "del" : !r.orig ? "new" : this._fkChanged(r) ? "mod" : ""; this._changed(); };
      const name = h("input.input.xs.mono", { value: c.name, disabled: ro });
      name.addEventListener("input", () => { c.name = name.value.trim(); upd(); });
      const ref = h("select.input.xs", { disabled: ro }, h("option", { value: "" }, "—"),
        [...new Set([...tables, c.ref_table].filter(Boolean))].map((t) => h("option", { value: t, selected: t === c.ref_table }, t)));
      ref.addEventListener("change", async () => {
        c.ref_table = ref.value;
        const rc = ref.value ? await this._refColumns(ref.value) : [];
        c.ref_columns = rc.filter((x) => x.pk).map((x) => x.name).slice(0, c.columns.length || 1);
        this.renderPage(); this._changed();
      });
      const rule = (key) => {
        const s = h("select.input.xs", { disabled: ro }, RULES.map((x) => h("option", { value: x, selected: (c[key] || "").toUpperCase() === x }, x || "—")));
        s.addEventListener("change", () => { c[key] = s.value || null; upd(); });
        return s;
      };
      const tr = h(`tr${state ? "." + state : ""}`,
        h("td", name),
        h("td", h("span.chips", c.columns.map((x) => h("span.chip-s", x))), ro ? null : h("button.ibtn.tiny", { title: "Choose columns", on: { click: async () => {
          const cols = await this.pickColumns(`${c.name || "Foreign key"} – columns`, this.columnNames, c.columns);
          if (cols && cols.length) { c.columns = cols; this.renderPage(); this._changed(); }
        } } }, "✎")),
        h("td", ref),
        h("td", h("span.chips", c.ref_columns.map((x) => h("span.chip-s", x))), ro || !c.ref_table ? null : h("button.ibtn.tiny", { title: "Choose referenced columns", on: { click: async () => {
          const rc = await this._refColumns(c.ref_table);
          const cols = await this.pickColumns(`${c.ref_table} – referenced columns`, rc.map((x) => x.name), c.ref_columns);
          if (cols && cols.length) { c.ref_columns = cols; this.renderPage(); this._changed(); }
        } } }, "✎")),
        h("td", rule("on_delete")), h("td", rule("on_update")),
        h("td.act", r.deleted
          ? h("button.ibtn.undo", { title: "Undo delete", on: { click: () => { r.deleted = false; this.renderPage(); this._changed(); } } }, ib("undo"))
          : h("button.ibtn.danger", { title: "Drop foreign key", on: { click: () => { if (r.orig) r.deleted = true; else this.fks.splice(i, 1); this.renderPage(); this._changed(); } } }, ib("remove"))));
      tbody.append(tr);
    });
    return h("div.st-scroll",
      h("div.st-actions", h("button.btn.xs", { on: { click: () => this.addFk() } }, "+ Foreign key"),
        h("span.muted", "Changing an existing foreign key drops and recreates the constraint. The number of columns and referenced columns must match.")),
      h("table.st-table.fks", h("thead", h("tr", ["Name", "Columns", "References table", "Referenced columns", "On delete", "On update", ""].map((x) => h("th", x)))), tbody),
      !this.fks.length ? h("p.muted.pad", "No foreign keys.") : null);
  }

  /** the existing foreign key (not dropped in this change) that column `name` belongs to: {name, ref_table, ref} */
  fkOfColumn(name) {
    for (const r of this.fks) {
      if (!r.orig || r.deleted) continue;
      const i = r.orig.columns.findIndex((x) => x.toUpperCase() === name.toUpperCase());
      if (i >= 0) return { name: r.orig.name, ref_table: r.orig.ref_table, ref_schema: r.orig.ref_schema || this.tschema, ref: r.orig.ref_columns[i] };
    }
    return null;
  }

  /** the type of a foreign-key column can not be changed here – said at once, with the way to do it */
  fkColumnDialog(col, fk) {
    if (this._fkDlg) return;
    this._fkDlg = modal({
      title: "The column is linked by a foreign key",
      width: 560,
      body: h("div",
        h("p", "The type of ", h("b", col), " can not be changed here: foreign key ", h("b.mono", fk.name),
          " links it to ", h("b", `${fk.ref_table}.${fk.ref}`), ", and both columns must have the same type."),
        h("p", "Change the column ", h("b", fk.ref), " in table ", h("b", fk.ref_table),
          " instead – the columns of the foreign keys that reference it (also this one) get the new type with it."),
        h("p.muted", "To change only this column, drop the foreign key first (Foreign keys tab)."))
      ,
      onClose: () => { this._fkDlg = null; },
      buttons: [
        { label: "Close" },
        { label: `Open ${fk.ref_table} – Structure`, primary: true,
          click: () => { App.openObject(this.conn, { name: fk.ref_table, type: "table", schema: fk.ref_schema || null }, "Structure"); } },
      ],
    });
  }

  async addFk() {
    const cols = await this.pickColumns("New foreign key – columns of this table", this.columnNames, []);
    if (!cols || !cols.length) return;
    this.fks.push({ orig: null, cur: { name: `FK_${this.tname}_${cols[0]}`.slice(0, 31), columns: cols, ref_table: "", ref_columns: [], ref_schema: this.tschema, on_delete: null, on_update: null } });
    this.renderPage();
    this._changed();
    toast("Now choose the referenced table and columns", "info");
  }

  // ------------------------------------------------------------------ triggers
  triggerPage() {
    const list = h("div.trg-side");
    const editorHost = h("div.trg-editor");
    const head = h("div.trg-head");
    const page = h("div.trg-page", h("div.trg-list-wrap",
      h("div.st-actions", h("button.btn.xs", { on: { click: () => this.addTrigger() } }, "+ Trigger")), list), h("div.trg-main", head, editorHost));
    const drawList = () => {
      list.innerHTML = "";
      for (const t of this.trg) {
        const st = t.deleted ? "del" : !t.obj ? "new" : t.source !== null && t.source !== t.origSource ? "mod" : "";
        list.append(h(`div.trg-item${t === this.selTrigger ? ".sel" : ""}${st ? "." + st : ""}`, { on: { click: () => { this.selTrigger = t; this.renderPage(); } } },
          iconEl("trigger"), h("span", t.name || "(new trigger)")));
      }
      if (!this.trg.length) list.append(h("p.muted.pad-s", "No triggers."));
    };
    drawList();
    const t = this.selTrigger;
    if (t) {
      head.append(...[h("b", t.name || "new trigger"),
        h("span.spacer"),
        t.obj ? h("button.btn.xs", { on: { click: () => App.openObject(this.conn, t.obj) } }, "Open in own tab") : null,
        t.source !== null && t.source !== t.origSource ? h("button.btn.xs", { on: { click: () => { t.source = t.origSource; this.renderPage(); this._changed(); } } }, "↺ Revert") : null,
        h(`button.btn.xs${t.deleted ? "" : ".danger"}`, { on: { click: () => {
          if (!t.obj) { this.trg.splice(this.trg.indexOf(t), 1); this.selTrigger = this.trg[0] || null; } else t.deleted = !t.deleted;
          this.renderPage(); this._changed();
        } } }, t.deleted ? ib("undo", "Undo delete") : ib("remove", "Drop trigger"))].filter(Boolean));
      const ed = new SqlEditor(editorHost, {
        readOnly: t.deleted,
        complete: (text, pos) => api("complete", { conn: this.conn, text, pos, schema: this.tschema }),
        onChange: () => { t.source = ed.value; this._changed(); drawList(); },
      });
      App.words(this.conn).then((w) => ed.setWords(w.keywords, w.functions));
      if (t.source !== null) ed.value = t.source;
      else {
        ed.value = "-- loading…";
        api("source", { conn: this.conn, obj: t.obj }).then((r) => { t.source = t.origSource = r.source; if (this.selTrigger === t) ed.value = r.source; })
          .catch((e) => { ed.value = "-- " + e.message; });
      }
    } else editorHost.append(h("p.muted.pad", "Select a trigger or add a new one."));
    return page;
  }

  async addTrigger() {
    try {
      const r = await api("new_template", { conn: this.conn, otype: "trigger", schema: this.tschema });
      const q = this.tname;
      const src = r.source.replace(/<table>|<TABLE>/g, q).replace(/NEW_TRIGGER|new_trigger|NewTrigger/, (m) => (m === m.toUpperCase() ? `TRG_${q.toUpperCase()}` : `trg_${q.toLowerCase()}`));
      const t = { obj: null, name: "", source: src, origSource: null };
      this.trg.push(t);
      this.selTrigger = t;
      this.renderPage();
      this._changed();
    } catch (e) { toast(e.message, "error"); }
  }

  // ------------------------------------------------------------------ references & DDL
  refPage() {
    const refs = this.data.referencing || [];
    return h("div.st-scroll",
      h("p.muted", "Tables whose foreign keys reference this table."),
      refs.length ? h("table.st-table", h("thead", h("tr", ["Table", "Columns", "→ columns of this table", "Constraint"].map((x) => h("th", x)))),
        h("tbody", refs.map((r) => h("tr",
          h("td", h("a.link", { href: "#", on: { click: (e) => { e.preventDefault(); App.openObject(this.conn, { name: r.table, type: "table", schema: r.schema || this.obj.schema }); } } }, r.table)),
          h("td", r.columns.join(", ")), h("td", r.ref_columns.join(", ")), h("td.mono", r.name)))))
        : h("p.muted.pad", "No table references this table."));
  }

  ddlPage() {
    const host = h("div.def-editor");
    const page = h("div.ddl-page",
      h("div.st-actions",
        h("button.btn.xs", { on: { click: () => navigator.clipboard?.writeText(this.ddlEd?.value || "") } }, "Copy"),
        h("button.btn.xs", { on: { click: () => App.openQuery(this.conn, this.ddlEd?.value || "") } }, "Open in SQL editor"),
        h("span.muted", this.isNew ? "CREATE statement of the new table with its foreign keys, indexes and triggers." : "Only the statements needed for the pending changes.")),
      host);
    this.ddlEd = new SqlEditor(host, { readOnly: true, value: "-- generating…" });
    App.words(this.conn).then((w) => this.ddlEd?.setWords(w.keywords, w.functions));
    queueMicrotask(() => this.updateDdl());   // after the page is attached
    return page;
  }

  async script() {
    if (this.isNew) {
      const ch = this.changes();
      const r = await api("create_table_sql", { conn: this.conn, name: this.nameInp.value.trim(), schema: this.opts.schema,
        columns: this.cols.filter((x) => !x.deleted).map((x) => colDict(x.cur, this.catalog)),
        changes: { add_indexes: ch.add_indexes, add_fks: ch.add_fks, triggers: ch.triggers, add_uniques: ch.add_uniques, add_checks: ch.add_checks } });
      return r.script;
    }
    if (!this.changeCount()) return "";
    const r = await api("structure_sql", { conn: this.conn, obj: this.obj, changes: this.changes() });
    return r.script;
  }

  /** plan of the pending changes (data checks, dependent objects, steps) – null for a new table / no changes */
  async plan() {
    if (this.isNew || !this.changeCount()) return null;
    return api("structure_plan", { conn: this.conn, obj: this.obj, changes: this.changes(), options: {} });
  }

  /** other tables / views whose structure changes with this change (open tabs of them are refreshed afterwards):
   *  what the server found (foreign-key neighbours, columns that follow a key, views on the changed columns) and the
   *  tables of foreign keys known here (also for a new table) */
  related(plan) {
    const out = [...(plan?.touched || [])];
    const add = (name, schema) => { if (name) out.push({ name, type: "table", schema: schema || null }); };
    for (const r of this.data?.referencing || []) add(r.table, r.schema);
    for (const f of this.data?.fks || []) add(f.ref_table, f.ref_schema);
    for (const r of this.fks || []) add(r.cur?.ref_table, r.cur?.ref_schema);
    return out;
  }

  static isSimple(plan) {
    return plan.mode === "direct" && !plan.issues.some((i) => i.level !== "info");
  }

  async updateDdl() {
    if (this.activeTab !== "DDL" || !this.ddlEd || !this.ddlEd.el.isConnected) return;
    try {
      const plan = await this.plan();
      if (plan && !StructureEditor.isSimple(plan)) {
        const why = plan.issues.filter((i) => i.level === "error").map((i) => `--   ${i.column ? i.column + ": " : ""}${i.message}`);
        this.ddlEd.value = "-- ⚠ This change can not be made directly – Apply shows the process in steps.\n" +
          (why.length ? "-- Findings:\n" + why.join("\n") + "\n" : "") + "\n" + plan.script;
        return;
      }
      const s = await this.script();
      this.ddlEd.value = s || "-- no pending changes";
    } catch (e) { this.ddlEd.value = "-- ⚠ " + e.message.replace(/\n/g, "\n-- "); }
  }

  // ------------------------------------------------------------------ apply
  async apply() {
    const name = this.nameInp.value.trim();
    if (!name) { toast("Enter a table name", "error"); return; }
    if (this.cols.some((r) => !r.deleted && !r.cur.name.trim())) { toast("Every column needs a name", "error"); return; }
    if (this.fks.some((r) => !r.deleted && (!r.cur.ref_table || r.cur.columns.length !== r.cur.ref_columns.length))) {
      toast("A foreign key needs a referenced table and the same number of referenced columns", "error"); this.activeTab = "Foreign keys"; this.renderPage(); return;
    }
    try {
      // changes the database can not make directly (or that would lose data) go through the process dialog
      const plan = await this.plan();
      if (plan && !StructureEditor.isSimple(plan)) {
        const related = this.related(plan);
        const ok = await migrationDialog(this.conn, this.obj, this.changes(), plan);
        if (!ok) return;
        const renamed = name !== this.obj.name ? name : null;
        this.opts.onApplied && this.opts.onApplied(renamed, related);
        if (!renamed) this.load();
        return;
      }
      const related = this.related(plan);
      const script = await this.script();
      const ok = await sqlPreview(this.conn, script, this.isNew ? "New table" : `Structure change: ${this.obj.name}`);
      if (!ok) return;
      if (this.isNew) { this.opts.onCreated && this.opts.onCreated(name, related); return; }
      const renamed = name !== this.obj.name ? name : null;
      this.opts.onApplied && this.opts.onApplied(renamed, related);
      if (!renamed) this.load();
    } catch (e) { modal({ title: "The change is not possible", body: h("pre.errbox", e.message), buttons: [{ label: "Close" }] }); }
  }
}
