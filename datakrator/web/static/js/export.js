// Export dialog of the data grids – a wizard in four steps:
//   1 Format · 2 Rows & columns (all, loaded, a range or the selected cells; choice and order of the columns)
//   3 Options of the format · 4 Preview & export (file, clipboard or – for SQL – a new SQL editor).
// Every step can be opened directly; Export works from any step. The files are written by exportfmt.js.
import { h, modal, toast, download, storage, api, confirmDlg } from "./util.js";
import { getSettings } from "./settings.js";
import { fileDialog } from "./filedlg.js";
import { FORMATS, DEFAULTS, SQL_DIALECTS, NO_MULTI_ROW, textWriter, exportText, encodeParts, buildXlsx, sqlProblems, XLSX_MAX_ROWS, numText } from "./exportfmt.js";
import { display as fdisplay, isErr, fmtDate } from "./formula.js";
import { formatCell } from "./numfmt.js";
import { App } from "./shared.js";

const fmt = (n) => Number(n).toLocaleString("en-US");
const truthy = (v) => v === true || v === 1 || v === "1" || (typeof v === "string" && /^(true|t|y|yes)$/i.test(v));
const PREVIEW_ROWS = 12;
const CHUNK = 5000;
const MAX_CLIPBOARD = 20 * 1048576;
const STEPS = ["Format", "Rows & columns", "Options", "Preview & export"];

// file type icons of the formats (own generic designs: a page with a coloured label)
const FORMAT_LOOK = {
  sql: ["#2563eb", "SQL"], xlsx: ["#1e7a44", "XLSX"], csv: ["#0f766e", "CSV"], fixed: ["#64748b", "TXT"],
  xml: ["#c2410c", "XML"], json: ["#a16207", "JSON"], html: ["#be185d", "HTML"], md: ["#6d28d9", "MD"], zip: ["#475569", "ZIP"],
  fbk: ["#b45309", "FBK"],
};
export function formatIcon(id, size = 40) {
  const [color, label] = FORMAT_LOOK[id] || ["#64748b", "?"];
  const fs = label.length > 3 ? 7.2 : 8.4;
  const lines = id === "xlsx" || id === "csv"
    ? '<path d="M10 13h16M10 17h16M10 21h16M16 11v12M21 11v12" stroke="#c9d1dc" stroke-width="1.1"/>'
    : '<path d="M10 12h13M10 15.5h16M10 19h11M10 22.5h14" stroke="#c9d1dc" stroke-width="1.3" stroke-linecap="round"/>';
  return h("span.fmt-ico", {
    html: `<svg viewBox="0 0 36 40" width="${size * 0.9}" height="${size}" aria-hidden="true">` +
      '<path d="M5 2.5h18l8 8V36a1.5 1.5 0 01-1.5 1.5h-23A1.5 1.5 0 015 36V4A1.5 1.5 0 016.5 2.5z" fill="#fff" stroke="#c4ccd8" stroke-width="1.2"/>' +
      '<path d="M23 2.5v6.5a1.5 1.5 0 001.5 1.5H31" fill="#eef1f5" stroke="#c4ccd8" stroke-width="1.2"/>' + lines +
      `<rect x="1" y="25" width="26" height="11" rx="2.5" fill="${color}"/>` +
      `<text x="14" y="33" text-anchor="middle" font-family="system-ui, Segoe UI, sans-serif" font-size="${fs}" font-weight="700" fill="#fff">${label}</text></svg>`,
  });
}

/** kind of a grid column for the export */
function colKind(c) {
  if (!c.computed) return c.kind === "computed" ? "text" : (c.kind || "text");
  const f = c.computed.format;
  if (["num0", "num2", "pct", "eur"].includes(f)) return "number";
  if (f === "date") return "date";
  if (f === "text") return "text";
  return c.rkind || "text";
}

