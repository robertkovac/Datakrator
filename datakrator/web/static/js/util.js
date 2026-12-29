import { BUILTIN_DB_ICONS } from "./dbicons.js";
// Small DOM helpers, API client, modal dialogs, context menus, toasts.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** h("div.cls#id", {attrs, on:{click}}, ...children) */
export function h(tag, attrs = {}, ...kids) {
  const m = tag.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
  const el = document.createElement(m[1] || "div");
  if (el.tagName === "INPUT") el.autocomplete = "off";     // no browser autofill (saved passwords …) in app fields
  for (const part of m[2].match(/[.#][\w-]+/g) || []) {
    if (part[0] === ".") el.classList.add(part.slice(1)); else el.id = part.slice(1);
  }
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) { kids.unshift(attrs); attrs = {}; }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "on") for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k === "html") el.innerHTML = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

// ------------------------------------------------------------------ API
const TOKEN = document.querySelector('meta[name="dbw-token"]')?.content || "";

/** fire-and-forget POST that survives closing the page (workspace autosave) */
export function apiBeacon(path, body = {}) {
  try {
    fetch("/api/" + path, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-DBW-Token": TOKEN }, body: JSON.stringify(body) });
  } catch { /* ignore */ }
}

/** opts.raw: an answer that carries an "error" field (e.g. the status of a tool that failed) is returned, not thrown */
export async function api(path, body = {}, opts = {}) {
  let res;
  try {
    res = await fetch("/api/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-DBW-Token": TOKEN, "X-DBW-Page": "1" },   // (a page of the program asks: it is open)
      body: JSON.stringify(body),
    });
  } catch (e) {
    throw new Error("The server is not reachable. Is \"python -m datakrator.web\" running?");
  }
  let data;
  try { data = await res.json(); } catch { data = { error: `HTTP ${res.status}` }; }
  if (!res.ok || (!opts.raw && data && data.error)) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

// ------------------------------------------------------------------ toasts
export function toast(msg, kind = "info", ms = 4000, actions = null) {
  let box = $("#toasts");
  if (!box) { box = h("div#toasts"); document.body.append(box); }
  // actions [{label, click}]: buttons in the notice (e.g. Open the folder)
  const t = h(`div.toast.${kind}`, String(msg),
    actions?.length ? h("div.toast-acts", ...actions.map((a) => h("button.btn.sm", { type: "button", on: { click: (e) => { e.stopPropagation(); t.remove(); a.click(); } } }, a.label))) : null);
  box.append(t);
  setTimeout(() => t.classList.add("out"), ms);
  setTimeout(() => t.remove(), ms + 400);
  t.addEventListener("click", () => t.remove());
}

// ------------------------------------------------------------------ modal dialogs
export function modal({ title, body, buttons = [], width = 520, onClose, cls = "" }) {
  const back = h("div.modal-back");
  const close = (v) => { back.remove(); document.removeEventListener("keydown", key, true); onClose && onClose(v); };
  // nothing over the dialog (a list, a menu, another dialog) – the notices do not count, they may come later
  const onTop = () => { for (let n = back.nextElementSibling; n; n = n.nextElementSibling) if (n.id !== "toasts") return false; return true; };
  const btns = buttons.map((b) =>
    h(`button.btn${b.primary ? ".primary" : ""}${b.danger ? ".danger" : ""}`, {
      on: { click: async () => { if (b.click) { const r = await b.click(close); if (r === false) return; } close(b.value); } },
    }, b.label));
  const dlg = h(`div.modal${cls ? "." + cls : ""}`, { style: { width: typeof width === "number" ? width + "px" : width }, role: "dialog" },
    h("div.modal-head", h("span", title), h("button.icon-btn", { title: "Close", on: { click: () => close(null) } }, "✕")),
    h("div.modal-body", body),
    btns.length ? h("div.modal-foot", btns) : null);
  back.append(dlg);
  back.addEventListener("mousedown", (e) => { if (e.target === back) close(null); });
  const key = (e) => {
    // (the top-most dialog – notices shown after it opened do not count)
    if (e.key === "Escape" && !e.defaultPrevented && onTop()) { e.stopPropagation(); close(null); }
  };
  document.addEventListener("keydown", key, true);
  document.body.append(back);
  setTimeout(() => {
    if (!dlg.contains(document.activeElement)) (dlg.querySelector("[autofocus]") || dlg.querySelector("input,textarea,select"))?.focus();
  }, 30);
  return { close, el: dlg };
}

