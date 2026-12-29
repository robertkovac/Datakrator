// Settings window (File ▸ Settings): General, SQL formatting, Copy as / Paste from.
import { h, modal, toast, storage } from "./util.js";
import { App } from "./shared.js";
import { languagePanel } from "./codecopy.js";
import { CLAUSES, DEFAULT_FORMAT, SAMPLE_SQL, formatSql, getFormatOptions, saveFormatOptions } from "./sqlformat.js";
import { DEFAULT_DISPLAY, DATE_PRESETS, TS_PRESETS, formatNumber, formatDateText } from "./numfmt.js";

const GENERAL_KEY = "settings";
export const DEFAULT_GENERAL = { restoreWorkspace: true, autosaveWorkspace: true, theme: "system", splash: true, formatOnDesign: true, exportRecentFolders: 5, checkUpdates: true, updateRepo: "" };
export function getSettings() { return { ...DEFAULT_GENERAL, ...(storage(GENERAL_KEY) || {}) }; }

const clone = (x) => JSON.parse(JSON.stringify(x));

function generalPanel() {
  const s = getSettings();
  const chk = (key, label, hint) => {
    const cb = h("input", { type: "checkbox", checked: !!s[key] });
    cb.addEventListener("change", () => { s[key] = cb.checked; });
    return h("label.set-row", cb, h("span", label, hint ? h("small.muted", hint) : null));
  };
  const theme = h("select.input.sm", [["system", "Same as the system"], ["light", "Light"], ["dark", "Dark"], ["datakrator", "Datakrator (dark, in the colours of the logo)"]].map(([v, l]) => h("option", { value: v, selected: s.theme === v }, l)));
  theme.addEventListener("change", () => { s.theme = theme.value; });
  const recent = h("input.input.sm.set-recent", { type: "number", min: 0, max: 20, step: 1, value: s.exportRecentFolders, style: "width: 80px" });
  recent.addEventListener("change", () => {
    const n = Math.max(0, Math.min(20, Math.round(Number(recent.value) || 0)));
    recent.value = n;
    s.exportRecentFolders = n;
  });
  const repo = h("input.input.sm.set-update-repo", { type: "text", value: s.updateRepo || "", placeholder: "owner/name (empty: where the program came from)", style: "width: 300px", spellcheck: false });
  repo.addEventListener("change", () => { s.updateRepo = repo.value.trim(); });
  const el = h("div.set-general",
    h("h3", "Workspace"),
    chk("autosaveWorkspace", "Save the workspace automatically", "open connections, tabs, SQL text, design views, filters – saved while you work and when the program closes"),
    chk("restoreWorkspace", "Restore the workspace when the program starts", "reconnects the connections (asks for passwords that are not saved) and reopens the tabs"),
    h("h3", "Appearance"),
    h("label.set-row", h("span.set-lbl", "Theme"), theme),
    chk("splash", "Show the start screen", "the logo that lights up when the program starts (once; a key or a click closes it)"),
    h("h3", "SQL editor"),
    chk("formatOnDesign", "Format the SQL written by the Design view", "with the SQL formatting settings"),
    h("h3", "Export"),
    h("label.set-row.set-recentdirs", h("span.set-lbl", "Recent folders to remember"), recent,
      h("small.muted", "the folders of exports to a file on disk, offered in the card File and in the folder picker (0 = none)")),
    h("h3", "Updates"),
    chk("checkUpdates", "Check for a new version when the program starts", "once a day, on the Releases page of GitHub – a notice only when there is one (Help ▸ Check for updates)"),
    h("label.set-row", h("span.set-lbl", "GitHub repository"), repo));
  return { el, save: () => { storage(GENERAL_KEY, s); App.applyTheme?.(); } };
}

function formatPanel() {
  let o = clone(getFormatOptions());
  const host = h("div.fmt-host");
  const build = () => { host.innerHTML = ""; host.append(formatForm(o, () => { o = clone(DEFAULT_FORMAT); build(); })); };
  build();
  return { el: host, save: () => saveFormatOptions(o) };
}

