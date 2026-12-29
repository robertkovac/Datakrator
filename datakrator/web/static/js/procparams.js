// Parameter editor of stored procedures – edited like the columns of a table. The parameters live in the source
// (CREATE … PROCEDURE name (inputs) RETURNS (outputs) AS …): every change writes the parameter lists of the source
// again; the body is kept as it is. Descriptions (Firebird) are not part of the source – they are applied with
// COMMENT ON PARAMETER after the procedure.
import { h, api, modal, iconEl, ib } from "./util.js";
import { parseType, composeType } from "./structure.js";
import { PARAM_DIALECTS, routineParams, replaceParams, splitRoutine } from "./routineparams.js";

const TEXT_RE = /^\s*(N?VAR)?CHAR|^\s*CHARACTER|^\s*NCHAR|^\s*NATIONAL|^\s*BLOB\s+SUB_TYPE\s+(TEXT|1)\b/i;
const PG_MODES = ["IN", "OUT", "INOUT", "VARIADIC"];
const key = (out, name) => `${out ? "o" : "i"}:${String(name || "").toUpperCase()}`;

export class ParamEditor {
  /** opts: {conn, obj, schema, dialect, getSource(), setSource(text)} */
  constructor(host, opts) {
    this.host = host;
    this.opts = opts;
    this.dialect = opts.dialect;
    this.lists = PARAM_DIALECTS[this.dialect]?.lists || ["inputs"];
    this.meta = null;
    this.comments = new Map();       // description of every parameter, by in/out + name
    this.origComments = new Map();
    this.el = h("div.pe");
    host.append(this.el);
  }

  static supports(dialect) { return !!PARAM_DIALECTS[dialect]; }

  async loadMeta() {
    if (this.meta) return;
    try {
      this.meta = await api("routine_params", { conn: this.opts.conn, obj: this.opts.obj?.name ? this.opts.obj : null, schema: this.opts.schema || null });
    } catch {
      this.meta = { type_catalog: [], domains: [], charsets: null, tables: [], comments: [], param_comments: false };
    }
    this.catalog = this.meta.type_catalog || [];
    this.domains = this.meta.domains || [];
    for (const c of this.meta.comments || []) {
      if (c.comment) { this.comments.set(key(c.output, c.name), c.comment); this.origComments.set(key(c.output, c.name), c.comment); }
    }
  }

  /** read the parameters from the source and show them */
  async show() {
    await this.loadMeta();
    const r = routineParams(this.opts.getSource(), this.dialect);
    this.el.innerHTML = "";
    if (!r) {
      this.params = null;
      this.el.append(h("div.pe-msg", "The parameter lists can not be found in the source – the CREATE PROCEDURE statement is not recognised."));
      return;
    }
    const mk = (p, out) => ({ ...p, out, t: this.toT(p.type), comment: this.comments.get(key(out, p.name)) || "" });
    this.params = { inputs: r.inputs.map((p) => mk(p, false)), outputs: r.outputs.map((p) => mk(p, true)) };
    this.render();
  }

