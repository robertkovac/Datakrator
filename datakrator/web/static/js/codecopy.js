// "Copy as" / "Paste from" programming languages: wraps SQL into a string literal of a language
// (concatenated lines or one multi-line literal) and extracts SQL back out of such code.
// The languages and their templates are user-configurable (stored in the browser).
import { h, modal, toast, storage, ib } from "./util.js";

const KEY = "dbw.codeLanguages.v1";
const DEFKEY = "dbw.codeLanguages.default";
const INDENTKEY = "dbw.codeLanguages.indentOutside";

/** indented SQL lines (concatenated lines): the indentation goes in front of the literal – the whole code line is
 *  indented – instead of spaces inside the string (default; Settings ▸ Languages) */
export function indentOutside() { const v = storage(INDENTKEY); return v === null || v === undefined ? true : !!v; }
export function setIndentOutside(on) { storage(INDENTKEY, !!on); }

/*
 * A language:
 *  mode:      "lines"  – every SQL line is a separate literal, joined with lineSuffix
 *             "block"  – the whole SQL is one multi-line literal
 *  start:     text before the code (e.g. "var sql = ")
 *  prefix:    opens each line literal (lines) / opens the literal (block), e.g. "\"" or "Query.SQL.Add('"
 *  lineBreak: text added inside the literal at the end of every line but the last (lines), e.g. " " or "\\n"
 *  suffix:    closes a line literal and continues (lines), e.g. "\" +"
 *  end:       closes the last literal / the block, e.g. "\";"
 *  indent:    put in front of continuation lines (lines)
 *  escapes:   [[from, to], …] applied to the SQL text inside the literal
 */
export const DEFAULT_LANGUAGES = [
  { id: "csharp", name: "C#", enabled: true, mode: "lines", start: "var sql = ", prefix: "\"", lineBreak: " ", suffix: "\" +", end: "\";", indent: "    ",
    escapes: [["\\", "\\\\"], ["\"", "\\\""]] },
  { id: "csharp-verbatim", name: "C# verbatim @\"…\"", enabled: true, mode: "block", start: "var sql = ", prefix: "@\"", end: "\";", escapes: [["\"", "\"\""]] },
  { id: "java", name: "Java", enabled: true, mode: "lines", start: "String sql = ", prefix: "\"", lineBreak: " ", suffix: "\" +", end: "\";", indent: "    ",
    escapes: [["\\", "\\\\"], ["\"", "\\\""]] },
  { id: "java-textblock", name: "Java text block", enabled: false, mode: "block", start: "String sql = ", prefix: "\"\"\"\n", end: "\"\"\";", escapes: [["\\", "\\\\"]] },
  { id: "js", name: "JavaScript / TypeScript", enabled: true, mode: "block", start: "const sql = ", prefix: "`", end: "`;",
    escapes: [["\\", "\\\\"], ["`", "\\`"], ["${", "\\${"]] },
  { id: "python", name: "Python", enabled: true, mode: "block", start: "sql = ", prefix: "\"\"\"", end: "\"\"\"", escapes: [["\\", "\\\\"], ["\"\"\"", "\\\"\\\"\\\""]] },
  { id: "delphi", name: "Delphi / Pascal", enabled: true, mode: "lines", start: "SQL := ", prefix: "'", lineBreak: " ", suffix: "' +", end: "';", indent: "  ",
    escapes: [["'", "''"]] },
  { id: "delphi-add", name: "Delphi SQL.Add", enabled: false, mode: "lines", start: "", prefix: "Query.SQL.Add('", lineBreak: "", suffix: "');", end: "');", indent: "",
    escapes: [["'", "''"]] },
  { id: "php", name: "PHP", enabled: true, mode: "lines", start: "$sql = ", prefix: "\"", lineBreak: " ", suffix: "\" .", end: "\";", indent: "    ",
    escapes: [["\\", "\\\\"], ["\"", "\\\""], ["$", "\\$"]] },
  { id: "vbnet", name: "VB.NET", enabled: true, mode: "lines", start: "Dim sql As String = ", prefix: "\"", lineBreak: " ", suffix: "\" &", end: "\"", indent: "    ",
    escapes: [["\"", "\"\""]] },
  { id: "c", name: "C / C++", enabled: false, mode: "lines", start: "const char *sql = ", prefix: "\"", lineBreak: " ", suffix: "\"", end: "\";", indent: "    ",
    escapes: [["\\", "\\\\"], ["\"", "\\\""]] },
  { id: "go", name: "Go", enabled: false, mode: "block", start: "sql := ", prefix: "`", end: "`", escapes: [] },
];

