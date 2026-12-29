// Form editor for domains (Firebird, PostgreSQL): name, data type, length / scale, NOT NULL, default, check.
// The DDL tab shows only the statements needed for the changes (CREATE DOMAIN for a new one, ALTER DOMAIN …).
import { h, api, toast, debounce, ib } from "./util.js";
import { App } from "./shared.js";
import { SqlEditor } from "./editor.js";
import { parseType, composeType, sqlPreview } from "./structure.js";

export class DomainEditor {
  /** opts: {conn, name (null = new), schema, onSaved(name), onTitle(title, dirty)} */
  constructor(host, opts) {
    this.opts = opts;
    this.conn = opts.conn;
    this.el = h("div.dom-ed");
    host.append(this.el);
    this.load();
  }
  get isNew() { return !this.orig; }

  async load() {
    this.el.innerHTML = "";
    this.el.append(h("div.muted.pad-s", "loading…"));
    try {
      const r = await api("domain", { conn: this.conn, name: this.opts.name, schema: this.opts.schema });
      this.catalog = r.type_catalog;
      this.domains = r.domains.filter((d) => d !== this.opts.name);
      this.orig = r.domain;
      const d = r.domain || { name: "NEW_DOMAIN", type: "VARCHAR(100)", nullable: true, default: null, check: null };
      this.cur = { ...d, t: parseType(d.type, this.catalog, []) };
      this.render();
    } catch (e) {
      this.el.innerHTML = "";
      this.el.append(h("pre.errbox", e.message));
    }
  }

  value() {
    const c = this.cur;
    return { name: c.name.trim(), type: composeType(c.t, this.catalog), nullable: c.nullable, default: (c.default || "").trim() || null,
      check: (c.check || "").trim() || null, checks: this.orig?.checks };
  }
  dirty() {
    if (this.isNew) return true;
    const a = this.value(), b = this.orig;
    const n = (x) => String(x ?? "").replace(/\s+/g, " ").trim().toLowerCase();
    return a.name !== b.name || n(a.type) !== n(b.type) || a.nullable !== b.nullable || n(a.default) !== n(b.default) || n(a.check) !== n(b.check);
  }

  render() {
    const c = this.cur;
    this.el.innerHTML = "";
    const name = h("input.input.sm.mono", { value: c.name, spellcheck: false });
    name.addEventListener("input", () => { c.name = name.value; this.changed(); });
    const typeSel = h("select.input.sm",
      h("optgroup", { label: "Data types" }, this.catalog.map((t) => h("option", { value: t.name, selected: c.t.kind !== "custom" && t.name === c.t.name }, t.name))),
      c.t.kind === "custom" ? h("optgroup", { label: "Other" }, h("option", { value: c.t.name, selected: true }, c.t.name)) : null);
    const len = h("input.input.sm.num", { value: c.t.len || "", placeholder: "" });
    const scale = h("input.input.sm.num", { value: c.t.scale || "" });
    const syncParams = () => {
      const cat = this.catalog.find((x) => x.name === c.t.name);
      const p = cat ? cat.params : "PS";
      len.disabled = !p;
      scale.disabled = p !== "PS";
      len.placeholder = p === "L" ? "length" : p ? "precision" : "";
    };
    typeSel.addEventListener("change", () => { c.t = { ...c.t, name: typeSel.value, kind: "type", insertAfter: undefined }; syncParams(); this.changed(); });
    len.addEventListener("input", () => { c.t.len = len.value.trim(); this.changed(); });
    scale.addEventListener("input", () => { c.t.scale = scale.value.trim(); this.changed(); });
    syncParams();
    const nn = h("input", { type: "checkbox", checked: !c.nullable });
    nn.addEventListener("change", () => { c.nullable = !nn.checked; this.changed(); });
    const dflt = h("input.input.sm.mono", { value: c.default || "", placeholder: "e.g. 0, 'N', CURRENT_DATE", spellcheck: false });
    dflt.addEventListener("input", () => { c.default = dflt.value; this.changed(); });
    const chk = h("textarea.input.mono.dom-check", { rows: 3, spellcheck: false, placeholder: "e.g. VALUE >= 0  (VALUE is the value being checked)" }, c.check || "");
    chk.addEventListener("input", () => { c.check = chk.value; this.changed(); });
    this.status = h("span.muted.small");
    this.ddlHost = h("div.dom-ddl");
    this.applyBtn = h("button.btn.primary", { on: { click: () => this.apply() } }, this.isNew ? "✔ Create domain…" : "✔ Apply changes…");
    this.el.append(
      h("div.toolbar", this.opts.toolbarStart ? this.opts.toolbarStart() : null, this.opts.toolbarStart ? h("span.sep") : null, this.applyBtn,
        h("button.btn", { title: "Reload from the database", disabled: this.isNew, on: { click: () => this.load() } }, "↻ Reload"),
        !this.isNew ? h("button.btn", { title: "Drop the domain", on: { click: () => this.drop() } }, ib("remove", "Drop…")) : null,
        h("span.spacer"), this.status),
      h("div.dom-body",
        h("div.dom-form",
          h("label.field", h("span", "Name"), name),
          h("div.dom-row",
            h("label.field.grow", h("span", "Data type"), typeSel),
            h("label.field", h("span", "Length / precision"), len),
            h("label.field", h("span", "Scale"), scale)),
          h("label.chk", nn, "Not null"),
          h("label.field", h("span", "Default"), dflt),
          h("label.field", h("span", "Check (condition)"), chk)),
        h("div.dom-side", h("div.cl-prev-title", this.isNew ? "DDL" : "DDL – only the changes"), this.ddlHost)));
    this.ddl = new SqlEditor(this.ddlHost, { readOnly: true });
    App.words(this.conn).then((w) => this.ddl.setWords(w.keywords, w.functions));
    this.updDdl = this.updDdl || debounce(() => this.updateDdl(), 200);
    this.updateDdl();
    this.opts.onTitle?.(this.isNew ? "new domain" : this.orig.name, false);
  }

  changed() {
    this.opts.onTitle?.(this.isNew ? "new domain" : this.orig.name, this.dirty());
    this.updDdl();
  }

  async script() {
    if (!this.isNew && !this.dirty()) return "";
    const r = await api("domain_sql", { conn: this.conn, schema: this.opts.schema, old: this.orig, new: this.value() });
    return r.script;
  }

  async updateDdl() {
    try {
      const s = await this.script();
      this.ddl.value = s || "-- no pending changes";
      this.status.textContent = s ? "" : "no pending changes";
    } catch (e) { this.ddl.value = "-- " + e.message.replace(/\n/g, "\n-- "); }
  }

  async apply() {
    let s;
    try { s = await this.script(); } catch (e) { toast(e.message, "error"); return; }
    if (!(await sqlPreview(this.conn, s, this.isNew ? "Create domain" : "Change domain"))) return;
    this.opts.name = this.value().name;
    this.opts.onSaved?.(this.opts.name);
    await this.load();
  }

  async drop() {
    try {
      const r = await api("domain_sql", { conn: this.conn, schema: this.opts.schema, old: this.orig, new: null });
      if (await sqlPreview(this.conn, r.script, "Drop domain")) this.opts.onSaved?.(null);
    } catch (e) { toast(e.message, "error"); }
  }
}