export function confirmDlg(title, text, okLabel = "OK", danger = false) {
  return new Promise((resolve) => {
    modal({
      title, body: h("p.confirm-text", text), width: 440, onClose: (v) => resolve(v === true),
      buttons: [{ label: "Cancel", value: false }, { label: okLabel, primary: !danger, danger, value: true }],
    });
  });
}

export function promptDlg(title, label, value = "", type = "text") {
  return new Promise((resolve) => {
    const inp = h("input.input", { type, value, autofocus: true, autocomplete: type === "password" ? "new-password" : "off" });
    let ok = false;
    const m = modal({
      title, width: 420, body: h("label.field", h("span", label), inp), onClose: () => resolve(ok ? inp.value : null),
      buttons: [{ label: "Cancel" }, { label: "OK", primary: true, click: () => { ok = true; } }],
    });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { ok = true; m.close(); } });
  });
}

// ------------------------------------------------------------------ context menu
let openMenu = null;
let onMenuClose = null;
let menuNav = null;              // menubar: ←/→ on the top level opens the menu next to it
export function closeMenu() { if (openMenu) { openMenu.remove(); openMenu = null; menuNav = null; const f = onMenuClose; onMenuClose = null; f && f(); } }
export const menuIsOpen = () => !!openMenu;
document.addEventListener("mousedown", (e) => { if (openMenu && !openMenu.contains(e.target) && !e.target.closest?.(".menubar")) closeMenu(); });
window.addEventListener("blur", closeMenu);

/**
 * items: [{label, icon, click, disabled, danger, kbd, sub:[...]} | "-" ]
 * opts.keyboard: opened from the keyboard (the first item is chosen, the access letters are underlined)
 * opts.nav(dir): ←/→ on the top level (menubar)
 */
export function contextMenu(x, y, items, onClose, opts = {}) {
  closeMenu();
  const menu = buildMenu(items);
  if (opts.keyboard) menu.classList.add("kbd");
  document.body.append(menu);
  placeMenu(menu, x, y);
  openMenu = menu;
  onMenuClose = onClose || null;
  menuNav = opts.nav || null;
  if (opts.keyboard) selectItem(menu, firstItem(menu));
  return menu;
}

/** the access letter of every item: the first letter of the label that no item before it has (Alt + letter, or the
 *  letter alone while the menu is open) */
function accessLetters(items) {
  const used = new Set();
  return items.map((it) => {
    if (!it || it === "-" || it.el || !it.label) return null;
    const text = String(it.label);
    const pick = (re) => { for (let i = 0; i < text.length; i++) { const c = text[i].toLowerCase(); if (re.test(c) && !used.has(c)) { used.add(c); return i; } } return -1; };
    const i = pick(/[a-z0-9]/);
    return i < 0 ? null : i;
  });
}

function labelEl(text, i) {
  if (i === null || i === undefined) return h("span.lbl", text);
  // the label stays one text; the underline of the access letter is drawn by a transparent copy laid over it
  return h("span.lbl-wrap", h("span.lbl", text),
    h("span.lbl-mn", { "aria-hidden": "true" }, text.slice(0, i), h("u.mn", text[i]), text.slice(i + 1)));
}

function buildMenu(items) {
  const menu = h("div.ctx-menu");
  menu.addEventListener("mousedown", (e) => { if (!e.target.closest("input, select, textarea")) e.preventDefault(); });   // keep the focus in the editor
  const letters = accessLetters(items);
  items.forEach((it, idx) => {
    if (!it) return;
    if (it === "-") { menu.append(h("div.sep")); return; }
    if (it.el) { menu.append(it.el); return; }
    const row = h(`div.item${it.disabled ? ".disabled" : ""}${it.danger ? ".danger" : ""}`,
      h("span.ico", it.icon || ""), labelEl(String(it.label), letters[idx]), it.sub ? h("span.arrow", "›") : h("span.kbd", it.kbd || ""));
    if (letters[idx] !== null) row.dataset.mn = String(it.label)[letters[idx]].toLowerCase();
    if (it.sub) {
      row._openSub = (keyboard) => {
        menu.querySelectorAll(":scope > .ctx-menu").forEach((m) => m.remove());
        const sub = buildMenu(it.sub);
        if (keyboard || menu.classList.contains("kbd")) sub.classList.add("kbd");
        menu.append(sub);
        const r = row.getBoundingClientRect();
        placeMenu(sub, r.right - 2, r.top - 4, r.left);
        if (keyboard) selectItem(sub, firstItem(sub));
        return sub;
      };
      row.addEventListener("mouseenter", () => { selectItem(menu, row); row._openSub(false); });
    } else {
      row.addEventListener("mouseenter", () => { selectItem(menu, row); menu.querySelectorAll(":scope > .ctx-menu").forEach((m) => m.remove()); });
      if (!it.disabled) row._run = () => { closeMenu(); it.click && it.click(); };
      if (!it.disabled) row.addEventListener("click", row._run);
    }
    menu.append(row);
  });
  return menu;
}