  // ---- type of a parameter: data type / domain / TYPE OF domain / TYPE OF COLUMN table.column / other
  toT(type) {
    const s = String(type || "").trim();
    let m;
    if ((m = s.match(/^TYPE\s+OF\s+COLUMN\s+("?[^".]+"?)\.("?[^"]+"?)$/i))) return { kind: "typeofcol", table: m[1].replace(/"/g, ""), column: m[2].replace(/"/g, "") };
    if ((m = s.match(/^TYPE\s+OF\s+(.+)$/i))) return { kind: "typeof", name: m[1].replace(/"/g, "") };
    const t = parseType(s.replace(/^"(.*)"$/, "$1"), this.catalog, this.domains);
    return t;
  }

  typeText(t) {
    if (t.kind === "typeofcol") return `TYPE OF COLUMN ${this.qi(t.table)}.${this.qi(t.column)}`;
    if (t.kind === "typeof") return `TYPE OF ${this.qi(t.name)}`;
    if (t.kind === "domain") return this.qi(t.name);
    if (t.kind === "custom") return t.name;
    return composeType(t, this.catalog);
  }

  qi(n) { return this.dialect === "firebird" && n && !/^[A-Z_][A-Z0-9_$]*$/.test(n) ? `"${n.replace(/"/g, '""')}"` : n; }

  /** write the parameter lists into the source */
  write() {
    if (!this.params) return;
    const conv = (p) => ({ ...p, type: this.typeText(p.t) });
    const src = replaceParams(this.opts.getSource(), this.dialect, this.params.inputs.map(conv), this.params.outputs.map(conv));
    this.opts.setSource(src);
  }

  /** descriptions to apply after the procedure: every parameter that has one, and the ones that were cleared */
  pendingComments() {
    if (!this.meta?.param_comments) return [];
    const r = routineParams(this.opts.getSource(), this.dialect);
    if (!r) return [];
    const out = [];
    for (const [list, isOut] of [[r.inputs, false], [r.outputs, true]]) {
      for (const p of list) {
        const k = key(isOut, p.name);
        const c = this.comments.get(k) || "";
        if (c || this.origComments.get(k)) out.push({ name: p.name, comment: c || null });
      }
    }
    return out;
  }

  procName() {
    const sp = splitRoutine(this.opts.getSource(), this.dialect);
    return sp ? sp.name.replace(/^"(.*)"$/, "$1") : null;
  }

  applied() { this.origComments = new Map(this.comments); }

  // ------------------------------------------------------------------ UI
  render() {
    this.el.innerHTML = "";
    const titles = this.dialect === "firebird" ? { inputs: "Input parameters", outputs: "Output parameters (RETURNS)" } : { inputs: "Parameters" };
    for (const list of this.lists) {
      const arr = this.params[list];
      const out = list === "outputs";
      this.el.append(h(`div.pe-block.pe-${list}`,
        h("div.st-actions",
          h("b", titles[list]),
          h("button.btn.xs.pe-add", { on: { click: () => this.add(list) } }, "+ Parameter"),
          h("span.muted", this.hint(out))),
        h("table.st-table.pe-table",
          h("thead", h("tr", this.headers(out).map((x) => h("th", x)))),
          h("tbody", arr.length ? arr.map((p, i) => this.row(list, p, i)) : h("tr.pe-empty", h("td", { colSpan: this.headers(out).length }, "no parameters"))))));
    }
  }

  hint(out) {
    if (this.dialect === "firebird") {
      return out ? "Values the procedure returns (SUSPEND returns a row)."
        : "Parameters with a default value must be the last ones – they can be left out when the procedure is called.";
    }
    if (this.dialect === "postgres") return "Mode IN / OUT / INOUT / VARIADIC. Parameters with a default must follow the ones without.";
    return "Output = OUTPUT parameter, Read only = table-valued parameter (READONLY).";
  }

  headers(out) {
    if (this.dialect === "firebird") {
      return ["#", "", "Name", "Type / domain", "Length / prec.", "Scale", "Not null", ...(out ? [] : ["Default"]),
        "Character set", "Collation", ...(this.meta.param_comments ? ["Description"] : []), ""];
    }
    if (this.dialect === "postgres") return ["#", "", "Mode", "Name", "Type", "Length / prec.", "Scale", "Default", ""];
    return ["#", "", "Name", "Type", "Length / prec.", "Scale", "Default", "Output", "Read only", ""];
  }

  changed() { this.write(); }

  add(list) {
    const out = list === "outputs";
    const n = this.params[list].length + 1;
    const nm = this.dialect === "mssql" ? `@param${n}` : this.dialect === "postgres" ? `p${n}` : `${out ? "OUT" : "IN"}_${n}`;
    const t = this.toT(this.dialect === "mssql" ? "int" : this.dialect === "postgres" ? "integer" : "INTEGER");
    this.params[list].push({ name: nm, type: "", t, notNull: false, charset: "", collation: "", default: null, mode: "", output: false, readonly: false, out, comment: "" });
    this.write();
    this.render();
    const inp = this.el.querySelector(`.pe-${list} tbody tr:last-child .pe-name`);
    inp?.focus(); inp?.select();
  }

  move(list, i, d) {
    const a = this.params[list];
    const j = i + d;
    if (j < 0 || j >= a.length) return;
    [a[i], a[j]] = [a[j], a[i]];
    this.write();
    this.render();
  }

  remove(list, i) {
    this.params[list].splice(i, 1);
    this.write();
    this.render();
  }

  typeCell(p, onType) {
    const sel = h("select.input.xs.mono.pe-type");
    const t = p.t;
    sel.append(h("optgroup", { label: "Data types" }, this.catalog.map((c) => h("option", { value: "t:" + c.name, selected: t.kind === "type" && c.name === t.name }, c.name))));
    if (this.domains.length) {
      sel.append(h("optgroup", { label: "Domains" }, this.domains.map((d) => h("option", { value: "d:" + d, selected: t.kind === "domain" && d.toUpperCase() === String(t.name).toUpperCase() }, d))));
      if (this.dialect === "firebird") {
        sel.append(h("optgroup", { label: "TYPE OF domain (type without its constraints)" },
          this.domains.map((d) => h("option", { value: "o:" + d, selected: t.kind === "typeof" && d.toUpperCase() === String(t.name).toUpperCase() }, "TYPE OF " + d))));
      }
    }
    if (this.dialect === "firebird") sel.append(h("optgroup", { label: "Type of a column" }, h("option", { value: "c:", selected: t.kind === "typeofcol" }, "TYPE OF COLUMN table.column…")));
    sel.append(h("optgroup", { label: "Other" }, h("option", { value: "x:", selected: t.kind === "custom" }, t.kind === "custom" && t.name ? t.name : "other type…")));
    const extra = h("div.pe-typex");
    const drawExtra = () => {
      extra.innerHTML = "";
      if (p.t.kind === "typeofcol") {
        const tsel = h("select.input.xs.pe-tcol-table", h("option", { value: "" }, "table…"),
          (this.meta.tables || []).map((x) => h("option", { value: x, selected: x.toUpperCase() === String(p.t.table || "").toUpperCase() }, x)));
        const csel = h("select.input.xs.pe-tcol-col", h("option", { value: p.t.column || "" }, p.t.column || "column…"));
        const loadCols = async () => {
          if (!tsel.value) return;
          try {
            const items = await api("tree", { conn: this.opts.conn, node: { kind: "object", obj: { name: tsel.value, type: "table", schema: this.opts.schema || null } } });
            csel.innerHTML = "";
            csel.append(h("option", { value: "" }, "column…"), ...items.map((c) => h("option", { value: c.label, selected: c.label.toUpperCase() === String(p.t.column || "").toUpperCase() }, c.label)));
          } catch { /* keep the current value */ }
        };
        tsel.addEventListener("change", () => { p.t.table = tsel.value; p.t.column = ""; loadCols(); onType(); });
        csel.addEventListener("change", () => { p.t.column = csel.value; onType(); });
        loadCols();
        extra.append(tsel, h("span", "."), csel);
      } else if (p.t.kind === "custom") {
        const ci = h("input.input.xs.mono.pe-custom", { value: p.t.name || "", placeholder: "type", spellcheck: false });
        ci.addEventListener("input", () => { p.t.name = ci.value; onType(); });
        extra.append(ci);
      }
    };
    sel.addEventListener("change", () => {
      const [k, ...rest] = sel.value.split(":");
      const nm = rest.join(":");
      if (k === "t") {
        const c = this.catalog.find((x) => x.name === nm);
        p.t = { kind: "type", name: nm, len: c?.params === "L" ? p.t.len || "50" : c?.params ? p.t.len || "" : "", scale: c?.params === "PS" ? p.t.scale || "" : "", suffix: "" };
      } else if (k === "d") p.t = { kind: "domain", name: nm, len: "", scale: "", suffix: "" };
      else if (k === "o") p.t = { kind: "typeof", name: nm };
      else if (k === "c") p.t = { kind: "typeofcol", table: "", column: "" };
      else p.t = { kind: "custom", name: this.typeText(p.t) };
      drawExtra();
      onType(true);
    });
    drawExtra();
    return h("td", sel, extra);
  }

  row(list, p, i) {
    const out = list === "outputs";
    const arr = this.params[list];
    const tr = h("tr");
    const ch = () => this.changed();
    const cat = () => (p.t.kind === "type" ? this.catalog.find((x) => x.name === p.t.name) : null);
    const lenParams = () => cat()?.params || "";
    const name = h("input.input.xs.pe-name", { value: p.name, spellcheck: false, placeholder: "name" });
    name.addEventListener("input", () => {
      const old = key(out, p.name);
      p.name = name.value.trim();
      if (this.comments.has(old)) { this.comments.set(key(out, p.name), this.comments.get(old)); this.comments.delete(old); }
      ch();
    });
    const len = h("input.input.xs.num.pe-len", { value: p.t.len || "" });
    const scale = h("input.input.xs.num.pe-scale", { value: p.t.scale || "" });
    len.addEventListener("input", () => { p.t.len = len.value.trim(); ch(); });
    scale.addEventListener("input", () => { p.t.scale = scale.value.trim(); ch(); });
    let syncCs = () => {};
    const syncLen = () => {
      const lp = lenParams();
      len.disabled = !lp;
      len.placeholder = lp === "L" ? "length" : lp ? "precision" : "";
      scale.disabled = lp !== "PS";
      scale.placeholder = lp === "PS" ? "scale" : "";
      if (!lp) len.value = "";
      if (lp !== "PS") scale.value = "";
      syncCs();
    };
    const typeTd = this.typeCell(p, (redraw) => {
      if (redraw) { len.value = p.t.len || ""; scale.value = p.t.scale || ""; }
      syncLen(); ch();
    });
    const moves = h("td.st-move",
      h("button.ibtn.tiny", { title: "Move up", disabled: i === 0, on: { click: () => this.move(list, i, -1) } }, "▲"),
      h("button.ibtn.tiny", { title: "Move down", disabled: i === arr.length - 1, on: { click: () => this.move(list, i, 1) } }, "▼"));
    const del = h("td", h("button.ibtn.danger.pe-del", { title: "Remove the parameter", on: { click: () => this.remove(list, i) } }, ib("remove")));
    const dflt = h("input.input.xs.mono.pe-default", { value: p.default ?? "", placeholder: "default value", spellcheck: false });
    dflt.addEventListener("input", () => { p.default = dflt.value === "" ? null : dflt.value; ch(); });
    const chk = (prop, cls) => {
      const el = h(`input.${cls}`, { type: "checkbox", checked: !!p[prop] });
      el.addEventListener("change", () => { p[prop] = el.checked; ch(); });
      return el;
    };

    if (this.dialect === "firebird") {
      const csCat = this.meta.charsets || { charsets: [] };
      const csSel = h("select.input.xs.pe-charset");
      const coSel = h("select.input.xs.pe-collation");
      const fillCs = () => {
        csSel.innerHTML = "";
        csSel.append(h("option", { value: "" }, csCat.default ? `(default – ${csCat.default})` : "(default)"),
          ...csCat.charsets.map((x) => h("option", { value: x.name, selected: x.name === p.charset }, x.name)));
        if (p.charset && !csCat.charsets.some((x) => x.name === p.charset)) csSel.append(h("option", { value: p.charset, selected: true }, p.charset));
      };
      const fillCo = () => {
        const csName = p.charset || csCat.default;
        const list2 = csCat.charsets.find((x) => x.name === csName)?.collations || [];
        coSel.innerHTML = "";
        coSel.append(h("option", { value: "" }, "(default)"), ...list2.filter((x) => x !== csName).map((x) => h("option", { value: x, selected: x === p.collation }, x)));
        if (p.collation && !list2.includes(p.collation)) coSel.append(h("option", { value: p.collation, selected: true }, p.collation));
      };
      syncCs = () => {
        const isText = p.t.kind === "type" && TEXT_RE.test(this.typeText(p.t));
        const collOk = isText || p.t.kind === "domain" || p.t.kind === "typeof" || p.t.kind === "typeofcol";
        csSel.disabled = !isText;
        coSel.disabled = !collOk;
        if (!isText && p.charset) { p.charset = ""; fillCs(); }
        if (!collOk && p.collation) { p.collation = ""; fillCo(); }
        csSel.title = isText ? "" : "only for character types (a domain has its own character set)";
      };
      fillCs(); fillCo();
      csSel.addEventListener("change", () => { p.charset = csSel.value; p.collation = ""; fillCo(); ch(); });
      coSel.addEventListener("change", () => { p.collation = coSel.value; ch(); });
      // the same order as the columns of a table: … Not null, Default, Character set, Collation, Description
      const cells = [h("td.st-num", String(i + 1)), moves, h("td", name), typeTd, h("td", len), h("td", scale),
        h("td.center", chk("notNull", "pe-notnull"))];
      if (!out) cells.push(h("td", dflt));
      cells.push(h("td", csSel), h("td", coSel));
      if (this.meta.param_comments) {
        const k = () => key(out, p.name);
        const dInp = h("input.input.xs.pe-comment", { value: this.comments.get(k()) || "", placeholder: "description" });
        dInp.addEventListener("input", () => { if (dInp.value) this.comments.set(k(), dInp.value); else this.comments.delete(k()); this.opts.onCommentChange?.(); });
        const dBtn = h("button.ibtn.tiny.in-btn", { title: "Edit the description in a larger window", on: { click: async () => {
          const v = await textDialog(`Description – ${p.name}`, this.comments.get(k()) || "");
          if (v === null) return;
          dInp.value = v;
          if (v) this.comments.set(k(), v); else this.comments.delete(k());
          this.opts.onCommentChange?.();
        } } }, "…");
        cells.push(h("td.in-wrap", dInp, dBtn));
      }
      cells.push(del);
      tr.append(...cells);
    } else if (this.dialect === "postgres") {
      const mode = h("select.input.xs.pe-mode", PG_MODES.map((m) => h("option", { value: m, selected: (p.mode || "IN") === m }, m)));
      mode.addEventListener("change", () => { p.mode = mode.value === "IN" ? "" : mode.value; dflt.disabled = p.mode === "OUT"; ch(); });
      dflt.disabled = p.mode === "OUT";
      tr.append(h("td.st-num", String(i + 1)), moves, h("td", mode), h("td", name), typeTd, h("td", len), h("td", scale), h("td", dflt), del);
    } else {
      tr.append(h("td.st-num", String(i + 1)), moves, h("td", name), typeTd, h("td", len), h("td", scale), h("td", dflt),
        h("td.center", chk("output", "pe-output")), h("td.center", chk("readonly", "pe-readonly")), del);
    }
    syncLen();
    return tr;
  }
}

function textDialog(title, value) {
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