function formatForm(o, restore) {
  const sample = h("textarea.input.mono.fmt-sample", { spellcheck: false, rows: 6 }, SAMPLE_SQL);
  const preview = h("pre.fmt-preview");
  const upd = () => { try { preview.textContent = formatSql(sample.value, o); } catch (e) { preview.textContent = "✖ " + e.message; } };
  sample.addEventListener("input", upd);
  const sel = (obj, key, opts, label) => {
    const s = h("select.input.xs", opts.map(([v, l]) => h("option", { value: String(v), selected: String(obj[key]) === String(v) }, l)));
    s.addEventListener("change", () => { obj[key] = typeof obj[key] === "number" ? Number(s.value) : s.value; upd(); });
    return h("label.fmt-row", h("span", label), s);
  };
  const selBool = (obj, key, opts, label) => {
    const s = h("select.input.xs", opts.map(([v, l]) => h("option", { value: String(v), selected: !!obj[key] === v }, l)));
    s.addEventListener("change", () => { obj[key] = s.value === "true"; upd(); });
    return h("label.fmt-row", h("span", label), s);
  };
  const cb = (obj, key, label) => {
    const c = h("input", { type: "checkbox", checked: !!obj[key] });
    c.addEventListener("change", () => { obj[key] = c.checked; upd(); });
    return h("label.fmt-chk", c, h("span", label));
  };
  const clauseRows = CLAUSES.map(([k, label, list]) => {
    const c = o.clauses[k];
    const box = (key, enabled = true) => {
      const x = h("input", { type: "checkbox", checked: key === "items" ? c.items === "lines" : !!c[key], disabled: !enabled });
      x.addEventListener("change", () => { if (key === "items") c.items = x.checked ? "lines" : "inline"; else c[key] = x.checked; upd(); });
      return h("td.center", x);
    };
    return h("tr", h("td", label), box("newline"), box("blank"), box("items", list), box("contentNewline", !["UNION", "JOIN"].includes(k)));
  });
  const el = h("div.fmt-wrap",
    h("div.fmt-left",
      h("h3", "General"),
      sel(o, "keywordCase", [["upper", "UPPER"], ["lower", "lower"], ["preserve", "as written"]], "Keywords"),
      sel(o, "functionCase", [["preserve", "as written"], ["upper", "UPPER"], ["lower", "lower"]], "Function names"),
      sel(o, "indent", [[2, "2 spaces"], [4, "4 spaces"], [8, "8 spaces"], [0, "Tab"]], "Indent"),
      sel(o, "commaPosition", [["after", "at the end of the line"], ["before", "at the start of the line"]], "Commas in lists"),
      selBool(o, "joinIndent", [[true, "indented under FROM"], [false, "not indented (aligned with FROM)"]], "JOIN lines"),
      h("h3", "Clauses"),
      h("table.fmt-clauses",
        h("thead", h("tr", h("th", "Block"), h("th", "New line"), h("th", "Blank line before"), h("th", "Items on separate lines"), h("th", "Content on next line"))),
        h("tbody", clauseRows)),
      h("h3", "Conditions, joins, nesting"),
      cb(o, "andOrNewline", "AND / OR start a new line"),
      sel(o, "andOrPosition", [["before", "at the start of the line"], ["after", "at the end of the line"]], "AND / OR position"),
      cb(o, "onNewline", "ON on its own line"),
      cb(o, "caseNewline", "CASE: WHEN / ELSE on separate lines"),
      cb(o, "subqueryIndent", "Subqueries on indented lines"),
      cb(o, "blankBetweenStatements", "Blank line between statements"),
      h("h3", "Spaces"),
      cb(o.spaces, "comparison", "around comparison operators  a = b,  a <> b"),
      cb(o.spaces, "arithmetic", "around arithmetic operators  a + b,  a || b"),
      cb(o.spaces, "afterComma", "after commas  f(a, b)"),
      cb(o.spaces, "insideParens", "inside parentheses  f( a )"),
      cb(o.spaces, "beforeFuncParen", "before the parenthesis of a function  COUNT (x)"),
      cb(o.spaces, "afterKeywordParen", "between a keyword and a parenthesis  IN (1, 2)"),
      h("div.cl-btns", h("button.btn.xs", { on: { click: restore } }, "Restore defaults"))),
    h("div.fmt-right", h("div.cl-prev-title", "Sample SQL (you can edit it)"), sample, h("div.cl-prev-title", "Formatted"), preview));
  upd();
  return el;
}