// ---- the keyboard in an open menu: ↑ ↓ Home End, → / Enter opens a submenu, ← / Esc closes it, Enter runs,
//      a letter runs (or opens) the item with that access letter
const menuItems = (m) => [...m.querySelectorAll(":scope > .item:not(.disabled)")];
const firstItem = (m) => menuItems(m)[0] || null;
function selectItem(m, row) {
  m.querySelectorAll(":scope > .item.kb").forEach((x) => x.classList.remove("kb"));
  if (row) { row.classList.add("kb"); row.scrollIntoView({ block: "nearest" }); }
}
function deepestMenu() {
  let m = openMenu;
  while (m) {
    const sub = m.querySelector(":scope > .ctx-menu");
    if (!sub || !sub.querySelector(":scope > .item.kb")) return m;
    m = sub;
  }
  return m;
}
function activate(m, row, keyboard = true) {
  if (!row) return;
  if (row._openSub) row._openSub(keyboard);
  else if (row._run) row._run();
}
document.addEventListener("keydown", (e) => {
  if (!openMenu) return;
  if (e.target.closest?.(".ctx-menu") && e.target.closest("input, select, textarea")) return;   // a field inside the menu
  const m = deepestMenu();
  const items = menuItems(m);
  const cur = m.querySelector(":scope > .item.kb");
  const i = items.indexOf(cur);
  const top = m === openMenu;
  const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); };
  m.classList.add("kbd");
  switch (e.key) {
    case "Escape":
      stop();
      if (top) closeMenu(); else { m.remove(); }
      return;
    case "ArrowDown": stop(); selectItem(m, items[(i + 1) % items.length] || null); return;
    case "ArrowUp": stop(); selectItem(m, items[(i - 1 + items.length) % items.length] || null); return;
    case "Home": stop(); selectItem(m, items[0]); return;
    case "End": stop(); selectItem(m, items[items.length - 1]); return;
    case "ArrowRight":
      stop();
      if (cur?._openSub) cur._openSub(true);
      else if (menuNav) menuNav(1);
      return;
    case "ArrowLeft":
      stop();
      if (!top) m.remove();
      else if (menuNav) menuNav(-1);
      return;
    case "Enter": case " ":
      stop();
      activate(m, cur);
      return;
    case "Tab": stop(); return;
    default:
      if (e.ctrlKey || e.metaKey || e.altKey || e.key.length !== 1) return;     // Alt + letter: the menubar
      {
        const row = items.find((r) => r.dataset.mn === e.key.toLowerCase());
        if (row) { stop(); selectItem(m, row); activate(m, row); }
        else if (/^[\p{L}\p{N}]$/u.test(e.key)) stop();           // a letter without an item: nothing (and not into the page)
      }
  }
}, true);

function placeMenu(menu, x, y, altX) {
  menu.style.left = x + "px";
  menu.style.top = y + "px";
  const r = menu.getBoundingClientRect();
  if (r.right > innerWidth - 4) menu.style.left = Math.max(4, (altX ?? innerWidth) - r.width) + "px";
  if (r.bottom > innerHeight - 4) menu.style.top = Math.max(4, innerHeight - r.height - 4) + "px";
}

// ------------------------------------------------------------------ misc
export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