/** open the export dialog for a DataGrid; ds = display settings of the grid */
export function exportDialog(grid, ds, { selection = false, quick = false } = {}) {
  const info = { ...(grid.opts.exportInfo?.() || {}) };
  const title = info.title || grid.opts.title || "data";
  const srcDialect = info.dialect || "";
  const saved = storage("export") || {};
  let format = FORMATS.some((f) => f.id === saved.format) ? saved.format : "xlsx";
  let step = 0;
  const opts = {};
  for (const f of FORMATS) opts[f.id] = { ...DEFAULTS[f.id], ...(saved.opts?.[f.id] || {}) };
  Object.assign(opts.sql, {
    table: info.table || "", schema: info.schema || "",
    dialect: SQL_DIALECTS.some(([d]) => d === srcDialect) ? srcDialect : (opts.sql.dialect || "generic"),
  });
  opts.fixed.widths = {};

  // ---- rows
  const [r0, r1, c0, c1] = grid._selRange();
  const selCols = new Set(grid.visibleOrder.slice(c0, c1 + 1));
  const multiSel = grid.view.length && (r1 > r0 || c1 > c0);
  let scope = selection || multiSel ? "selection" : "all";
  let from = 1, to = Math.min(grid.view.length || 1, 100);

  // ---- columns: display order, hidden columns unchecked
  const pkNames = new Set(grid.cols.filter((c) => c.meta?.pk).map((c) => c.name));
  const colState = grid.order.map((ci) => ({
    ci, name: grid.cols[ci].name,
    on: scope === "selection" ? selCols.has(ci) : !grid.cols[ci].hidden,
    key: pkNames.has(grid.cols[ci].name),
  }));
  const dbComputed = (c) => !!grid.cols[c.ci].meta?.computed;
  // columns computed by the database can not be written with INSERT / UPDATE: left out while the format is SQL,
  // back again for the other formats (unless they were checked or unchecked by hand meanwhile)
  const autoOff = new Set();
  const sqlColumns = () => {
    if (format === "sql") {
      colState.forEach((c) => { if (dbComputed(c) && c.on) { c.on = false; autoOff.add(c); } });
    } else {
      autoOff.forEach((c) => { c.on = true; });
      autoOff.clear();
    }
  };
  sqlColumns();

  const el = {};
  const body = h("div.export-dlg-body");
  const progressEl = h("div.export-progress", { hidden: true });
  let busy = false;

  // ------------------------------------------------------------------ data access
  const live = (ri) => grid.rows[ri] && grid.rows[ri]._st !== "del";
  function rowIndices() {
    const v = grid.view;
    if (scope === "selection") return v.slice(r0, r1 + 1).filter(live);
    if (scope === "range") return v.slice(Math.max(0, from - 1), Math.max(0, to)).filter(live);
    return v.filter(live);
  }
  const chosen = () => colState.filter((c) => c.on);
  function exportCols(rows) {
    const d = format === "sql" ? opts.sql.dialect : srcDialect;
    return chosen().map(({ ci }) => {
      const c = grid.cols[ci];
      let kind = colKind(c);
      // dates of computed columns: a timestamp when any value has a time
      if (c.computed && kind === "date" && rows.some((r) => { const v = grid.rows[r][ci]; return v instanceof Date && fmtDate(v).length > 10; })) kind = "datetime";
      return {
        name: c.name, kind, ci, computed: !!c.computed,
        scale: c.computed ? (c.computed.format === "num0" ? 0 : c.computed.format === "num2" || c.computed.format === "eur" ? 2 : undefined) : c.scale,
        type: c.meta?.type, pk: !!c.meta?.pk, nullable: c.meta?.nullable, sameDialect: !!c.meta?.type && d === srcDialect,
      };
    });
  }
  function valueGetter(cols, values) {
    if (values === "display") {
      return (row) => cols.map((c) => {
        const v = row[c.ci];
        if (v === null || v === undefined) return null;
        const gc = grid.cols[c.ci];
        if (gc.computed) return isErr(v) ? v.code : fdisplay(v, gc.computed.format);
        if (typeof v === "boolean") return v ? "true" : "false";
        return ["number", "date", "datetime"].includes(gc.kind) ? formatCell(v, gc.kind, gc.scale, ds) : String(v);
      });
    }
    return (row) => cols.map((c) => {
      const v = row[c.ci];
      if (v === null || v === undefined || isErr(v)) return null;
      if (v instanceof Date) return fmtDate(v);
      if (c.kind === "bool" && typeof v !== "boolean") return truthy(v);
      return v;
    });
  }
  /** rows as a lazy list (arrays have the same .length / .at) */
  const lazy = (idx, get) => ({ length: idx.length, at: (j) => get(grid.rows[idx[j]]) });

  // ------------------------------------------------------------------ helpers for the option controls
  // where "⇩ Export" puts the file: a download of the browser, or a file on disk (a folder of the computer of the server)
  const dest = { mode: "download", folder: "", stamp: false, append: false, compress: "", recent: [], ...(saved.dest || {}) };
  const canAppend = () => format === "csv";
  const appending = () => canAppend() && !!dest.append;
  /** .zip / .gz of the file on disk (not when rows are appended to a file that is there) */
  const compressing = () => (dest.mode === "disk" && !appending() ? dest.compress || "" : "");
  const stamped = () => dest.mode === "disk" && dest.stamp && !(canAppend() && dest.append);
  /** the last folders exported to (5): offered in the card File */
  // how many: File ▸ Settings ▸ General ▸ Export (default 5, 0 = none)
  const maxRecent = () => { const n = Number(getSettings().exportRecentFolders); return Number.isFinite(n) ? Math.max(0, Math.min(20, n)) : 5; };
  const rememberFolder = (f) => { if (!f) return; dest.recent = [f, ...(dest.recent || []).filter((x) => x !== f)].slice(0, maxRecent()); save(); };
  dest.recent = (dest.recent || []).slice(0, maxRecent());        // (fewer set meanwhile)
  const save = () => {
    const keep = {};
    for (const f of FORMATS) {
      const { table, schema, keys, widths, ...rest } = opts[f.id];
      keep[f.id] = rest;
    }
    storage("export", { format, opts: keep, dest });
  };
  const changed = () => { save(); renderOptions(); renderCols(); refresh(); };
  const o = () => opts[format];
  const field = (label, ctl, hint) => h("label.field", h("span", label), ctl, hint ? h("small.muted", hint) : null);
  const sel = (label, key, choices, hint) => field(label, h("select.input.sm", {
    on: { change: (e) => { o()[key] = e.target.value; changed(); } },
  }, choices.map(([v, t]) => h("option", { value: v, selected: String(o()[key]) === String(v) }, t))), hint);
  const txt = (label, key, ph = "", hint) => field(label, h("input.input.sm", {
    value: o()[key] ?? "", placeholder: ph, autocomplete: "off",
    on: { input: (e) => { o()[key] = e.target.value; save(); refresh(); } },
  }), hint);
  const num = (label, key, min, max, hint) => field(label, h("input.input.sm", {
    type: "number", min, max, value: o()[key],
    on: { input: (e) => { o()[key] = Math.max(min, Math.min(max, +e.target.value || 0)); save(); refresh(); } },
  }), hint);
  const chk = (label, key) => h("label.chk", h("input", {
    type: "checkbox", checked: !!o()[key], on: { change: (e) => { o()[key] = e.target.checked; changed(); } },
  }), label);
  const valuesSel = () => sel("Values", "values", [["raw", "Raw (ISO dates, plain numbers)"], ["display", "As shown in the grid (Data display settings)"]]);
  const encSel = () => sel("Encoding", "enc", [["utf8bom", "UTF-8 with BOM (Excel)"], ["utf8", "UTF-8"], ["cp1250", "Windows-1250"]]);
  const eolSel = () => sel("Line ends", "eol", [["crlf", "Windows (CR LF)"], ["lf", "Unix (LF)"]]);
  const decSel = () => (o().values === "display" ? null : sel("Decimal separator", "dec", [[",", "comma  1234,5"], [".", "point  1234.5"]]));
  const card = (title, ...kids) => h("section.ex-card", title ? h("div.export-h", title) : null, ...kids);

  // ------------------------------------------------------------------ step 1: format
  el.formats = h("div.ex-formats");
  function renderFormats() {
    el.formats.replaceChildren(...FORMATS.map((f) => h("button.ex-fmt" + (f.id === format ? ".on" : ""), {
      type: "button", "data-f": f.id, title: f.hint,
      on: {
        click: () => { format = f.id; sqlColumns(); save(); renderFormats(); el.fileName.value = fileName(); renderOptions(); renderCols(); refresh(); },
        dblclick: () => go(1),
      },
    }, formatIcon(f.id, 56), h("span.ex-fmt-t", h("b", f.label), h("small", f.hint)))));
  }

  // ------------------------------------------------------------------ step 2: rows & columns
  const radio = (value, label, extra = null) => h("label.chk.export-scope", h("input", {
    type: "radio", name: "export-scope", checked: scope === value, value,
    on: { change: () => { scope = value; if (value === "selection") colState.forEach((c) => { c.on = selCols.has(c.ci); }); renderCols(); updateScope(); refresh(); } },
  }), label, extra);
  el.from = h("input.input.xs.num", { type: "number", min: 1, value: from, on: { input: (e) => { from = Math.max(1, +e.target.value || 1); updateScope(); refresh(); } } });
  el.to = h("input.input.xs.num", { type: "number", min: 1, value: to, on: { input: (e) => { to = Math.max(1, +e.target.value || 1); updateScope(); refresh(); } } });
  el.scopeInfo = h("div.muted.export-scope-info");
  const selRows = r1 - r0 + 1, selColsN = c1 - c0 + 1;
  el.scope = card("Rows",
    radio("all", grid.more ? "All rows" : `All rows (${fmt(grid.view.length)})`),
    grid.more ? radio("loaded", `Loaded rows only (${fmt(grid.view.length)})`) : null,
    radio("range", "Rows from ", h("span.export-range", el.from, " to ", el.to)),
    radio("selection", `Selected cells (${fmt(selRows)} ${selRows === 1 ? "row" : "rows"} × ${selColsN} ${selColsN === 1 ? "column" : "columns"})`),
    el.scopeInfo);
  function updateScope() {
    const parts = [];
    if (scope === "all" && grid.more) parts.push(`${fmt(grid.view.length)} rows are loaded – the rest are fetched from the server first.`);
    if (scope === "range" && grid.more && to > grid.view.length) parts.push(`Rows up to ${fmt(to)} are fetched from the server first.`);
    if (grid.filters?.size || grid.search) parts.push("Filters and search of the grid apply.");
    if (grid.rows.some((r) => r._st)) parts.push("Unsaved changes are included; rows marked for deletion are left out.");
    el.scopeInfo.textContent = parts.join(" ");
  }
  el.cols = h("div.export-cols");
  el.colsHead = h("div.export-cols-head");
  el.colsNote = h("div.ex-cols-note.muted");
  function renderCols() {
    const showKey = format === "sql" && (opts.sql.stmt === "update" || opts.sql.stmt === "upsert");
    const showW = format === "fixed";
    el.colsHead.replaceChildren(
      h("div.export-h", `Columns – ${chosen().length} of ${colState.length}`),
      h("span.spacer"),
      h("button.btn.xs", { on: { click: () => { colState.forEach((c) => { c.on = true; }); autoOff.clear(); renderCols(); refresh(); } } }, "All"),
      h("button.btn.xs", { on: { click: () => { colState.forEach((c) => { c.on = false; }); autoOff.clear(); renderCols(); refresh(); } } }, "None"),
      h("button.btn.xs", { title: "The columns that are visible in the grid", on: { click: () => { colState.forEach((c) => { c.on = !grid.cols[c.ci].hidden; }); autoOff.clear(); renderCols(); refresh(); } } }, "Visible"));
    const cls = ".export-col" + (showKey ? ".k" : "") + (showW ? ".w" : "");
    el.cols.replaceChildren(
      h(cls + ".head", h("span"), h("span", "Column"), h("span", "Type"), h("span", "Default"),
        showKey ? h("span.c", { title: "Key columns identify the rows (WHERE / ON CONFLICT / MATCHING)" }, "Key") : null,
        showW ? h("span", "Width") : null, h("span")),
      ...colState.map((c, i) => {
        const gc = grid.cols[c.ci];
        const m = gc.meta || {};
        const badges = [
          m.pk ? h("span.ex-badge.pk", { title: "Primary key" }, "PK") : null,
          gc.computed ? h("span.ex-badge.fx", { title: `Computed column of the grid: ${gc.computed.formula}` }, "ƒx") : null,
          m.computed ? h("span.ex-badge.gen", { title: `Computed by the database: ${m.computed}` }, "computed") : null,
          m.autoinc ? h("span.ex-badge.ai", { title: "Value generated by the database (identity / autoincrement)" }, "auto") : null,
        ].filter(Boolean);
        const dflt = m.default === null || m.default === undefined || m.default === "" ? "" : String(m.default);
        return h(cls + (c.on ? "" : ".off"),
          h("input", { type: "checkbox", checked: c.on, title: "Export this column", on: { change: (e) => { c.on = e.target.checked; autoOff.delete(c); renderCols(); refresh(); } } }),
          h("span.name", { title: c.name }, h("span.nm", c.name), ...badges, gc.hidden ? h("small.muted", " hidden") : null),
          h("span.type.muted", { title: gc.computed ? gc.computed.formula : (m.type || gc.kind) }, gc.computed ? `formula · ${colKind(gc)}` : (m.type || gc.kind)),
          h("span.dflt", { title: dflt ? `DEFAULT ${dflt}` : "no default value" }, dflt ? h("code", dflt) : h("span.faint", "—")),
          showKey ? h("span.c", h("input", { type: "checkbox", checked: c.key, title: "Key column", on: { change: (e) => { c.key = e.target.checked; refresh(); } } })) : null,
          showW ? h("input.input.xs.num", { type: "number", min: 0, placeholder: "auto", value: opts.fixed.widths[c.name] || "",
            on: { input: (e) => { const v = +e.target.value; if (v > 0) opts.fixed.widths[c.name] = v; else delete opts.fixed.widths[c.name]; refresh(); } } }) : null,
          h("span.updown",
            h("button.ibtn", { title: "Move up", disabled: i === 0, on: { click: () => { colState.splice(i - 1, 0, colState.splice(i, 1)[0]); renderCols(); refresh(); } } }, "▲"),
            h("button.ibtn", { title: "Move down", disabled: i === colState.length - 1, on: { click: () => { colState.splice(i + 1, 0, colState.splice(i, 1)[0]); renderCols(); refresh(); } } }, "▼")));
      }));
    const gen = colState.filter(dbComputed);
    el.colsNote.textContent = format === "sql" && gen.some((c) => !c.on)
      ? "Columns computed by the database are left out of the SQL script – they can not be written with INSERT or UPDATE." : "";
  }

  // ------------------------------------------------------------------ step 3: options
  el.options = h("div.ex-options");
  el.fileName = h("input.input.sm", { value: "", autocomplete: "off", on: { input: () => { clearTimeout(tDisk); tDisk = setTimeout(checkDisk, 400); } } });
  const fileName = () => `${title.replace(/[^\w\-.čšžćđČŠŽĆĐ]+/g, "_")}.${FORMATS.find((f) => f.id === format).ext}`;
  el.fileName.value = fileName();
  // ---- the workbook to add a sheet to, open in another program: said before the export
  const bookLockHost = h("div.ex-lockhost");
  let tLock = 0, tLockAgain = 0;
  async function checkBookLock(path) {
    if (!path || !/\.xls[xm]$/i.test(path)) { bookLockHost.replaceChildren(); return; }
    let busy = [];
    try { busy = (await api("fs/locks", { path })).busy || []; } catch { busy = []; }
    if ((opts.xlsx.book || "") !== path) return;
    const was = bookLockHost.querySelector(".ex-lockwarn");
    bookLockHost.replaceChildren();
    if (!busy.length) { if (was && was.dataset.path === path) toast(`${was.dataset.file} is closed – the sheet can be added now`, "ok", 5000); return; }
    const [f0, prog] = busy[0];
    // looked at again every 3 s while it is shown: the bar goes away by itself once the workbook is closed there
    clearTimeout(tLockAgain);
    tLockAgain = setTimeout(() => { if (bookLockHost.isConnected && bookLockHost.firstChild) checkBookLock(opts.xlsx.book); }, 3000);
    bookLockHost.append(h("div.lock-bar.ex-lockwarn", { "data-file": f0, "data-path": path }, h("span", `⚠ ${f0} is open in ${prog} – close it there first: when it saves, the new sheet would be lost.`),
      h("button.btn.sm", { type: "button", on: { click: () => checkBookLock(opts.xlsx.book) } }, "Check again")));
  }

  // ---- the file: its name and where it goes
  const diskHost = h("div.ex-diskhost");
  let tDisk = 0, tDiskAgain = 0;
  const addSheet = () => format === "xlsx" && opts.xlsx.target === "add";
  const fullName = () => {
    let name = el.fileName.value.trim() || fileName();
    const ext = "." + FORMATS.find((f) => f.id === format).ext;
    if (!/\.[\w]+$/.test(name)) name += ext;
    if (stamped()) {     // name_2026-12-26_1725.csv: earlier files stay
      const d = new Date(), p2 = (n) => String(n).padStart(2, "0");
      const stamp = `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}_${p2(d.getHours())}${p2(d.getMinutes())}`;
      name = name.replace(/(\.[\w]+)$/, `_${stamp}$1`);
    }
    return name;
  };
  const diskPath = () => (dest.folder ? `${dest.folder.replace(/[\\/]+$/, "")}/${fullName()}${compressing() ? "." + compressing() : ""}` : "");
  /** the file on disk: open in another program (a bar – it goes away by itself once it is closed there), or there already */
  async function checkDisk() {
    const path = diskPath();
    if (dest.mode !== "disk" || addSheet() || !path) { diskHost.replaceChildren(); return; }
    let r = null;
    try { r = await api("fs/locks", { path, head: appending() }); } catch { r = null; }
    if (diskPath() !== path || dest.mode !== "disk") return;
    const was = diskHost.querySelector(".ex-disklock");
    diskHost.replaceChildren();
    const busy = r?.busy || [];
    clearTimeout(tDiskAgain);
    if (busy.length) {
      const [f0, prog] = busy[0];
      diskHost.append(h("div.lock-bar.ex-disklock", { "data-path": path }, h("span", `⚠ ${f0} is open in ${prog} – close it there first: the file can not be written while it is open (or that program would save over it).`),
        h("button.btn.sm", { type: "button", on: { click: checkDisk } }, "Check again")));
      tDiskAgain = setTimeout(() => { if (diskHost.isConnected && diskHost.querySelector(".ex-disklock")) checkDisk(); }, 3000);
      return;
    }
    if (was && was.dataset.path === path) toast(`${fullName()} is closed – it can be saved now`, "ok", 5000);
    if (r && !r.folder) diskHost.append(h("small.ex-diskinfo.warn", "⚠ This folder does not exist."));
    else if (r?.exists) diskHost.append(h("small.ex-diskinfo", appending() ? "The file is there – the rows are added at its end." : "The file is there already – you are asked before it is replaced."),
      appending() && r.head ? h("small.ex-diskinfo.ex-filecols", `Its columns: ${r.head}`) : null);
  }
  function fileCard() {
    const setMode = (m) => { dest.mode = m; save(); renderOptions(); refresh(); };
    const folderInp = h("input.input.sm.mono.ex-folder", { value: dest.folder, placeholder: "/path/to/folder", autocomplete: "off",
      on: { input: (e) => { dest.folder = e.target.value.trim(); save(); refresh(); clearTimeout(tDisk); tDisk = setTimeout(checkDisk, 400); } } });
    const browse = h("button.btn.sm", { type: "button", on: { click: async () => {
      const p = await fileDialog({ mode: "folder", title: "The folder to save the file to", recent: false, recentFolders: dest.recent, path: dest.folder || dest.recent?.[0] || "" });
      const v = p && typeof p === "object" ? p.path : p;
      if (v && v !== "upload") { dest.folder = v; folderInp.value = v; save(); refresh(); checkDisk(); }
    } } }, "Browse…");
    if (addSheet()) return card("File name", el.fileName);
    checkDisk();
    return card("File",
      field("File name", el.fileName),
      field("Save to", h("select.input.sm.ex-dest", { on: { change: (e) => setMode(e.target.value) } },
        ...[["download", document.querySelector('meta[name="dbw-shell"]')?.content === "pywebview" ? "Save as… (the Save dialog)" : "A download (the browser saves it)"], ["disk", "A file on disk (a folder you choose)"]].map(([v, t]) => h("option", { value: v, selected: dest.mode === v }, t))),
        dest.mode === "disk" ? h("small.muted", "Saved directly where you say – also the web version; a file open in another program is said before.") : null),
      dest.mode === "disk" ? field("Folder", h("div.ex-bookrow", folderInp, browse),
        (dest.recent || []).length ? h("div.ex-recent", h("span.muted", "Recent:"), ...dest.recent.map((f) => h("button.chip.ex-recentf", { type: "button", title: f,
          on: { click: () => { dest.folder = f; folderInp.value = f; save(); refresh(); checkDisk(); } } }, f.replace(/^.*[\\/](?=[^\\/]+$)/, "…/")))) : null) : null,
      dest.mode === "disk" && canAppend() ? field("If the file is there", h("select.input.sm.ex-append", { on: { change: (e) => { dest.append = e.target.value === "append"; save(); renderOptions(); refresh(); } } },
        h("option", { value: "replace", selected: !dest.append }, "Replace it (you are asked first)"),
        h("option", { value: "append", selected: !!dest.append }, "Append the rows at the end (without the column names)"))) : null,
      dest.mode === "disk" && !appending() ? field("Compress", h("select.input.sm.ex-compress", { on: { change: (e) => { dest.compress = e.target.value; save(); renderOptions(); refresh(); } } },
        ...[["", "No"], ["zip", "ZIP archive (.zip)"], ["gz", "gzip (.gz)"]].map(([v, t]) => h("option", { value: v, selected: (dest.compress || "") === v }, t))),
        compressing() ? h("small.muted", `saved as ${fullName()}.${compressing()} – smaller for large exports`) : null) : null,
      dest.mode === "disk" && !(canAppend() && dest.append) ? h("label.chk.ex-stamp", h("input", { type: "checkbox", checked: !!dest.stamp,
        on: { change: (e) => { dest.stamp = e.target.checked; save(); refresh(); checkDisk(); renderOptions(); } } }), " Add the date and time to the name (earlier files stay)") : null,
      dest.mode === "disk" && dest.stamp && !(canAppend() && dest.append) ? h("small.muted.ex-stampname", `e.g. ${fullName()}${compressing() ? "." + compressing() : ""}`) : null,
      dest.mode === "disk" ? diskHost : null);
  }

  function renderOptions() {
    const f = format, x = o();
    const rows = [];
    if (f === "sql") {
      rows.push(card("Statements",
        sel("Statements", "stmt", [["insert", "INSERT"], ["update", "UPDATE … WHERE key"], ["upsert", "INSERT OR UPDATE (upsert)"]],
          x.stmt === "upsert" ? { sqlite: "INSERT … ON CONFLICT DO UPDATE", postgres: "INSERT … ON CONFLICT DO UPDATE", mysql: "INSERT … ON DUPLICATE KEY UPDATE", firebird: "UPDATE OR INSERT … MATCHING" }[x.dialect] || "MERGE INTO … USING"
            : x.stmt === "update" ? "The key columns are marked in step 2 (Rows & columns)." : ""),
        sel("SQL dialect", "dialect", SQL_DIALECTS),
        h("div.export-row2", txt("Schema", "schema", "(none)"), txt("Table", "table", "target table"))),
      card("Script",
        sel("Quote names", "quote", [["auto", "When needed"], ["always", "Always"], ["never", "Only for unusual characters"]]),
        x.stmt === "insert" && !NO_MULTI_ROW.has(x.dialect) ? num("Rows per INSERT", "batch", 1, 1000, "more than 1 = INSERT … VALUES (…), (…), …") : null,
        num("COMMIT after every … rows", "commit", 0, 1000000, "0 = no COMMIT in the script"),
        x.stmt === "insert" ? chk("CREATE TABLE before the data", "create") : null));
    } else if (f === "xlsx") {
      // the workbook open in Excel / LibreOffice: said before the export (that program would save over the new sheet)
      const bookLockBar = (path) => { checkBookLock(path); return bookLockHost; };
      const bookInp = h("input.input.sm.mono.ex-book", { value: x.book || "", placeholder: "/path/to/workbook.xlsx", autocomplete: "off",
        on: { input: (e) => { x.book = e.target.value.trim(); save(); refresh(); clearTimeout(tLock); tLock = setTimeout(() => checkBookLock(x.book), 400); } } });
      const browse = h("button.btn.sm", { type: "button", on: { click: async () => {
        const p = await fileDialog({ mode: "open", title: "The workbook to add the sheet to", ext: [".xlsx", ".xlsm"], recent: false });
        const v = p && typeof p === "object" ? p.path : p;
        if (v && v !== "upload") { x.book = v; bookInp.value = v; save(); refresh(); checkBookLock(v); }
      } } }, "Browse…");
      rows.push(card("Where",
        sel("Export to", "target", [["file", "A new workbook (a file to download)"], ["add", "A new sheet in an existing workbook"]],
          x.target === "add" ? "The workbook gets one more sheet; its other sheets stay as they are (a copy .bak is made first)." : ""),
        x.target === "add" ? field("Workbook (.xlsx, .xlsm)", h("div.ex-bookrow", bookInp, browse)) : null,
        x.target === "add" ? bookLockBar(x.book) : null,
        x.target === "add" ? chk("A sheet of the same name: replace it (else the new sheet gets a number)", "replace") : null));
      rows.push(card("Workbook", txt("Sheet name", "sheet", title), chk("Column names in the first row", "header"),
        x.header ? chk("Freeze the first row", "freeze") : null, x.header ? chk("AutoFilter", "filter") : null,
        h("small.muted", "Numbers and dates are written as real Excel values; date formats follow the Data display settings.")));
    } else if (f === "csv") {
      rows.push(card("Layout",
        h("div.export-row2",
          sel("Delimiter", "delim", [[";", "Semicolon ;"], [",", "Comma ,"], ["tab", "Tab"], ["|", "Pipe |"], ["custom", "Other…"]]),
          x.delim === "custom" ? txt("Delimiter character(s)", "delimCustom", ";") : sel("Text qualifier", "quote", [['"', 'Double quote "'], ["'", "Single quote '"], ["", "None"]])),
        x.delim === "custom" ? sel("Text qualifier", "quote", [['"', 'Double quote "'], ["'", "Single quote '"], ["", "None"]]) : null,
        chk("Column names in the first row", "header"),
        x.quote ? chk("Put every text value in quotes", "quoteAll") : null),
      card("Values", valuesSel(), h("div.export-row2", decSel(), txt("NULL as", "nullText", "(empty)"))),
      card("File", h("div.export-row2", encSel(), eolSel())));
    } else if (f === "fixed") {
      rows.push(card("Layout",
        sel("Between columns", "sep", [[" ", "Space"], ["  ", "Two spaces"], [" | ", "Vertical bar  |"], ["", "Nothing"]]),
        chk("Column names in the first row", "header"), x.header ? chk("Line of dashes under the names", "underline") : null,
        h("small.muted", "Widths: the longest value of each column, or set them in step 2. Longer values are cut off; numbers are right-aligned.")),
      card("Values", valuesSel(), h("div.export-row2", decSel(), txt("NULL as", "nullText", "(empty)"))),
      card("File", h("div.export-row2", encSel(), eolSel())));
    } else if (f === "xml") {
      rows.push(card("Structure",
        h("div.export-row2", txt("Root element", "root", info.table || "data"), txt("Row element", "row", "row")),
        sel("Columns as", "mode", [["elements", "Elements  <name>value</name>"], ["attributes", "Attributes  name=\"value\""]]),
        x.mode !== "attributes" ? sel("NULL values", "nulls", [["omit", "Left out"], ["empty", "Empty element <name/>"], ["nil", "xsi:nil=\"true\""]]) : null,
        chk("Indented (one element per line)", "indent")),
      card("Values", valuesSel()));
    } else if (f === "json") {
      rows.push(card("Structure", sel("Structure", "shape", [["objects", "Array of objects  [{\"col\": value}, …]"], ["arrays", "Columns + rows  {columns, rows: [[…]]}"], ["lines", "JSON Lines (one object per line)"]]),
        o().shape !== "lines" ? chk("Indented (readable)", "pretty") : null,
        h("small.muted", "Dates as ISO text (2024-03-07, 2024-03-07T09:05:00), NULL as null.")));
    } else if (f === "html") {
      rows.push(card("Page", txt("Title", "title", title), valuesSel()));
    } else if (f === "md") {
      rows.push(card("Values", valuesSel()));
    }
    el.options.replaceChildren(fileCard(), ...rows);
  }

  // ------------------------------------------------------------------ step 4: preview
  el.preview = h("pre.export-preview");
  el.summary = h("div.ex-summary");
  el.problem = h("div.export-problem", { hidden: true });
  let tPrev = 0;
  function refresh() { clearTimeout(tPrev); tPrev = setTimeout(update, 100); validate(); }
  const currentKeys = () => colState.filter((c) => c.key).map((c) => c.name);
  function problem() {
    if (!chosen().length) return ["Choose at least one column.", 1];
    if (format === "sql") { const p = sqlProblems(chosen(), { ...opts.sql, keys: currentKeys() }); if (p) return [p, /key/i.test(p) ? 1 : 2]; }
    if (format === "csv" && opts.csv.delim === "custom" && !opts.csv.delimCustom) return ["Enter the delimiter.", 2];
    if (format === "xlsx" && opts.xlsx.target === "add" && !/\.xls[xm]$/i.test(opts.xlsx.book || "")) return ["Choose the workbook (.xlsx / .xlsm) to add the sheet to.", 2];
    if (dest.mode === "disk" && !addSheet() && !dest.folder) return ["Choose the folder to save the file to (or Save to: a download).", 2];
    return null;
  }
  function validate() {
    const p = problem();
    el.problem.hidden = !p;
    el.problem.replaceChildren(...(p ? [h("span", "⚠ ", p[0]), p[1] !== step ? h("button.btn.xs", { on: { click: () => go(p[1]) } }, `Go to step ${p[1] + 1}`) : null] : []));
    for (const b of [el.exportBtn, el.copyBtn, el.sqlBtn]) if (b) b.disabled = !!p || busy;
    el.stepper?.querySelectorAll(".ex-step").forEach((s, i) => s.classList.toggle("bad", !!p && p[1] === i));
    return p;
  }
  function update() {
    const idx = rowIndices();
    const total = scope === "all" && grid.more ? `${fmt(idx.length)}+` : fmt(idx.length);
    el.stepper.querySelector('[data-i="1"] small').textContent = `${total} rows · ${chosen().length} columns`;
    el.stepper.querySelector('[data-i="0"] small').textContent = FORMATS.find((f) => f.id === format).label;
    if (step !== 3) return;
    const sample = idx.slice(0, PREVIEW_ROWS);
    const cols = exportCols(sample);
    el.summary.replaceChildren(formatIcon(format, 34), h("div",
      h("b", el.fileName.value || fileName()),
      h("div.muted", `${FORMATS.find((f) => f.id === format).label} · ${total} rows · ${cols.length} columns · preview of the first ${Math.min(PREVIEW_ROWS, idx.length)} rows`)));
    if (validate()) { el.preview.textContent = ""; return; }
    if (format === "xlsx") {
      const get = valueGetter(cols, "raw");
      el.preview.replaceChildren(h("table.export-xlsx-prev",
        opts.xlsx.header ? h("tr", cols.map((c) => h("th", c.name))) : null,
        sample.map((ri) => h("tr", get(grid.rows[ri]).map((v, i) => h("td" + (cols[i].kind === "number" ? ".n" : ""), v === null ? "" : typeof v === "boolean" ? (v ? "TRUE" : "FALSE") : typeof v === "number" ? numText(v) : String(v)))))));
      return;
    }
    const x = format === "sql" ? { ...opts.sql, keys: currentKeys() } : opts[format];
    const get = valueGetter(cols, x.values || "raw");
    const rows = sample.map((ri) => get(grid.rows[ri]));
    let text = exportText(format, cols, rows, x, { title, table: info.table, rows: total, when: new Date().toISOString().slice(0, 19).replace("T", " ") });
    if (text.length > 12000) text = text.slice(0, 12000) + "\n…";
    el.preview.textContent = text;
  }

  // ------------------------------------------------------------------ export
  async function ensureRows() {
    if (scope === "all" && grid.more) {
      progress(`Fetching the remaining rows from the server… (${fmt(grid.view.length)} loaded)`);
      await grid.loadMore(null);
    } else if (scope === "range" && grid.more && to > grid.view.length) {
      while (grid.more && grid.view.length < to && body.isConnected) {
        progress(`Fetching rows from the server… (${fmt(grid.view.length)} loaded)`);
        await grid.loadMore(Math.min(20000, Math.max(5000, to - grid.view.length)));
      }
    }
  }
  function progress(t) { progressEl.hidden = !t; progressEl.textContent = t || ""; }

  /** the output: {blob, text} – text only for text formats */
  async function build(asText) {
    await ensureRows();
    const idx = rowIndices();
    const cols = exportCols(idx);
    const x = format === "sql" ? { ...opts.sql, keys: currentKeys() } : opts[format];
    const when = new Date().toISOString().slice(0, 19).replace("T", " ");
    if (format === "xlsx") {
      if (idx.length + 1 > XLSX_MAX_ROWS) throw new Error(`Excel allows at most ${fmt(XLSX_MAX_ROWS)} rows in a sheet – export a smaller range or use CSV.`);
      const get = valueGetter(cols, "raw");
      const blob = await buildXlsx(cols, lazy(idx, get), { ...x, sheet: x.sheet || title }, ds,
        (done, all) => progress(`Writing the Excel workbook… ${fmt(done)} / ${fmt(all)} rows`));
      return { blob, rows: idx.length };
    }
    const get = valueGetter(cols, x.values || "raw");
    const all = lazy(idx, get);
    const w = textWriter(format, cols, x, { title, table: info.table, rows: idx.length, when }, all);
    const parts = [w.head(all)];
    for (let k = 0; k < idx.length; k += CHUNK) {
      const p = [];
      for (let j = k; j < Math.min(idx.length, k + CHUNK); j++) p.push(w.row(all.at(j)));
      parts.push(p.join(""));
      if (idx.length > CHUNK) { progress(`Writing… ${fmt(Math.min(idx.length, k + CHUNK))} / ${fmt(idx.length)} rows`); await new Promise((r) => setTimeout(r, 0)); }
    }
    parts.push(w.foot());
    if (asText) return { text: parts.join(""), rows: idx.length };
    const mime = { sql: "application/sql", csv: "text/csv", fixed: "text/plain", xml: "application/xml", json: "application/json", html: "text/html", md: "text/markdown" }[format];
    const enc = format === "csv" || format === "fixed" ? x.enc : "utf8";
    return { blob: encodeParts(parts, enc, mime), rows: idx.length };
  }

  async function run(what) {
    if (busy) return false;
    const p = validate();
    if (p) { go(p[1]); return false; }
    busy = true;
    validate();
    try {
      const r = await build(what !== "file");
      if (what === "file" && format === "xlsx" && opts.xlsx.target === "add") {
        progress("Adding the sheet to the workbook…");
        const b64 = await new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(",")[1]); fr.onerror = rej; fr.readAsDataURL(r.blob); });
        const res = await api("export/add_sheet", { path: opts.xlsx.book, sheet: opts.xlsx.sheet || title, data: b64, replace: !!opts.xlsx.replace });
        progress("");
        toast(`Exported ${fmt(r.rows)} rows to the sheet ${res.sheet} of ${res.path}${res.replaced ? " (the sheet was replaced)" : ""}`, "ok");
      } else if (what === "file" && dest.mode === "disk") {
        progress("Saving the file…");
        const path = diskPath();                   // (with the date and time: fixed now)
        const b64 = (blob) => new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(",")[1]); fr.onerror = rej; fr.readAsDataURL(blob); });
        const append = canAppend() && dest.append;
        let blob = r.blob;
        if (append) {
          const st = await api("fs/locks", { path, head: true }).catch(() => null);
          if (st?.exists) {
            // the columns of the export against the first line of the file: said before anything is written
            let withHead = r.blob;
            if (!opts.csv.header) { opts.csv.header = true; try { withHead = (await build(false)).blob; } finally { opts.csv.header = false; } }
            let dec;
            try { dec = new TextDecoder(opts.csv.enc === "cp1250" ? "windows-1250" : "utf-8"); } catch { dec = new TextDecoder(); }
            const first = dec.decode(await withHead.slice(0, 65536).arrayBuffer()).replace(/^\ufeff/, "").split(/\r?\n/)[0];
            if (st.head != null && first.trim() !== st.head.trim()) {
              progress("");
              const ok2 = await confirmDlg("The columns are not the same",
                `The file has:  ${st.head}\nThe export has:  ${first}\n\nThe rows would not fit the columns of the file. Append them anyway?`, "Append anyway", true);
              if (!ok2) return false;
              progress("Saving the file…");
            }
            if (opts.csv.header) { opts.csv.header = false; try { blob = (await build(false)).blob; } finally { opts.csv.header = true; } }   // (without the column names)
          }
        }
        let res = await api("export/save_file", { path, data: await b64(blob), append, compress: compressing() });
        if (res.exists && stamped()) {             // (with the date and time earlier files stay: the same minute → + seconds, then -2, -3 …)
          const sec = String(new Date().getSeconds()).padStart(2, "0");
          const data = await b64(blob);
          for (let k = 1; res.exists && k <= 20; k++) {
            res = await api("export/save_file", { path: path.replace(/_(\d{4})((?:\.[\w]+)+)$/, `_$1${sec}${k > 1 ? `-${k}` : ""}$2`), data, compress: compressing() });
          }
        }
        if (res.exists) {
          progress("");
          if (!await confirmDlg("Replace the file?", `${res.path} is there already. Replace it with the export?`, "Replace", true)) return false;
          res = await api("export/save_file", { path, data: await b64(blob), overwrite: true, compress: compressing() });
        }
        progress("");
        rememberFolder(dest.folder);
        const open = (what2) => api("os/open", { path: res.path, what: what2 }).catch((e) => toast(e.message, "error"));
        toast(`${res.appended ? "Appended" : "Exported"} ${fmt(r.rows)} rows ${res.appended ? "at the end of" : "to"} ${res.path}`, "ok", 10000,
          [{ label: "📂 Open the folder", click: () => open("folder") }, { label: "↗ Open the file", click: () => open("file") }]);
        checkDisk();
      } else if (what === "file") {
        const name = fullName();
        download(name, r.blob);
        toast(`Exported ${fmt(r.rows)} rows to ${name}`, "ok");
      } else if (what === "copy") {
        if (r.text.length > MAX_CLIPBOARD) throw new Error("Too much data for the clipboard – save it to a file.");
        await navigator.clipboard.writeText(r.text);
        toast(`Copied ${fmt(r.rows)} rows (${FORMATS.find((f) => f.id === format).label})`, "ok");
      } else if (what === "sql") {
        if (r.text.length > MAX_CLIPBOARD) throw new Error("The script is too large for the SQL editor – save it to a file.");
        App.openQuery(info.conn, r.text);
      }
      return true;
    } catch (e) {
      toast(e.message || String(e), "error");
      return false;
    } finally {
      busy = false;
      progress("");
      validate();
    }
  }

  // ------------------------------------------------------------------ steps
  el.stepper = h("div.ex-stepper", STEPS.map((s, i) => h("button.ex-step", { type: "button", "data-i": i, on: { click: () => go(i) } },
    h("span.ex-num", String(i + 1)), h("span.ex-st", h("b", s), h("small", "")))));
  el.pages = [
    h("div.ex-page", h("div.ex-lead", "Choose the format of the export."), el.formats),
    h("div.ex-page.ex-two", h("div", el.scope), h("section.ex-card.ex-colcard", el.colsHead, el.cols, el.colsNote)),
    h("div.ex-page", el.options),
    h("div.ex-page.ex-prev", el.summary, el.preview),
  ];
  function go(i) {
    step = Math.max(0, Math.min(STEPS.length - 1, i));
    el.pages.forEach((p, k) => { p.hidden = k !== step; });
    el.stepper.querySelectorAll(".ex-step").forEach((s, k) => { s.classList.toggle("on", k === step); s.classList.toggle("done", k < step); });
    el.backBtn.hidden = step === 0;
    el.nextBtn.hidden = step === STEPS.length - 1;
    el.nextBtn.textContent = step < STEPS.length - 1 ? `Next: ${STEPS[step + 1]} ›` : "";
    el.nextBtn.classList.toggle("primary", step < STEPS.length - 1);
    el.exportBtn.classList.toggle("primary", step === STEPS.length - 1);
    el.copyBtn.hidden = step !== STEPS.length - 1 || format === "xlsx";
    el.sqlBtn.hidden = step !== STEPS.length - 1 || format !== "sql" || !info.conn;
    update();
    validate();
  }

  body.append(el.stepper, h("div.ex-body", ...el.pages), h("div.ex-foot-msg", el.problem), progressEl);
  const dlg = modal({
    title: `Export – ${title}`, body, width: 1000, cls: "export-dlg",
    buttons: [
      { label: "Cancel" },
      { label: "‹ Back", click: () => { go(step - 1); return false; } },
      { label: "Next ›", click: () => { go(step + 1); return false; } },
      { label: "Open in SQL editor", click: () => run("sql") },
      { label: "Copy to clipboard", click: () => run("copy") },
      { label: "⇩ Export", click: () => run("file") },
    ],
  });
  [, el.backBtn, el.nextBtn, el.sqlBtn, el.copyBtn, el.exportBtn] = [...dlg.el.querySelectorAll(".modal-foot .btn")];
  el.backBtn.classList.add("ex-back");
  el.exportBtn.title = "Save the file (Downloads folder of the browser) – possible from every step";
  renderFormats();
  renderOptions();
  renderCols();
  updateScope();
  go(scope === "selection" ? 1 : 0);
  // quick export (Ctrl+Alt+Shift+E): the last format, its options and the folder – no dialog; it is shown only when
  // something must be decided (no folder yet, a file to replace, a problem)
  if (quick) {
    if (dest.mode === "disk" && dest.folder && !addSheet() && !validate()) {
      const back = dlg.el.closest(".modal-back") || dlg.el.parentElement;
      back.style.visibility = "hidden";
      const showIt = () => { back.style.visibility = ""; };
      setTimeout(async () => {
        const quickConfirm = new MutationObserver((muts) => {       // (a question – e.g. replace the file?)
          if (muts.some((m) => [...m.addedNodes].some((n) => n !== back && n.classList?.contains("modal-back")))) showIt();
        });
        quickConfirm.observe(document.body, { childList: true });
        const done = await run("file");
        quickConfirm.disconnect();
        if (done) dlg.close(); else showIt();
      }, 0);
    } else {
      go(2);
      toast("Quick export saves the file to a folder: choose Save to ▸ A file on disk and the folder once – then Ctrl+Alt+Shift+E saves without this dialog", "info", 9000);
    }
  }
  return dlg;
}
