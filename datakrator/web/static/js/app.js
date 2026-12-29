// Datakrator Web – application shell: connections, navigator tree, tabs.
import { $, h, esc, api, apiBeacon, toast, modal, confirmDlg, promptDlg, contextMenu, closeMenu, storage, download, KIND_ICON, debounce, iconEl, ib, dbIcon, DB_META, TRADEMARK_NOTICE } from "./util.js";
import { QueryDesigner } from "./designer.js";
import { emptyModel } from "./querymodel.js";
import { getLanguages, defaultLanguageId, toCode, fromCode, detectFromCode, writeClipboard, readClipboard } from "./codecopy.js";
import { openSettings, getSettings } from "./settings.js";
import { showAbout, checkUpdates, autoCheckUpdates } from "./about.js";
import { attachOdsHint, upgradeDialog } from "./fbupgrade.js";
import { formatSql, getFormatOptions } from "./sqlformat.js";
import { DomainEditor } from "./domaineditor.js";
import { askParams } from "./params.js";
import { fileDialog, recentFiles } from "./filedlg.js";
import { ParamEditor } from "./procparams.js";
import { objectBar, chooseObjectDialog, clearPickerCache } from "./picker.js";
import { DataGrid, lookupTable, lookupNames } from "./grid.js";
import { SqlEditor } from "./editor.js";
import { DataView } from "./dataview.js";
import { StructureEditor, sqlPreview } from "./structure.js";
import { App } from "./shared.js";
import { startTool, TOOLS, TOOL_ORDER, toolIcon } from "./tools.js";

const state = { conns: new Map(), drivers: [], tabs: [], active: null, words: new Map(), showSystem: !!storage("showSystem"),
  pendingTabs: [], workspaceName: null, restoring: false };
const TYPE_LABEL = {
  table: "table", view: "view", "materialized view": "materialized view", procedure: "procedure", function: "function",
  trigger: "trigger", sequence: "sequence", index: "index", package: "package", "package body": "package body",
  domain: "domain", exception: "exception", synonym: "synonym", type: "type", event: "event",
};
const DATA_TYPES = new Set(["table", "view", "materialized view"]);
const RUNNABLE = new Set(["procedure", "function"]);

function setStatus(text, kind = "") {
  const s = $("#status-msg");
  s.textContent = text;
  s.className = kind;
}

function hashStr(s) {
  let x = 0;
  for (let i = 0; i < s.length; i++) x = (x * 31 + s.charCodeAt(i)) | 0;
  return (x >>> 0).toString(36);
}

async function words(connId) {
  if (!state.words.has(connId)) {
    try { state.words.set(connId, await api("keywords", { conn: connId })); } catch { state.words.set(connId, { keywords: [], functions: [] }); }
  }
  return state.words.get(connId);
}

// =====================================================================================
// Tabs
// =====================================================================================
class Tab {
  constructor({ title, icon, kind, conn }) {
    this.id = Math.random().toString(36).slice(2);
    this.title = title;
    this.icon = icon;
    this.kind = kind;
    this.conn = conn;
    this.page = h("div.tab-page");
    this.btn = h("div.tab", { title }, iconEl(kind || "sql"),
      this.label = h("span.lbl", title),
      h("span.tab-spin", { title: "Working…" }),
      // a window of single tabs: one click takes the tab back to the main window
      SOLO && !(this instanceof WelcomeTab) ? h("button.ret", { title: "Return to the main window", on: { click: (e) => { e.stopPropagation(); returnToMain(this); } } }, "⇤") : null,
      h("button.x", { title: "Close (Ctrl+Alt+W)", on: { click: (e) => { e.stopPropagation(); closeTab(this); } } }, "✕"));
    this.btn.addEventListener("mousedown", (e) => {
      if (e.button === 1) { e.preventDefault(); closeTab(this); }
      else if (e.button === 0) { activate(this); if (!SOLO && !e.target.closest(".x, .ret")) dragTab(this, e); }
    });
    if (SOLO) {
      // a window of single tabs: the tab can be dragged into the strip of the main window (it goes back there)
      this.btn.draggable = true;
      this.btn.addEventListener("dragstart", (e) => {
        e.dataTransfer.setData(TAB_MIME, JSON.stringify({ wid: SOLO, tab: this.id, title: this.title }));
        e.dataTransfer.setData("text/plain", this.title);
        e.dataTransfer.effectAllowed = "move";
        this.btn.classList.add("dragging");
      });
      this.btn.addEventListener("dragend", (e) => {
        this.btn.classList.remove("dragging");
        // dropped nowhere, outside this window: in another new window (as a tab pulled out of the strip)
        const outside = e.clientX < 0 || e.clientY < 0 || e.clientX > innerWidth || e.clientY > innerHeight;
        if (e.dataTransfer.dropEffect === "none" && outside && state.tabs.length > 1) openInNewWindow(this);
      });
    }
    this.btn.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      contextMenu(e.clientX, e.clientY, [
        SOLO ? { label: "Return to the main window", icon: "⇤", title: "The tab goes back to the main window of the program", click: () => returnToMain(this) } : null,
        this instanceof WelcomeTab ? null : { label: SOLO ? "Open in another new window" : "Open in a new window", icon: "⧉",
          title: "This tab alone in a new window (in the browser: a new tab of the browser) – e.g. on a second screen", click: () => openInNewWindow(this) },
        // into a window that is open already
        ...(this instanceof WelcomeTab ? [] : OTHER_WINDOWS.map((w) => ({ label: `Move to the window: ${w.title || "(a tab)"}`, icon: "⇥",
          title: "The tab goes to that window, with all its state", click: () => moveToWindow(this, w.wid) }))),
        this instanceof WelcomeTab ? null : "-",
        { label: "Close", click: () => closeTab(this) },
        { label: "Close others", click: () => state.tabs.filter((t) => t !== this && !(t instanceof WelcomeTab)).forEach(closeTab) },
        { label: "Close all", click: () => [...state.tabs].filter((t) => !(t instanceof WelcomeTab)).forEach(closeTab) },
      ]);
    });
  }
  /** the tab works (a query runs, a tool runs): a spinner on the tab – also when it is not the active one */
  setBusy(on) {
    this._busy = (this._busy || 0) + (on ? 1 : -1);
    if (this._busy < 0) this._busy = 0;
    this.btn.classList.toggle("busy", this._busy > 0);
  }
  setTitle(t, dirty) { this.title = t; this.label.textContent = t + (dirty ? " •" : ""); this.btn.title = t; }
  onActivate() {}
  onClose() { return true; }
}

/** a tool of the Tools menu (schema compare, data compare, data pump, search) – a wizard in a tab */
class ToolTab extends Tab {
  constructor(key, init) {
    super({ title: TOOLS[key].title, icon: "T", kind: "tool", conn: null });
    this.tool = key;
    this.page.classList.add("tool-page-host");
    this.btn.querySelector(".ico")?.replaceWith(toolIcon(key, 15));
    this.wizard = startTool(key, this.page, {
      conns: () => [...state.conns.values()].filter((c) => c.driver !== "xdb"),   // (the tools work on real databases)
      connect: (cid) => connect(cid),
      openQuery: (cid, sql) => openQuery(cid, sql),
      openObject: (cid, obj, sub) => openObject(cid, obj, sub),
      openRow: async (cid, obj, match, label) => {      // the table on the Data page, at the row with these values
        const tab = openObject(cid, obj, "Data");
        if (tab?.view) return tab.view.locate(match, label);
        return false;
      },
      reloadConns: () => loadConnections(),
      refreshTree: (cid) => refreshConnTree(cid),
      openTool: (k, init) => openTool(k, init),
      busy: (on) => { this.btn.classList.toggle("busy", on); },
    }, init);
  }
  async onClose() {
    if (this.detached) return true;            // (moved to another window: its trace goes on there)
    if (this.wizard?.running) return confirmDlg("Close", `${this.title} is still running. Close the tab and stop it?`, "Stop and close", true).then((ok) => {
      if (ok) { api("tools/cancel", { job: this.wizard.running }).catch(() => {}); this.wizard.dispose?.(); }
      return ok;
    });
    this.wizard?.dispose?.();         // e.g. the trace session on the server stops
    return true;
  }
}

function openTool(key, init) {
  return addTab(new ToolTab(key, init));
}

function addTab(tab) {
  state.tabs.push(tab);
  $("#tabbar").append(tab.btn);
  $("#tabpages").append(tab.page);
  activate(tab);
  return tab;
}

/** put `tab` in place of `old` (same position in the tab bar) */
function replaceTab(old, tab) {
  const i = state.tabs.indexOf(old);
  state.tabs.splice(i, 1, tab);
  old.btn.replaceWith(tab.btn);
  old.page.replaceWith(tab.page);
  activate(tab);
}

/** move a tab with the mouse: it follows the pointer among the other tabs; the order is kept (also in the workspace) */
function dragTab(tab, e0) {
  const bar = $("#tabbar");
  const x0 = e0.clientX;
  let dragging = false, scrollTimer = null, lastX = x0;
  let grab = 0, tx = 0;                         // where the tab was grabbed; its shift from its place in the row
  const el = tab.btn;
  // the dragged tab follows the mouse; the others glide to their new places (FLIP)
  const follow = (x) => {
    const natural = el.getBoundingClientRect().left - tx;
    tx = x - grab - natural;
    el.style.transform = `translateX(${tx}px)`;
  };
  const place = (x) => {
    const others = [...bar.querySelectorAll(".tab")].filter((b) => b !== el);
    const mid = x - grab + el.offsetWidth / 2;        // the middle of the dragged tab decides its place
    const before = others.find((b) => { const r = b.getBoundingClientRect(); return mid < r.left + r.width / 2; });
    const moves = before ? el.nextSibling !== before : bar.lastElementChild !== el;
    if (moves) {
      const old = new Map(others.map((b) => [b, b.getBoundingClientRect().left]));
      if (before) bar.insertBefore(el, before); else bar.append(el);
      for (const b of others) {
        const d = old.get(b) - b.getBoundingClientRect().left;
        if (!d) continue;
        b.style.transition = "none";
        b.style.transform = `translateX(${d}px)`;
        b.getBoundingClientRect();                     // apply before the transition starts
        b.style.transition = "transform .18s cubic-bezier(.2, .7, .3, 1)";
        b.style.transform = "";
      }
    }
    follow(x);
  };
  const edgeScroll = () => {
    const r = bar.getBoundingClientRect();
    const d = lastX < r.left + 30 ? -12 : lastX > r.right - 30 ? 12 : 0;
    if (d) { bar.scrollLeft += d; place(lastX); }
  };
  // pulled away from the strip (down into the page, or out of the window): on release it opens in a new window
  let out = false;
  const tear = h("div.tab-tear", "⧉ Release to open in a new window");
  const pulled = (e) => {
    if (tab instanceof WelcomeTab) return false;
    const r = bar.getBoundingClientRect();
    return e.clientY > r.bottom + 60 || e.clientY < r.top - 40 || e.clientX < 0 || e.clientX > innerWidth || e.clientY > innerHeight;
  };
  // …or onto one of the windows open now (a list appears below the strip): the tab goes into that window
  const targets = h("div.tab-targets", h("div.tt-head", "Drop on a window to move the tab there"),
    ...OTHER_WINDOWS.map((w) => h("div.tt-win", { "data-wid": w.wid }, h("span.tt-ico", "⧉"), h("span.tt-name", w.title || "(a tab)"))));
  let overWin = null;
  const move = (e) => {
    lastX = e.clientX;
    if (dragging) {
      const o = pulled(e);
      if (o !== out) {
        out = o; el.classList.toggle("tearing", o);
        if (o) { document.body.append(tear); if (OTHER_WINDOWS.length) document.body.append(targets); } else { tear.remove(); targets.remove(); }
      }
      if (out) {
        const hit = document.elementFromPoint(e.clientX, e.clientY)?.closest?.(".tt-win");
        overWin = hit?.dataset.wid || null;
        targets.querySelectorAll(".tt-win").forEach((x) => x.classList.toggle("on", x === hit));
        tear.textContent = overWin ? `⇥ Release to move it to ${hit.querySelector(".tt-name").textContent}` : "⧉ Release to open in a new window";
        tear.style.left = `${Math.min(e.clientX + 14, innerWidth - 300)}px`; tear.style.top = `${Math.min(e.clientY + 14, innerHeight - 40)}px`;
      }
    }
    if (!dragging) {
      if (Math.abs(e.clientX - x0) < 6) return;
      dragging = true;
      grab = x0 - el.getBoundingClientRect().left;
      el.style.transition = "none";
      el.classList.add("dragging");
      document.body.classList.add("dragging-tab");
      scrollTimer = setInterval(edgeScroll, 30);
    }
    place(e.clientX);
  };
  const up = () => {
    document.removeEventListener("mousemove", move);
    document.removeEventListener("mouseup", up);
    clearInterval(scrollTimer);
    if (!dragging) return;
    tear.remove();
    targets.remove();
    el.classList.remove("tearing");
    if (out) {                                         // (window.open in the mouseup: a pop-up blocker allows it)
      el.style.transition = ""; el.style.transform = "";
      el.classList.remove("dragging");
      document.body.classList.remove("dragging-tab");
      for (const b of bar.querySelectorAll(".tab")) { b.style.transition = ""; b.style.transform = ""; }
      if (overWin) moveToWindow(tab, overWin); else openInNewWindow(tab);
      return;
    }
    // the tab settles into its place
    el.style.transition = "transform .18s cubic-bezier(.2, .7, .3, 1)";
    el.style.transform = "";
    el.classList.remove("dragging");
    el.classList.add("settling");
    setTimeout(() => {
      el.classList.remove("settling");
      // a new drag may have started meanwhile: its tab keeps its shift
      for (const b of bar.querySelectorAll(".tab:not(.dragging)")) { b.style.transition = ""; b.style.transform = ""; }
    }, 200);
    document.body.classList.remove("dragging-tab");
    // the order of the tabs = the order of their buttons
    const order = [...bar.querySelectorAll(".tab")];
    state.tabs.sort((a, b) => order.indexOf(a.btn) - order.indexOf(b.btn));
    revealTab(tab);
    lastAutosave = "";
    autosave();
  };
  document.addEventListener("mousemove", move);
  document.addEventListener("mouseup", up);
}

/** scroll the tab strip (only the strip – never the page) so the tab is visible */
function revealTab(tab) {
  const bar = $("#tabbar");
  const b = tab.btn;
  if (!b.isConnected) return;
  const l = b.offsetLeft - bar.offsetLeft, r = l + b.offsetWidth;
  if (l < bar.scrollLeft) bar.scrollLeft = Math.max(0, l - 8);
  else if (r > bar.scrollLeft + bar.clientWidth) bar.scrollLeft = r - bar.clientWidth + 8;
  updateTabNav();
}

/** ‹ › buttons only when the tabs do not fit; disabled at the ends */
function updateTabNav() {
  const bar = $("#tabbar");
  const over = bar.scrollWidth > bar.clientWidth + 1;
  $("#tabstrip").classList.toggle("overflow", over);
  $("#tab-left").disabled = !over || bar.scrollLeft <= 0;
  $("#tab-right").disabled = !over || bar.scrollLeft + bar.clientWidth >= bar.scrollWidth - 1;
  $("#tab-list").title = `All open tabs (${state.tabs.length})`;
  $("#tab-list").innerHTML = `<span class="tl-n">${state.tabs.length}</span><span class="tl-a">▾</span>`;
}

/** the icon of a tab in the lists of windows: a tool its own picture, other tabs the icon of their kind */
function tabIcon(t) {
  return t instanceof ToolTab ? toolIcon(t.tool, 15) : iconEl(t.kind || "sql");
}