export function download(name, text, mime = "text/csv;charset=utf-8") {
  const blob = text instanceof Blob ? text : new Blob(["\ufeff" + text], { type: mime });
  // the window of the program: the Save dialog of the system, the file written by the program (a web view may not
  // download by itself)
  if (document.querySelector('meta[name="dbw-shell"]')?.content === "pywebview") {
    const wid = new URLSearchParams(location.search).get("tab") || "main";
    const fr = new FileReader();
    fr.onload = async () => {
      try {
        const r = await api("desktop/save_download", { name, wid, data: String(fr.result).split(",")[1] || "" });
        if (r.path) toast(`Saved: ${r.path}`, "ok", 8000, [{ label: "📂 Open the folder", click: () => api("os/open", { path: r.path, what: "folder" }) }]);
      } catch (e) { toast(`Not saved: ${e.message}`, "error", 9000); }
    };
    fr.readAsDataURL(blob);
    return;
  }
  const a = h("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

export function storage(key, value) {
  try {
    if (value === undefined) { const v = localStorage.getItem("dbw:" + key); return v ? JSON.parse(v) : null; }
    if (value === null) localStorage.removeItem("dbw:" + key);
    else localStorage.setItem("dbw:" + key, JSON.stringify(value));
  } catch { /* storage unavailable */ }
  return null;
}

export const KIND_ICON = {
  table: "T", view: "V", "materialized view": "MV", procedure: "P", function: "F", trigger: "TR", sequence: "G",
  index: "I", package: "PK", "package body": "PB", domain: "D", exception: "E", synonym: "SY", type: "TY", event: "EV",
  column: "c", all_columns: "*", join_condition: "⋈", keyword: "k", alias: "a", schema: "S", function_builtin: "ƒ", computed: "fx",
};

// ------------------------------------------------------------------ object type icons (16×16 SVG, stroke = currentColor)
const P = {
  conn: '<ellipse cx="8" cy="3.8" rx="5.5" ry="2"/><path d="M2.5 3.8v8.4c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V3.8M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2"/>',
  schema: '<path d="M8 2L1.8 5 8 8l6.2-3z"/><path d="M1.8 8L8 11l6.2-3M1.8 11L8 14l6.2-3"/>',
  folder: '<path d="M1.8 4.2c0-.7.5-1.2 1.2-1.2h3.3l1.5 1.7H13c.7 0 1.2.5 1.2 1.2v6.4c0 .7-.5 1.2-1.2 1.2H3c-.7 0-1.2-.5-1.2-1.2z"/>',
  table: '<rect x="2" y="2.5" width="12" height="11" rx="1.5"/><path d="M2 6h12M2 9.75h12M6.5 6v7.5"/>',
  view: '<path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/><circle cx="8" cy="8" r="2"/>',
  "materialized view": '<path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8"/><circle cx="8" cy="8" r="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1" fill="currentColor"/>',
  procedure: '<rect x="2" y="2.5" width="12" height="11" rx="1.5"/><path d="M6.5 5.8l3.4 2.2-3.4 2.2z" fill="currentColor"/>',
  function: '<path d="M11 2.5c-1.7 0-2.4.9-2.7 2.5L7 11c-.3 1.6-1 2.5-2.7 2.5M5.3 6.5h5.4"/>',
  trigger: '<path d="M9.2 1.5L3.5 9.2h4.1L6.8 14.5l5.7-7.7H8.4z"/>',
  sequence: '<path d="M6.2 2.5L4.6 13.5M11.4 2.5L9.8 13.5M2.5 6h11M2 10h11"/>',
  index: '<path d="M4 2.2h8v11.6l-4-3-4 3z"/><path d="M6.3 5.5h3.4"/>',
  domain: '<path d="M2.2 2.2h5.4l6.2 6.2-5.4 5.4-6.2-6.2z"/><circle cx="5.2" cy="5.2" r="1"/>',
  exception: '<path d="M8 2l6.5 11.5h-13z"/><path d="M8 6.5v3.3M8 11.7v.2"/>',
  synonym: '<path d="M6.5 9.5l3-3M5 7.5L3.5 9a2.5 2.5 0 003.5 3.5L8.5 11M11 8.5L12.5 7A2.5 2.5 0 009 3.5L7.5 5"/>',
  type: '<rect x="2" y="2" width="5.2" height="5.2" rx="1"/><circle cx="11.4" cy="4.6" r="2.6"/><path d="M4.6 9.2l2.8 4.8H1.8z"/><rect x="8.8" y="9.2" width="5.2" height="4.8" rx="2.4"/>',
  package: '<path d="M8 1.8l5.8 3.1v6.2L8 14.2 2.2 11.1V4.9z"/><path d="M2.2 4.9L8 8l5.8-3.1M8 8v6.2"/>',
  "package body": '<path d="M8 1.8l5.8 3.1v6.2L8 14.2 2.2 11.1V4.9z"/><path d="M2.2 4.9L8 8l5.8-3.1M8 8v6.2M5 6.4l5.8-3.1"/>',
  event: '<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.5 1.5"/>',
  column: '<rect x="5.2" y="2" width="5.6" height="12" rx="1.2"/><path d="M5.2 5.5h5.6"/>',
  pk: '<circle cx="5" cy="8" r="2.8"/><path d="M7.8 8h6.4M12.2 8v2.6M10.2 8v1.8"/>',
  fk: '<path d="M6.5 4H4a1.5 1.5 0 00-1.5 1.5v6.5A1.5 1.5 0 004 13.5h6.5A1.5 1.5 0 0012 12V9.5M9 2.5h4.5V7M13.5 2.5L7.5 8.5"/>',
  system: '<path d="M8 1.8l5.2 2v4.4c0 3-2.2 5.2-5.2 6-3-.8-5.2-3-5.2-6V3.8z"/><path d="M6 8l1.5 1.5L10.5 6.5"/>',
  sql: '<path d="M9.5 1.8H4a1.2 1.2 0 00-1.2 1.2v10A1.2 1.2 0 004 14.2h8a1.2 1.2 0 001.2-1.2V5.5z"/><path d="M9.5 1.8v3.7h3.7M6.5 8.5L5 10l1.5 1.5M9.5 8.5L11 10l-1.5 1.5"/>',
  calendar: '<rect x="2" y="3" width="12" height="11" rx="1.3"/><path d="M2 6.5h12M5.2 1.8v2.6M10.8 1.8v2.6"/>',
  home: '<path d="M2 7.5L8 2.5l6 5M3.8 6.2v7.3h8.4V6.2"/>',
  remove: '<circle cx="8" cy="8" r="6"/><path d="M5 8h6"/>',
  undo: '<path d="M4.5 6.5H10a3.5 3.5 0 010 7H6.5"/><path d="M6.8 3.8L4 6.5l2.8 2.7"/>',
  design: '<rect x="1.8" y="2.2" width="5" height="5.5" rx="1"/><rect x="9.2" y="8.3" width="5" height="5.5" rx="1"/><path d="M6.8 5h2.2a1.2 1.2 0 011.2 1.2v2.1"/>',
  code: '<path d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5M9 3l-2 10"/>',
  copy: '<rect x="5.2" y="5.2" width="8.6" height="8.6" rx="1.3"/><path d="M10.8 5.2V3.4a1.2 1.2 0 00-1.2-1.2H3.4a1.2 1.2 0 00-1.2 1.2v6.2a1.2 1.2 0 001.2 1.2h1.8"/>',
  paste: '<rect x="3" y="3" width="10" height="11.2" rx="1.3"/><path d="M6 3V1.8h4V3M5.8 7h4.4M5.8 9.8h4.4"/>',
  settings: '<circle cx="8" cy="8" r="2.2"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/>',
};

/** small icon button content: SVG icon (+ optional text) */
export function ib(kind, text) {
  return [h(`span.ico.k-${kind}`, { html: iconSvg(kind) }), text ? h("span", text) : null];
}

/** SVG markup of an icon for an object kind (table, view, procedure, …) */
export function iconSvg(kind) {
  const p = P[kind] || P.folder;
  return `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
}

/** <span class="ico k-…"> element with the icon of a kind */
export function iconEl(kind) {
  return h(`span.ico.k-${String(kind || "folder").replace(/\s/g, "_")}`, { html: iconSvg(kind) });
}

// ------------------------------------------------------------------ database type icons (own designs, no product logos)
export const DB_META = {
  firebird: { color: "#d9480f", abbr: "FB", desc: "Firebird 2.5 – 5 and InterBase, server or embedded" },
  mssql: { color: "#c92a2a", abbr: "MS", desc: "Microsoft SQL Server, Azure SQL, LocalDB" },
  mysql: { color: "#1971c2", abbr: "My", desc: "MySQL and MariaDB" },
  postgres: { color: "#3b5bdb", abbr: "PG", desc: "PostgreSQL" },
  oracle: { color: "#a61e4d", abbr: "Or", desc: "Oracle Database" },
  access: { color: "#862e9c", abbr: "Ac", desc: "Microsoft Access .mdb / .accdb file" },
  sqlite: { color: "#0c8599", abbr: "SQ", desc: "SQLite database file" },
  dbase: { color: "#2b8a3e", abbr: "DBF", desc: "Folder with dBase / FoxPro .dbf files" },
  odbc: { color: "#495057", abbr: "ODBC", desc: "Any database with an ODBC driver" },
  csv: { color: "#5c7cfa", abbr: "CSV", desc: "A folder of CSV / TSV files – every file is a table" },
  excel: { color: "#2f9e44", abbr: "XLSX", desc: "Excel (.xlsx, .xls) or LibreOffice Calc (.ods) – sheets and tables of the workbook as tables" },
  xdb: { color: "#5f3dc4", abbr: "XDB", desc: "One SQL query over tables of several connections (any database types)" },
};
const dbMeta = (key) => DB_META[key] || { color: "#5c677d", abbr: "DB", desc: "" };
// pictures of the database types: the logos built into the program (dbicons.js), else the drawn icon below
const DB_IMG = new Map(Object.entries(BUILTIN_DB_ICONS));
/** notice about the trademarks of the database products (Help ▸ About, connection dialog) */
export const TRADEMARK_NOTICE = "Firebird, InterBase, Microsoft SQL Server, Microsoft Access, MySQL, MariaDB, PostgreSQL, Oracle, " +
  "SQLite, dBase and FoxPro are trademarks or registered trademarks of their respective owners. Their names and logos " +
  "are used only to identify the supported databases; Datakrator is not affiliated with or endorsed by them.";

/** icon of a database type: a coloured tile with a database symbol and an abbreviation; small = only the symbol */
export function dbIcon(key, size = 32, small = false) {
  const m = dbMeta(key);
  const img = DB_IMG.get(key);
  if (img) {
    return small
      ? h("span.ico.k-conn.dbico-s.dbimg", { title: m.desc }, h("img", { src: img, alt: "", width: 15, height: 15 }))
      : h("span.dbico.dbimg", { style: { width: size + "px", height: size + "px" } }, h("img", { src: img, alt: "", width: size, height: size }));
  }
  if (small) {
    return h("span.ico.k-conn.dbico-s", {
      title: m.desc, style: { color: m.color },
      html: `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">${P.conn}</svg>`,
    });
  }
  if (key === "xdb") {
    return h("span.dbico", {
      style: { width: size + "px", height: size + "px" },
      html: `<svg viewBox="0 0 32 32" width="${size}" height="${size}" aria-hidden="true"><rect width="32" height="32" rx="8" fill="${m.color}"/>` +
        `<rect width="32" height="16" rx="8" fill="#fff" opacity=".10"/><g fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round">` +
        `<ellipse cx="9.5" cy="9" rx="4.6" ry="1.8"/><path d="M4.9 9v6.4c0 1 2.1 1.8 4.6 1.8s4.6-.8 4.6-1.8V9"/>` +
        `<ellipse cx="22.5" cy="9" rx="4.6" ry="1.8"/><path d="M17.9 9v6.4c0 1 2.1 1.8 4.6 1.8s4.6-.8 4.6-1.8V9"/>` +
        `<path d="M9.5 19.5v2.5h13v-2.5M16 22v3"/></g>` +
        `<text x="16" y="30.2" text-anchor="middle" font-family="system-ui, Segoe UI, sans-serif" font-size="6.2" font-weight="700" fill="#fff">XDB</text></svg>`,
    });
  }
  const fs = m.abbr.length > 3 ? 6.6 : m.abbr.length > 2 ? 7.4 : 8.2;
  return h("span.dbico", {
    style: { width: size + "px", height: size + "px" },
    html: `<svg viewBox="0 0 32 32" width="${size}" height="${size}" aria-hidden="true">` +
      `<rect width="32" height="32" rx="8" fill="${m.color}"/>` +
      `<rect width="32" height="16" rx="8" fill="#fff" opacity=".10"/>` +
      `<g fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round">` +
      `<ellipse cx="16" cy="7.6" rx="6.6" ry="2.4"/><path d="M9.4 7.6v8.2c0 1.3 3 2.4 6.6 2.4s6.6-1.1 6.6-2.4V7.6M9.4 11.7c0 1.3 3 2.4 6.6 2.4s6.6-1.1 6.6-2.4"/></g>` +
      `<text x="16" y="28" text-anchor="middle" font-family="system-ui, Segoe UI, sans-serif" font-size="${fs}" font-weight="700" fill="#fff" letter-spacing=".2">${m.abbr}</text></svg>`,
  });
}