/** default display of the columns by their type: whole numbers, decimal numbers, dates, timestamps */
function displayPanel() {
  const s = { ...DEFAULT_DISPLAY, ...(storage("display") || {}) };
  if (s.thousandSep !== undefined) {           // settings of 1.23.0: one character for both
    if (!(storage("display") || {}).intThousandSep) s.intThousandSep = s.thousandSep;
    if (!(storage("display") || {}).decThousandSep) s.decThousandSep = s.thousandSep;
    delete s.thousandSep;
  }
  const ex = {};
  const sel = (key, options, cls = "") => {
    const el = h(`select.input.sm${cls}`, options.map(([v, l]) => h("option", { value: String(v), selected: String(s[key]) === String(v) }, l)));
    el.addEventListener("change", () => { s[key] = key === "decimals" && el.value !== "scale" ? Number(el.value) : el.value; upd(); });
    return el;
  };
  const chk = (key, cls) => {
    const el = h(`input${cls}`, { type: "checkbox", checked: !!s[key] });
    el.addEventListener("change", () => { s[key] = el.checked; upd(); });
    return el;
  };
  // a common format from the list, or "Custom…" with a format of one's own
  const pat = (key, presets, cls, sample) => {
    const custom = !presets.includes(s[key]);
    const select = h(`select.input.sm.mono${cls}`,
      presets.map((p) => h("option", { value: p, selected: p === s[key] }, `${p}   →   ${formatDateText(sample, p)}`)),
      h("option", { value: "", selected: custom }, "Custom…"));
    const inp = h(`input.input.sm.mono${cls}-custom`, { value: s[key], spellcheck: false, autocomplete: "off", placeholder: "e.g. dd.mm.yyyy",
      style: { display: custom ? "" : "none" } });
    select.addEventListener("change", () => {
      if (select.value) { s[key] = select.value; inp.value = select.value; inp.style.display = "none"; }
      else { inp.style.display = ""; inp.focus(); inp.select(); }
      upd();
    });
    inp.addEventListener("input", () => { s[key] = inp.value; upd(); });
    return [select, inp];
  };
  const SEPS = [[".", "dot  ( 1.234 )"], [",", "comma  ( 1,234 )"], [" ", "space  ( 1 234 )"], ["'", "apostrophe  ( 1'234 )"]];
  const exEl = (k) => (ex[k] = h("span.set-example.mono"));
  const warn = h("div.set-warn");
  const upd = () => {
    ex.int.textContent = formatNumber(1234567, 0, s);
    ex.dec.textContent = `${formatNumber(1234567.891, 2, s)}    ${formatNumber(-0.5, 2, s)}    ${formatNumber(12.3456, -1, s)}`;
    ex.date.textContent = formatDateText("2026-03-07", s.dateFmt);
    ex.ts.textContent = formatDateText("2026-03-07 09:05:01.250", s.tsFmt);
    const clash = s.decGroup && s.decThousandSep === s.decimalSep;      // only decimal numbers have both
    const it = el?.querySelector(".ds-int-thousand"), dt = el?.querySelector(".ds-thousand");
    if (it) it.disabled = !s.intGroup;
    if (dt) dt.disabled = !s.decGroup;
    warn.textContent = clash ? "The thousands separator and the decimal separator are the same character – numbers can not be read." : "";
  };
  const el = h("div.set-general.set-display",
    h("p.muted", "How the values are shown in the data grids (table data and query results). Only the display changes – editing, copying, sorting and filtering use the values themselves. A computed (ƒx) column keeps its own format."),
    h("h3", "Whole numbers"),
    h("label.set-row", chk("intGroup", ".ds-intgroup"), h("span", "Thousands separator")),
    h("label.set-row", h("span.set-lbl", "Thousands separator"), sel("intThousandSep", SEPS, ".ds-int-thousand")),
    h("div.set-row", h("span.set-lbl", "Example"), exEl("int")),
    h("h3", "Decimal numbers"),
    h("label.set-row", chk("decGroup", ".ds-decgroup"), h("span", "Thousands separator")),
    h("label.set-row", h("span.set-lbl", "Thousands separator"), sel("decThousandSep", SEPS, ".ds-thousand")),
    h("label.set-row", h("span.set-lbl", "Decimal separator"), sel("decimalSep", [[",", "comma  ( 0,5 )"], [".", "dot  ( 0.5 )"]], ".ds-decimal")),
    h("label.set-row", h("span.set-lbl", "Decimal places"),
      sel("decimals", [["scale", "as the column type says (else as needed)"], ...[0, 1, 2, 3, 4, 5, 6, 8].map((n) => [n, `always ${n}`])], ".ds-decimals")),
    h("div.set-row", h("span.set-lbl", "Example"), exEl("dec")),
    warn,
    h("h3", "Dates"),
    h("label.set-row", h("span.set-lbl", "Format"), ...pat("dateFmt", DATE_PRESETS, ".ds-date", "2026-03-07"), exEl("date")),
    h("h3", "Timestamps (date and time)"),
    h("label.set-row", h("span.set-lbl", "Format"), ...pat("tsFmt", TS_PRESETS, ".ds-ts", "2026-03-07 09:05:01.250"), exEl("ts")),
    h("p.muted.small", "Choose a common format from the list, or Custom… for your own: yyyy year, yy two digits · mm month, m without a leading zero · dd day, d without a leading zero · hh hour, h without a leading zero · nn minutes · ss seconds · fff milliseconds."));
  upd();
  return { el, save: () => {
    if (!s.dateFmt) s.dateFmt = DEFAULT_DISPLAY.dateFmt;
    if (!s.tsFmt) s.tsFmt = DEFAULT_DISPLAY.tsFmt;
    storage("display", s); window.dispatchEvent(new Event("dbw-display-changed"));
  } };
}

const PAGES = [
  ["general", "General", generalPanel],
  ["display", "Data display", displayPanel],
  ["format", "SQL formatting", formatPanel],
  ["languages", "Copy as / Paste from", languagePanel],
];

/** open the settings window, optionally on a page: "general" | "format" | "languages" */
export function openSettings(page = "general") {
  const panels = {};
  const nav = h("div.set-nav");
  const body = h("div.set-body");
  const show = (key) => {
    const def = PAGES.find((p) => p[0] === key) || PAGES[0];
    panels[def[0]] ||= def[2]();
    body.innerHTML = "";
    body.append(panels[def[0]].el);
    [...nav.children].forEach((b) => b.classList.toggle("sel", b.dataset.key === def[0]));
  };
  for (const [key, label] of PAGES) nav.append(h("div.set-nav-item", { "data-key": key, on: { click: () => show(key) } }, label));
  show(page);
  modal({
    title: "Settings", width: 1180, cls: "settings-dlg",
    body: h("div.set-wrap", nav, body),
    buttons: [{ label: "Cancel" }, { label: "Save", primary: true, click: () => {
      for (const p of Object.values(panels)) p.save();
      toast("Settings saved", "ok");
      App.settingsChanged?.();
    } }],
  });
}
