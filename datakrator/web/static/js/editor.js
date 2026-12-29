// Lightweight SQL code editor: syntax highlighting, line numbers, auto indent, comment toggle
// and context aware code completion (candidates come from the server: tables, columns by alias, ...).
import { h, esc, KIND_ICON, debounce, contextMenu } from "./util.js";
import { analyse, refAtSlot, refAt, qualifierEdits, qualifierOf, applyEdits, mapPos, slotLimit } from "./aliasrename.js";

const BASE_KW = `SELECT FROM WHERE AND OR NOT IN IS NULL AS ON JOIN LEFT RIGHT INNER OUTER FULL CROSS GROUP BY ORDER
HAVING UNION ALL DISTINCT INSERT INTO VALUES UPDATE SET DELETE CREATE ALTER DROP TABLE VIEW INDEX PROCEDURE FUNCTION
TRIGGER BEGIN END CASE WHEN THEN ELSE LIKE BETWEEN EXISTS ASC DESC LIMIT OFFSET TOP WITH PRIMARY KEY FOREIGN REFERENCES
DEFAULT CONSTRAINT UNIQUE CHECK RETURNS RETURN DECLARE IF COMMIT ROLLBACK GRANT EXECUTE EXEC CALL REPLACE`.split(/\s+/);

export class SqlEditor {
  constructor(host, opts = {}) {
    this.opts = opts;
    this.kw = new Set(BASE_KW);
    this.fn = new Set();
    this.el = h("div.sqled" + (opts.readOnly ? ".ro" : ""));
    this.gutter = h("div.gutter");
    this.marks = h("div.marks");
    this.pre = h("pre.hl", { "aria-hidden": "true" });
    this.ta = h("textarea.input-ta", { spellcheck: false, autocomplete: "off", autocapitalize: "off", wrap: "off", readOnly: !!opts.readOnly });
    this.area = h("div.area", this.marks, this.pre, this.ta);
    this.pop = h("div.ac-pop");
    this.el.append(this.gutter, this.area, this.pop);
    host.append(this.el);
    this.items = [];
    this.sel = 0;
    this._mark = null;
    this.ta.value = opts.value || "";
    this._prev = this.ta.value;      // text before the last input (to see what an input changed)
    this._alias = null;              // alias being edited: {anchor (start of the table), orig (qualifier before)}
    this.ta.setSelectionRange(0, 0);
    this._render();
    this.ta.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      SqlEditor.last = this;
      this.hidePop();
      const items = SqlEditor.menu ? SqlEditor.menu(this) : this._basicMenu();
      if (items?.length) contextMenu(e.clientX, e.clientY, items);
    });
    this.ta.addEventListener("input", () => { if (!this._applying) this._trackAlias(); this._mark = null; this._render(); this.opts.onChange && this.opts.onChange(); });
    this.ta.addEventListener("scroll", () => this._sync());
    this.ta.addEventListener("focus", () => { SqlEditor.last = this; });
    this.ta.addEventListener("keydown", (e) => this._key(e));
    this.ta.addEventListener("keyup", (e) => { this._afterKey(e); this._aliasLeave(); });
    this.ta.addEventListener("mouseup", () => setTimeout(() => this._aliasLeave(), 0));
    this.ta.addEventListener("blur", () => {
      setTimeout(() => this.hidePop(), 150);
      // leaving the editor finishes an alias edit; the element that got the focus keeps it
      if (this._alias) setTimeout(() => {
        const active = document.activeElement;
        if (!this._alias || active === this.ta) return;
        this.commitAliasEdit();
        if (active && active !== document.body) active.focus(); else this.ta.blur();
      }, 0);
    });
    this.ta.addEventListener("mousedown", () => this.hidePop());
    this._request = debounce(() => this.showCompletions(false), 90);
    if (opts.keywords) this.setWords(opts.keywords, opts.functions || []);
  }

  get value() { return this.ta.value; }
  set value(v) {
    this.ta.value = v;
    this._prev = v;
    this._alias = null;
    this._mark = null;
    this.ta.setSelectionRange(0, 0);
    this.ta.scrollTop = 0;
    this.ta.scrollLeft = 0;
    this._render();
  }
  get cursor() { return this.ta.selectionStart; }
  get selection() { return [this.ta.selectionStart, this.ta.selectionEnd]; }
  focus() { this.ta.focus(); }

  setWords(keywords, functions) {
    this.kw = new Set([...BASE_KW, ...keywords.flatMap((k) => k.split(/\s+/)).map((k) => k.toUpperCase())]);
    this.fn = new Set(functions.map((f) => f.toUpperCase()));
    this._render();
  }

  // ------------------------------------------------------------------ rendering
  _highlight(text) {
    const re = /(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|('(?:[^']|'')*'?)|("(?:[^"]|"")*"?|`[^`]*`?|\[[^\]\n]*\])|(\b\d+(?:\.\d+)?\b)|([:@][A-Za-z_]\w*)|([A-Za-z_$#][\w$#]*)/g;
    let out = "", last = 0, m;
    while ((m = re.exec(text))) {
      out += esc(text.slice(last, m.index));
      const t = m[0];
      if (m[1]) out += `<span class="t-com">${esc(t)}</span>`;
      else if (m[2]) out += `<span class="t-str">${esc(t)}</span>`;
      else if (m[3]) out += `<span class="t-qid">${esc(t)}</span>`;
      else if (m[4]) out += `<span class="t-num">${t}</span>`;
      else if (m[5]) out += `<span class="t-var">${esc(t)}</span>`;
      else {
        const u = t.toUpperCase();
        if (this.kw.has(u)) out += `<span class="t-kw">${esc(t)}</span>`;
        else if (this.fn.has(u) && text[re.lastIndex] === "(") out += `<span class="t-fn">${esc(t)}</span>`;
        else out += esc(t);
      }
      last = re.lastIndex;
    }
    return out + esc(text.slice(last));
  }

  _render() {
    const v = this.ta.value;
    this.pre.innerHTML = this._highlight(v) + "\n ";
    const lines = v.split("\n").length;
    if (lines !== this._lines) {
      this._lines = lines;
      let g = "";
      for (let i = 1; i <= lines; i++) g += `<div>${i}</div>`;
      this.gutter.innerHTML = g + "<div>&nbsp;</div>";
    }
    this._drawMarks();
    this._sync();
  }

  _sync() {
    this.pre.style.transform = `translate(${-this.ta.scrollLeft}px, ${-this.ta.scrollTop}px)`;
    this.gutter.scrollTop = this.ta.scrollTop;
    this.marks.style.transform = `translateY(${-this.ta.scrollTop}px)`;
  }

  _metrics() {
    if (!this._m) {
      const cs = getComputedStyle(this.ta);
      const span = h("span", { style: { font: cs.font, position: "absolute", visibility: "hidden", whiteSpace: "pre" } }, "M".repeat(50));
      document.body.append(span);
      const cw = span.getBoundingClientRect().width / 50;
      span.remove();
      this._m = { cw, lh: parseFloat(cs.lineHeight) || 20, pt: parseFloat(cs.paddingTop) || 0, pl: parseFloat(cs.paddingLeft) || 0 };
    }
    return this._m;
  }

  /** highlight lines of a character range: kind = "run" | "error" */
  mark(start, end, kind = "run") {
    this._mark = start === null || start === undefined ? null : { start, end, kind };
    this._drawMarks();
  }

  _drawMarks() {
    this.marks.innerHTML = "";
    if (!this._mark) return;
    const v = this.ta.value;
    const l0 = v.slice(0, this._mark.start).split("\n").length - 1;
    const l1 = v.slice(0, Math.max(this._mark.start, this._mark.end)).split("\n").length - 1;
    const { lh, pt } = this._metrics();
    this.marks.append(h(`div.mark.${this._mark.kind}`, { style: { top: pt + l0 * lh + "px", height: (l1 - l0 + 1) * lh + "px" } }));
  }

  // ------------------------------------------------------------------ editing helpers
  insert(text, start = this.ta.selectionStart, end = this.ta.selectionEnd) {
    this.ta.focus();
    this.ta.setSelectionRange(start, end);
    if (!document.execCommand("insertText", false, text)) {
      this.ta.setRangeText(text, start, end, "end");
      this._render();
    }
  }

  // ------------------------------------------------------------------ renaming of table aliases
  // Changing the alias of a table (FROM / JOIN / UPDATE) changes the references "alias.column" of the statement too.
  // It happens when the alias edit is finished – the caret leaves the alias, the editor loses the focus, or the SQL
  // is run / saved – so that typing e.g. "where" after a table does not rename the references to "w", "wh", …

  /** after an input: does it edit the alias of a table? (starts an alias edit) */
  _trackAlias() {
    const prev = this._prev, cur = this.ta.value;
    this._prev = cur;
    if (this.opts.readOnly || cur.length > 500000) { this._alias = null; return; }
    let a = 0;
    while (a < prev.length && a < cur.length && prev[a] === cur[a]) a++;
    let pe = prev.length, ce = cur.length;
    while (pe > a && ce > a && prev[pe - 1] === cur[ce - 1]) { pe--; ce--; }
    if (this._alias) {
      if (pe <= this._alias.anchor) this._alias.anchor += ce - pe;   // edit before the table: the table moves
      else if (a < this._alias.anchor) this._alias = null;            // the table itself was replaced
    }
    const hit = refAtSlot(analyse(prev), a, pe);
    if (!hit || (this._alias && this._alias.anchor === hit.ref.s)) return;
    const orig = qualifierOf(hit.ref);
    let anchor = hit.ref.s;
    if (this._alias) anchor = mapPos(anchor, this.commitAliasEdit());   // another table: finish the previous edit
    this._alias = orig ? { anchor, orig } : null;
  }

  /** the caret left the alias that is being edited → finish the edit */
  _aliasLeave() {
    if (!this._alias) return;
    const sts = analyse(this.ta.value);
    const hit = refAt(sts, this._alias.anchor);
    if (!hit) { this._alias = null; return; }
    const [s, e] = this.selection;
    if (s >= hit.ref.e && e <= slotLimit(hit.stmt, hit.ref)) return;
    this.commitAliasEdit();
  }

  /** finish an alias edit: change the references of the old alias to the new one (one undoable change); the edits */
  commitAliasEdit() {
    const st = this._alias;
    this._alias = null;
    if (!st) return [];
    const text = this.ta.value;
    const hit = refAt(analyse(text), st.anchor);
    if (!hit) return [];
    const now = qualifierOf(hit.ref);
    const r = qualifierEdits(hit.stmt, hit.ref, st.orig, now);
    if (r.skipped) { this.opts.onNote?.(`References not renamed: ${r.skipped}`, "error"); return []; }
    if (!r.edits.length) return [];
    const lo = Math.min(...r.edits.map((x) => x.s)), hi = Math.max(...r.edits.map((x) => x.e));
    const seg = applyEdits(text.slice(lo, hi), r.edits.map((x) => ({ ...x, s: x.s - lo, e: x.e - lo })));
    const [ss, se] = this.selection;
    const top = this.ta.scrollTop, left = this.ta.scrollLeft;
    this._applying = true;
    try { this.insert(seg, lo, hi); } finally { this._applying = false; }
    this._prev = this.ta.value;
    this.ta.setSelectionRange(mapPos(ss, r.edits), mapPos(se, r.edits));
    this.ta.scrollTop = top; this.ta.scrollLeft = left;
    this._render();
    this.opts.onNote?.(`Alias ${st.orig} → ${now}: ${r.edits.length} reference${r.edits.length === 1 ? "" : "s"} changed`, "ok");
    return r.edits;
  }

  /** replace the selection (or everything when nothing is selected) through fn(text) – undoable */
  transform(fn, wholeIfEmpty = true) {
    let [s, e] = this.selection;
    if (s === e) { if (!wholeIfEmpty) return; s = 0; e = this.ta.value.length; }
    const before = this.ta.value.slice(s, e);
    const after = fn(before);
    if (after === before) return;
    this.insert(after, s, e);
    this.ta.setSelectionRange(s, s + after.length);
  }

  /** context menu without the application: clipboard and selection */
  _basicMenu() {
    const [s, e] = this.selection;
    const cmd = (c) => { this.ta.focus(); document.execCommand(c); };
    return [
      { label: "Copy", kbd: "Ctrl+C", disabled: s === e, click: () => cmd("copy") },
      { label: "Select all", kbd: "Ctrl+A", click: () => { this.ta.focus(); this.ta.select(); } },
    ];
  }

  toggleComment() {
    const v = this.ta.value;
    let [s, e] = this.selection;
    const ls = v.lastIndexOf("\n", s - 1) + 1;
    let le = v.indexOf("\n", e > s && v[e - 1] === "\n" ? e - 1 : e);
    if (le < 0) le = v.length;
    const lines = v.slice(ls, le).split("\n");
    const all = lines.every((l) => /^\s*--/.test(l) || !l.trim());
    const out = lines.map((l) => (all ? l.replace(/^(\s*)-- ?/, "$1") : l.trim() ? "-- " + l : l)).join("\n");
    this.insert(out, ls, le);
    this.ta.setSelectionRange(ls, ls + out.length);
  }

  _indent(outdent) {
    const v = this.ta.value;
    const [s, e] = this.selection;
    const ls = v.lastIndexOf("\n", s - 1) + 1;
    const le = v.indexOf("\n", e) < 0 ? v.length : v.indexOf("\n", e);
    const lines = v.slice(ls, le).split("\n");
    const out = lines.map((l) => (outdent ? l.replace(/^( {1,2}|\t)/, "") : "  " + l)).join("\n");
    this.insert(out, ls, le);
    this.ta.setSelectionRange(ls, ls + out.length);
  }

  // ------------------------------------------------------------------ keys
  _key(e) {
    const ctrl = e.ctrlKey || e.metaKey;
    if (this.pop.style.display === "block") {
      const n = this.items.length;
      if (["ArrowDown", "ArrowUp", "PageDown", "PageUp"].includes(e.key)) {
        e.preventDefault();
        const step = e.key.startsWith("Page") ? 8 : 1;
        this.sel = Math.max(0, Math.min(n - 1, this.sel + (e.key.endsWith("Down") ? step : -step)));
        this._paintSel();
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); this.accept(); return; }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); this.hidePop(); return; }
    }
    if ((ctrl && (e.key === "Enter" || e.key.toLowerCase() === "s")) || e.key === "F5" || e.key === "F9") this.commitAliasEdit();
    if (ctrl && e.key === "Enter") { e.preventDefault(); this.opts.onRun && this.opts.onRun(e.shiftKey ? "all" : "current"); return; }
    if (e.key === "F9") { e.preventDefault(); this.opts.onRun && this.opts.onRun("current"); return; }
    if (e.key === "F5" && this.opts.onRun) { e.preventDefault(); this.opts.onRun("all"); return; }
    if (ctrl && e.key === " ") { e.preventDefault(); this.showCompletions(true); return; }
    if (ctrl && (e.key === "/" || e.code === "Slash")) { e.preventDefault(); if (!this.opts.readOnly) this.toggleComment(); return; }
    if (ctrl && e.key.toLowerCase() === "s" && this.opts.onSave) { e.preventDefault(); this.opts.onSave(); return; }
    if (this.opts.readOnly) return;
    if (e.key === "Tab") {
      e.preventDefault();
      const [s, en] = this.selection;
      if (s !== en || e.shiftKey) this._indent(e.shiftKey); else this.insert("  ");
      return;
    }
    if (e.key === "Enter" && !ctrl && !e.altKey) {
      e.preventDefault();
      const v = this.ta.value, s = this.ta.selectionStart;
      const line = v.slice(v.lastIndexOf("\n", s - 1) + 1, s);
      let ind = line.match(/^\s*/)[0];
      if (/\b(BEGIN|THEN|LOOP|AS|ELSE|DO)\s*$|\($/i.test(line)) ind += "  ";
      this.insert("\n" + ind);
    }
  }

  _afterKey(e) {
    if (this.opts.readOnly || !this.opts.complete) return;
    if (["ArrowDown", "ArrowUp", "Enter", "Tab", "Escape", "PageDown", "PageUp", "Control", "Shift", "Meta", "Alt"].includes(e.key)) return;
    if (e.ctrlKey || e.metaKey) return;
    const before = this.ta.value.slice(0, this.ta.selectionStart);
    const word = before.match(/[\w$#]*$/)[0];
    if (e.key === ".") { this.showCompletions(true); return; }
    if (e.key === " " && /\bON\s$/i.test(before.slice(-4))) { this.hidePop(); this.showCompletions(false, true); return; }   // JOIN … ON: FK conditions
    if (this.pop.style.display === "block") {
      if (!word && !before.endsWith(".")) { this.hidePop(); return; }
      if (this._prefix !== undefined && word.toLowerCase().startsWith(this._prefix.toLowerCase()) && this._anchor === this.ta.selectionStart - word.length) {
        this._filter(word);
        return;
      }
      this._request();
      return;
    }
    if (word.length >= 2 && /^[\w$#]$/.test(e.key)) this._request();
  }

  // ------------------------------------------------------------------ completion
  async showCompletions(force, joinOnly = false) {
    if (!this.opts.complete) return;
    const pos = this.ta.selectionStart;
    const text = this.ta.value;
    const seq = (this._seq = (this._seq || 0) + 1);
    let res;
    try { res = await this.opts.complete(text, pos); } catch { return; }
    if (seq !== this._seq || this.ta.selectionStart !== pos && !force) return;
    if (!res || !res.items) return;
    if (joinOnly) {
      res = { ...res, items: res.items.filter((it) => it.kind === "join_condition") };
      if (!res.items.length) return;
    }
    this._prefix = res.prefix;
    this._anchor = pos - res.prefix.length;
    // "all columns" entry: inserts every offered column, qualified like the one being typed (k.a, k.b, …)
    const cols = [...new Set(res.items.filter((it) => it.kind === "column").map((it) => it.text))];
    const qual = (text.slice(0, this._anchor).match(/([\w$#]+|"[^"]+"|`[^`]+`|\[[^\]]+\])\.$/) || [])[1];
    // offered only in the column list of SELECT (not in WHERE, ON, ORDER BY, …)
    this._all = cols.length > 1 && this.opts.allColumns !== false && (res.clause === "select" || (res.clause === undefined && this.opts.allColumns === true))
      ? [{ text: qual ? `${qual}.* – all ${cols.length} columns` : `* – all ${cols.length} columns`, kind: "all_columns",
          insert: cols.join(qual ? `, ${qual}.` : ", "), always: true }, ...res.items]
      : res.items;
    const cur = this.ta.value.slice(this._anchor, this.ta.selectionStart);
    this._filter(cur, force);
  }

  _filter(word, force) {
    const w = word.toLowerCase();
    this.items = (this._all || []).filter((it) => (it.always && !w) || it.text.toLowerCase().startsWith(w) || it.text.replace(/^["`[]/, "").toLowerCase().startsWith(w));
    if (!this.items.length || (!force && this.items.length === 1 && this.items[0].text.toLowerCase() === w)) { this.hidePop(); return; }
    this.sel = 0;
    this.pop.innerHTML = "";
    this.items.slice(0, 200).forEach((it, i) => {
      this.pop.append(h(`div.ac-item${i === 0 ? ".sel" : ""}`, {
        on: { mousedown: (e) => { e.preventDefault(); this.sel = i; this.accept(); } },
      }, h(`span.ac-kind.k-${it.kind.replace(/\s/g, "_")}`, KIND_ICON[it.kind] || it.kind[0]), h("span.ac-label", it.text),
      h("span.ac-hint", kindLabel(it.kind))));
    });
    this._place();
    this.pop.style.display = "block";
  }

  _place() {
    const v = this.ta.value;
    const pos = this._anchor;
    const before = v.slice(0, pos);
    const line = before.split("\n").length - 1;
    const col = before.length - before.lastIndexOf("\n") - 1;
    const { cw, lh, pt, pl } = this._metrics();
    const x = this.gutter.offsetWidth + pl + col * cw - this.ta.scrollLeft;
    const y = pt + (line + 1) * lh - this.ta.scrollTop + 2;
    const maxX = this.el.clientWidth - 320;
    this.pop.style.left = Math.max(0, Math.min(x, maxX)) + "px";
    this.pop.style.top = y + "px";
    const space = this.el.clientHeight - y;
    this.pop.style.maxHeight = Math.max(120, Math.min(300, space - 6)) + "px";
    if (space < 130) { this.pop.style.top = Math.max(0, y - lh - Math.min(300, this.pop.offsetHeight || 200) - 4) + "px"; }
  }

  _paintSel() {
    [...this.pop.children].forEach((c, i) => c.classList.toggle("sel", i === this.sel));
    this.pop.children[this.sel]?.scrollIntoView({ block: "nearest" });
  }

  accept() {
    const it = this.items[this.sel];
    if (!it) return;
    const end = this.ta.selectionStart;
    let text = it.insert ?? it.text;
    if (it.kind === "function_builtin" && this.ta.value[end] !== "(") text += "(";
    this.insert(text, this._anchor, end);
    this.hidePop();
  }

  hidePop() { this.pop.style.display = "none"; this.items = []; this._prefix = undefined; }
}

function kindLabel(k) {
  return { table: "table", view: "view", "materialized view": "mat. view", procedure: "procedure", function: "function",
    column: "column", keyword: "keyword", alias: "alias", schema: "schema", function_builtin: "function",
    sequence: "sequence", synonym: "synonym", package: "package", all_columns: "insert all", join_condition: "FK join" }[k] || k;
}

SqlEditor.last = null;