const clone = (x) => JSON.parse(JSON.stringify(x));

export function getLanguages() {
  const saved = storage(KEY);
  return Array.isArray(saved) && saved.length ? saved : clone(DEFAULT_LANGUAGES);
}
export function saveLanguages(list) { storage(KEY, list); }
export function defaultLanguageId() {
  const id = storage(DEFKEY);
  const langs = getLanguages().filter((l) => l.enabled);
  return langs.find((l) => l.id === id)?.id || langs[0]?.id;
}

const escapeText = (s, escapes) => {
  // apply all escapes in one left-to-right pass (so "\\" and "\"" don't interfere)
  const list = (escapes || []).filter((e) => e[0]).sort((a, b) => b[0].length - a[0].length);
  if (!list.length) return s;
  let out = "";
  for (let i = 0; i < s.length;) {
    const e = list.find(([from]) => s.startsWith(from, i));
    if (e) { out += e[1]; i += e[0].length; } else { out += s[i]; i++; }
  }
  return out;
};

/** SQL → code */
export function toCode(sql, lang, opts = {}) {
  const text = sql.replace(/\r\n?/g, "\n").replace(/\s+$/, "");
  const esc = (s) => escapeText(s, lang.escapes);
  const unbs = (s) => String(s ?? "").replace(/\\n/g, "\n").replace(/\\t/g, "\t");   // templates may contain \n written literally
  if (lang.mode === "block") return `${unbs(lang.start)}${unbs(lang.prefix)}${esc(text)}${unbs(lang.end)}`;
  const lines = text.split("\n");
  const outside = opts.indentOutside ?? indentOutside();
  return lines.map((ln, i) => {
    const last = i === lines.length - 1;
    const lead = i === 0 ? unbs(lang.start) : unbs(lang.indent);
    let ws = "";
    if (outside) {
      ws = ln.match(/^[ \t]*/)[0].replace(/\t/g, "    ");
      ln = ln.slice(ln.match(/^[ \t]*/)[0].length);
    }
    return `${lead}${ws}${unbs(lang.prefix)}${esc(ln)}${last ? "" : lang.lineBreak ?? ""}${last ? unbs(lang.end) : unbs(lang.suffix)}`;
  }).join("\n");
}