function initTabStrip() {
  const bar = $("#tabbar");
  const step = () => Math.max(160, bar.clientWidth * 0.7);
  $("#tab-left").addEventListener("click", () => { bar.scrollBy({ left: -step(), behavior: "smooth" }); });
  $("#tab-right").addEventListener("click", () => { bar.scrollBy({ left: step(), behavior: "smooth" }); });
  bar.addEventListener("scroll", updateTabNav, { passive: true });
  // the mouse wheel scrolls the tabs sideways
  bar.addEventListener("wheel", (e) => {
    if (bar.scrollWidth <= bar.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    e.preventDefault();
    bar.scrollLeft += e.deltaY;
  }, { passive: false });
  new ResizeObserver(updateTabNav).observe(bar);
  new MutationObserver(updateTabNav).observe(bar, { childList: true });
  $("#tab-list").addEventListener("click", (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    contextMenu(r.right - 280, r.bottom + 2, state.tabs.map((t) => ({
      label: t.title + (t.dirty ? " •" : ""),
      icon: tabIcon(t),
      kbd: t === state.active ? "●" : (t.conn && state.conns.get(t.conn)?.name) || "",
      click: () => activate(t),
    })));
    document.querySelector(".ctx-menu")?.classList.add("tab-list-menu");
  });
  updateTabNav();
}

function activate(tab) {
  state.active = tab;
  for (const t of state.tabs) {
    t.btn.classList.toggle("active", t === tab);
    t.page.classList.toggle("active", t === tab);
  }
  revealTab(tab);
  tab.onActivate();
  updateConnInfo(tab.conn);
}

async function closeTab(tab) {
  if (!state.tabs.includes(tab)) return;
  if (tab instanceof WelcomeTab && state.tabs.length === 1) return;
  if (!(await tab.onClose())) return;
  const i = state.tabs.indexOf(tab);
  state.tabs.splice(i, 1);
  tab.btn.remove();
  tab.page.remove();
  // the last used editor (for the Edit menu) must not keep the closed tab and its results in memory
  if (SqlEditor.last && !SqlEditor.last.ta?.isConnected) SqlEditor.last = null;
  if (state.active === tab) {
    const next = state.tabs[Math.min(i, state.tabs.length - 1)];
    if (next) activate(next); else if (SOLO) { SOLO_CLOSING = true; apiBeacon("windows/drop", { wid: SOLO }); closeThisWindow(); } else openWelcome();
  }
}

function findTab(pred) { return state.tabs.find(pred); }

// ------------------------------------------------------------------ welcome
class WelcomeTab extends Tab {
  constructor() {
    super({ title: "Start", icon: "⌂", kind: "home" });
    this.render();
  }
  render() {
    const conns = [...state.conns.values()];
    this.page.innerHTML = "";
    this.page.append(h("div.welcome",
      h("div.hero", h("img.logo-big", { src: "/static/brand/icon.svg", alt: "" }), h("div",
        h("h1", "Datakrator"),
        h("p.tagline", "Rule your data"),
        h("p", "Tables, views, procedures and your own SQL queries in a grid that works like Excel: filters, sorting, computed columns with formulas – plus editing and structure design."))),
      h("div.cards",
        conns.map((c) => h(`div.card${c.connected ? ".on" : ""}`, { on: { click: () => connectAndOpen(c.id) } },
          h("div.card-head", dbIcon(c.driver, 26), h("b", c.name), h("span.dot")),
          h("div.card-sub", c.driver_name),
          h("div.card-sub.muted", c.params?.database || c.params?.folder || c.params?.dsn || c.params?.host || ""),
        )),
        h("div.card.add", { on: { click: () => connectionDialog() } }, h("div.plus", "+"), h("div", "New connection"))),
      h("div.welcome-sec", h("h3", "Tools"),
        h("div.welcome-tools", TOOL_ORDER.filter((k) => k !== "-").map((k) => h("button.welcome-tool", { type: "button", on: { click: () => openTool(k) } },
          toolIcon(k, 32), h("span", h("b", TOOLS[k].title), h("small", TOOLS[k].desc)))))),
      h("div.tips",
        h("h3", "Tips"),
        h("ul",
          h("li", h("b", "Double-click"), " a table or view to open its data; a procedure to open its code and a window to run it."),
          h("li", h("b", "▾ in a column header"), " opens the Excel-like filter: sorting, filter by condition and a list of values."),
          h("li", h("b", "ƒx New column"), " adds a computed column, e.g. ", h("code", "=[@Price]*[@Quantity]*1.22"), " or ", h("code", '=IF([@Stock]<10,"Order","OK")'), "."),
          h("li", h("b", "Ctrl+Enter"), " runs the statement at the cursor, ", h("b", "Ctrl+Shift+Enter"), " the whole script, ", h("b", "Ctrl+Space"), " code completion."),
          h("li", "Select cells in the grid – sum, average and count are shown at the bottom, like in Excel.")))));
  }
}

function openWelcome() {
  const t = findTab((x) => x instanceof WelcomeTab);
  if (t) { t.render(); activate(t); return; }
  addTab(new WelcomeTab());
}

// ------------------------------------------------------------------ result area (shared by query & code tabs)
class ResultsPanel {
  constructor(host, connId) {
    this.connId = connId;
    this.el = h("div.results");
    this.bar = h("div.subtabs");
    this.pages = h("div.subpages");
    this.msgs = h("div.messages");
    this.el.append(this.bar, this.pages);
    host.append(this.el);
    this.grids = [];
    this.rids = [];
    this._addPage("Messages", this.msgs, true);
  }
  _addPage(title, el, fixed) {
    const btn = h("div.subtab", title);
    const page = h("div.subpage", el);
    btn.addEventListener("click", () => this.show(btn));
    btn._page = page;
    this.bar.append(btn);
    this.pages.append(page);
    if (!fixed) btn.classList.add("res");
    return btn;
  }
  /** the grid of the result shown now (or the first one) */
  activeGrid() {
    const page = this.pages?.querySelector?.(".subpage.active") || null;
    return this.grids.find((g) => page && page.contains(g.root || g.el)) || this.grids[0] || null;
  }

  show(btn) {
    [...this.bar.children].forEach((b) => { b.classList.toggle("active", b === btn); b._page.classList.toggle("active", b === btn); });
  }
  clear() {
    for (const g of this.grids) g.destroy();
    this.grids = [];
    this.shown = null;
    [...this.bar.querySelectorAll(".res")].forEach((b) => { b._page.remove(); b.remove(); });
    const old = this.rids;
    this.rids = [];
    return old;
  }
  log(text, kind = "", time = null) {
    const t = time || new Date().toLocaleTimeString("en-US");
    (this.logged ||= []).push([text, kind, t]);
    if (this.logged.length > 500) this.logged.splice(0, this.logged.length - 500);
    if (this.quiet) return;
    this.msgs.prepend(h(`div.msg.${kind}`, h("span.time", t), h("pre", text)));
  }
  /** everything shown, for another window: the messages, the results with the rows loaded so far (their server cursors
   *  go on there), which one is shown */
  snapshot() {
    if (!this.shown) return { logged: this.logged || [], statements: [] };
    const statements = this.shown.statements.map((st) => ({ ...st, results: (st.results || []).map((r) => {
      const g = this.grids.find((x) => x._r === r);
      if (!g) return r;
      return { ...r, rows: g.rows.filter((x) => x._st !== "new").map((x) => x.slice(0, g.nb)), more: g.more };
    }) }));
    // how each grid shows them (filters, sorting, widths, computed columns) and edits not saved yet
    const grids = this.grids.map((g) => ({ view: g.viewState(), edits: g.editState() }));
    const active = [...this.bar.children].findIndex((b) => b.classList.contains("active"));
    return { logged: this.logged || [], statements, prefix: this.shown.prefix, active, grids };
  }
  restore(snap) {
    if (!snap) return;
    this.clear();
    this.msgs.replaceChildren();
    this.logged = [];
    for (const [text, kind, t] of snap.logged || []) this.log(text, kind, t);
    if (snap.statements?.length) {
      this.quiet = true;
      try { this.showResults(snap.statements, snap.prefix); } finally { this.quiet = false; }
    }
    const btn = this.bar.children[snap.active];
    if (btn) this.show(btn);
    (snap.grids || []).forEach((gs, k) => {
      const g = this.grids[k];
      if (!g) return;
      g.applyViewState(gs.view);
      if (gs.edits?.length) g.applyEdits(gs.edits);
    });
  }
  showResults(statements, storagePrefix) {
    this.shown = { statements, prefix: storagePrefix };
    let first = null, n = 0, errBtn = null;
    for (const st of statements) {
      const short = st.sql.replace(/\s+/g, " ").slice(0, 160);
      if (st.error) { this.log(`${short}\n✖ ${st.error}`, "error"); errBtn = this.bar.firstChild; continue; }
      for (const r of st.results) {
        if (r.columns.length) {
          n++;
          const div = h("div.grid-host");
          const btn = this._addPage(`Result ${n}`, div);
          const grid = new DataGrid(div, {
            storageKey: storagePrefix ? `${storagePrefix}:${hashStr(st.sql.replace(/\s+/g, " ").trim().toLowerCase())}` : null,
            title: `result_${n}`,
            exportInfo: () => ({ conn: this.connId, dialect: state.conns.get(this.connId)?.dialect, table: guessTable(st.sql), title: guessTable(st.sql) || `result_${n}` }),
            onLoadMore: (cnt) => this.fetchMore(r, cnt),
            lookupTable: (name) => lookupTable(this.connId, name, state.conns.get(this.connId)?.schema || null),
            lookupNames: () => lookupNames(this.connId),
          });
          grid.setData(r);
          grid._r = r;
          this.grids.push(grid);
          if (r.rid) this.rids.push(r.rid);
          first ||= btn;
          this.log(`${short}\n✔ ${r.rows.length.toLocaleString("en-US")}${r.more ? "+" : ""} rows · ${st.elapsed.toFixed(3)} s`, "ok");
        } else {
          this.log(`${short}\n✔ ${r.message || "Done"} · ${st.elapsed.toFixed(3)} s`, "ok");
        }
      }
    }
    this.show(errBtn || first || this.bar.firstChild);
    return n;
  }
  async fetchMore(r, cnt) {
    if (!r.rid) return { rows: [], more: false };
    const res = await api("fetch", { conn: this.connId, rid: r.rid, n: cnt });
    if (!res.more) this.rids = this.rids.filter((x) => x !== r.rid);
    return res;
  }
}

/** table of a simple single-table SELECT (target table of an export of the result), else "" */
function guessTable(sql) {
  const s = String(sql || "").replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, " ");
  if (/\bjoin\b|\bunion\b/i.test(s)) return "";
  const m = s.match(/\bfrom\s+((?:[\w$]+|"[^"]+"|`[^`]+`|\[[^\]]+\])(?:\s*\.\s*(?:[\w$]+|"[^"]+"|`[^`]+`|\[[^\]]+\]))?)\s*(?:$|[\s;,)]|as\b|where\b|order\b|group\b|limit\b)/i);
  if (!m || /,/.test(s.slice(m.index + m[1].length + 4).split(/\bwhere\b|\border\b|\bgroup\b/i)[0])) return "";
  const parts = m[1].split(/\s*\.\s*/);
  return parts[parts.length - 1].replace(/^["`[]|["`\]]$/g, "");
}

// ------------------------------------------------------------------ query tab
let queryCounter = 0;

class QueryTab extends Tab {
  constructor(connId, sql = "", title) {
    const c = state.conns.get(connId);
    super({ title: title || `Query ${++queryCounter}`, icon: "SQL", kind: "sql", conn: connId });
    this.dirty = false;
    this.fileName = null;
    this.filePath = null;
    const tb = h("div.toolbar",
      h("button.btn.primary", { title: "Run the statement at the cursor or the selection (Ctrl+Enter / F9)", on: { click: () => this.run("current") } }, "▶ Run"),
      h("button.btn", { title: "Run the whole script (Ctrl+Shift+Enter / F5)", on: { click: () => this.run("all") } }, "▶▶ Script"),
      h("button.btn", { title: "Execution plan", on: { click: () => this.explain() } }, "Plan"),
      c?.driver === "xdb" ? h("button.btn.xdb-into", { title: "Save the rows of the query as a table of one of the databases (CREATE TABLE … AS / INSERT INTO … SELECT)", on: { click: () => this.intoTable() } }, "Into table…") : null,
      this.stopBtn = h("button.btn", { title: "Cancel execution", disabled: true, on: { click: () => api("cancel", { conn: this.conn }).catch(() => {}) } }, "■ Stop"),
      h("span.sep"),
      this.modeSeg = h("span.seg",
        h("button.btn.sm.on", { "data-mode": "sql", title: "Edit the SQL text", on: { click: () => this.setMode("sql") } }, ib("sql", "SQL")),
        h("button.btn.sm", { "data-mode": "design", title: "Design the query graphically (like Access)", on: { click: () => this.setMode("design") } }, ib("design", "Design"))),
      h("span.sep"),
      this.schemaSel = h("select.input.sm", { title: "Default schema", on: { change: () => this.changeSchema() } }),
      h("label.lbl-inline", "Rows:", this.limitSel = h("select.input.sm",
        ["1000", "5000", "20000", "100000"].map((v) => h("option", { value: v, selected: v === "5000" }, Number(v).toLocaleString("en-US"))))),
      h("label.chk", this.acChk = h("input", { type: "checkbox", checked: c?.autocommit !== false, on: { change: () => this.setAutocommit() } }), "Autocommit"),
      this.txBtns = h("span.txbtns",
        h("button.btn.sm", { on: { click: () => this.tx("commit") } }, "Commit"),
        h("button.btn.sm", { on: { click: () => this.tx("rollback") } }, "Rollback")),
      h("span.spacer"),
      h("button.btn.sm", { title: "Copy the SQL (selection or all) as code of a programming language (Ctrl+Shift+C = default language)", on: { click: (e) => this.copyAsMenu(e) } }, ib("copy", "Copy as ▾")),
      h("button.btn.sm", { title: "Paste SQL taken out of program code (Ctrl+Shift+V = default language)", on: { click: (e) => this.pasteFromMenu(e) } }, ib("paste", "Paste from ▾")),
      h("button.btn.sm", { title: "Format the SQL (selection or all) with the formatting settings (Ctrl+Shift+F)", on: { click: () => this.format() } }, "{ } Format"),
      h("span.split-btn",
        h("button.btn.sm.ob-open", { title: "Open a .sql file into this editor (recently used files on the left)", on: { click: () => this.openFile() } }, "Open…"),
        h("button.btn.sm.split-arrow.ob-recent", { title: "Recently used files", on: { click: (e) => this.recentMenu(e) } }, "▾")),
      h("span.split-btn",
        h("button.btn.sm.ob-save", { title: "Save the SQL into its file (Ctrl+S)", on: { click: () => this.saveFile() } }, "Save"),
        h("button.btn.sm.split-arrow.ob-saveas", { title: "Save as… / download", on: { click: (e) => this.saveMenu(e) } }, "▾")),
    );
    const split = h("div.vsplit");
    const top = h("div.vs-top");
    const handle = h("div.vs-handle");
    const bottom = h("div.vs-bottom");
    split.append(top, handle, bottom);
    this.page.append(tb, split);
    makeSplitter(handle, top, split);
    this.mode = "sql";
    this.vsTop = top;
    this.edHost = h("div.q-host");
    this.dzHost = h("div.q-host.design", { style: { display: "none" } });
    top.append(this.edHost, this.dzHost);
    this.edHost.addEventListener("keydown", (e) => {
      // the results shown below: the last export again, to its folder (Ctrl+Alt+Shift+E – also from the editor)
      if ((e.ctrlKey || e.metaKey) && e.altKey && e.shiftKey && (e.key === "E" || e.key === "e")) {
        e.preventDefault(); e.stopPropagation();
        const g = this.results?.activeGrid?.();
        if (g) g.quickExport(); else toast("Run the query first – then Ctrl+Alt+Shift+E exports its results", "info");
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "C" || e.key === "c")) { e.preventDefault(); e.stopPropagation(); this.copyAs(defaultLanguageId()); }
      else if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "V" || e.key === "v")) { e.preventDefault(); e.stopPropagation(); this.pasteFrom(defaultLanguageId()); }
    }, true);
    this.dzHost.addEventListener("keydown", (e) => {
      if (((e.ctrlKey || e.metaKey) && e.key === "Enter") || e.key === "F9" || e.key === "F5") { e.preventDefault(); this.run("all"); }
    });
    this.editor = new SqlEditor(this.edHost, {
      value: sql,
      complete: (text, pos) => api("complete", { conn: this.conn, text, pos, schema: this.schemaSel.value || null }),
      onRun: (mode) => this.run(mode),
      onSave: () => this.saveFile(),
      onNote: (msg, kind) => setStatus(msg, kind === "error" ? "error" : "ok"),
      onChange: () => { if (!this.dirty) { this.dirty = true; this.setTitle(this.title, true); } },
    });
    this.results = new ResultsPanel(bottom, connId);
    this.txBtns.style.display = this.acChk.checked ? "none" : "";
    this.ready = this.init();
  }
  async init() {
    const c = state.conns.get(this.conn);
    const w = await words(this.conn);
    this.editor.setWords(w.keywords, w.functions);
    if (c?.supports_schemas && c.driver !== "xdb") {      // (cross-database: every table has the alias of its database)
      try {
        const schemas = await api("tree", { conn: this.conn, node: { kind: "conn" } });
        this.schemaSel.append(...schemas.map((s) => h("option", { value: s.schema, selected: s.default }, s.schema)));
        if (this._wantSchema && schemas.some((s) => s.schema === this._wantSchema) && this.schemaSel.value !== this._wantSchema) {
          this.schemaSel.value = this._wantSchema;
          this.changeSchema();
        }
      } catch { /* ignore */ }
    } else this.schemaSel.style.display = "none";
    if (!state.restoring) setTimeout(() => this.editor.focus(), 50);
  }
  getState() {
    return { type: "query", conn: this.conn, title: this.title, sql: this.editor.value, mode: this.mode, dirty: !!this.dirty,
      fileName: this.fileName || null, filePath: this.filePath || null, schema: this.schemaSel.value || null, limit: this.limitSel.value,
      cursor: this.editor.selection, layout: this.mode === "design" && this.designer ? this.designer.layout() : null, params: this.params || null };
  }
  format() {
    if (this.mode !== "sql") { toast("Switch to the SQL view to format the text", "info"); return; }
    this.editor.transform((t) => formatSql(t, getFormatOptions()));
  }
  onActivate() { setTimeout(() => this.editor.focus(), 0); }
  async onClose() {
    if (this.dirty && this.editor.value.trim() && !(await confirmDlg("Close query", "The query is not saved. Close anyway?", "Close", true))) return false;
    const rids = this.results.clear();
    if (rids.length) api("close_result", { conn: this.conn, rids }).catch(() => {});
    return true;
  }
  async changeSchema() {
    try { await api("schema", { conn: this.conn, schema: this.schemaSel.value }); setStatus(`Default schema: ${this.schemaSel.value}`); }
    catch (e) { toast(e.message, "error"); }
  }
  async setAutocommit() {
    try {
      const info = await api("tx", { conn: this.conn, action: "autocommit", value: this.acChk.checked });
      state.conns.set(this.conn, { ...state.conns.get(this.conn), ...info });
      this.txBtns.style.display = this.acChk.checked ? "none" : "";
      updateConnInfo(this.conn);
    } catch (e) { toast(e.message, "error"); }
  }
  async tx(action) {
    try { await api("tx", { conn: this.conn, action }); this.results.log(action.toUpperCase() + " done.", "ok"); }
    catch (e) { toast(e.message, "error"); }
  }
  /** cross-database: the rows of the query (selection or the statement at the cursor) into a new or an existing table */
  async intoTable() {
    const [s0, e0] = this.editor.selection;
    let sql = e0 > s0 ? this.editor.value.slice(s0, e0) : this.editor.value;
    sql = sql.trim().replace(/;\s*$/, "");
    if (!/^(SELECT|WITH|VALUES)\b/i.test(sql.replace(/^(\s*(--[^\n]*\n|\/\*[\s\S]*?\*\/))*\s*/, ""))) {
      toast("Write (or select) one SELECT – its rows go into the table", "error", 5000);
      return;
    }
    let dbs = [];
    try { dbs = await api("tree", { conn: this.conn, node: { kind: "conn" } }); } catch (e) { toast(e.message, "error"); return; }
    const qid = (n) => (/^[A-Za-z_][A-Za-z0-9_$]*$/.test(n) ? n : `"${n.replace(/"/g, '""')}"`);
    const dbSel = h("select.input", dbs.map((d) => h("option", { value: d.schema }, d.label)));
    const name = h("input.input.it-name", { placeholder: "name of the new table", spellcheck: false });
    const existing = h("select.input.it-table");
    const mode = { v: "new" };
    const radios = h("div.tool-radios", [["new", "A new table", "CREATE TABLE … AS SELECT – the types of the columns come from the source columns"],
      ["append", "Add the rows to an existing table", "INSERT INTO … SELECT – the columns of the query in the order of the table"]].map(([v, l, hint]) =>
      h(`label.tool-radio${v === "new" ? ".on" : ""}`, h("input", { type: "radio", name: "it-mode", value: v, checked: v === "new", on: { change: () => { mode.v = v; draw(); } } }), h("span", h("b", l), h("small", hint)))));
    const loadTables = async () => {
      existing.replaceChildren(h("option", { value: "" }, "…"));
      try {
        const r = await api("tree", { conn: this.conn, node: { kind: "folder", otype: "table", schema: dbSel.value } });
        existing.replaceChildren(...r.map((x) => h("option", { value: x.obj.name }, x.obj.name)));
      } catch { existing.replaceChildren(); }
    };
    const preview = h("pre.it-sql");
    const target = () => `${dbSel.value}.${mode.v === "new" ? qid(name.value.trim() || "NEW_TABLE") : qid(existing.value || "TABLE")}`;
    const draw = () => {
      radios.querySelectorAll(".tool-radio").forEach((x) => x.classList.toggle("on", x.querySelector("input").checked));
      name.parentElement.hidden = mode.v !== "new";
      existing.parentElement.hidden = mode.v !== "append";
      preview.textContent = (mode.v === "new" ? `CREATE TABLE ${target()} AS\n` : `INSERT INTO ${target()}\n`) + sql;
    };
    dbSel.addEventListener("change", () => { loadTables().then(draw); draw(); });
    name.addEventListener("input", draw);
    existing.addEventListener("change", draw);
    const body = h("div.it-dlg", h("label.field", h("span", "Database"), dbSel), radios,
      h("label.field", h("span", "Table"), name), h("label.field", h("span", "Table"), existing),
      h("div.muted.small", "The statement that will run (the rows are read first, then written in one transaction):"), preview);
    await loadTables();
    draw();
    modal({
      title: "Rows of the query into a table", width: 640, cls: "it-modal", body,
      buttons: [{ label: "Cancel" }, { label: "Run", primary: true, click: async () => {
        if (mode.v === "new" && !name.value.trim()) { toast("Name of the new table", "error"); return false; }
        if (mode.v === "append" && !existing.value) { toast("Choose the table", "error"); return false; }
        const text = preview.textContent;
        try {
          const old = this.results.clear();
          const res = await api("query", { conn: this.conn, sql: text, mode: "all", close: old, limit: 1000 });
          this.results.showResults(res.statements, `q:${this.conn}`);
          const st = res.statements[0];
          if (st?.error) { toast(st.error.split("\n")[0], "error", 8000); return false; }
          const msg = st?.results?.[0]?.message || "Done";
          toast(msg.split("\n")[0], "ok", 7000);
          setStatus(msg.split("\n")[0], "ok");
          refreshConnTree(this.conn);
        } catch (e) { toast(e.message, "error", 8000); return false; }
      } }],
    });
  }

  /** a connection to CSV / workbook files with changes allowed: before a statement that changes data, a file that
   *  another program has open (or changed meanwhile) is named – the change could not be written */
  async fileCheck(text) {
    const c = state.conns.get(this.conn);
    if (!(c?.driver === "csv" || c?.driver === "excel") || !c.params?.write) return true;
    const sql = text.replace(/--[^\n]*/g, " ").replace(/\/\*[\s\S]*?\*\//g, " ").replace(/'(?:[^']|'')*'/g, "''");
    if (!/\b(insert|update|delete|merge|replace|create|alter|drop)\b/i.test(sql)) return true;
    let r = null;
    try { r = await api("filedb/status", { conn: this.conn, sql }); } catch { return true; }
    const busy = r?.busy || [];
    if (!busy.length && !r?.changed) return true;
    const what = busy.length ? busy.map(([f, prog]) => `${f} is open in ${prog}`).join(", ") : "A file of this connection was changed by another program after it was read";
    return await confirmDlg("A file is in use", `${what} – the change can not be written to the file until ${busy.length ? "it is closed there" : "the data is read again (reconnect)"}. Run the statement anyway?`, "Run anyway", true);
  }

  async run(mode) {
    if (this.running) return;
    this.editor.commitAliasEdit();
    const [s, e] = this.editor.selection;
    const hasSel = e > s;
    const text = hasSel ? this.editor.value.slice(s, e) : this.editor.value;
    if (!text.trim()) return;
    const runMode = hasSel ? "all" : mode;
    // :parameters → ask for their values (remembered for this query)
    let params = null;
    try {
      const pn = await api("query_params", { conn: this.conn, sql: text, mode: runMode, pos: this.editor.cursor - (hasSel ? s : 0) });
      if (pn.errors?.length) {
        // the SQL is not valid: say so and do not ask for the parameters
        const off = hasSel ? s : 0;
        const errs = pn.errors.map((x) => ({ ...x, start: x.start + off, end: x.end + off, elapsed: 0,
          error: `${x.error}\n(checked before asking for the parameters – the query was not run)` }));
        this.editor.mark(errs[0].start, errs[0].end, "error");
        const old = this.results.clear();
        if (old.length) api("close_result", { conn: this.conn, rids: old }).catch(() => {});
        this.results.showResults(errs, `q:${this.conn}`);
        setStatus(`SQL is not valid: ${pn.errors[0].error.split("\n")[0]}`, "error");
        toast(`The SQL is not valid – ${pn.errors[0].error.split("\n")[0]}`, "error", 5000);
        return;
      }
      if (pn.names.length) {
        const r = await askParams(pn.names, this.params, pn.types || {}, this.conn);
        if (!r) return;
        this.params = r.saved;
        params = r.values;
      }
    } catch { /* the query itself reports problems */ }
    if (!(await this.fileCheck(text))) return;
    this.running = true;
    this.setBusy(true);
    this.stopBtn.disabled = false;
    const t0 = performance.now();
    setStatus("Running…", "busy");
    const close = this.results.clear();
    try {
      const res = await api("query", {
        conn: this.conn, sql: text, mode: runMode, pos: this.editor.cursor, offset: hasSel ? s : 0,
        limit: +this.limitSel.value, close, params,
      });
      const sts = res.statements;
      if (!sts.length) { setStatus("No statement to run"); return; }
      const err = sts.find((x) => x.error);
      if (err) this.editor.mark(err.start, err.end, "error");
      else if (sts.length === 1) this.editor.mark(sts[0].start, sts[0].end, "run");
      else this.editor.mark(null);
      this.results.showResults(sts, `q:${this.conn}`);
      setStatus(err ? `Error: ${err.error.split("\n")[0]}` : `Executed ${sts.length} statement${sts.length === 1 ? "" : "s"} in ${((performance.now() - t0) / 1000).toFixed(2)} s`, err ? "error" : "ok");
      if (res.ddl) refreshConnTree(this.conn);
    } catch (e2) {
      this.results.log(e2.message, "error");
      setStatus(e2.message, "error");
    } finally {
      this.running = false;
      this.setBusy(false);
      this.stopBtn.disabled = true;
    }
  }
  async explain() {
    try {
      this.editor.commitAliasEdit();
      const res = await api("explain", { conn: this.conn, sql: this.editor.value, pos: this.editor.cursor });
      this.results.clear();
      this.results.showResults([{ sql: "Execution plan", results: res.results, elapsed: 0 }], null);
    } catch (e) { toast(e.message, "error"); }
  }
  // ------------------------------------------------------------------ design view
  async setMode(mode, quiet = false) {
    if (mode === this.mode) return;
    if (mode === "design") {
      if (!this.designer) {
        this.designer = new QueryDesigner(this.dzHost, {
          conn: this.conn, getSchema: () => this.schemaSel.value || null, joinIndent: () => getFormatOptions().joinIndent,
          onChange: (sql) => {
            if (getSettings().formatOnDesign && sql) sql = formatSql(sql, getFormatOptions());
            this._designSql = sql;
            this.editor.value = sql;
            if (!this.dirty) { this.dirty = true; this.setTitle(this.title, true); }
          },
        });
      }
      this.editor.commitAliasEdit();
      const text = this.editor.value;
      if (text !== this._designSql) {
        try {
          await this.designer.loadSql(text);
          this._designSql = text;
        } catch (e) {
          if (quiet) return;
          const ok = await confirmDlg("Design view", `This query cannot be shown in the design view: ${e.message} `
            + "Start a new, empty design? The SQL text is replaced only when you change the design.", "New design");
          if (!ok) return;
          this.designer.setModel(emptyModel());
          this._designSql = text;
        }
      }
      this.edHost.style.display = "none";
      this.dzHost.style.display = "";
      // the design view needs more room: give the top pane ~65 % (restored when going back to SQL)
      this._sqlTopStyle = this.vsTop.getAttribute("style") || "";
      this.vsTop.style.flex = "0 0 70%";
      this.vsTop.style.height = "";
      requestAnimationFrame(() => this.designer.drawLines());
    } else {
      this.dzHost.style.display = "none";
      this.edHost.style.display = "";
      if (this._sqlTopStyle !== undefined) this.vsTop.setAttribute("style", this._sqlTopStyle);
      setTimeout(() => this.editor.focus(), 0);
    }
    this.mode = mode;
    for (const b of this.modeSeg.children) b.classList.toggle("on", b.dataset.mode === mode);
  }

  // ------------------------------------------------------------------ copy as / paste from code
  sqlForCopy() {
    const [s, e] = this.editor.selection;
    return this.mode === "sql" && e > s ? this.editor.value.slice(s, e) : this.editor.value;
  }
  copyAsMenu(ev) {
    const r = ev.currentTarget.getBoundingClientRect();
    const def = defaultLanguageId();
    const langs = getLanguages().filter((l) => l.enabled);
    contextMenu(r.left, r.bottom + 2, [
      ...langs.map((l) => ({ label: l.name, kbd: l.id === def ? "Ctrl+Shift+C" : "", click: () => this.copyAs(l.id) })),
      "-", { icon: ib("settings"), label: "Languages…", click: () => openSettings("languages") }]);
  }
  pasteFromMenu(ev) {
    const r = ev.currentTarget.getBoundingClientRect();
    const def = defaultLanguageId();
    const langs = getLanguages().filter((l) => l.enabled);
    contextMenu(r.left, r.bottom + 2, [
      { label: "Detect automatically", click: () => this.pasteFrom(null) }, "-",
      ...langs.map((l) => ({ label: l.name, kbd: l.id === def ? "Ctrl+Shift+V" : "", click: () => this.pasteFrom(l.id) })),
      "-", { icon: ib("settings"), label: "Languages…", click: () => openSettings("languages") }]);
  }
  async copyAs(id) {
    const lang = getLanguages().find((l) => l.id === id);
    const sql = this.sqlForCopy();
    if (!lang) { toast("No programming language is set up", "error"); return; }
    if (!sql.trim()) { toast("There is no SQL to copy", "info"); return; }
    const ok = await writeClipboard(toCode(sql, lang));
    toast(ok ? `Copied as ${lang.name}` : "The clipboard is not available", ok ? "ok" : "error");
  }
  async pasteFrom(id) {
    const lang = id ? getLanguages().find((l) => l.id === id) : null;
    const code = await readClipboard(lang ? `Paste from ${lang.name}` : "Paste from code");
    if (code === null || code === undefined) return;
    let sql = null, name = lang?.name;
    if (lang) sql = fromCode(code, lang);
    else { const d = detectFromCode(code); if (d) { sql = d.sql; name = d.lang.name; } }
    if (sql === null) { toast(lang ? `No ${lang.name} string literal found in the clipboard` : "No string literal of a known language found", "error"); return; }
    if (this.mode !== "sql") await this.setMode("sql");
    const [s, e] = this.editor.selection;
    this.editor.insert(sql, s, e);
    toast(`Pasted from ${name}`, "ok");
  }

  async openFile() {
    const r = await fileDialog({ mode: "open", path: this.filePath || "" });
    if (r === "upload") this.uploadFile();
    else if (r) this.loadPath(r);
  }
  async recentMenu(ev) {
    const rect = ev.currentTarget.getBoundingClientRect();
    const files = await recentFiles();
    contextMenu(rect.left, rect.bottom + 2, [
      ...(files.length ? files.slice(0, 12).map((f) => ({ label: f.name, kbd: f.dir, icon: iconEl("sql"), disabled: !f.exists, click: () => this.loadPath(f.path) }))
        : [{ label: "(no recently used files)", disabled: true }]),
      "-",
      { label: "Browse…", click: () => this.openFile() },
      { label: "Upload from this computer…", click: () => this.uploadFile() },
    ]);
  }
  async loadPath(path) {
    if (this.dirty && this.editor.value.trim() && !(await confirmDlg("Open file", "The SQL in this editor has not been saved. Replace it with the file?", "Open"))) return;
    try {
      const r = await api("files/read", { path });
      await this.setMode("sql");
      this.editor.value = r.text;
      this.fileName = r.name;
      this.filePath = r.path;
      this.dirty = false;
      this.setTitle(r.name);
      this.btn.title = r.path;
    } catch (e) { toast(e.message, "error"); }
  }
  uploadFile() {
    this.setMode("sql");
    const inp = h("input", { type: "file", accept: ".sql,.txt" });
    inp.addEventListener("change", async () => {
      const f = inp.files[0];
      if (!f) return;
      this.editor.value = await f.text();
      this.fileName = f.name;
      this.filePath = null;
      this.dirty = false;
      this.setTitle(f.name);
    });
    inp.click();
  }
  saveMenu(ev) {
    const rect = ev.currentTarget.getBoundingClientRect();
    contextMenu(rect.left, rect.bottom + 2, [
      { label: "Save", kbd: "Ctrl+S", click: () => this.saveFile() },
      { label: "Save as…", click: () => this.saveFile(true) },
      "-",
      { label: "Download…", click: () => this.downloadFile() },
    ]);
  }
  async saveFile(as = false) {
    let target = !as && this.filePath ? { path: this.filePath, overwrite: true } : null;
    if (!target) {
      target = await fileDialog({ mode: "save", name: this.fileName || (this.title.replace(/[^\w-]+/gi, "_") + ".sql"), path: this.filePath || "" });
      if (!target) return;
    }
    try {
      this.editor.commitAliasEdit();
      const r = await api("files/write", { path: target.path, text: this.editor.value, overwrite: target.overwrite });
      if (r.exists) { toast("The file already exists", "error"); return; }
      this.fileName = r.name;
      this.filePath = r.path;
      this.dirty = false;
      this.setTitle(r.name);
      this.btn.title = r.path;
      toast(`Saved ${r.path}`, "ok", 2000);
    } catch (e) { toast(e.message, "error"); }
  }
  downloadFile() {
    this.editor.commitAliasEdit();
    const name = this.fileName || (this.title.replace(/[^\w-]+/gi, "_") + ".sql");
    download(name, this.editor.value, "text/plain;charset=utf-8");
  }
}

// ------------------------------------------------------------------ table / view tab
function put(el, ...kids) { el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return el; }

class TableTab extends Tab {
  constructor(connId, obj, initialSub) {
    super({ title: obj.name, icon: KIND_ICON[obj.type] || "T", kind: obj.type, conn: connId });
    this.obj = obj;
    this.isTable = obj.type === "table";
    this.sub = h("div.subtabs");
    this.sub.append(formBar(this, obj.type, obj, obj.schema));
    this.pages = h("div.subpages");
    this.page.append(this.sub, this.pages);
    this.dataPage = h("div.data-page");
    this.mainHost = h("div.dp-main");
    this.dpHandle = h("div.vs-handle.dp-handle");
    this.detailWrap = h("div.dp-detail");
    this.dataPage.append(this.mainHost, this.dpHandle, this.detailWrap);
    makeSplitter(this.dpHandle, this.mainHost, this.dataPage, 0.55);
    this.mainHost.style.flexBasis = "";
    const snapshot = TableTab.adopting;      // (a tab moved from another window: its data, view and changes)
    TableTab.adopting = null;
    this.view = new DataView(this.mainHost, {
      conn: connId, obj, snapshot,
      onTitle: () => this.updateTitle(),
      onOpenDetail: (spec) => this.openDetail(spec),
    });
    this._sub("Data", this.dataPage);
    this.structHost = h("div.struct-host");
    this._sub(this.isTable ? "Structure" : "Columns", this.structHost, () => {
      this.struct ||= new StructureEditor(this.structHost, {
        conn: connId, obj,
        onApplied: (renamed, related) => {
          refreshConnTree(connId);
          refreshRelated(connId, related, this);
          if (renamed) { closeTab(this); openObject(connId, { ...obj, name: normName(connId, renamed) }); return; }
          this.view.load({ force: true });
        },
      });
    });
    if (!this.isTable) {
      this.defHost = h("div.def-host");
      this._sub("Definition", this.defHost, () => this.loadDefinition());
    }
    this.ddlHost = h("div.ddl-host");
    this._sub("DDL", this.ddlHost, () => this.loadDdl());
    this.activateSub(initialSub || "Data");
    // a table of a file (CSV, workbook) with changes allowed: warned before editing when another program has the file open
    const drv = state.conns.get(connId)?.driver;
    if ((drv === "csv" || drv === "excel") && state.conns.get(connId)?.params?.write && this.isTable) {
      this.lockBar = h("div.lock-bar", { hidden: true });
      this.dataPage.prepend(this.lockBar);
      this.checkLock = async () => {
        if (!this.page.isConnected) return;
        let r = null;
        try { r = await api("filedb/status", { conn: connId, table: obj.name }); } catch { r = null; }
        const busy = r?.busy || [];
        // it was open elsewhere and is closed now: said for a moment (the bar goes away by itself)
        if (this.lockBusy?.length && !busy.length && !r?.changed) toast(`${this.lockBusy.map(([f]) => f).join(", ")} is closed – changes made here can be written now`, "ok", 5000);
        this.lockBusy = busy;
        this.lockBar.hidden = !busy.length && !r?.changed;
        if (busy.length || r?.changed) {
          put(this.lockBar, h("span", "⚠ ", busy.length
            ? `${busy.map(([f, prog]) => `${f} is open in ${prog}`).join(", ")} – changes made here can not be written until it is closed there (that program would overwrite them).`
            : "The file was changed by another program after it was read – reload the data before you change it."),
          h("button.btn.sm", { type: "button", on: { click: () => (r?.changed && !busy.length ? this.view.load({ force: true }).then(this.checkLock) : this.checkLock()) } },
            r?.changed && !busy.length ? "Reload" : "Check again"));
        }
      };
      this.checkLock();
      // every 8 s; while the bar is shown every 3 s – it goes away by itself soon after the file is closed there
      let ticks = 0;
      this.lockTimer = setInterval(() => { ticks++; if (state.active === this && (!this.lockBar.hidden || ticks % 3 === 0)) this.checkLock(); }, 3000);
    }
  }
  getState() {
    return { type: "table", conn: this.conn, obj: { name: this.obj.name, type: this.obj.type, schema: this.obj.schema || null },
      sub: this.sub.querySelector(".subtab.active")?.textContent || "Data", where: this.view?.where?.value || "", limit: this.view?.limitSel?.value || null };
  }
  /** the structure of the object was changed from another tab (a related table): show it again. Unsaved changes
   *  are never thrown away – returns what was left as it is */
  refreshStructure() {
    const kept = [];
    if (this.struct) {
      if (this.struct.dirty) kept.push("structure"); else this.struct.load();
    }
    if (this.view) {
      if ((this.view.pending || 0) > 0) kept.push("data"); else this.view.load({ force: true });
    }
    if (this.ddl) {
      if (this.activeSubName() === "DDL") this.loadDdl(); else { this.ddl = null; this.ddlHost.innerHTML = ""; }
    }
    return kept;
  }
  /** replace this tab by a tab with another table (table picker) */
  switchTo(o) { return switchObject(this, o); }

  activeSubName() { return this.sub.querySelector(".subtab.active")?.textContent || "Data"; }
  updateTitle() {
    const dirty = (this.view?.pending || 0) > 0 || (this.detail?.pending || 0) > 0;
    this.setTitle(this.obj.name, dirty);
    this.dirty = dirty;
  }
  _sub(title, el, onShow) {
    const b = h("div.subtab", title);
    const p = h("div.subpage", el);
    b._page = p;
    b._onShow = onShow;
    b.addEventListener("click", () => this.activateSub(title));
    this.sub.append(b);
    this.pages.append(p);
  }
  activateSub(title) {
    for (const b of this.sub.querySelectorAll(":scope > .subtab")) {
      const on = b.textContent === title;
      b.classList.toggle("active", on);
      b._page.classList.toggle("active", on);
      if (on && b._onShow) b._onShow();
    }
  }
  async loadDefinition() {
    if (this.defEd) return;
    const tb = h("div.toolbar",
      h("button.btn.primary", { title: "Save the definition to the database (Ctrl+S)", on: { click: () => this.applyDefinition() } }, "✔ Apply"),
      h("button.btn", { on: { click: async () => { const r = await api("source", { conn: this.conn, obj: this.obj }); this.defEd.value = r.source; } } }, "↻ Reload"),
      h("span.muted", "Changing the view definition changes its columns and data."));
    const host = h("div.def-editor");
    this.defHost.append(tb, host);
    this.defEd = new SqlEditor(host, { complete: (text, pos) => api("complete", { conn: this.conn, text, pos, schema: this.obj.schema }), onSave: () => this.applyDefinition() });
    const w = await words(this.conn);
    this.defEd.setWords(w.keywords, w.functions);
    try { this.defEd.value = (await api("source", { conn: this.conn, obj: this.obj })).source; } catch (e) { toast(e.message, "error"); }
  }
  async applyDefinition() {
    try {
      const r = await api("apply", { conn: this.conn, obj: this.obj, source: this.defEd.value });
      toast(r.message ? "⚠ " + r.message : `View ${this.obj.name} changed`, r.message ? "error" : "ok");
      this.view.load({ force: true });
      this.ddl = null;
      refreshConnTree(this.conn);
    } catch (e) { modal({ title: "Error", body: h("pre.errbox", e.message), buttons: [{ label: "Close" }] }); }
  }
  async loadDdl() {
    try {
      const r = await api("source", { conn: this.conn, obj: this.obj });
      if (!this.ddl) {
        this.ddlHost.innerHTML = "";
        const tb = h("div.toolbar", h("button.btn.sm", { on: { click: () => openQuery(this.conn, this.ddl.value) } }, "Open in SQL editor"),
          h("button.btn.sm", { on: { click: () => navigator.clipboard?.writeText(this.ddl.value) } }, "Copy"));
        const host = h("div.def-editor");
        this.ddlHost.append(tb, host);
        this.ddl = new SqlEditor(host, { value: r.source, readOnly: true });
        const w = await words(this.conn);
        this.ddl.setWords(w.keywords, w.functions);
      } else this.ddl.value = r.source;
    } catch (e) { toast(e.message, "error"); }
  }
  /** open a table that references this one in the lower pane, filtered by the current row */
  async openDetail(spec, snapshot = null) {
    if (this.detail && this.detail.pending && !(await confirmDlg("Detail", "The current detail has unsaved changes. Discard them?", "Discard", true))) return;
    this.closeDetail(true);
    const head = h("div.dp-head", h("span.ico.k-table", "T"), h("b", spec.table),
      h("span.muted", spec.pairs.map(([m, d]) => `${d} = ${this.obj.name}.${m}`).join(", ")),
      h("span.spacer"),
      h("button.btn.sm", { title: "Open in its own tab", on: { click: () => openObject(this.conn, { name: spec.table, type: "table", schema: spec.schema }) } }, "↗ Tab"),
      h("button.ibtn", { title: "Close detail", on: { click: () => this.closeDetail() } }, "✕"));
    const host = h("div.dp-body");
    this.detailWrap.append(head, host);
    this.dataPage.classList.add("has-detail");
    this.mainHost.style.flexBasis = "55%";
    this.detailSpec = spec;
    this.detail = new DataView(host, {
      conn: this.conn, obj: { name: spec.table, type: "table", schema: spec.schema }, compact: true, snapshot,
      onTitle: () => this.updateTitle(), onUnlink: () => this.closeDetail(true),
    });
    await this.detail.ready;
    if (snapshot) { this.detail.linkAs(this.view, spec.pairs, snapshot.match); this.updateTitle(); } else this.detail.linkTo(this.view, spec.pairs);
  }
  closeDetail(silent) {
    if (!this.detail) return;
    const d = this.detail;
    this.detail = null;
    this.detailSpec = null;
    d.opts.onUnlink = null;
    d.destroy();
    this.detailWrap.innerHTML = "";
    this.dataPage.classList.remove("has-detail");
    this.mainHost.style.flexBasis = "";
    if (!silent) this.updateTitle();
  }
  async onClose() {
    const n = this.view.pending + (this.detail?.pending || 0) + (this.struct?.dirty ? 1 : 0);
    if (n && !(await confirmDlg("Close", `${this.obj.name} has unsaved changes. Discard them and close?`, "Discard and close", true))) return false;
    clearInterval(this.lockTimer);
    this.closeDetail(true);
    this.view.destroy();
    return true;
  }
}

// ------------------------------------------------------------------ new table designer
class TableDesignTab extends Tab {
  constructor(connId, schema) {
    super({ title: "New table", icon: "T", kind: "table", conn: connId });
    this.schema = schema;
    const host = h("div.struct-host");
    this.page.append(host);
    this.editor = new StructureEditor(host, {
      conn: connId, obj: null, schema,
      toolbarStart: () => formBar(this, "table", null, schema),
      onCreated: (name, related) => {
        closeTab(this);
        refreshConnTree(connId);
        refreshRelated(connId, related, this);
        openObject(connId, { name: normName(connId, name), type: "table", schema }, "Structure");
      },
    });
  }
}

TableDesignTab.prototype.getState = function () { return { type: "newtable", conn: this.conn, schema: this.schema || null }; };

/** after a structure change: refresh the open tabs of related tables and views (foreign keys, columns that followed a
 *  key, views on changed columns) so they do not show the old structure */
function refreshRelated(connId, related, except) {
  if (!related?.length) return;
  const key = (n) => normName(connId, n || "").toUpperCase();
  const wanted = new Set(related.map((o) => key(o.name)));
  const done = [], kept = [];
  for (const t of state.tabs) {
    if (t === except || !(t instanceof TableTab) || t.conn !== connId || !t.obj || !wanted.has(key(t.obj.name))) continue;
    const k = t.refreshStructure();
    (k.length ? kept : done).push(k.length ? `${t.obj.name} (unsaved ${k.join(" and ")} changes kept)` : t.obj.name);
  }
  if (done.length) toast(`Refreshed the open related tab${done.length === 1 ? "" : "s"}: ${done.join(", ")}`, "info");
  if (kept.length) toast(`Structure changed, not refreshed: ${kept.join(", ")}`, "info");
}

function normName(cid, name) {
  if (/^["`[]/.test(name)) return name.slice(1, -1);
  const d = state.conns.get(cid)?.dialect;
  if (d === "firebird" || d === "oracle") return name.toUpperCase();
  if (d === "postgres") return name.toLowerCase();
  return name;
}

// ------------------------------------------------------------------ code object tab (procedures, functions, triggers ...)
class CodeTab extends Tab {
  constructor(connId, obj, isNew = false) {
    super({ title: obj.name || `new ${TYPE_LABEL[obj.type] || obj.type}`, icon: KIND_ICON[obj.type] || "?", kind: obj.type, conn: connId });
    this.obj = obj;
    this.isNew = isNew;
    this.dirty = false;
    const runnable = RUNNABLE.has(obj.type);
    this.bar = formBar(this, obj.type, isNew ? null : obj, obj.schema);
    const tb = h("div.toolbar",
      this.bar, h("span.sep"),
      this.applyBtn = h("button.btn.primary", { title: "Save to the database (Ctrl+S)", on: { click: () => this.apply() } }, "✔ Apply"),
      h("button.btn", { title: "Reload from the database", on: { click: () => this.load() } }, "↻ Reload"),
      h("button.btn", { on: { click: () => openQuery(this.conn, this.src.value) } }, "Open in SQL editor"),
      h("span.spacer"),
      this.info = h("span.muted"));
    const split = h("div.vsplit");
    const top = h("div.vs-top");
    const handle = h("div.vs-handle");
    const bottom = h("div.vs-bottom");
    split.append(top, handle, bottom);
    this.page.append(tb, split);
    makeSplitter(handle, top, split, runnable ? 0.5 : 0.82);
    // stored procedure: the parameters can also be edited like the columns of a table
    const dialect = state.conns.get(connId)?.dialect;
    let srcHost = top;
    if (obj.type === "procedure" && ParamEditor.supports(dialect)) {
      top.classList.add("code-top");
      srcHost = h("div.code-src");
      const prmHost = h("div.code-params.st-scroll", { style: { display: "none" } });
      const tabSrc = h("div.subtab.active", { "data-tab": "source" }, "Source");
      const tabPrm = h("div.subtab", { "data-tab": "params" }, "Parameters");
      const show = async (which) => {
        tabSrc.classList.toggle("active", which === "source");
        tabPrm.classList.toggle("active", which === "params");
        srcHost.style.display = which === "source" ? "" : "none";
        prmHost.style.display = which === "params" ? "" : "none";
        if (which === "params") await this.params.show();
        else this.src.focus?.();
      };
      tabSrc.addEventListener("click", () => show("source"));
      tabPrm.addEventListener("click", () => show("params"));
      top.append(h("div.subtabs.code-tabs", tabSrc, tabPrm), srcHost, prmHost);
      this.params = new ParamEditor(prmHost, {
        conn: connId, obj, schema: obj.schema, dialect,
        getSource: () => this.src.value,
        setSource: (text) => { this.src.value = text; if (!this.dirty) { this.dirty = true; this.setTitle(this.title, true); } },
        onCommentChange: () => { if (!this.dirty) { this.dirty = true; this.setTitle(this.title, true); } },
      });
      this.showCodeTab = show;
    }
    this.src = new SqlEditor(srcHost, {
      complete: (text, pos) => api("complete", { conn: this.conn, text, pos, schema: obj.schema }),
      onSave: () => this.apply(),
      onChange: () => { if (!this.dirty) { this.dirty = true; this.setTitle(this.title, true); } },
    });
    if (runnable) {
      const callBar = h("div.toolbar.call",
        h("b", "Run:"),
        h("button.btn.primary.sm", { title: "Run the call (Ctrl+Enter)", on: { click: () => this.run() } }, "▶ Run"),
        h("span.muted", "Edit the parameters in the call and run it – the result is shown in the grid."));
      const callHost = h("div.call-editor");
      const resHost = h("div.call-results");
      bottom.append(callBar, callHost, resHost);
      this.call = new SqlEditor(callHost, {
        complete: (text, pos) => api("complete", { conn: this.conn, text, pos, schema: obj.schema }),
        onRun: () => this.run(),
      });
      this.results = new ResultsPanel(resHost, connId);
    } else {
      this.msg = h("div.messages");
      bottom.append(h("div.subtabs", h("div.subtab.active", "Messages")), this.msg);
    }
    this.ready = this.init();
  }
  getState() {
    return { type: "code", conn: this.conn, obj: { name: this.obj.name, type: this.obj.type, schema: this.obj.schema || null },
      isNew: !!this.isNew, source: this.dirty || this.isNew ? this.src.value : null, call: this.call?.value || null };
  }
  async init() {
    const w = await words(this.conn);
    this.src.setWords(w.keywords, w.functions);
    this.call?.setWords(w.keywords, w.functions);
    if (this.isNew) {
      const r = await api("new_template", { conn: this.conn, otype: this.obj.type, schema: this.obj.schema });
      if (!this.src.value) this.src.value = r.source;
    } else await this.load();
  }
  async load() {
    try {
      const r = await api("source", { conn: this.conn, obj: this.obj });
      this.src.value = r.source;
      this.dirty = false;
      this.setTitle(this.title);
      if (this.call && r.call_sql && !this.call.value) this.call.value = r.call_sql;
      this.ddlMode = !r.editable;
      this.info.textContent = r.editable ? "" : "Object DDL – the edited statements are executed as a script";
      this.applyBtn.textContent = r.editable ? "✔ Apply" : "▶ Execute DDL";
    } catch (e) { toast(e.message, "error"); }
  }
  log(text, kind) {
    if (this.results) this.results.log(text, kind);
    else this.msg.prepend(h(`div.msg.${kind}`, h("span.time", new Date().toLocaleTimeString("en-US")), h("pre", text)));
  }
  async apply() {
    if (this.ddlMode) {
      try {
        const r = await api("query", { conn: this.conn, sql: this.src.value, mode: "all" });
        const bad = r.statements.find((x) => x.error);
        this.log(bad ? "✖ " + bad.error : `✔ Executed ${r.statements.length} statement${r.statements.length === 1 ? "" : "s"}.`, bad ? "error" : "ok");
        if (!bad) { this.dirty = false; this.setTitle(this.title); refreshConnTree(this.conn); }
      } catch (e) { this.log("✖ " + e.message, "error"); }
      return;
    }
    try {
      const obj = this.isNew ? { ...this.obj, name: null } : this.obj;
      const extra = this.params ? { param_comments: this.params.pendingComments(), proc_name: this.params.procName() } : {};
      const r = await api("apply", { conn: this.conn, obj, source: this.src.value, ...extra });
      this.params?.applied();
      this.log(r.message ? "⚠ " + r.message : "✔ Applied successfully.", r.message ? "error" : "ok");
      if (this.isNew) {
        const m = this.src.value.match(/CREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?(?:\w+\s+)*?(?:PROCEDURE|FUNCTION|TRIGGER|VIEW|PACKAGE(?:\s+BODY)?|SEQUENCE|TYPE|EVENT|DOMAIN|EXCEPTION|SYNONYM)\s+(?:[\w"`[\]]+\.)?["`[]?([\w$#]+)/i);
        if (m) { this.obj.name = m[1]; this.isNew = false; }
      }
      this.dirty = false;
      this.setTitle(this.obj.name || this.title);
      refreshConnTree(this.conn);
      if (this.obj.name) { const nb = formBar(this, this.obj.type, this.obj, this.obj.schema); this.bar.replaceWith(nb); this.bar = nb; }
    } catch (e) { this.log("✖ " + e.message, "error"); toast("Apply failed", "error"); }
  }
  async run() {
    const sql = this.call.value;
    this.setBusy(true);
    try {
      this.results.clear();
      const res = await api("query", { conn: this.conn, sql, mode: "all", limit: 20000 });
      this.results.showResults(res.statements, `p:${this.conn}:${this.obj.name}`);
    } catch (e) { this.results.log(e.message, "error"); }
    finally { this.setBusy(false); }
  }
  async onClose() {
    if (this.dirty && !(await confirmDlg("Close", "The changes are not applied. Close anyway?", "Close", true))) return false;
    return true;
  }
}

// ------------------------------------------------------------------ domain (form editor)
class DomainEditorTab extends Tab {
  constructor(connId, obj, schema) {
    super({ title: obj?.name || "new domain", kind: "domain", conn: connId });
    this.obj = obj ? { ...obj } : { name: null, type: "domain", schema };
    this.isNew = !obj;
    const host = h("div.struct-host");
    this.page.append(host);
    this.ed = new DomainEditor(host, {
      conn: connId, name: obj?.name || null, schema: schema || obj?.schema || null,
      toolbarStart: () => formBar(this, "domain", this.isNew ? null : this.obj, this.obj.schema),
      onTitle: (t, dirty) => { this.dirty = dirty && !this.isNew; this.setTitle(t, dirty); },
      onSaved: (name) => {
        refreshConnTree(connId);
        if (name) { this.obj.name = normName(connId, name); this.isNew = false; } else closeTab(this);
      },
    });
  }
  getState() { return { type: "domain", conn: this.conn, obj: this.isNew ? null : this.obj, schema: this.obj.schema || null }; }
  async onClose() {
    if (this.ed.orig && this.ed.dirty() && !(await confirmDlg("Close", "The changes are not applied. Close anyway?", "Close", true))) return false;
    return true;
  }
}

// ------------------------------------------------------------------ object editors (Editors menu)
const EDITOR_TYPES = ["table", "view", "materialized view", "procedure", "function", "trigger", "sequence", "domain", "package", "type",
  "exception", "synonym", "event", "index"];
const CAP = (t) => (TYPE_LABEL[t] || t).replace(/^./, (c) => c.toUpperCase());

/** object picker + "New…" for the toolbar of an object form (same type; tables also list views) */
function formBar(tab, type, obj, schema) {
  const c = state.conns.get(tab.conn);
  const types = DATA_TYPES.has(type) ? ["table", "view", "materialized view"].filter((t) => !c?.object_types || c.object_types.includes(t)) : [type];
  const sc = schema ?? obj?.schema ?? c?.default_schema ?? null;
  return objectBar({
    conn: tab.conn, types, schema: sc, current: obj ? { name: obj.name, type: obj.type } : null, newType: TYPE_LABEL[type] || type,
    onPick: (o) => switchObject(tab, o),
  });
}

/** the form a double-click in the navigator opens */
function makeObjectTab(cid, obj, sub) {
  if (obj.type === "domain" && state.conns.get(cid)?.domain_editor) return new DomainEditorTab(cid, obj, obj.schema);
  if (DATA_TYPES.has(obj.type)) return new TableTab(cid, obj, sub);
  return new CodeTab(cid, obj);
}

/** show another object in the same tab (object picker) */
async function switchObject(tab, o) {
  const target = { name: o.name, type: o.type, schema: o.schema ?? tab.obj?.schema ?? null };
  const existing = findTab((t) => t !== tab && t.obj && t.conn === tab.conn && t.obj.name === target.name && t.obj.type === target.type && !(t instanceof QueryTab));
  if (existing) { activate(existing); return; }
  if (!(await tab.onClose())) return;
  const sub = tab instanceof TableTab && tab.activeSubName() === "Structure" && target.type === "table" ? "Structure" : "Data";
  replaceTab(tab, makeObjectTab(tab.conn, target, sub));
}

/** Editors menu: choose an object of a type (or create one) and open the same form as in the navigator */
function openEditor(cid, otype) {
  const c = state.conns.get(cid);
  const schema = c?.default_schema ?? null;
  chooseObjectDialog({
    title: `${CAP(otype)} editor`, conn: cid, types: [otype], schema,
    newLabel: `＋ New ${TYPE_LABEL[otype] || otype}…`,
    onPick: (o) => openObject(cid, o),
    onNew: () => newObject(cid, otype, schema),
  });
}

function makeSplitter(handle, top, container, ratio = 0.45) {
  top.style.flexBasis = ratio * 100 + "%";
  handle.addEventListener("mousedown", (e) => {
    e.preventDefault();
    const r = container.getBoundingClientRect();
    document.body.classList.add("resizing-v");
    const move = (ev) => { top.style.flexBasis = Math.max(60, Math.min(r.height - 80, ev.clientY - r.top)) + "px"; };
    const up = () => { document.body.classList.remove("resizing-v"); document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  });
}

// =====================================================================================
// open helpers
// =====================================================================================
function openQuery(connId, sql = "") {
  const c = state.conns.get(connId);
  if (!c?.connected) { toast("Connect to the database first", "error"); return; }
  return addTab(new QueryTab(connId, sql));
}

function openObject(connId, obj, asCode = false) {
  const sub = typeof asCode === "string" ? asCode : null;
  if (sub) asCode = false;
  const domainForm = obj.type === "domain" && !asCode && state.conns.get(connId)?.domain_editor;
  const Cls = domainForm ? DomainEditorTab : DATA_TYPES.has(obj.type) && !asCode ? TableTab : CodeTab;
  const same = findTab((t) => t instanceof Cls && t.conn === connId && t.obj && t.obj.name === obj.name && t.obj.type === obj.type && (t.obj.schema || null) === (obj.schema || null));
  if (same) { activate(same); if (sub && same.activateSub) same.activateSub(sub); return same; }
  return addTab(Cls === TableTab ? new TableTab(connId, obj, sub) : Cls === DomainEditorTab ? new DomainEditorTab(connId, obj, obj.schema) : new CodeTab(connId, obj));
}

function newObject(connId, otype, schema) {
  if (otype === "table") return addTab(new TableDesignTab(connId, schema));
  if (otype === "domain" && state.conns.get(connId)?.domain_editor) return addTab(new DomainEditorTab(connId, null, schema));
  return addTab(new CodeTab(connId, { name: null, type: otype, schema }, true));
}

/** jump from a foreign key value to the referenced row (opens the table first if needed) */
async function fkJump(connId, fk, match, schema) {
  const tab = openObject(connId, { name: fk.table, type: "table", schema: fk.schema || schema || null }, "Data");
  if (!tab) return;
  const ok = await tab.view.locate(match);
  if (ok) setStatus(`Related row: ${fk.table} (${Object.entries(match).map(([k, v]) => `${k} = ${v}`).join(", ")})`, "ok");
}

/** link an already open table tab as detail of the given master DataView */
async function linkTabDialog(master) {
  const tabs = state.tabs.filter((t) => t instanceof TableTab && t.conn === master.conn && t.view !== master);
  if (!tabs.length) { toast("First open the table or view that should be the detail in another tab", "info", 5000); return; }
  const tabSel = h("select.input", tabs.map((t, i) => h("option", { value: i }, t.obj.name)));
  const pairsEl = h("div.pairs");
  const mcols = master.grid.cols.slice(0, master.grid.nb).map((c) => c.name);
  const addPair = (m = "", d = "") => {
    const t = tabs[+tabSel.value];
    const dcols = t.view.grid.cols.slice(0, t.view.grid.nb).map((c) => c.name);
    const ms = h("select.input.sm", mcols.map((c) => h("option", { value: c, selected: c === m }, c)));
    const ds = h("select.input.sm", dcols.map((c) => h("option", { value: c, selected: c === d }, c)));
    pairsEl.append(h("div.pair", ms, h("span", "→"), ds, h("button.ibtn", { on: { click: (e) => e.target.parentElement.remove() } }, "✕")));
  };
  const propose = async () => {
    pairsEl.innerHTML = "";
    const t = tabs[+tabSel.value];
    let fks = [];
    try { fks = (await api("foreign_keys", { conn: master.conn, obj: t.obj })).fks; } catch { /* ignore */ }
    const fk = fks.find((f) => f.ref_table.toLowerCase() === master.obj.name.toLowerCase());
    if (fk) fk.ref_columns.forEach((rc, i) => addPair(rc, fk.columns[i]));
    else {
      const dcols = t.view.grid.cols.slice(0, t.view.grid.nb).map((c) => c.name.toLowerCase());
      const guess = mcols.find((c) => dcols.includes(c.toLowerCase())) || mcols[0];
      addPair(guess, t.view.grid.cols.find((c) => c.name.toLowerCase() === guess?.toLowerCase())?.name);
    }
  };
  tabSel.addEventListener("change", propose);
  await propose();
  modal({
    title: `Master–detail: ${master.obj.name} → …`, width: 560,
    body: h("div.link-dlg", h("label.field", h("span", "Detail tab"), tabSel), h("div.field", h("span", "Column pairs (master → detail)"), pairsEl),
      h("button.btn.sm", { on: { click: () => addPair() } }, "+ Column pair"),
      h("p.muted", "When you move to another row in the master, the detail is filtered on the server automatically.")),
    buttons: [{ label: "Cancel" }, { label: "Link", primary: true, click: () => {
      const pairs = [...pairsEl.querySelectorAll(".pair")].map((p) => [...p.querySelectorAll("select")].map((x) => x.value));
      if (!pairs.length) return false;
      const t = tabs[+tabSel.value];
      t.view.linkTo(master, pairs);
      toast(`${t.obj.name} is now a detail of ${master.obj.name}`, "ok");
    } }],
  });
}

// =====================================================================================
// Navigator tree
// =====================================================================================
function treeNode(connId, data, depth) {
  const leaf = data.leaf || data.kind === "column";
  // icons only on connections, schemas and object groups (a group shows the icon of its object type)
  const iconKind = data.kind === "conn" ? "conn" : data.kind === "schema" ? "schema"
    : data.kind === "folder" ? (data.otype === "system" ? "system" : data.otype || "folder")
    : data.kind === "column" && data.pk ? "pk" : null;
  const row = h(`div.trow${data.invalid ? ".invalid" : ""}`, { style: { paddingLeft: 6 + depth * 14 + "px" }, tabindex: -1 },
    h("span.twisty", leaf ? null : { html: '<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M4.2 2.4 7.8 6l-3.6 3.6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>' }),
    iconKind ? iconEl(iconKind) : null,
    h("span.tlabel", data.label),
    data.kind === "column" ? h("span.ttype", data.type) : null,
    data.count !== undefined ? h("span.tcount", data.count)
      : data.kind === "folder" && (data.names || data.counted) ? h("span.tcount.counting", { title: "counting…" }, "…") : null);
  const node = h("div.tnode", row);
  node._data = data;
  node._conn = connId;
  node._depth = depth;
  node._loaded = false;
  row.addEventListener("click", () => { selectRow(row); if (!leaf) toggle(node); });
  row.addEventListener("dblclick", () => onDouble(node));
  row.addEventListener("contextmenu", (e) => { e.preventDefault(); selectRow(row); nodeMenu(node, e.clientX, e.clientY); });
  return node;
}

function selectRow(row) {
  document.querySelectorAll(".trow.sel").forEach((r) => r.classList.remove("sel"));
  row.classList.add("sel");
}

async function toggle(node, forceOpen) {
  const open = forceOpen ?? !node.classList.contains("open");
  if (!open) { node.classList.remove("open"); return; }
  if (node._data.kind === "conn" && !state.conns.get(node._conn)?.connected) {
    await connect(node._conn);
    if (!state.conns.get(node._conn)?.connected) return;
    node = connNodeFor(node._conn) || node;   // connecting redraws the navigator: open the new node
  }
  node.classList.add("open");
  if (!node._loaded) await loadChildren(node);
}

async function loadChildren(node) {
  const seq = (node._seq = (node._seq || 0) + 1);
  let kids = node.querySelector(":scope > .tkids");
  if (!kids) { kids = h("div.tkids"); node.append(kids); }
  kids.innerHTML = "";
  kids.append(h("div.tloading", { style: { paddingLeft: 26 + node._depth * 14 + "px" } }, "loading…"));
  try {
    const d = node._data;
    const req = d.kind === "conn" ? { kind: "conn" } : d;
    const items = await api("tree", { conn: node._conn, node: req, system: state.showSystem });
    if (seq !== node._seq) return;   // a newer reload of this node is in progress
    kids.innerHTML = "";
    const toCount = [];
    for (const it of items) {
      const child = treeNode(node._conn, it, node._depth + 1);
      kids.append(child);
      if (it.kind === "schema" && it.default) toggle(child, true);
      if (it.kind === "folder" && it.counted && !it.names) toCount.push(child);
    }
    if (toCount.length) countInBackground(node._conn, toCount);
    if (d.kind === "folder") {
      d.names = items.filter((it) => it.kind === "object").map((it) => it.label);
      if (!node.querySelector(":scope > .trow .tcount")) node.querySelector(":scope > .trow").append(h("span.tcount"));
    }
    if (!items.length) kids.append(h("div.tempty", { style: { paddingLeft: 26 + node._depth * 14 + "px" } }, "(empty)"));
    node._loaded = true;
    applyTreeFilter();
  } catch (e) {
    if (seq !== node._seq) return;
    kids.innerHTML = "";
    kids.append(h("div.terror", { style: { paddingLeft: 26 + node._depth * 14 + "px" } }, e.message));
  }
}

function onDouble(node) {
  const d = node._data;
  if (d.kind === "object") openObject(node._conn, d.obj);
  else if (d.kind === "conn" && !state.conns.get(node._conn)?.connected) connect(node._conn).then(() => { const n = connNodeFor(node._conn); if (n) toggle(n, true); });
  else if (d.kind === "column") {
    const t = state.active;
    if (t instanceof QueryTab) t.editor.insert(d.label);
  }
}

function nodeMenu(node, x, y) {
  const d = node._data, cid = node._conn;
  const c = state.conns.get(cid);
  let items = [];
  if (d.kind === "conn") {
    items = c.connected ? [
      { icon: "＋", label: "New SQL query", kbd: "Ctrl+Alt+N", click: () => openQuery(cid) },
      { icon: "↻", label: "Refresh", click: () => refreshConnTree(cid) },
      { icon: "⏏", label: "Disconnect", click: () => disconnect(cid) },
    ] : [{ icon: "⚡", label: "Connect", click: () => connect(cid).then(() => toggle(node, true)) }];
    const where = fileOf(c);
    if (where) {
      items.push("-", { icon: "📂", label: where.folder ? "Open the folder" : "Show the file in its folder", click: () => api("os/open", { conn: cid, what: "folder" }).catch((e) => toast(e.message, "error")) });
      if (!where.folder && c.driver === "excel") items.push({ icon: "↗", label: "Open the workbook (Excel / Calc)", click: () => api("os/open", { conn: cid, what: "file" }).catch((e) => toast(e.message, "error")) });
    }
    items.push("-", { icon: "✎", label: "Edit connection…", click: () => connectionDialog(c) },
      { icon: "⧉", label: "Duplicate connection", click: () => connectionDialog({ ...c, id: null, name: c.name + " (copy)" }) },
      { icon: "🗑", label: "Delete connection", danger: true, click: () => deleteConnection(cid) });
  } else if (d.kind === "schema") {
    items = [{ icon: "＋", label: "New SQL query in this schema", click: async () => { const t = openQuery(cid); if (t) { await api("schema", { conn: cid, schema: d.schema }).catch(() => {}); t.schemaSel.value = d.schema; } } },
      { icon: "↻", label: "Refresh", click: () => loadChildren(node) }];
  } else if (d.kind === "folder") {
    items = [{ icon: "↻", label: "Refresh", click: () => loadChildren(node) }];
    if (d.otype !== "index" && d.otype !== "system") items.unshift({ icon: "＋", label: d.otype === "table" ? "New table…" : `New ${TYPE_LABEL[d.otype] || d.otype}…`, click: () => newObject(cid, d.otype, d.schema) });
  } else if (d.kind === "object") {
    const o = d.obj;
    const isData = DATA_TYPES.has(o.type);
    items = [
      { icon: "▤", label: isData ? "Open data" : RUNNABLE.has(o.type) ? "Open code and run" : "Open code", click: () => openObject(cid, o) },
      isData ? { icon: "SQL", label: "New query (SELECT)", click: () => gen(cid, o, "SELECT") } : null,
      o.type === "table" ? { icon: "🛠", label: "Edit structure", click: () => openObject(cid, o, "Structure") } : null,
      isData && o.type !== "table" ? { icon: "✎", label: "Edit view definition", click: () => openObject(cid, o, "Definition") } : null,
      RUNNABLE.has(o.type) ? { icon: "▶", label: "Call in SQL editor", click: () => gen(cid, o, "CALL") } : null,
      { icon: "⌘", label: "Generate SQL", sub: [
        ...(isData ? ["SELECT", "INSERT", "UPDATE", "DELETE"] : []).map((k) => ({ label: k, click: () => gen(cid, o, k) })),
        { label: "DDL", click: () => gen(cid, o, "DDL") }] },
      { icon: "⧉", label: "Copy name", click: () => navigator.clipboard?.writeText(o.name) },
      "-",
      { icon: "🗑", label: "Drop…", danger: true, click: () => dropObject(cid, o, node) },
    ];
  } else if (d.kind === "column") {
    items = [{ icon: "⧉", label: "Copy name", click: () => navigator.clipboard?.writeText(d.label) }];
  }
  contextMenu(x, y, items);
}

async function gen(cid, o, kind) {
  try { const r = await api("generate", { conn: cid, obj: o, kind }); openQuery(cid, r.sql); }
  catch (e) { toast(e.message, "error"); }
}


async function dropObject(cid, o, node) {
  if (!(await confirmDlg("Drop object", `Really drop ${TYPE_LABEL[o.type] || o.type} "${o.name}"? This cannot be undone.`, "Drop", true))) return;
  try {
    await api("drop", { conn: cid, obj: o });
    toast(`Dropped: ${o.name}`, "ok");
    const parent = node.parentElement.closest(".tnode");
    if (parent) loadChildren(parent);
    const t = findTab((x) => x.conn === cid && x.obj && x.obj.name === o.name && x.obj.type === o.type);
    if (t) { t.dirty = false; closeTab(t); }
  } catch (e) { toast(e.message, "error"); }
}

function applyTreeFilter() {
  const q = $("#tree-filter").value.trim().toLowerCase();
  document.querySelectorAll(".tnode").forEach((n) => {
    if (n._data.kind === "folder") { folderCount(n, q); return; }
    if (n._data.kind !== "object") return;
    n.style.display = !q || n._data.label.toLowerCase().includes(q) ? "" : "none";
  });
}

/**
 * numbers of objects of the groups, read in the background one group after another (the navigator and the rest of
 * the program stay usable; a group opened meanwhile counts its own objects)
 */
const countQueue = [];
let counting = false;
function countInBackground(connId, folders) {
  countQueue.push(...folders.map((f) => ({ connId, f })));
  if (counting) return;
  counting = true;
  (async () => {
    while (countQueue.length) {
      const { connId: cid, f } = countQueue.shift();
      if (!f.isConnected || f._data.names || !state.conns.get(cid)?.connected) continue;
      await new Promise((r) => setTimeout(r, 0));
      try {
        const r = await api("tree_names", { conn: cid, otype: f._data.otype, schema: f._data.schema || null });
        if (!f._data.names) f._data.names = r.names;
      } catch (e) {
        const cnt = f.querySelector(":scope > .trow .tcount");
        if (cnt) { cnt.textContent = "?"; cnt.title = e.message; cnt.classList.remove("counting"); }
        continue;
      }
      folderCount(f, $("#tree-filter").value.trim().toLowerCase());
    }
    counting = false;
  })();
}

/** number of objects of a group; with a filter also how many of them match it ("3 / 12") */
function folderCount(node, q) {
  const names = node._data.names;
  const cnt = node.querySelector(":scope > .trow .tcount");
  if (!cnt || !names) return;
  cnt.classList.remove("counting");
  const total = names.length;
  if (!q) {
    cnt.textContent = total;
    cnt.title = `${total} object${total === 1 ? "" : "s"}`;
    cnt.classList.remove("filtered", "none");
    return;
  }
  const m = names.filter((x) => x.toLowerCase().includes(q)).length;
  cnt.textContent = "";
  cnt.append(h("b", String(m)), ` / ${total}`);
  cnt.title = `${m} of ${total} match the filter`;
  cnt.classList.add("filtered");
  cnt.classList.toggle("none", m === 0);
}

function connNodeFor(cid) {
  return [...document.querySelectorAll("#tree > .tnode")].find((n) => n._conn === cid);
}

function renderTree() {
  const tree = $("#tree");
  const openIds = new Set([...tree.querySelectorAll(":scope > .tnode.open")].map((n) => n._conn));
  tree.innerHTML = "";
  for (const c of state.conns.values()) {
    const node = treeNode(c.id, { kind: "conn", label: c.name }, 0);
    node.querySelector(".trow .ico.k-conn")?.replaceWith(dbIcon(c.driver, 16, true));
    node.classList.toggle("connected", !!c.connected);
    node.querySelector(".trow").title = `${c.driver_name}${c.server_version ? "\n" + c.server_version : ""}${c.connected ? "" : "\nnot connected"}`;
    // type of the database: green when connected, grey otherwise
    const fileRw = (c.driver === "csv" || c.driver === "excel") ? !!c.params?.write : null;
    node.querySelector(".trow").append(h("span.tbadge" + (c.connected ? "" : ".off") + (fileRw ? ".rw" : ""),
      { title: `${c.driver_name || c.driver} – ${c.connected ? "connected" : "not connected"}` +
        (fileRw === null ? "" : fileRw ? "\nAllow changes: changes are written to the files" : "\nread only (Allow changes is off)") },
      (({ xdb: "cross-db", csv: "csv", excel: "excel" })[c.driver] || c.dialect || c.driver || "") + (fileRw ? " ✎" : "")));
    tree.append(node);
    if (c.connected && openIds.has(c.id)) toggle(node, true);
  }
  if (!state.conns.size) tree.append(h("div.tree-empty", "No saved connections.", h("br"), h("button.btn.sm.primary", { on: { click: () => connectionDialog() } }, "+ New connection")));
}

const refreshing = new Map();
async function refreshConnTree(cid) {
  clearPickerCache(cid);
  if (refreshing.get(cid)) { refreshing.set(cid, "again"); return; }
  refreshing.set(cid, true);
  try { await doRefreshConnTree(cid); } finally {
    const again = refreshing.get(cid) === "again";
    refreshing.delete(cid);
    if (again) refreshConnTree(cid);
  }
}

async function doRefreshConnTree(cid) {
  const node = connNodeFor(cid);
  if (!node || !node.classList.contains("open")) return;
  // reload all expanded folders/objects, keep expansion
  const expanded = [...node.querySelectorAll(".tnode.open")].map((n) => keyOfNode(n));
  node._loaded = false;
  await loadChildren(node);
  const restore = async (parent) => {
    for (const n of parent.querySelectorAll(":scope > .tkids > .tnode")) {
      if (expanded.includes(keyOfNode(n))) { await toggle(n, true); await restore(n); }
    }
  };
  await restore(node);
}

function keyOfNode(n) {
  const d = n._data;
  return [d.kind, d.schema || "", d.otype || "", d.obj?.name || "", d.label].join("|");
}

// =====================================================================================
// Connections
// =====================================================================================
async function loadConnections() {
  const list = await api("connections");
  state.conns = new Map(list.map((c) => [c.id, c]));
  renderTree();
  const w = findTab((t) => t instanceof WelcomeTab);
  if (w) w.render();
}

/** connect; a connection that is being connected already (e.g. both clicks of a double-click) is not started twice */
const connecting = new Map();
function connect(cid, password) {
  if (connecting.has(cid)) return connecting.get(cid);
  const p = connectNow(cid, password).finally(() => connecting.delete(cid));
  connecting.set(cid, p);
  return p;
}

async function connectNow(cid, password) {
  const c = state.conns.get(cid);
  if (!c || c.connected) return;
  const drv = state.drivers.find((d) => d.key === c.driver);
  const needsPw = drv?.params.some((p) => p.kind === "password") && !c.has_password && !["sqlite", "dbase", "access"].includes(c.driver) && c.params?.auth !== "Windows";
  if (needsPw && password === undefined) {
    password = await promptDlg(`Password – ${c.name}`, `Password for user ${c.params?.user || ""}`, "", "password");
    if (password === null) return;
  }
  setStatus(`Connecting ${c.name}…`, "busy");
  try {
    const info = await api("connect", { id: cid, password });
    state.conns.set(cid, info);
    setStatus(`Connected: ${c.name} · ${info.server_version || ""}`, "ok");
    for (const e of info.load_errors || []) toast(e, "error", 8000);
    renderTree();
    const w = findTab((t) => t instanceof WelcomeTab);
    if (w) w.render();
    if (!state.restoring && state.pendingTabs.some((t) => t.conn === cid)) restorePendingTabs(cid);
  } catch (e) {
    setStatus(e.message, "error");
    modal({ title: "Connection failed", body: h("pre.errbox", e.message), buttons: [{ label: "Close" }, { label: "Edit connection…", primary: true, click: () => connectionDialog(c) }] });
  }
}

async function connectAndOpen(cid) {
  await connect(cid);
  const node = connNodeFor(cid);
  if (node && state.conns.get(cid)?.connected) {
    await toggle(node, true);
    // open an empty query only if the user has not started working in another tab meanwhile
    if (state.active instanceof WelcomeTab && !findTab((t) => t.conn === cid)) openQuery(cid);
  }
}

async function disconnect(cid) {
  const tabs = state.tabs.filter((t) => t.conn === cid);
  for (const t of tabs) await closeTab(t);
  if (state.tabs.some((t) => t.conn === cid)) return;
  try {
    const info = await api("disconnect", { id: cid });
    state.conns.set(cid, info);
    state.words.delete(cid);
    renderTree();
    setStatus("Disconnected");
  } catch (e) { toast(e.message, "error"); }
}

async function deleteConnection(cid) {
  const c = state.conns.get(cid);
  if (!(await confirmDlg("Delete connection", `Delete the saved connection "${c.name}"?`, "Delete", true))) return;
  for (const t of state.tabs.filter((x) => x.conn === cid)) await closeTab(t);
  await api("connections/delete", { id: cid });
  await loadConnections();
}

// ---- connection dialog: database types with icons on the left, the settings in sections on the right
const CONN_GROUP = {
  host: "Server", port: "Server", instance: "Server", service: "Server", use_sid: "Server",
  database: "Database", members: "Database", folder: "Database", file: "Database", delimiter: "Database", encoding: "Database", header: "Database", dsn: "Database", connstr: "Database", system_db: "Database", embedded: "Database",
  user: "Sign-in", password: "Sign-in", auth: "Sign-in", role: "Sign-in", mode: "Sign-in",
};
const CONN_SPAN = { host: 5, port: 1, user: 3, password: 3, auth: 3, role: 3, mode: 3, service: 4, use_sid: 6, instance: 6 };

/** editable field with a drop-down list of suggested values (▾ button, Alt+↓ or F4) */
function comboField(choices, value) {
  const inp = h("input.input", { value: value ?? "", autocomplete: "off", spellcheck: false });
  const btn = h("button.cd-combo-btn", { type: "button", tabindex: -1, title: "Choose from the list (Alt+↓)" }, "▾");
  const wrap = h("div.cd-combo", inp, btn);
  let pop = null, idx = -1;
  const items = () => (pop ? [...pop.children] : []);
  const mark = (i) => { idx = i; items().forEach((el, k) => el.classList.toggle("act", k === i)); items()[i]?.scrollIntoView({ block: "nearest" }); };
  const choose = (v) => { inp.value = v; inp.dispatchEvent(new Event("input", { bubbles: true })); close(); inp.focus(); };
  const keys = (e) => {
    if (!pop) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); mark(Math.max(0, Math.min(choices.length - 1, idx + (e.key === "ArrowDown" ? 1 : -1)))); }
    else if (e.key === "Enter" && idx >= 0) { e.preventDefault(); e.stopPropagation(); choose(choices[idx]); }
  };
  const outside = (e) => { if (!wrap.contains(e.target) && !pop?.contains(e.target)) close(); };
  function close() {
    pop?.remove(); pop = null;
    wrap.classList.remove("open");
    document.removeEventListener("mousedown", outside, true);
    window.removeEventListener("keydown", keys, true);
  }
  function open() {
    if (pop) { close(); return; }
    const r = wrap.getBoundingClientRect();
    pop = h("div.cd-combo-pop", { style: { left: r.left + "px", top: r.bottom + 3 + "px", width: r.width + "px" } },
      choices.map((c) => h("div.cd-opt" + (c === inp.value ? ".on" : ""), { on: { mousedown: (e) => { e.preventDefault(); choose(c); } } }, c)));
    document.body.append(pop);
    wrap.classList.add("open");
    mark(Math.max(0, choices.indexOf(inp.value)));
    document.addEventListener("mousedown", outside, true);
    window.addEventListener("keydown", keys, true);
  }
  btn.addEventListener("click", () => { open(); inp.focus(); });
  inp.addEventListener("keydown", (e) => { if ((e.altKey && e.key === "ArrowDown") || e.key === "F4") { e.preventDefault(); open(); } });
  return { el: wrap, inp };
}

/** extensions of the first group of a Qt style file filter: "Firebird (*.fdb *.gdb);;All (*)" → [".fdb", ".gdb"] */
const filterExts = (f) => ((String(f || "").split(";;")[0].match(/\*\.[\w.]+/g)) || []).map((x) => x.slice(1));

/** the connections of a cross-database connection: [{alias, conn}] – an alias per connection (fb.TABLE) */
const XDB_ALIAS = { firebird: "fb", postgres: "pg", mysql: "my", sqlite: "sq", mssql: "ms", oracle: "ora", access: "acc", dbase: "dbf", odbc: "odbc", csv: "csv", excel: "xl" };
function membersControl(val, selfId) {
  let rows = (Array.isArray(val) ? val : []).map((m) => ({ ...m }));
  const box = h("div.xdb-members");
  const others = () => [...state.conns.values()].filter((c) => c.driver !== "xdb" && c.id !== selfId);
  const suggest = (c) => {
    const base = XDB_ALIAS[c?.driver] || "db";
    let a = base, i = 2;
    while (rows.some((r) => r.alias === a)) a = base + i++;
    return a;
  };
  const draw = () => {
    box.replaceChildren(
      ...rows.map((r, i) => {
        const alias = h("input.input.xdb-alias", { value: r.alias || "", placeholder: "alias", spellcheck: false, autocomplete: "off",
          on: { input: (e) => { r.alias = e.target.value.trim(); } } });
        const sel = h("select.input.xdb-conn", { on: { change: (e) => { const c = state.conns.get(e.target.value); const old = r.alias; r.conn = e.target.value;
          if (!old || Object.values(XDB_ALIAS).some((b) => old.replace(/\d+$/, "") === b)) { r.alias = ""; r.alias = suggest(c); alias.value = r.alias; } } } },
          h("option", { value: "" }, "— connection —"),
          others().map((c) => h("option", { value: c.id, selected: c.id === r.conn }, `${c.name}  (${state.drivers.find((d) => d.key === c.driver)?.name || c.driver})`)));
        return h("div.xdb-row", alias, h("span.xdb-dot", "="), sel,
          h("button.btn.xs", { type: "button", title: "Remove", on: { click: () => { rows.splice(i, 1); draw(); } } }, "✕"));
      }),
      h("div.xdb-foot", h("button.btn.sm", { type: "button", on: { click: () => { rows.push({ alias: "", conn: "" }); draw(); } } }, "+ Add a database"),
        h("small.cd-help", "In SQL: alias.TABLE (or alias.schema.table) – e.g. SELECT … FROM fb.ARTIKLI a JOIN pg.prodaja p ON p.artikel_id = a.ID")));
  };
  if (!rows.length) rows = [{ alias: "", conn: "" }, { alias: "", conn: "" }];
  draw();
  box.value = () => rows.filter((r) => r.conn && r.alias).map((r) => ({ alias: r.alias, conn: r.conn }));
  return { inp: box };
}

function connectionDialog(existing) {
  const cfg = existing ? JSON.parse(JSON.stringify(existing)) : { driver: state.drivers[0]?.key, params: {}, autocommit: true, save_password: false };
  let drvKey = state.drivers.some((d) => d.key === cfg.driver) ? cfg.driver : state.drivers[0]?.key;
  const typed = {};                       // values typed in this dialog per database type (kept when switching back)
  const name = h("input.input.cd-name", { value: cfg.name || "", placeholder: "e.g. Production – Firebird", autocomplete: "off" });
  const savePw = h("input", { type: "checkbox", checked: !!cfg.save_password });
  const ac = h("input", { type: "checkbox", checked: cfg.autocommit !== false });
  const inputs = {};
  const types = h("div.cd-types");
  const renderTypes = () => types.replaceChildren(...state.drivers.map((d) => h("button.cd-type" + (d.key === drvKey ? ".on" : ""), {
    type: "button", "data-k": d.key, title: d.name,
    on: { click: () => { if (d.key === drvKey) return; typed[drvKey] = collect().params; drvKey = d.key; build(); } },
  }, dbIcon(d.key, 30), h("span.cd-tn", h("b", d.name), h("small", DB_META[d.key]?.desc || "")))));
  renderTypes();
  const tmNote = h("div.cd-tm", { title: TRADEMARK_NOTICE }, "Product names and logos are trademarks of their respective owners (Help ▸ About).");
  const head = h("div.cd-head");
  const form = h("div.cd-form");
  // the settings scroll: a bar at the bottom says that there is more below (click = scroll to the next section)
  const more = h("button.cd-more", { type: "button", hidden: true }, h("span", "▾"), h("span.cd-more-t", "More settings below"));
  let right = null;
  const updateMore = () => {
    if (!right) return;
    const below = right.scrollHeight - right.scrollTop - right.clientHeight;
    more.hidden = below < 6;
    right.classList.toggle("scrolled", right.scrollTop > 4);
    if (!more.hidden) {
      const hiddenSecs = [...right.querySelectorAll(".cd-sec")].filter((s) => s.getBoundingClientRect().top > right.getBoundingClientRect().bottom - 30);
      more.querySelector(".cd-more-t").textContent = hiddenSecs.length
        ? `More settings below: ${hiddenSecs.map((s) => s.querySelector(".cd-sec-h").textContent).join(", ")}` : "More settings below";
    }
  };
  more.addEventListener("click", () => {
    const r = right.getBoundingClientRect();
    const next = [...right.querySelectorAll(".cd-sec")].find((s) => s.getBoundingClientRect().bottom > r.bottom - 40);
    if (next) right.scrollTo({ top: right.scrollTop + next.getBoundingClientRect().top - r.top - 12, behavior: "smooth" });
    else right.scrollTo({ top: right.scrollHeight, behavior: "smooth" });
  });

  function control(p, val) {
    if (p.kind === "members") return membersControl(val, cfg.id);
    if (p.kind === "bool") return { inp: h("input", { type: "checkbox", checked: !!val }) };
    if (p.kind === "choice" && p.strict) {
      const opts = p.choices.includes(val) || val === "" || val === null || val === undefined ? p.choices : [val, ...p.choices];
      return { inp: h("select.input", opts.map((c) => h("option", { value: c, selected: String(c) === String(val ?? p.default) }, c))) };
    }
    if (p.kind === "choice") { const c = comboField(p.choices, val); return { inp: c.inp, el: c.el }; }
    if (p.kind === "int") return { inp: h("input.input", { type: "number", value: val ?? "" }) };
    if (p.kind === "password") return { inp: h("input.input", { type: "password", value: "", autocomplete: "new-password", placeholder: existing?.has_password ? "(unchanged)" : "" }) };
    const inp = h("input.input", { value: val ?? "", autocomplete: "off", spellcheck: false,
      placeholder: p.kind === "file" ? "path on this computer, e.g. C:\\data\\company.fdb" : p.kind === "dir" ? "folder path" : "" });
    if (p.kind !== "file" && p.kind !== "dir") return { inp };
    const exts = filterExts(p.file_filter);
    const browse = h("button.btn", { type: "button", title: p.kind === "dir" ? "Choose a folder" : "Choose a file", on: { click: async () => {
      const mode = p.kind === "dir" ? "folder" : "open";
      browse.disabled = true;
      try {
        // the dialog of the operating system; the built-in one when it can not be shown (no desktop, no toolkit)
        const r = await api("files/native", { mode, title: p.label, filter: p.file_filter || "", path: inp.value.trim() }).catch(() => ({ unsupported: true }));
        if (!r.unsupported) { if (r.path) { inp.value = r.path; inp.dispatchEvent(new Event("input", { bubbles: true })); } return; }
        const f = await fileDialog({ mode, title: p.label, path: inp.value.trim(), recent: false, ext: exts, native: false });
        if (typeof f === "string" && f !== "upload") { inp.value = f; inp.dispatchEvent(new Event("input", { bubbles: true })); }
      } finally { browse.disabled = false; }
    } } }, "Browse…");
    return { inp, el: h("div.cd-file", inp, browse) };
  }

  function build() {
    const d = state.drivers.find((x) => x.key === drvKey);
    types.querySelectorAll(".cd-type").forEach((b) => b.classList.toggle("on", b.dataset.k === drvKey));
    head.replaceChildren(dbIcon(d.key, 42), h("div.cd-head-t", h("div.cd-title", d.name),
      h("div.cd-pkg", d.hint ? ["Python package: ", h("code", d.hint)] : "No additional packages are needed")));
    name.placeholder = d.name;
    if (typeof behaviour !== "undefined") behaviour.hidden = ["xdb", "csv", "excel"].includes(d.key);   // (these connections only read)
    for (const k of Object.keys(inputs)) delete inputs[k];
    const src = typed[d.key] || (cfg.driver === d.key ? cfg.params || {} : {});
    const groups = new Map([["Server", []], ["Database", []], ["Sign-in", []], ["Options", []]]);
    for (const p of d.params) {
      const val = src[p.key] !== undefined ? src[p.key] : p.default;
      const c = control(p, val);
      inputs[p.key] = { p, inp: c.inp };
      const span = p.kind === "bool" || p.kind === "file" || p.kind === "dir" || p.kind === "members" ? 6 : CONN_SPAN[p.key] || (p.kind === "choice" ? 3 : 6);
      const help = p.help ? h("small.cd-help", p.help) : null;
      const field = p.kind === "bool"
        ? h(`label.cd-field.cd-bool.s${span}`, c.inp, h("span", h("b", p.label), help))
        : h(`label.cd-field.s${span}`, h("span.cd-l", p.label), c.el || c.inp, help);
      groups.get(CONN_GROUP[p.key] || "Options").push(field);
    }
    form.replaceChildren(...[...groups].filter(([, f]) => f.length).map(([title, fields]) =>
      h("section.cd-sec", h("div.cd-sec-h", title), h("div.cd-grid", fields))));
    if (d.key === "firebird") attachOdsHint(inputs);     // (which Firebird made the file, who opens it, Upgrade…)
    requestAnimationFrame(updateMore);
  }

  function collect() {
    const params = {};
    for (const [k, { p, inp }] of Object.entries(inputs)) {
      if (p.kind === "bool") params[k] = inp.checked;
      else if (p.kind === "members") params[k] = inp.value();
      else if (p.kind === "int") params[k] = inp.value === "" ? null : +inp.value;
      else if (p.kind === "password") { if (inp.value) params[k] = inp.value; }
      else params[k] = inp.value.trim();
    }
    const d = state.drivers.find((x) => x.key === drvKey);
    return { id: cfg.id || undefined, name: name.value.trim() || d.name, driver: drvKey, params, save_password: savePw.checked, autocommit: ac.checked };
  }
  const behaviour = h("section.cd-sec.cd-behaviour", h("div.cd-sec-h", "Behaviour"), h("div.cd-grid",
    h("label.cd-field.cd-bool.s3", savePw, h("span", h("b", "Save password"), h("small.cd-help", "stored in the connection settings of this computer"))),
    h("label.cd-field.cd-bool.s3", ac, h("span", h("b", "Autocommit"), h("small.cd-help", "every statement is committed at once; off = Commit / Rollback yourself")))));
  build();
  modal({
    title: existing?.id ? "Edit connection" : "New connection", width: 900, cls: "conn-dlg-m",
    body: h("div.cd",
      h("div.cd-left", h("div.cd-sec-h", "Database type"), types, tmNote),
      right = h("div.cd-right",
        head,
        h("label.cd-field", h("span.cd-l", "Connection name"), name),
        form,
        behaviour,
        more)),
    buttons: [
      { label: "Test connection", click: async () => {
        try { const r = await api("connections/test", { cfg: collect() }); toast("Connection successful: " + r.server_version, "ok", 5000); }
        catch (e) { modal({ title: "Test failed", body: h("pre.errbox", e.message), buttons: [{ label: "Close" }] }); }
        return false;
      } },
      { label: "Cancel" },
      { label: "Save and connect", primary: true, click: async () => {
        try {
          const saved = await api("connections/save", { cfg: collect() });
          await loadConnections();
          await connectAndOpen(saved.id);
        } catch (e) { toast(e.message, "error"); return false; }
      } },
    ],
  });
  right.addEventListener("scroll", updateMore);
  new ResizeObserver(updateMore).observe(right);
  setTimeout(() => { types.querySelector(".cd-type.on")?.scrollIntoView({ block: "nearest" }); updateMore(); }, 0);
}

function updateConnInfo(cid) {
  const c = cid && state.conns.get(cid);
  const el = $("#status-conn");
  el.innerHTML = "";
  el.className = "";
  if (!c) return;
  // the connection the current tab works with – shown as a clearly visible badge
  const manual = c.connected && c.autocommit === false;
  el.className = `conn-badge ${!c.connected ? "off" : manual ? "manual" : "on"}`;
  el.title = !c.connected ? `${c.name} – not connected` : `Connection of this tab: ${c.name}${c.server_version ? " · " + c.server_version : ""}${manual ? " · manual transaction (commit / rollback)" : ""}`;
  el.append(...[h("span.cb-dot"), iconEl("conn"), h("b.cb-name", c.name),
    c.connected ? (c.server_version ? h("span.cb-ver", c.server_version) : null) : h("span.cb-ver", "not connected"),
    manual ? h("span.cb-tx", "MANUAL TRANSACTION") : null].filter(Boolean));
}

// =====================================================================================
// Shell
// =====================================================================================
// =====================================================================================
// A tab in its own window: the page /?tab=<id> shows only that tab (no navigator, no Start page, no workspace of its
// own); in the browser it is a new tab of the browser, in the window of the program (datakrator.window) a new window.
// =====================================================================================
const SOLO = new URLSearchParams(location.search).get("tab");
const TAB_MIME = "application/x-datakrator-tab";
const WIN_HANDLES = new Map();          // windows opened from this one (their id → the window): focus() works on them
let OTHER_WINDOWS = [];                 // the windows of single tabs open now [{wid, title}] (Window menu)
let SOLO_CLOSING = false;      // (the window closes because its last tab left: not opened again at the next start)

// Datakrator as a program of its own (datakrator.desktop): "pywebview" – the program opens, focuses and closes the
// windows and passes the messages between them; "appmode" – a window of Edge / Chrome without its toolbars
const SHELL = document.querySelector('meta[name="dbw-shell"]')?.content || "";
const IN_SHELL = SHELL === "pywebview";

/** the messages between the windows of the program: BroadcastChannel – or, in the window of the program, through it
 *  (its windows may not share a profile of the web view): the same interface */
const CHANNEL = (() => {
  if (IN_SHELL) {
    const listeners = new Set();
    window.__dbwMessage = (data) => { for (const fn of [...listeners]) { try { fn({ data }); } catch (e) { console.error(e); } } };
    return {
      postMessage: (data) => { api("desktop/post", { from: SOLO || "main", msg: data }).catch(() => {}); },
      addEventListener: (_type, fn) => listeners.add(fn),
      removeEventListener: (_type, fn) => listeners.delete(fn),
    };
  }
  try { return new BroadcastChannel("datakrator"); } catch { return null; }
})();

/** a window of a tab of this program: of the program – or of the browser (app mode: a window without toolbars) */
function openTabWindow(url, geo = null, title = "Datakrator") {
  if (IN_SHELL) { api("desktop/open_window", { url, geo, title }).catch((e) => toast(e.message, "error")); return true; }
  const feats = SHELL === "appmode" ? `popup,width=${geo?.[2] || 1280},height=${geo?.[3] || 840}${geo ? `,left=${geo[0]},top=${geo[1]}` : ""}` : undefined;
  return window.open(url, "_blank", feats);
}
/** the user guide as web pages: in the browser – or, in the program, in a window of its own */
function openDocs(url) {
  if (IN_SHELL) { api("desktop/open_window", { url, title: "Datakrator – User guide" }).catch((e) => toast(e.message, "error")); return; }
  window.open(url, "_blank", "noopener");
}
/** this window closes (the last tab left) */
function closeThisWindow() {
  if (IN_SHELL) api("desktop/close", { wid: SOLO || "main" }).catch(() => {}); else window.close();
}

/** the whole state of a tab, for another window: a query with its results (the rows loaded so far – the rest is read
 *  from the same cursor of the server), a tool with all its choices and the step it is on (a running job or trace is
 *  taken over), a table with its filter, an object with its code */
function tabState(tab) {
  const st = tabState0(tab);
  // its place in the strip of the main window: it goes back there
  if (st) st.home = SOLO ? (tab.home ?? null) : state.tabs.indexOf(tab);
  return st;
}
function tabState0(tab) {
  if (tab instanceof ToolTab) {
    const w = tab.wizard;
    const ws = w?.s || {};
    let wstate = null;
    try {
      wstate = JSON.parse(JSON.stringify(ws, (k, v) => (k === "live" || k === "audit" || k === "loading" || k === "attach" || k === "attachJob"
        || typeof v === "function" || (typeof Node !== "undefined" && v instanceof Node) || v instanceof Promise ? undefined : v)));
    } catch { wstate = null; }
    const st = { type: "tool", tool: tab.tool, conn: ws.src?.cid || null, dst: ws.dst?.cid || null, wstate, step: w?.i || 0, reached: w?.reached || 0,
      job: w?.running || null };
    if (tab.tool === "trace" && ws.live?.trace && ws.live.handoff) st.attach = ws.live.handoff();
    return st;
  }
  let st = null;
  try { st = tab.getState?.() || null; } catch { st = null; }
  if (st && tab.results?.snapshot) st.results = tab.results.snapshot();
  if (st && tab instanceof TableTab && tab.view?.meta) { try { st.data = tab.view.snapshot(); } catch { /* it is loaded again there */ } }
  if (st && tab instanceof TableTab && tab.detail?.meta && tab.detailSpec) {
    try { st.detail = { spec: tab.detailSpec, data: tab.detail.snapshot() }; } catch { /* without it */ }
  }
  return st;
}

function cannotMove(tab) {
  if (tab instanceof WelcomeTab) return "The Start page stays here";
  if (tab instanceof TableTab && tab.struct?.dirty) return "Apply or discard the changes of the structure first";
  if ((tab instanceof TableDesignTab || tab instanceof DomainEditorTab) && (tab.dirty || tab.ed?.dirty?.())) return "Apply or discard the changes first";
  if (tab instanceof QueryTab && tab.running) return "Wait until the query has finished";
  if (tab instanceof ToolTab && tab.wizard?.moving) return "A moment – the tool is changing its step";
  return null;
}

/** the tab leaves this window: its server resources (cursors of results, a running job or trace) stay for the other */
async function releaseTab(tab) {
  tab.detached = true;
  if (tab instanceof ToolTab) {
    if (tab.wizard) tab.wizard.detached = true;
    if (tab.tool === "trace") tab.wizard?.s?.live?.detach?.();
  }
  if (tab.results) tab.results.rids = [];
  if (tab instanceof TableTab && tab.view) {        // (the cursors and the changes went along)
    tab.view.rid = null; tab.view.grid.revertAll(); tab.view.pending = 0;
    if (tab.detail) { tab.detail.rid = null; tab.detail.grid.revertAll(); tab.detail.pending = 0; }
  }
  tab.dirty = false;
  if (tab.ed) tab.ed.orig = null;
  await closeTab(tab);
}

async function packTab(tab) {
  const why = cannotMove(tab);
  if (why) { toast(why, "error"); return null; }
  const st = tabState(tab);
  if (!st) { toast("This tab can not be moved to another window", "error"); return null; }
  try { return (await api("handoff/put", { data: { st, at: Date.now() } })).id; }
  catch (e) { toast(e.message, "error"); return null; }
}

async function openInNewWindow(tab) {
  if (IN_SHELL) {                                           // (the program opens its own window)
    const id = await packTab(tab);
    if (!id) return;
    try { await api("desktop/open_window", { url: `/?tab=${id}`, title: `${tab.title} – Datakrator` }); } catch (e) {
      await api("handoff/take", { id }).catch(() => {});
      toast(e.message, "error");
      return;
    }
    await releaseTab(tab);
    return;
  }
  const win = window.open("about:blank", "_blank", SHELL === "appmode" ? "popup,width=1280,height=840" : undefined);   // (opened at once: a pop-up blocker allows only that)
  if (!win) { toast("The browser did not allow a new window (allow pop-ups for this page)", "error"); return; }
  const id = await packTab(tab);
  if (!id) { win.close(); return; }
  win.location.href = `${location.pathname}?tab=${id}`;
  WIN_HANDLES.set(id, win);
  await releaseTab(tab);
}

/** back to the main window (the first window of the program): it takes the tab, this window lets it go */
async function returnToMain(tab, index = null) {
  if (!CHANNEL) { toast("This browser can not pass tabs between its windows", "error"); return; }
  if (Number.isInteger(index)) tab.home = index;          // (dropped at this place of the strip of the main window)
  const id = await packTab(tab);
  if (!id) return;
  const taken = await new Promise((resolve) => {
    const onMsg = (e) => { if (e.data?.type === "taken" && e.data.id === id) { CHANNEL.removeEventListener("message", onMsg); resolve(true); } };
    CHANNEL.addEventListener("message", onMsg);
    CHANNEL.postMessage({ type: "return", id });
    setTimeout(() => { CHANNEL.removeEventListener("message", onMsg); resolve(false); }, 3000);
  });
  if (!taken) {
    await api("handoff/take", { id }).catch(() => {});      // (nobody took it: it stays here)
    toast("The main window is not open – open Datakrator (without ?tab= in the address) and try again", "error", 6000);
    return;
  }
  await releaseTab(tab);
}

/** a tab into another window of single tabs that is open now (its id = wid): that window takes it, then it leaves here */
async function moveToWindow(tab, wid) {
  if (!CHANNEL) { toast("This browser can not pass tabs between its windows", "error"); return; }
  if (wid === "main") { await returnToMain(tab); return; }
  const why = cannotMove(tab);
  if (why) { toast(why, "error"); return; }
  const id = await packTab(tab);
  if (!id) return;
  const took = await new Promise((resolve) => {
    const onMsg = (e) => { if (e.data?.type === "took" && e.data.id === id) { CHANNEL.removeEventListener("message", onMsg); resolve(true); } };
    CHANNEL.addEventListener("message", onMsg);
    CHANNEL.postMessage({ type: "adopt", wid, id });
    setTimeout(() => { CHANNEL.removeEventListener("message", onMsg); resolve(false); }, 4000);
  });
  if (!took) {
    await api("handoff/take", { id }).catch(() => {});
    toast("That window did not answer (is it still open?) – the tab stays here", "error", 6000);
    return;
  }
  await releaseTab(tab);
  focusWindow(wid);
}
// a window of single tabs takes a tab sent to it
CHANNEL?.addEventListener("message", async (e) => {
  if (e.data?.type !== "adopt" || !SOLO || e.data.wid !== SOLO) return;
  let box = null;
  try { box = (await api("handoff/take", { id: e.data.id })).data; } catch { box = null; }
  if (!box?.st) return;
  CHANNEL.postMessage({ type: "took", id: e.data.id });
  const t = await adoptTab(box.st);
  if (t) toast(`${t.title} moved to this window`, "ok");
});
// Window ▸ Merge all windows: every window of single tabs sends its tabs back to the main window (and closes)
CHANNEL?.addEventListener("message", async (e) => {
  if (e.data?.type !== "gather" || !SOLO) return;
  const left = [];
  for (const t of [...state.tabs]) {
    if (t instanceof WelcomeTab) continue;
    const why = cannotMove(t);
    if (why) { left.push(t.title); continue; }
    await returnToMain(t);
  }
  if (left.length) toast(`Stays here: ${left.join(", ")} – ${cannotMove(state.tabs.find((t) => left.includes(t.title)))}`, "error", 8000);
});
function mergeAllWindows() {
  if (!CHANNEL) { toast("This browser can not pass tabs between its windows", "error"); return; }
  CHANNEL.postMessage({ type: "gather" });
  setTimeout(refreshOtherWindows, 2500);
}

/** a tab back in the main window: at the place it had in the strip */
function placeTab(t, index) {
  const i = state.tabs.indexOf(t);
  if (i < 0) return;
  state.tabs.splice(i, 1);
  const at = Math.max(0, Math.min(index, state.tabs.length));
  state.tabs.splice(at, 0, t);
  const bar = $("#tabbar");
  const next = state.tabs[at + 1];
  if (next?.btn?.parentNode === bar) bar.insertBefore(t.btn, next.btn); else bar.append(t.btn);
  lastAutosave = "";
}

/** builds a tab from a state of another window */
async function adoptTab(st) {
  for (const cid of [st.conn, st.dst].filter(Boolean)) {
    if (state.conns.has(cid) && !state.conns.get(cid).connected) { setStatus(`Connecting ${state.conns.get(cid).name}…`, "busy"); await connect(cid); }
  }
  let t = null;
  state.restoring = true;
  try {
    if (st.type === "tool") t = openTool(st.tool, st.wstate || {});      // (the choices are there before the first step is drawn)
    else t = await restoreTab(st);
  } finally { state.restoring = false; }
  if (!t) return null;
  if (st.type === "tool" && t.wizard) await adoptWizard(t.wizard, st);
  if (st.results && t.results) t.results.restore(st.results);
  if (st.detail && t instanceof TableTab) { try { await t.openDetail(st.detail.spec, st.detail.data); } catch (e) { toast(`The detail table: ${e.message}`, "error"); } }
  t.home = st.home ?? null;
  if (!SOLO && Number.isInteger(st.home)) placeTab(t, st.home);
  activate(t);
  setStatus("");
  return t;
}

async function adoptWizard(w, st) {
  const idle = async () => { for (let k = 0; k < 300 && (w.moving || w.busy); k++) await new Promise((r) => setTimeout(r, 30)); };
  await new Promise((r) => setTimeout(r, 0));
  await idle();
  let idx = st.step || 0;
  if (st.job) { w.s.attachJob = st.job; idx = w.steps.findIndex((x) => x.id === "run"); }
  else if (st.attach) { w.s.attach = st.attach; idx = w.steps.findIndex((x) => x.id === "live"); }
  if (idx < 0) idx = 0;
  w.reached = Math.max(st.reached || 0, idx);
  await w.go(idx, true);
  await idle();
  w.refresh?.();
}

async function openHandoff(id) {
  document.body.classList.add("solo");
  let box = null;
  try { box = (await api("handoff/take", { id })).data; } catch { box = null; }
  // reloaded (F5): the tabs this window had a moment ago
  if (!box?.st) { try { const w = (await api("windows/get", { wid: id })).state; if (w?.tabs?.length) box = { st: w.tabs[0], more: w.tabs.slice(1) }; } catch { /* */ } }
  if (!box?.st) { setStatus("The tab was already opened (or this link is old) – close this window", "error"); return; }
  const t = await adoptTab(box.st);
  if (!t) { setStatus("The tab could not be opened here", "error"); return; }
  for (const more of box.more || []) { try { await adoptTab(more); } catch { /* */ } }
  if (box.more?.length) activate(t);
  // the title of the window (also on the taskbar): the tab and its connection, to tell the windows apart
  const title = () => {
    const a = state.active || t;
    const conn = a.conn ? state.conns.get(a.conn)?.name : "";
    const t2 = [a.title, conn && conn !== a.title ? conn : "", "Datakrator"].filter(Boolean).join(" – ");
    if (t2 !== document.title && IN_SHELL) api("desktop/title", { wid: SOLO, title: t2 }).catch(() => {});   // (the title bar of its window)
    document.title = t2;
  };
  title();
  setInterval(title, 2000);
  // this window is remembered: open when the program closes → opened again at the next start
  const beat = (closed = false) => {
    if (SOLO_CLOSING) return;
    let tabs = [];
    try { tabs = state.tabs.map(persistState).filter(Boolean); } catch { tabs = []; }
    if (!tabs.length) return;
    const body = { wid: id, state: { tabs, title: document.title.replace(/ – Datakrator$/, "") }, closed };
    if (closed) apiBeacon("windows/put", body); else api("windows/put", body).catch(() => {});
  };
  beat();
  setInterval(() => beat(), 4000);
  window.addEventListener("pagehide", () => beat(true));
}

/** a tab as it is opened again at the next start (no data, no running job: those end with the program) */
function persistState(tab) {
  if (tab instanceof WelcomeTab) return null;
  if (tab instanceof ToolTab) {
    const st = tabState(tab);
    delete st.job; delete st.attach;
    if (tab.tool === "trace") st.step = 0;
    return st;
  }
  try { return tab.getState?.() || null; } catch { return null; }
}

/** at the start of the main window: the windows of single tabs that were open when the program closed */
async function reopenWindows() {
  let list = [];
  try { list = (await api("windows/reopen")).windows || []; } catch { return; }
  const blocked = [];
  for (const w of list) {
    const tabs = (w.tabs || []).filter(Boolean);
    if (!tabs.length) continue;
    let id = null;
    try { id = (await api("handoff/put", { data: { st: tabs[0], more: tabs.slice(1), at: Date.now() } })).id; } catch { continue; }
    const url = `${location.pathname}?tab=${id}${Array.isArray(w.geo) && w.geo.length === 4 ? `&geo=${w.geo.map((n) => Math.round(n)).join(",")}` : ""}`;
    const win = openTabWindow(url, Array.isArray(w.geo) && w.geo.length === 4 ? w.geo : null, w.title ? `${w.title} – Datakrator` : "Datakrator");
    if (win && win !== true) WIN_HANDLES.set(id, win);
    if (!win) blocked.push({ url, title: tabs[0].obj?.name || tabs[0].title || TOOLS_TITLE(tabs[0]) });
  }
  if (!blocked.length) return;
  // the browser blocks windows not opened by a click: one button per window
  const bar = h("div.reopen-bar", h("span", `${blocked.length === 1 ? "A window was" : `${blocked.length} windows were`} open when Datakrator was closed:`),
    ...blocked.map((b) => h("button.btn.sm", { type: "button", on: { click: (e) => { window.open(b.url, "_blank"); e.currentTarget.remove(); if (!bar.querySelector("button.btn.sm")) bar.remove(); } } }, `⧉ ${b.title}`)),
    h("button.ibtn", { type: "button", title: "Do not open them", on: { click: () => bar.remove() } }, "✕"));
  document.body.append(bar);
}
function TOOLS_TITLE(st) { return st.type === "tool" ? (TOOLS[st.tool]?.title || st.tool) : (st.type === "query" ? "Query" : st.type || "Tab"); }

// the window of the program did not save a file: it is open in another program
window.addEventListener("dbw-download-refused", (e) => toast(`Not saved: ${e.detail}`, "error", 9000));

/** Window ▸ a window of the list: bring it to the front ("main" = the main window) */
function focusWindow(wid) {
  if (IN_SHELL) { api("desktop/focus", { wid }).catch(() => {}); return; }
  const win = WIN_HANDLES.get(wid);
  try { if (win && !win.closed) win.focus(); } catch { /* */ }
  CHANNEL?.postMessage({ type: "focus", wid });
}
async function refreshOtherWindows() {
  try { OTHER_WINDOWS = ((await api("windows/list")).windows || []).filter((w) => w.wid !== SOLO); } catch { /* */ }
}
// the main window asks for a tab dragged from this window into its strip
CHANNEL?.addEventListener("message", (e) => {
  if (e.data?.type !== "pull" || !SOLO || e.data.wid !== SOLO) return;
  const tab = state.tabs.find((t) => t.id === e.data.tab);
  if (tab) returnToMain(tab, e.data.index);
});
CHANNEL?.addEventListener("message", (e) => {
  if (e.data?.type !== "focus") return;
  if (e.data.wid === (SOLO || "main")) { try { window.focus(); } catch { /* */ } console.info("dbw:raise"); }   // (the window of the program comes to the front)
});

// the main window takes the tabs that come back from their own windows
if (CHANNEL && !SOLO) {
  CHANNEL.addEventListener("message", async (e) => {
    if (e.data?.type !== "return") return;
    let box = null;
    try { box = (await api("handoff/take", { id: e.data.id })).data; } catch { box = null; }
    if (!box?.st) return;                                   // (another main window took it)
    CHANNEL.postMessage({ type: "taken", id: e.data.id });
    const t = await adoptTab(box.st);
    if (t) { toast(`${t.title} is back in this window`, "ok"); try { window.focus(); } catch { /* */ } }
  });
}

/** the navigator is where the user works now: the last click / key was there (its rows are drawn again on connect,
 *  so the focus itself is not reliable) */
let navActive = false;
document.addEventListener("mousedown", (e) => { navActive = !!e.target.closest?.("#tree, #tree-filter"); }, true);
document.addEventListener("focusin", (e) => { if (!e.target.closest?.("#tree, #tree-filter, .ctx-menu") && e.target !== document.body) navActive = false; }, true);
function inNavigator() { return navActive || !!document.activeElement?.closest?.("#tree"); }

/** the file or folder of a connection on this computer (CSV folder, workbook, SQLite, dBase, Access) */
function fileOf(c) {
  const p = c?.params || {};
  if (c?.driver === "csv" || c?.driver === "dbase") return p.folder ? { folder: p.folder } : null;
  if (c?.driver === "excel") return p.file ? { file: p.file } : null;
  if (c?.driver === "sqlite" || c?.driver === "access") return p.database || p.file ? { file: p.database || p.file } : null;
  return null;
}

function currentConn() {
  const t = state.active;
  const sel = document.querySelector(".trow.sel")?.closest("#tree > .tnode, .tnode");
  let n = sel;
  while (n && n._depth > 0) n = n.parentElement.closest(".tnode");
  const inTree = inNavigator();     // (in the navigator: its chosen connection first)
  if (inTree && n && state.conns.get(n._conn)?.connected) return n._conn;
  if (t?.conn && state.conns.get(t.conn)?.connected) return t.conn;
  if (n && state.conns.get(n._conn)?.connected) return n._conn;
  return [...state.conns.values()].find((c) => c.connected)?.id;
}

function newQuery() {
  const cid = currentConn();
  if (!cid) { toast("No active connection – connect first.", "error"); return null; }
  return openQuery(cid);
}

// the themes: light, dark and Datakrator (dark in the colours of the mark: data-theme="dark" + data-palette)
const THEMES = ["light", "dark", "datakrator"];
const THEME_NAME = { light: "Light", dark: "Dark", datakrator: "Datakrator" };
function currentTheme() {
  const d = document.documentElement;
  return d.dataset.palette === "datakrator" ? "datakrator" : d.dataset.theme === "dark" ? "dark" : "light";
}
function setTheme(t) {
  if (!THEMES.includes(t)) t = "light";
  const d = document.documentElement;
  d.dataset.theme = t === "light" ? "light" : "dark";
  if (t === "datakrator") d.dataset.palette = "datakrator"; else delete d.dataset.palette;
  storage("theme", t);
  const next = THEMES[(THEMES.indexOf(t) + 1) % THEMES.length];
  const btn = $("#theme-btn");
  btn.textContent = { light: "☾", dark: "◆", datakrator: "☀" }[t];
  btn.title = `Theme: ${THEME_NAME[t]} – click for ${THEME_NAME[next]} (Settings ▸ General ▸ Theme)`;
  btn.dataset.theme = t;
}
/** theme from the settings (system / light / dark / datakrator) */
function applyTheme() {
  const pref = getSettings().theme;
  const t = THEMES.includes(pref) ? pref : (storage("theme") && pref !== "system" ? storage("theme") : (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  setTheme(t);
}

// the start screen (index.html + boot.js show it before the first paint): it stays until the program is ready and
// the animation has played (about 1.7 s), then fades; a key or a click closes it at once. Once a session.
const SPLASH_PLAY = 1900;                  // (the animation takes 1.55 s from when the picture is there, then a moment still)
let splashStart = null, splashReady = false;
function closeSplash(now = false) {
  const d = document.documentElement, el = $("#splash");
  if (!d.classList.contains("splash-on") || !el || el.classList.contains("out")) return;
  try { sessionStorage.setItem("dbw:splash", "1"); } catch { /* no storage */ }
  const go = () => { el.classList.add("out"); setTimeout(() => { d.classList.remove("splash-on"); el.remove(); }, 450); };
  if (now) return go();
  splashReady = true;
  if (splashStart === null) return;                    // (the picture is not there yet: its load closes it)
  const left = splashStart + SPLASH_PLAY - performance.now();
  if (left <= 0) go(); else setTimeout(go, left);
}
function initSplash() {
  if (!document.documentElement.classList.contains("splash-on")) { $("#splash")?.remove(); return; }
  const img = $("#splash img");
  const loaded = () => { if (splashStart === null) splashStart = performance.now(); if (splashReady) closeSplash(); };
  if (img.complete && img.naturalWidth) {
    const e = performance.getEntriesByName(img.currentSrc || img.src)[0];
    splashStart = e?.responseEnd || performance.now();
  } else {
    img.addEventListener("load", loaded);
    img.addEventListener("error", () => closeSplash(true));
  }
  const skip = () => { closeSplash(true); off(); };
  const off = () => { removeEventListener("keydown", skip, true); removeEventListener("pointerdown", skip, true); };
  addEventListener("keydown", skip, true);
  addEventListener("pointerdown", skip, true);
  setTimeout(() => closeSplash(true), 6000);           // (never longer than that, whatever happens)
}

function sidebarResizer() {
  const res = $("#sb-resizer"), sb = $("#sidebar");
  const w = storage("sidebar");
  if (w) sb.style.width = w + "px";
  res.addEventListener("mousedown", (e) => {
    e.preventDefault();
    document.body.classList.add("resizing");
    const move = (ev) => { sb.style.width = Math.max(180, Math.min(600, ev.clientX)) + "px"; };
    const up = () => { document.body.classList.remove("resizing"); storage("sidebar", parseInt(sb.style.width)); document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  });
}

// =====================================================================================
// Workspace: open connections and tabs with their content – saved automatically and as named workspaces
// =====================================================================================
function collectWorkspace() {
  const tabs = [];
  let active = -1;
  for (const t of state.tabs) {
    let s = null;
    try { s = t.getState?.(); } catch { s = null; }
    if (!s) continue;
    if (t === state.active) active = tabs.length;
    tabs.push(s);
  }
  tabs.push(...state.pendingTabs);       // tabs of connections that are not connected (yet) stay in the workspace
  const conns = [...new Set([...[...state.conns.values()].filter((c) => c.connected).map((c) => c.id), ...state.pendingTabs.map((t) => t.conn)])];
  return { version: 1, name: state.workspaceName, tabs, active, connections: conns, sidebar: parseInt($("#sidebar").style.width) || null };
}

async function restoreTab(st) {
  const c = state.conns.get(st.conn);
  if (!c) return null;                                      // the connection was deleted
  if (!c.connected) { state.pendingTabs.push(st); return null; }
  try {
    switch (st.type) {
      case "query": {
        const t = addTab(new QueryTab(st.conn, st.sql || "", st.title));
        const m = /^Query (\d+)$/.exec(st.title || "");
        if (m) queryCounter = Math.max(queryCounter, +m[1]);
        t.fileName = st.fileName || null;
        t.filePath = st.filePath || null;
        t.dirty = !!st.dirty;
        t.setTitle(t.title, t.dirty);
        if (st.limit) t.limitSel.value = st.limit;
        if (st.schema) t._wantSchema = st.schema;
        if (st.params) t.params = st.params;
        if (Array.isArray(st.cursor)) t.editor.ta.setSelectionRange(st.cursor[0], st.cursor[1]);
        if (st.mode === "design") { await t.setMode("design", true); t.designer?.applyLayout(st.layout); }
        return t;
      }
      case "table": {
        if (st.data) TableTab.adopting = st.data;
        const t = openObject(st.conn, st.obj, st.sub || "Data");
        TableTab.adopting = null;
        if (st.data && t?.view) { t.view.where.value = st.where || ""; if (st.limit) t.view.limitSel.value = st.limit; await t.view.ready; t.updateTitle(); return t; }
        if (t?.view && (st.where || (st.limit && st.limit !== t.view.limitSel.value))) {
          t.view.where.value = st.where || "";
          if (st.limit) t.view.limitSel.value = st.limit;
          t.view.load();
        }
        return t;
      }
      case "code": {
        const t = st.isNew ? newObject(st.conn, st.obj.type, st.obj.schema) : openObject(st.conn, st.obj, true);
        if (t && (st.source !== null || st.call)) {
          await t.ready;
          if (st.source !== null && st.source !== undefined) { t.src.value = st.source; t.dirty = !st.isNew; t.setTitle(t.title, t.dirty); }
          if (st.call && t.call) t.call.value = st.call;
        }
        return t;
      }
      case "domain": return st.obj ? openObject(st.conn, st.obj) : newObject(st.conn, "domain", st.schema);
      case "newtable": return addTab(new TableDesignTab(st.conn, st.schema));
      case "editor": return st.selected ? openObject(st.conn, st.selected) : null;     // workspaces of version 1.5
    }
  } catch (e) { toast(`A tab could not be restored: ${e.message}`, "error"); }
  return null;
}

async function restoreWorkspace(ws) {
  if (!ws || !Array.isArray(ws.tabs)) return;
  state.restoring = true;
  state.pendingTabs = [];
  try {
    if (ws.sidebar) $("#sidebar").style.width = ws.sidebar + "px";
    const need = [...new Set([...(ws.connections || []), ...ws.tabs.map((t) => t.conn)])].filter((cid) => state.conns.has(cid));
    for (const cid of need) {
      setStatus(`Restoring the workspace: connecting ${state.conns.get(cid).name}…`, "busy");
      await connect(cid);
      const node = connNodeFor(cid);
      if (node && state.conns.get(cid)?.connected) await toggle(node, true);
    }
    let activeTab = null;
    for (let i = 0; i < ws.tabs.length; i++) {
      const t = await restoreTab(ws.tabs[i]);
      if (i === ws.active) activeTab = t;
    }
    state.workspaceName = ws.name || null;
    updateWorkspaceTitle();
    if (activeTab) activate(activeTab);
    const pend = state.pendingTabs.length;
    setStatus(pend ? `Workspace restored – ${pend} tab${pend === 1 ? "" : "s"} wait for their connection` : "Workspace restored", pend ? "" : "ok");
  } finally {
    state.restoring = false;
  }
}

async function restorePendingTabs(cid) {
  const mine = state.pendingTabs.filter((t) => t.conn === cid);
  state.pendingTabs = state.pendingTabs.filter((t) => t.conn !== cid);
  state.restoring = true;
  try { for (const st of mine) await restoreTab(st); } finally { state.restoring = false; }
  if (mine.length) setStatus(`${mine.length} tab${mine.length === 1 ? "" : "s"} of the workspace reopened`, "ok");
}

let lastAutosave = "";
function autosave(force = false) {
  if (SOLO || state.restoring || !getSettings().autosaveWorkspace) return;
  let json;
  try { json = JSON.stringify(collectWorkspace()); } catch { return; }
  if (!force && json === lastAutosave) return;
  lastAutosave = json;
  if (force) apiBeacon("workspace/autosave", { state: JSON.parse(json) });
  else api("workspace/autosave", { state: JSON.parse(json) }).catch(() => { lastAutosave = ""; });
}

function updateWorkspaceTitle() {
  document.title = state.workspaceName ? `${state.workspaceName} – Datakrator` : "Datakrator";
  $("#ws-name").textContent = state.workspaceName ? state.workspaceName : "";
  $("#ws-name").style.display = state.workspaceName ? "" : "none";
}

async function saveWorkspace(name) {
  try {
    await api("workspace/save", { name, state: { ...collectWorkspace(), name } });
    state.workspaceName = name;
    updateWorkspaceTitle();
    toast(`Workspace "${name}" saved`, "ok");
  } catch (e) { toast(e.message, "error"); }
}
async function saveWorkspaceAs() {
  const name = await promptDlg("Save workspace", "Name of the workspace (connections and tabs with their content are saved):", state.workspaceName || "");
  if (!name || !name.trim()) return;
  let list = [];
  try { list = (await api("workspace")).saved; } catch { /* ignore */ }
  if (list.some((w) => w.name === name.trim() && w.name !== state.workspaceName)
    && !(await confirmDlg("Save workspace", `A workspace named "${name.trim()}" already exists. Replace it?`, "Replace", true))) return;
  await saveWorkspace(name.trim());
}
async function closeAllTabs() {
  for (const t of [...state.tabs].filter((x) => !(x instanceof WelcomeTab))) {
    await closeTab(t);
    if (state.tabs.includes(t)) return false;      // the user kept a tab open
  }
  return true;
}
async function openWorkspace(name) {
  let ws;
  try { ws = await api("workspace/load", { name }); } catch (e) { toast(e.message, "error"); return; }
  if (state.tabs.some((t) => !(t instanceof WelcomeTab))
    && !(await confirmDlg("Open workspace", `Close the open tabs and open the workspace "${name}"?`, "Open", false))) return;
  if (!(await closeAllTabs())) return;
  state.pendingTabs = [];
  await restoreWorkspace({ ...ws, name });
  autosave();
}
async function manageWorkspaces() {
  let list = [];
  try { list = (await api("workspace")).saved; } catch (e) { toast(e.message, "error"); return; }
  const body = h("div.ws-list");
  let dlg;
  const draw = () => {
    body.innerHTML = "";
    if (!list.length) body.append(h("p.muted", "There are no saved workspaces yet. Use File ▸ Save workspace as… to save the current one."));
    for (const w of list) {
      body.append(h(`div.ws-item${w.name === state.workspaceName ? ".cur" : ""}`,
        h("div.ws-main", h("b", w.name), h("span.muted.small", `${w.tabs} tab${w.tabs === 1 ? "" : "s"} · saved ${w.saved_at || "?"}`)),
        h("button.btn.sm.primary", { on: { click: () => { dlg.close(); openWorkspace(w.name); } } }, "Open"),
        h("button.btn.sm", { title: "Delete the saved workspace", on: { click: async () => {
          if (!(await confirmDlg("Delete workspace", `Delete the saved workspace "${w.name}"?`, "Delete", true))) return;
          await api("workspace/delete", { name: w.name });
          list = list.filter((x) => x !== w);
          if (state.workspaceName === w.name) { state.workspaceName = null; updateWorkspaceTitle(); }
          draw();
        } } }, ib("remove", "Delete"))));
    }
  };
  draw();
  dlg = modal({ title: "Workspaces", width: 560, body,
    buttons: [{ label: "Save current as…", click: () => { saveWorkspaceAs(); } }, { label: "Close", primary: true }] });
}

// =====================================================================================
// Main menu
// =====================================================================================
function activeEditor() {
  const ed = SqlEditor.last;
  if (ed && !ed.ta.readOnly && document.body.contains(ed.el) && ed.el.offsetParent !== null) return ed;
  return null;
}
function focusedField() {
  const ae = document.activeElement;
  return ae && (ae.tagName === "TEXTAREA" || (ae.tagName === "INPUT" && /^(text|search|)$/.test(ae.type))) && !ae.readOnly ? ae : null;
}
function editCmd(cmd) {
  const ed = activeEditor();
  const el = focusedField() || ed?.ta;
  if (!el) { toast("Click into an editor first", "info"); return; }
  el.focus();
  if (cmd === "paste") {
    navigator.clipboard.readText().then((t) => {
      if (ed && el === ed.ta) ed.insert(t);
      else if (!document.execCommand("insertText", false, t)) { el.setRangeText(t, el.selectionStart, el.selectionEnd, "end"); el.dispatchEvent(new Event("input", { bubbles: true })); }
    }).catch(() => toast("The browser did not allow reading the clipboard – use Ctrl+V", "error"));
    return;
  }
  if (cmd === "selectAll") { el.select(); return; }
  if (!document.execCommand(cmd)) toast(`Use the keyboard shortcut for ${cmd}`, "info");
}
function editorCmd(fn) {
  const ed = activeEditor();
  if (!ed) { toast("Click into an SQL editor first", "info"); return; }
  ed.focus();
  fn(ed);
}
const formatEd = (ed) => ed.transform((t) => formatSql(t, getFormatOptions()));

/** context menu of every SQL editor (replaces the browser's own menu) */
SqlEditor.menu = (ed) => {
  const ro = ed.ta.readOnly;
  const [s, e] = ed.selection;
  const sel = s !== e;
  const q = state.tabs.find((t) => t instanceof QueryTab && t.editor === ed) || null;
  const def = defaultLanguageId();
  const langs = getLanguages().filter((l) => l.enabled);
  const run = (fn) => () => { ed.focus(); fn(ed); };
  if (ro) {
    return [
      { label: "Copy", kbd: "Ctrl+C", disabled: !sel, click: () => editCmd("copy") },
      { label: "Select all", kbd: "Ctrl+A", click: () => editCmd("selectAll") },
    ];
  }
  return [
    q ? { label: sel ? "Run selection" : "Run statement at cursor", kbd: "Ctrl+Enter", icon: "▶", click: () => q.run("current") } : null,
    q ? { label: "Run script", kbd: "F5", icon: "▶▶", click: () => q.run("all") } : null,
    q ? "-" : null,
    { label: "Undo", kbd: "Ctrl+Z", click: () => editCmd("undo") },
    { label: "Redo", kbd: "Ctrl+Y", click: () => editCmd("redo") },
    "-",
    { label: "Cut", kbd: "Ctrl+X", disabled: !sel, click: () => editCmd("cut") },
    { label: "Copy", kbd: "Ctrl+C", disabled: !sel, click: () => editCmd("copy") },
    { label: "Paste", kbd: "Ctrl+V", click: () => editCmd("paste") },
    { label: "Delete", kbd: "Del", disabled: !sel, click: run((x) => x.insert("")) },
    { label: "Select all", kbd: "Ctrl+A", click: () => editCmd("selectAll") },
    "-",
    { label: "Code completion", kbd: "Ctrl+Space", click: run((x) => x.showCompletions(true)) },
    { label: "Comment / uncomment", kbd: "Ctrl+/", click: run((x) => x.toggleComment()) },
    { label: sel ? "Format selection" : "Format SQL", kbd: "Ctrl+Shift+F", click: run(formatEd) },
    { label: "Change case", sub: [
      { label: "UPPER CASE", kbd: "Ctrl+Shift+U", disabled: !sel, click: run((x) => x.transform((t) => t.toUpperCase(), false)) },
      { label: "lower case", kbd: "Ctrl+Shift+L", disabled: !sel, click: run((x) => x.transform((t) => t.toLowerCase(), false)) },
    ] },
    q ? "-" : null,
    q ? { label: "Copy as", icon: ib("copy"), sub: langs.length ? langs.map((l) => ({ label: l.name, kbd: l.id === def ? "Ctrl+Shift+C" : "", click: () => q.copyAs(l.id) }))
      : [{ label: "(no languages set up)", disabled: true }] } : null,
    q ? { label: "Paste from", icon: ib("paste"), sub: [{ label: "Detect automatically", click: () => q.pasteFrom(null) }, "-",
      ...langs.map((l) => ({ label: l.name, kbd: l.id === def ? "Ctrl+Shift+V" : "", click: () => q.pasteFrom(l.id) }))] } : null,
    q ? "-" : null,
    q ? { label: "Open file…", click: () => q.openFile() } : null,
    q ? { label: "Save file", kbd: "Ctrl+S", click: () => q.saveFile() } : null,
  ].filter(Boolean).filter((x, i, a) => !(x === "-" && (i === 0 || a[i - 1] === "-")));
};

// ------------------------------------------------------------------ keyboard shortcuts of the whole program
// Ctrl+Alt+letter (⌘+⌥ on a Mac). On keyboards where Ctrl+Alt is AltGr (Windows, e.g. the Slovenian layout) a
// combination that types a character there (Ctrl+Alt+V = @) types it in a text field and runs the command elsewhere.
const EDITOR_KEYS = { table: "T", view: "V", procedure: "P", function: "U", trigger: "R", sequence: "G", domain: "D",
  index: "I", exception: "X", package: "K" };
const TOOL_KEYS = { schema: "C", datacmp: "Shift+C", pump: "M", backup: "B", restore: "Shift+B", search: "S", structsearch: "Shift+S", trace: "Shift+T", gtt: "Shift+G", import: "Shift+I" };
const kbdLabel = (k) => (k ? "Ctrl+Alt+" + k : "");
const SHORTCUTS = [
  { group: "Windows", keys: "Ctrl+Alt+N", label: "New query (SQL editor)", run: () => newQuery() },
  { group: "Windows", keys: "Ctrl+Alt+W", label: "Close the tab", run: () => state.active && closeTab(state.active) },
  { group: "Windows", keys: "Ctrl+Alt+PageDown", label: "Next tab", run: () => stepTab(1) },
  { group: "Windows", keys: "Ctrl+Alt+PageUp", label: "Previous tab", run: () => stepTab(-1) },
  { group: "Windows", keys: "Ctrl+Alt+H", label: "Start page", run: () => openWelcome() },
  { group: "Windows", keys: "Ctrl+Alt+O", label: "Filter of the navigator (find an object)", run: () => { const f = $("#tree-filter"); f.removeAttribute("readonly"); f.focus(); f.select(); } },
  { group: "Windows", keys: "Ctrl+Alt+Shift+N", label: "New connection…", run: () => connectionDialog() },
  { group: "Windows", keys: "Ctrl+,", label: "Settings", run: () => openSettings() },
  { group: "Windows", keys: "F1", label: "Help: the guide of what you are doing, shortcuts", run: () => showHelp(helpTopic()) },
  { group: "SQL files", keys: "Ctrl+O", label: "Open an SQL file (in the active SQL editor or a new one)", run: () => openSqlFile() },
  { group: "SQL files", keys: "Ctrl+S", label: "Save the SQL file", run: () => (state.active instanceof QueryTab ? state.active.saveFile() : null), only: () => state.active instanceof QueryTab },
  { group: "SQL files", keys: "Ctrl+Shift+S", label: "Save the SQL file as…", run: () => state.active.saveFile(true), only: () => state.active instanceof QueryTab },
  ...Object.entries(EDITOR_KEYS).map(([t, k]) => ({ group: "Editors", keys: kbdLabel(k), label: `${CAP(t)}…`, run: () => editorShortcut(t) })),
  ...TOOL_ORDER.filter((k) => k !== "-" && TOOL_KEYS[k]).map((k) => ({ group: "Tools", keys: kbdLabel(TOOL_KEYS[k]), label: TOOLS[k].title + "…", run: () => openTool(k) })),
];

function stepTab(dir) {
  if (!state.tabs.length) return;
  const i = state.tabs.indexOf(state.active);
  activate(state.tabs[(i + dir + state.tabs.length) % state.tabs.length]);
}

function editorShortcut(otype) {
  const cid = currentConn();
  if (!cid) { toast("No active connection – connect first.", "error"); return; }
  const c = state.conns.get(cid);
  if (!(c.object_types || []).includes(otype)) { toast(`${c.name} has no ${(TYPE_LABEL[otype] || otype)} objects`, "error"); return; }
  openEditor(cid, otype);
}

async function openSqlFile() {
  const q = state.active instanceof QueryTab ? state.active : newQuery();
  if (q) await q.openFile();
}

/** does the key event match "Ctrl+Alt+Shift+X" / "Ctrl+," / "F1" … */
function keyMatches(e, spec) {
  const parts = spec.split("+");
  const key = parts.pop();
  const want = { ctrl: parts.includes("Ctrl"), alt: parts.includes("Alt"), shift: parts.includes("Shift") };
  if (!!(e.ctrlKey || e.metaKey) !== want.ctrl || !!e.altKey !== want.alt || !!e.shiftKey !== want.shift) return false;
  if (key.length > 1) return e.key === key;                       // F1, PageDown …
  const k = key.toLowerCase();
  if (/^[a-z]$/.test(k)) {
    if ((e.key || "").toLowerCase() === k) return true;
    // AltGr: the key typed a character – in a text field it stays a character, elsewhere the command runs
    const editable = e.target?.closest?.("input, textarea, select, [contenteditable=true]");
    return !editable && e.code === "Key" + key.toUpperCase();
  }
  return e.key === key;
}

function shortcutKeydown(e) {
  if (e.defaultPrevented || e.repeat) return;
  if (document.querySelector(".modal-back") && !/^F1$/.test(e.key)) return;     // a dialog is open: its own keys
  for (const sc of SHORTCUTS) {
    if (!sc.keys || !keyMatches(e, sc.keys)) continue;
    if (sc.only && !sc.only()) return;
    if (sc.keys === "Ctrl+S" || sc.keys === "Ctrl+Shift+S") { if (!(state.active instanceof QueryTab)) return; }
    e.preventDefault();
    e.stopPropagation();
    closeMenu();
    sc.run();
    return;
  }
}

async function fileMenu() {
  let saved = [];
  try { saved = (await api("workspace")).saved; } catch { /* ignore */ }
  const wsItems = saved.map((w) => ({ label: w.name, kbd: w.saved_at || "", icon: w.name === state.workspaceName ? "✔" : "", click: () => openWorkspace(w.name) }));
  return [
    { label: "New connection…", icon: iconEl("conn"), kbd: "Ctrl+Alt+Shift+N", click: () => connectionDialog() },
    "-",
    { label: state.workspaceName ? `Save workspace "${state.workspaceName}"` : "Save workspace", disabled: !state.workspaceName, click: () => saveWorkspace(state.workspaceName) },
    { label: "Save workspace as…", click: saveWorkspaceAs },
    { label: "Open workspace", sub: [...(wsItems.length ? wsItems : [{ label: "(no saved workspaces)", disabled: true }]), "-", { label: "Manage workspaces…", click: manageWorkspaces }] },
    "-",
    { label: "Settings…", icon: iconEl("settings"), kbd: "Ctrl+,", click: () => openSettings() },
  ];
}

function editMenu() {
  const ed = activeEditor();
  const field = !!(focusedField() || ed);
  const q = state.active instanceof QueryTab && state.active.mode === "sql" ? state.active : null;
  const lang = getLanguages().find((l) => l.id === defaultLanguageId());
  return [
    { label: "Undo", kbd: "Ctrl+Z", disabled: !field, click: () => editCmd("undo") },
    { label: "Redo", kbd: "Ctrl+Y", disabled: !field, click: () => editCmd("redo") },
    "-",
    { label: "Cut", kbd: "Ctrl+X", disabled: !field, click: () => editCmd("cut") },
    { label: "Copy", kbd: "Ctrl+C", disabled: !field, click: () => editCmd("copy") },
    { label: "Paste", kbd: "Ctrl+V", disabled: !field, click: () => editCmd("paste") },
    { label: "Select all", kbd: "Ctrl+A", disabled: !field, click: () => editCmd("selectAll") },
    "-",
    { label: "Comment / uncomment", kbd: "Ctrl+/", disabled: !ed, click: () => editorCmd((e) => e.toggleComment()) },
    { label: "Format SQL", kbd: "Ctrl+Shift+F", disabled: !ed, click: () => editorCmd(formatEd) },
    { label: "UPPER CASE", kbd: "Ctrl+Shift+U", disabled: !ed, click: () => editorCmd((e) => e.transform((t) => t.toUpperCase(), false)) },
    { label: "lower case", kbd: "Ctrl+Shift+L", disabled: !ed, click: () => editorCmd((e) => e.transform((t) => t.toLowerCase(), false)) },
    "-",
    { label: `Copy as ${lang?.name || "code"}`, kbd: "Ctrl+Shift+C", disabled: !q || !lang, click: () => q.copyAs(lang.id) },
    { label: "Paste from code", kbd: "Ctrl+Shift+V", disabled: !q, click: () => q.pasteFrom(null) },
    "-",
    { label: "SQL formatting settings…", click: () => openSettings("format") },
  ];
}

function editorsMenu() {
  const cid = currentConn();
  if (!cid) return [{ label: "New query (SQL editor)", kbd: "Ctrl+Alt+N", disabled: true }, "-", { label: "Connect to a database first", disabled: true }, { label: "New connection…", click: () => connectionDialog() }];
  const c = state.conns.get(cid);
  const types = EDITOR_TYPES.filter((t) => (c.object_types || []).includes(t));
  return [
    { label: "New query (SQL editor)", kbd: "Ctrl+Alt+N", icon: iconEl("sql"), click: newQuery },
    "-",
    { label: c.name, icon: iconEl("conn"), disabled: true },
    ...types.map((t) => ({ label: `${CAP(t)}…`, icon: iconEl(t), kbd: kbdLabel(EDITOR_KEYS[t]), click: () => openEditor(cid, t) })),
    "-",
    { label: "New", sub: types.filter((t) => t !== "index").map((t) => ({ label: `New ${TYPE_LABEL[t] || t}…`, icon: iconEl(t), click: () => newObject(cid, t, c.default_schema ?? null) })) },
  ];
}

/** Tools: the wizards of the advanced tools (each opens in its own tab) */
function toolsMenu() {
  return [
    ...TOOL_ORDER.map((k) => (k === "-" ? "-" : { label: TOOLS[k].title + "…", icon: toolIcon(k, 15), kbd: kbdLabel(TOOL_KEYS[k]), click: () => openTool(k) })),
    "-",
    { label: "Upgrade a Firebird database file…", icon: dbIcon("firebird", 15), click: () => upgradeDialog() },
  ];
}

/** Window: every open tab (choose one to show it) and the Start page when it is closed */
function windowMenu() {
  const items = state.tabs.map((t, i) => ({
    label: t.title + (t.dirty ? " •" : ""),
    icon: tabIcon(t),
    kbd: t === state.active ? "●" : (t.conn && state.conns.get(t.conn)?.name) || "",
    click: () => activate(t),
  }));
  const hasStart = state.tabs.some((t) => t instanceof WelcomeTab);
  const out = items.length ? items : [{ label: "(no open windows)", disabled: true }];
  setTimeout(() => document.querySelector(".ctx-menu")?.classList.add("tab-list-menu"), 0);
  // the commands first – with many windows the list below scrolls
  return [
    !hasStart && !SOLO ? { label: "Show Start page", icon: iconEl("home"), kbd: "Ctrl+Alt+H", click: openWelcome } : null,
    SOLO ? { label: document.body.classList.contains("solo-nav") ? "Hide the navigator" : "Show the navigator", click: () => document.body.classList.toggle("solo-nav") } : null,
    SOLO && state.active ? { label: "Return this tab to the main window", icon: "⇤", click: () => returnToMain(state.active) } : null,
    state.active && !(state.active instanceof WelcomeTab) ? { label: "Open this tab in a new window", icon: "⧉", click: () => openInNewWindow(state.active) } : null,
    { label: "Next tab", kbd: "Ctrl+Alt+PgDn", disabled: state.tabs.length < 2, click: () => stepTab(1) },
    { label: "Previous tab", kbd: "Ctrl+Alt+PgUp", disabled: state.tabs.length < 2, click: () => stepTab(-1) },
    { label: "Close tab", kbd: "Ctrl+Alt+W", disabled: !state.active || state.active instanceof WelcomeTab, click: () => closeTab(state.active) },
    { label: "Close all tabs", disabled: !state.tabs.length, click: closeAllTabs },
    { label: "Close all windows except the active one", disabled: state.tabs.length < 2, click: async () => {
      for (const t of state.tabs.filter((x) => x !== state.active)) await closeTab(t);     // one after another (unsaved changes ask)
    } },
    "-",
    ...out,
    ...(OTHER_WINDOWS.length || SOLO ? ["-", { label: "Other windows", disabled: true, cls: "menu-head" }] : []),
    SOLO ? { label: "The main window", icon: "▣", click: () => focusWindow("main") } : null,
    !SOLO && OTHER_WINDOWS.length ? { label: "Merge all windows into this one", icon: "⇲", click: mergeAllWindows } : null,
    ...OTHER_WINDOWS.map((w) => ({ label: w.title || "(a tab)", icon: "⧉", kbd: w.tabs > 1 ? `${w.tabs} tabs` : "", click: () => focusWindow(w.wid) })),
  ].filter(Boolean);
}

function helpMenu() {
  return [
    { label: "Help and shortcuts", kbd: "F1", click: () => showHelp(helpTopic()) },
    { label: IN_SHELL ? "User guide (in its own window)" : "User guide (in the browser)", click: () => openDocs(`/static/docs/${helpLang()}/index.html`) },
    { label: "Start page", kbd: "Ctrl+Alt+H", click: openWelcome },
    "-",
    { label: "Check for updates…", click: () => checkUpdates({ manual: true }) },
    { label: "About Datakrator", click: () => showAbout(state.drivers) },
  ];
}

function setupMenubar() {
  const bar = $("#menubar");
  // name, access letter (Alt + letter), items
  const menus = [["File", "F", fileMenu], ["Edit", "E", editMenu], ["Editors", "d", editorsMenu], ["Tools", "T", toolsMenu], ["Window", "W", windowMenu], ["Help", "H", helpMenu]];
  let openName = null;
  const buttons = [];
  menus.forEach(([name, letter, build], idx) => {
    const i = name.indexOf(letter);
    const b = h("button.mb-item", { type: "button", "data-menu": name, title: `${name} (Alt+${letter.toUpperCase()})` },
      name.slice(0, i), h("u.mn", name[i]), name.slice(i + 1));
    const open = async (keyboard = false) => {
      openName = name;
      bar.querySelectorAll(".mb-item").forEach((x) => x.classList.toggle("open", x === b));
      bar.classList.toggle("kbd", keyboard);
      if (name === "Window") await Promise.race([refreshOtherWindows(), new Promise((r) => setTimeout(r, 800))]);   // (the other windows as they are now)
      const items = await build();
      if (openName !== name) return;
      const r = b.getBoundingClientRect();
      contextMenu(r.left, r.bottom + 2, items, () => { b.classList.remove("open"); bar.classList.remove("kbd"); if (openName === name) openName = null; },
        { keyboard, nav: (dir) => buttons[(idx + dir + buttons.length) % buttons.length].open(true) });
    };
    b.open = open;
    b.letter = letter.toLowerCase();
    b.addEventListener("mousedown", (e) => { e.preventDefault(); if (openName === name) closeMenu(); else open(); });
    b.addEventListener("mouseenter", () => { if (openName && openName !== name) open(); });
    buttons.push(b);
    bar.append(b);
  });
  // Alt + letter opens a menu (F10: the first one); Alt held shows the access letters
  document.addEventListener("keydown", (e) => {
    if (e.key === "Alt") { document.body.classList.add("alt-held"); return; }
    if (document.querySelector(".modal-back")) return;
    if (e.key === "F10" && !e.ctrlKey && !e.altKey && !e.shiftKey) { e.preventDefault(); buttons[0].open(true); return; }
    if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.getModifierState?.("AltGraph")) return;
    const k = /^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase() : (e.key || "").toLowerCase();
    const b = buttons.find((x) => x.letter === k);
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    b.open(true);
  }, true);
  document.addEventListener("keyup", (e) => { if (e.key === "Alt" || !e.altKey) document.body.classList.remove("alt-held"); });
  window.addEventListener("blur", () => document.body.classList.remove("alt-held"));
}

Object.assign(App, {
  openObject, newObject, fkJump, linkTabDialog, openQuery: (c, sql) => openQuery(c, sql),
  conn: (id) => state.conns.get(id), words,
  dataTypes: async (id) => (await words(id)).data_types || [],
  confirm: (title, text) => confirmDlg(title, text, "Yes", true),
  status: (t, k) => setStatus(t, k),
  applyTheme, settingsChanged: () => { lastAutosave = ""; autosave(); },
});

/** the strip of the main window takes tabs dragged from windows of single tabs */
function tabDropTarget() {
  const bar = $("#tabbar");
  const mark = h("div.tab-drop-mark");
  const indexAt = (x) => {
    const tabs = [...bar.querySelectorAll(".tab")];
    const i = tabs.findIndex((b) => { const r = b.getBoundingClientRect(); return x < r.left + r.width / 2; });
    return i < 0 ? tabs.length : i;
  };
  const showMark = (x) => {
    const tabs = [...bar.querySelectorAll(".tab")];
    const i = indexAt(x);
    const br = bar.getBoundingClientRect();
    const left = tabs.length ? (i < tabs.length ? tabs[i].getBoundingClientRect().left : tabs[tabs.length - 1].getBoundingClientRect().right) : br.left;
    mark.style.left = `${left - br.left + bar.scrollLeft - 1}px`;
    if (!mark.isConnected) bar.append(mark);
  };
  const ours = (e) => [...(e.dataTransfer?.types || [])].includes(TAB_MIME);
  bar.addEventListener("dragover", (e) => { if (!ours(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; bar.classList.add("drop-here"); showMark(e.clientX); });
  bar.addEventListener("dragleave", (e) => { if (!bar.contains(e.relatedTarget)) { bar.classList.remove("drop-here"); mark.remove(); } });
  bar.addEventListener("drop", (e) => {
    if (!ours(e)) return;
    e.preventDefault();
    bar.classList.remove("drop-here");
    mark.remove();
    let d = null;
    try { d = JSON.parse(e.dataTransfer.getData(TAB_MIME)); } catch { d = null; }
    if (!d?.wid || !CHANNEL) return;
    CHANNEL.postMessage({ type: "pull", wid: d.wid, tab: d.tab, index: indexAt(e.clientX) });
  });
}

async function main() {
  initSplash();
  applyTheme();
  initTabStrip();
  $("#theme-btn").addEventListener("click", () => {
    const t = THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length];
    const s = getSettings();
    if (s.theme !== "system") storage("settings", { ...s, theme: t });
    setTheme(t);
  });
  setupMenubar();
  $("#btn-help").addEventListener("click", showHelp);
  const tf = $("#tree-filter");
  tf.addEventListener("input", debounce(applyTreeFilter, 120));
  // the field starts read-only so that the browser does not offer saved logins / passwords in it
  const unlock = () => tf.removeAttribute("readonly");
  tf.addEventListener("pointerdown", unlock);
  tf.addEventListener("focus", unlock);
  const sys = $("#show-system");
  sys.checked = state.showSystem;
  sys.addEventListener("change", () => {
    state.showSystem = sys.checked;
    storage("showSystem", sys.checked);
    for (const c of state.conns.values()) if (c.connected) refreshConnTree(c.id);
  });
  sidebarResizer();
  // the shortcuts of the program (capture: also while an editor has the focus)
  document.addEventListener("keydown", shortcutKeydown, true);
  // editor shortcuts (capture: the editor stops the propagation of its own keys)
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || !e.shiftKey || !e.target.classList?.contains("input-ta")) return;
    const k = e.key.toLowerCase();
    const map = { f: formatEd, u: (ed) => ed.transform((t) => t.toUpperCase(), false), l: (ed) => ed.transform((t) => t.toLowerCase(), false) };
    if (map[k] && activeEditor() && !activeEditor().ta.readOnly) { e.preventDefault(); e.stopPropagation(); map[k](activeEditor()); }
  }, true);
  window.addEventListener("beforeunload", (e) => {
    autosave(true);
    if (!getSettings().autosaveWorkspace && state.tabs.some((t) => t.dirty)) { e.preventDefault(); e.returnValue = ""; }
  });
  // (in the window of the program, Python says it as the main window closes – with where the other windows were)
  window.addEventListener("pagehide", () => { autosave(true); if (!SOLO && !IN_SHELL && !/QtWebEngine/.test(navigator.userAgent)) apiBeacon("windows/main_closed"); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") autosave(true); });
  try {
    state.drivers = await api("drivers");
    const info = await api("info");
    $("#version").textContent = "v" + info.version;
    await loadConnections();
  } catch (e) {
    setStatus(e.message, "error");
  }
  closeSplash();
  refreshOtherWindows();
  setInterval(refreshOtherWindows, 4000);
  if (!SOLO) tabDropTarget();
  if (SOLO) { await openHandoff(SOLO); return; }
  openWelcome();
  if (getSettings().restoreWorkspace) {
    try {
      const ws = (await api("workspace")).current;
      if (ws && ws.tabs?.length) await restoreWorkspace(ws);
      else if (ws?.name) { state.workspaceName = ws.name; updateWorkspaceTitle(); }
    } catch (e) { toast(`The workspace could not be restored: ${e.message}`, "error"); }
  }
  lastAutosave = JSON.stringify(collectWorkspace());
  setInterval(() => autosave(), 2500);
  if (getSettings().restoreWorkspace) await reopenWindows();
  autoCheckUpdates();
}

// ------------------------------------------------------------------ help: shortcuts + the user guide (docs/<lang>/<topic>.html)
const HELP_TOPICS = [["keys", "Keys and shortcuts"], ["index", "Overview"], ["desktop", "A program of its own"], ["connections", "Connections & navigator"],
  ["sql-editor", "SQL editor"], ["design-view", "Design view"], ["grid", "Grid, formulas & export"], ["structure", "Structure"],
  ["tools", "Tools"], ["files", "Files as databases (Excel, CSV)"], ["import", "Import from a file"], ["cross-database", "Cross-database queries"],
  ["trace-audit", "Firebird trace & audit"], ["gtt-mirror", "Firebird GTT mirror"]];
function helpLang() {
  const saved = storage("helpLang");
  if (saved === "sl" || saved === "en") return saved;
  return (navigator.language || "").toLowerCase().startsWith("sl") ? "sl" : "en";
}
/** the topic of F1: the guide of the open tool / of a cross-database query, else the shortcuts */
function helpTopic() {
  const t = state.active;
  if (t instanceof ToolTab) return { trace: "trace-audit", gtt: "gtt-mirror", import: "import" }[t.tool] || "tools";
  if (inNavigator()) return "connections";      // (in the navigator)
  const drv = state.conns.get(t?.conn)?.driver;
  if (t instanceof QueryTab) {
    if (drv === "xdb") return "cross-database";
    if (drv === "csv" || drv === "excel") return "files";
    return t.mode === "design" ? "design-view" : "sql-editor";
  }
  if (t instanceof TableTab) {
    if (t.activeSubName() !== "Data") return "structure";
    return drv === "csv" || drv === "excel" ? "files" : "grid";     // (writing to the file, the warning when it is open elsewhere)
  }
  if (t instanceof TableDesignTab || t instanceof CodeTab || t instanceof DomainEditorTab) return "structure";
  if (IN_SHELL && t instanceof WelcomeTab) return "desktop";      // (the program in a window of its own: its windows, dialogs)
  return "keys";
}

/** a page of the user guide shown inside the help: its content (main), pictures and links that work here */
async function helpPage(lang, topic, host, go) {
  host.replaceChildren(h("div.muted", "Loading…"));
  try {
    const r = await fetch(`/static/docs/${lang}/${topic}.html`, { cache: "no-store" });
    if (!r.ok) throw new Error(`${r.status}`);
    const doc = new DOMParser().parseFromString(await r.text(), "text/html");
    const main = doc.querySelector("main");
    main.querySelector("footer")?.remove();
    for (const img of main.querySelectorAll("img")) img.setAttribute("src", new URL(img.getAttribute("src"), `${location.origin}/static/docs/${lang}/`).pathname);
    for (const a of main.querySelectorAll("a[href]")) {
      const href = a.getAttribute("href");
      const m = href.match(/^([\w-]+)\.html(#.*)?$/);
      if (m) { a.addEventListener("click", (e) => { e.preventDefault(); go(m[1]); }); continue; }
      if (href.startsWith("#")) { a.addEventListener("click", (e) => { e.preventDefault(); host.querySelector(href)?.scrollIntoView({ behavior: "smooth" }); }); continue; }
      a.target = "_blank"; a.rel = "noopener";
    }
    host.replaceChildren(...main.childNodes);
    host.scrollTop = 0;
  } catch (e) { host.replaceChildren(h("div.errbox", `The guide could not be loaded (${e.message})`)); }
}

/** all pages of the user guide of a language, split into sections (for the search in the help) */
const helpIndexCache = new Map();
async function helpIndex(lang) {
  if (helpIndexCache.has(lang)) return helpIndexCache.get(lang);
  const pages = await Promise.all(HELP_TOPICS.filter(([t]) => t !== "keys").map(async ([topic, label]) => {
    try {
      const r = await fetch(`/static/docs/${lang}/${topic}.html`);
      if (!r.ok) return null;
      const main = new DOMParser().parseFromString(await r.text(), "text/html").querySelector("main");
      main.querySelector("footer")?.remove();
      const title = main.querySelector("h1")?.textContent || label;
      const sections = [];
      let cur = { id: "", head: title, text: [] };
      for (const el of main.children) {
        if (el.tagName === "H2") { sections.push(cur); cur = { id: el.id, head: el.textContent, text: [] }; continue; }
        if (el.tagName !== "H1" && el.tagName !== "NAV") cur.text.push(el.textContent);
      }
      sections.push(cur);
      return { topic, title, sections: sections.map((x) => ({ ...x, text: x.text.join(" ").replace(/\s+/g, " ").trim() })) };
    } catch { return null; }
  }));
  const idx = pages.filter(Boolean);
  helpIndexCache.set(lang, idx);
  return idx;
}
const fold = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
/** sections of the guide that contain all the words: [{topic, title, id, head, snippet, score}] */
export function helpSearch(index, query) {
  const words = fold(query).split(/\s+/).filter((w) => w.length > 1);
  if (!words.length) return [];
  const out = [];
  for (const p of index) {
    for (const sec of p.sections) {
      const hay = fold(`${sec.head} ${sec.text}`);
      if (!words.every((w) => hay.includes(w))) continue;
      const head = fold(sec.head);
      const score = words.reduce((n, w) => n + (head.includes(w) ? 5 : 0) + (fold(p.title).includes(w) ? 2 : 0) + Math.min(hay.split(w).length - 1, 5), 0);
      const at = fold(sec.text).indexOf(words[0]);
      const from = Math.max(0, at - 70);
      const snippet = (from ? "…" : "") + sec.text.slice(from, from + 220) + (sec.text.length > from + 220 ? "…" : "");
      out.push({ topic: p.topic, title: p.title, id: sec.id, head: sec.head, snippet, score });
    }
  }
  return out.sort((a, b) => b.score - a.score).slice(0, 40);
}
/** marks the words in the text nodes of an element */
function markWords(root, query) {
  const words = fold(query).split(/\s+/).filter((w) => w.length > 1);
  if (!words.length) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const n of nodes) {
    const text = n.nodeValue, f = fold(text);
    const hits = [];
    for (const w of words) { let i = f.indexOf(w); while (i >= 0) { hits.push([i, i + w.length]); i = f.indexOf(w, i + w.length); } }
    if (!hits.length || n.parentElement?.closest("mark, script, style")) continue;
    hits.sort((a, b) => a[0] - b[0]);
    const frag = document.createDocumentFragment();
    let pos = 0;
    for (const [a, b] of hits) {
      if (a < pos) continue;
      frag.append(text.slice(pos, a), h("mark.help-mark", text.slice(a, b)));
      pos = b;
    }
    frag.append(text.slice(pos));
    n.replaceWith(frag);
  }
}

function showHelp(topic = "keys") {
  if (typeof topic !== "string") topic = "keys";
  let lang = helpLang();
  const content = h("div.help-content");
  const nav = h("div.help-nav");
  let query = "";
  const searchInp = h("input.input.sm.help-search", { type: "search", placeholder: "Search the guide…", spellcheck: false, autocomplete: "off",
    title: "Search in all pages of the user guide (Enter opens the first hit)" });
  let searchTimer = null;
  const runSearch = async () => {
    query = searchInp.value.trim();
    if (query.length < 2) { if (!query) go(topic); return; }
    nav.querySelectorAll(".help-tn").forEach((b) => b.classList.remove("on"));
    content.replaceChildren(h("div.muted", "Searching…"));
    const hits = helpSearch(await helpIndex(lang), query);
    if (searchInp.value.trim() !== query) return;
    const list = h("div.help-results");
    for (const x of hits) {
      const item = h("button.help-hit", { type: "button", on: { click: () => openHit(x) } },
        h("div.help-hit-t", h("b", x.title), x.id ? ` › ${x.head}` : ""), h("div.help-hit-s", x.snippet));
      markWords(item.lastChild, query);
      list.append(item);
    }
    content.replaceChildren(h("h1", `Search: ${query}`),
      hits.length ? h("p.lead", `${hits.length} section${hits.length === 1 ? "" : "s"} of the guide`) : h("p.lead", "Nothing found – try other words (English or Slovenian, depending on the language below)."),
      list);
    content.scrollTop = 0;
  };
  const openHit = async (x) => {
    await go(x.topic);
    markWords(content, query);
    const target = (x.id && content.querySelector(`#${CSS.escape(x.id)}`)) || content.querySelector("mark.help-mark");
    target?.scrollIntoView({ block: "start" });
  };
  searchInp.addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 250); });
  searchInp.addEventListener("keydown", async (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      clearTimeout(searchTimer);
      await runSearch();
      const first = helpSearch(await helpIndex(lang), searchInp.value.trim())[0];
      if (first) openHit(first);
    }
  });
  const langSel = h("select.input.sm.help-lang", { title: "Language of the user guide", on: { change: () => { lang = langSel.value; storage("helpLang", lang); if (searchInp.value.trim().length > 1) runSearch(); else go(topic); } } },
    h("option", { value: "en", selected: lang === "en" }, "English"), h("option", { value: "sl", selected: lang === "sl" }, "Slovenščina"));
  const go = (t) => {
    topic = t;
    nav.querySelectorAll(".help-tn").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
    if (t === "keys") { content.replaceChildren(keysHelp()); content.scrollTop = 0; return Promise.resolve(); }
    return helpPage(lang, t, content, go);
  };
  nav.append(searchInp, ...HELP_TOPICS.map(([t, label]) => h("button.help-tn", { type: "button", "data-t": t, on: { click: () => go(t) } }, label)),
    h("div.help-navfoot", langSel,
      h("button.btn.sm", { type: "button", title: "The user guide as web pages", on: { click: () => openDocs(`/static/docs/${lang}/${topic === "keys" ? "index" : topic}.html`) } }, IN_SHELL ? "Open in its own window ↗" : "Open in the browser ↗")));
  modal({
    title: "Help", width: 1040, cls: "help-modal",
    body: h("div.help-wrap", nav, content),
    buttons: [{ label: "Close", primary: true }],
  });
  go(topic);
}

function keysHelp() {
  return h("div.help",
      h("h4", "Menus"),
      h("p", h("kbd", "Alt"), " + the underlined letter opens a menu (", h("kbd", "Alt+F"), " File, ", h("kbd", "Alt+E"), " Edit, ",
        h("kbd", "Alt+D"), " Editors, ", h("kbd", "Alt+T"), " Tools, ", h("kbd", "Alt+W"), " Window, ", h("kbd", "Alt+H"), " Help; ",
        h("kbd", "F10"), " the first one). In an open menu: the underlined letter, ", h("kbd", "↑ ↓"), ", ", h("kbd", "→"), " / ",
        h("kbd", "Enter"), " opens a submenu, ", h("kbd", "←"), " / ", h("kbd", "Esc"), " closes it, ", h("kbd", "← →"), " on the top level moves to the next menu."),
      ...["Windows", "SQL files", "Editors", "Tools"].flatMap((g) => [
        h("h4", g === "Editors" ? "Editors (of the active connection)" : g),
        h("table.simple", h("tbody", SHORTCUTS.filter((x) => x.group === g).map((x) => h("tr", h("td", h("kbd", x.keys.replace("PageDown", "PgDn").replace("PageUp", "PgUp"))), h("td", x.label)))))]),
      h("p.muted", "On a keyboard where Ctrl+Alt is AltGr (e.g. the Slovenian layout), a combination that types a character (Ctrl+Alt+V = @, Ctrl+Alt+B = {) types it in a text field and runs the command everywhere else."),
      h("h4", "SQL editor"),
      h("table.simple", h("tbody",
        [["Ctrl+Enter / F9", "run the statement at the cursor or the selection"], ["Ctrl+Shift+Enter / F5", "run the whole script"],
          ["Ctrl+Space", "code completion (automatic after 2 letters and after a dot)"], ["Ctrl+/", "comment / uncomment lines"],
          ["Ctrl+Shift+F", "format the SQL (selection or all) – File ▸ Settings ▸ SQL formatting"], ["Ctrl+Shift+U / L", "selection to UPPER / lower case"],
          ["Ctrl+Shift+C", "copy the SQL as code of the default programming language"], ["Ctrl+Shift+V", "paste SQL out of program code (default language)"],
          ["Tab / Shift+Tab", "indent the selected lines"], ["Ctrl+S", "save .sql"]].map(([k, v]) => h("tr", h("td", h("kbd", k)), h("td", v))))),
      h("h4", "Grid (like Excel)"),
      h("table.simple", h("tbody",
        [["▾ in a column header", "sorting, filter by condition and by values (Shift+click adds a sort key)"],
          ["Click / Shift+click / drag", "select cells; sum, average and count are shown at the bottom"],
          ["Ctrl+C / Ctrl+A", "copy the selection (to Excel) / select all"], ["Arrows, PgUp/PgDn, Ctrl+Home/End", "navigation"], ["Drag a header", "move a column"], ["F2 / typing, Delete, Insert", "edit a cell, set NULL, new row – saved on Commit"],
          ["Double-click the header border", "auto-fit the column"], ["Ctrl+G", "find a column"], ["ƒx New column", "computed column with a formula (display only)"]].map(([k, v]) => h("tr", h("td", h("kbd", k)), h("td", v))))),
      h("h4", "Formulas"),
      h("p", "Write formulas like in Excel tables. ", h("code", "[@Column]"), " is the value in the same row, ", h("code", "[Column]"),
        " inside SUM, AVERAGE, COUNTIF … means the whole column. Separate arguments with ", h("code", ","), " or ", h("code", ";"), " (then a comma is the decimal separator)."),
      h("ul",
        h("li", h("code", "=[@Price]*[@Quantity]*1.22")),
        h("li", h("code", '=IF([@Stock]<[@Minimum],"Order","")')),
        h("li", h("code", "=ROUND([@Amount]/SUM([Amount])*100,1)"), " – share in %"),
        h("li", h("code", '=TEXT([@Date],"dd.mm.yyyy") & " – " & UPPER([@Customer])')),
        h("li", h("code", '=DATEDIF([@Birth date],TODAY(),"Y")'), " – age"),
        h("li", h("code", '=COUNTIF([City],[@City])'), " – how often the city occurs")));
}

main();