/** code → SQL. Returns null when no literal of that language is found. */
export function fromCode(code, lang) {
  const src = code.replace(/\r\n?/g, "\n");
  const unbs = (s) => String(s ?? "").replace(/\\n/g, "\n").replace(/\\t/g, "\t");
  const prefix = unbs(lang.prefix), end = unbs(lang.end), suffix = unbs(lang.suffix);
  // closing delimiter = the leading quote characters of the suffix / end
  const closeOf = (s) => (s.match(/^["'`]+/) || [""])[0];
  const close = closeOf(lang.mode === "block" ? end : (suffix || end)) || closeOf(end);
  const open = prefix;
  if (!open || !close) return null;
  // reverse escapes, longest "to" first
  const rev = (lang.escapes || []).filter((e) => e[1]).map(([a, b]) => [b, a]).sort((x, y) => y[0].length - x[0].length);
  const literals = [];
  let i = 0;
  while (i < src.length) {
    const at = src.indexOf(open, i);
    if (at < 0) break;
    let j = at + open.length, val = "", ok = false;
    while (j < src.length) {
      const r = rev.find(([to]) => src.startsWith(to, j));
      if (r) { val += r[1]; j += r[0].length; continue; }
      if (src.startsWith(close, j)) { ok = true; j += close.length; break; }
      if (lang.mode !== "block" && src[j] === "\n") break;    // a line literal never spans lines
      val += src[j]; j++;
    }
    if (!ok) { i = at + open.length; continue; }
    // spaces in front of the literal beyond the language's own indent: the indentation of that SQL line
    let extra = "";
    if (lang.mode !== "block") {
      const lineStart = src.lastIndexOf("\n", at - 1) + 1;
      const before = src.slice(lineStart, at);
      if (/^[ \t]*$/.test(before)) extra = " ".repeat(Math.max(0, before.replace(/\t/g, "    ").length - unbs(lang.indent).length));
      else {
        const st = unbs(lang.start);
        const k = st.trim() ? before.lastIndexOf(st.trimEnd()) : -1;
        if (k >= 0) {
          const gap = before.slice(k + st.trimEnd().length);
          if (/^[ \t]*$/.test(gap)) extra = " ".repeat(Math.max(0, gap.length - (st.length - st.trimEnd().length)));
        }
      }
    }
    literals.push(extra + val);
    i = j;
  }
  if (!literals.length) return null;
  if (lang.mode === "block") return literals.join("\n");
  const br = lang.lineBreak ?? "";
  const brReal = br.replace(/\\n/g, "\n");
  return literals.map((l, k) => {
    if (k === literals.length - 1) return l;
    if (brReal === "\n" && l.endsWith("\n")) return l.slice(0, -1);
    if (br && l.endsWith(br)) return l.slice(0, -br.length);
    if (brReal && l.endsWith(brReal)) return l.slice(0, -brReal.length);
    return l;
  }).join("\n");
}

/** try every enabled language and pick the one that extracts the most text */
export function detectFromCode(code) {
  let best = null;
  for (const l of getLanguages()) {
    const r = fromCode(code, l);
    if (r !== null && (!best || r.length > best.sql.length)) best = { sql: r, lang: l };
  }
  return best;
}

// ------------------------------------------------------------------ clipboard helpers
export async function writeClipboard(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* fallback below */ }
  const ta = h("textarea", { style: { position: "fixed", left: "-9999px" } }, text);
  document.body.append(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  return ok;
}

/** read the clipboard; when the browser refuses, ask the user to paste into a box */
export async function readClipboard(title) {
  try {
    const t = await navigator.clipboard.readText();
    if (t) return t;
  } catch { /* permission denied – manual paste */ }
  return new Promise((resolve) => {
    const ta = h("textarea.input.mono.paste-box", { placeholder: "Paste the code here (Ctrl+V)…", autofocus: true });
    let ok = false;
    modal({
      title, width: 640, body: h("div", h("p.muted", "The browser did not allow reading the clipboard directly – paste the code into the box."), ta),
      onClose: () => resolve(ok ? ta.value : null),
      buttons: [{ label: "Cancel" }, { label: "Convert", primary: true, click: () => { ok = true; } }],
    });
    ta.addEventListener("paste", () => setTimeout(() => { ok = true; document.querySelector(".modal-back:last-child .btn.primary")?.click(); }, 0));
  });
}

// ------------------------------------------------------------------ settings dialog
const SAMPLE = "SELECT k.name, o.amount\nFROM customer k\n  JOIN orders o ON o.customer_id = k.id\nWHERE k.city = 'Ljubljana'\n  AND o.note LIKE \"%\\%\"\nORDER BY o.amount DESC";

/** the Copy as / Paste from settings as a panel: {el, save()} (used by the Settings window) */
export function languagePanel() {
  let langs = clone(getLanguages());
  let defId = defaultLanguageId();
  let cur = 0;
  let outside = indentOutside();
  const list = h("div.cl-list");
  const form = h("div.cl-form");
  const preview = h("pre.cl-preview");
  const back = h("pre.cl-preview.cl-back");
  const drawList = () => {
    list.innerHTML = "";
    langs.forEach((l, i) => {
      const cb = h("input", { type: "checkbox", checked: l.enabled, title: "Show in the Copy as / Paste from menus" });
      cb.addEventListener("change", () => { l.enabled = cb.checked; });
      cb.addEventListener("click", (e) => e.stopPropagation());
      const row = h(`div.cl-item${i === cur ? ".sel" : ""}`, cb, h("span", l.name || "(unnamed)"), l.id === defId ? h("span.cl-def", "default") : null);
      row.addEventListener("click", () => { cur = i; drawList(); drawForm(); });
      list.append(row);
    });
  };
  const upd = () => {
    const l = langs[cur];
    if (!l) { preview.textContent = ""; back.textContent = ""; return; }
    const code = toCode(SAMPLE, l, { indentOutside: outside });
    preview.textContent = code;
    const r = fromCode(code, l);
    back.textContent = r === null ? "✖ the code could not be read back" : r === SAMPLE.replace(/\s+$/, "") ? "✔ Paste from gives back the same SQL" : "⚠ Paste from gives:\n" + r;
    back.className = "cl-preview cl-back " + (r === SAMPLE ? "ok" : "warn");
  };
  const field = (l, key, label, hint) => {
    const inp = h("input.input.sm.mono", { value: (l[key] ?? "").replace(/\n/g, "\\n") });
    inp.addEventListener("input", () => { l[key] = inp.value.replace(/\\n/g, "\n"); if (key === "name") drawList(); upd(); });
    return h("label.cl-field", h("span", label), inp, hint ? h("small.muted", hint) : null);
  };
  const drawForm = () => {
    form.innerHTML = "";
    const l = langs[cur];
    if (!l) return;
    const mode = h("select.input.sm", h("option", { value: "lines", selected: l.mode === "lines" }, "Concatenated lines – one literal per line"),
      h("option", { value: "block", selected: l.mode === "block" }, "One multi-line literal"));
    mode.addEventListener("change", () => { l.mode = mode.value; drawForm(); });
    const esc = h("textarea.input.mono.cl-esc", { rows: 3, spellcheck: false }, (l.escapes || []).map(([a, b]) => `${a} => ${b}`).join("\n"));
    esc.addEventListener("input", () => {
      l.escapes = esc.value.split("\n").map((x) => x.split(" => ")).filter((p) => p.length === 2 && p[0] !== "").map(([a, b]) => [a, b]);
      upd();
    });
    form.append(
      field(l, "name", "Name"),
      h("label.cl-field", h("span", "Form"), mode),
      field(l, "start", "Start", "before the code, e.g. var sql = "),
      field(l, "prefix", l.mode === "block" ? "Literal opens with" : "Line starts with", l.mode === "block" ? "e.g. @\" or \"\"\" or `" : "e.g. \" or Query.SQL.Add('"),
      l.mode === "lines" ? field(l, "lineBreak", "Line break in text", "added inside the literal at line ends: a space, \\n, or nothing") : null,
      l.mode === "lines" ? field(l, "suffix", "Line ends with", "e.g. \" +   ' +   \" &   \" .") : null,
      field(l, "end", l.mode === "block" ? "Literal ends with" : "Last line ends with", "e.g. \";"),
      l.mode === "lines" ? field(l, "indent", "Indent of next lines") : null,
      h("label.cl-field", h("span", "Escapes"), esc, h("small.muted", "one per line: text => replacement, e.g.  \" => \\\"")),
      h("div.cl-btns",
        h("button.btn.xs", { on: { click: () => { defId = l.id; drawList(); } } }, "Make default"),
        h("button.btn.xs", { on: { click: () => { const c = clone(l); c.id = "lang" + Date.now(); c.name += " (copy)"; langs.splice(cur + 1, 0, c); cur++; drawList(); drawForm(); } } }, "Duplicate"),
        h("button.btn.xs.danger", { disabled: langs.length < 2, on: { click: () => { langs.splice(cur, 1); cur = Math.max(0, cur - 1); drawList(); drawForm(); } } }, ib("remove", "Delete")),
        h("span.spacer"),
        h("button.btn.xs", { title: "Move up", disabled: cur === 0, on: { click: () => { [langs[cur - 1], langs[cur]] = [langs[cur], langs[cur - 1]]; cur--; drawList(); drawForm(); } } }, "▲"),
        h("button.btn.xs", { title: "Move down", disabled: cur === langs.length - 1, on: { click: () => { [langs[cur + 1], langs[cur]] = [langs[cur], langs[cur + 1]]; cur++; drawList(); drawForm(); } } }, "▼")),
    );
    upd();
  };
  drawList();
  drawForm();
  const indentChk = h("label.chk.cl-indent", h("input", { type: "checkbox", checked: outside, on: { change: (e) => { outside = e.target.checked; upd(); } } }),
    h("span", h("b", "Indentation of SQL lines in front of the literal"),
      h("small.muted", " – an indented SQL line is indented as a whole code line (no spaces at the start of the string). Off: the spaces stay inside the string.")));
  const el = h("div.cl-wrap",
    h("div.cl-left", list,
      h("div.cl-btns",
        h("button.btn.xs", { on: { click: () => {
          langs.push({ id: "lang" + Date.now(), name: "New language", enabled: true, mode: "lines", start: "sql = ", prefix: "\"", lineBreak: " ", suffix: "\" +", end: "\";", indent: "    ", escapes: [["\"", "\\\""]] });
          cur = langs.length - 1; drawList(); drawForm();
        } } }, "+ Language"),
        h("button.btn.xs", { title: "Restore the built-in languages", on: { click: () => { langs = clone(DEFAULT_LANGUAGES); cur = 0; defId = langs[0].id; drawList(); drawForm(); } } }, "Reset"))),
    h("div.cl-right", indentChk, form, h("div.cl-prev-title", "Preview"), preview, back));
  return { el, save: () => { saveLanguages(langs); storage(DEFKEY, defId); setIndentOutside(outside); } };
}
