// Pop-ups used while editing grid cells: date / time picker, foreign key lookup list, preview of the referenced
// row and the BLOB viewer.
import { h, esc, modal, toast, download } from "./util.js";

const pad = (n, l = 2) => String(n).padStart(l, "0");
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];

function place(pop, rect) {
  document.body.append(pop);
  const w = pop.offsetWidth, hgt = pop.offsetHeight;
  let x = rect.left, y = rect.bottom + 2;
  if (x + w > innerWidth - 6) x = Math.max(6, innerWidth - w - 6);
  if (y + hgt > innerHeight - 6) y = Math.max(6, rect.top - hgt - 2);
  pop.style.left = x + "px";
  pop.style.top = y + "px";
}

/** parse "YYYY-MM-DD[ HH:MM[:SS[.fff]]]", "HH:MM[:SS]" or "DD.MM.YYYY …" */
function parseValue(s, kind) {
  const now = new Date();
  const r = { y: now.getFullYear(), m: now.getMonth(), d: now.getDate(), H: 0, M: 0, S: 0, ok: false };
  s = String(s || "").trim();
  let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?/) ||
    s.match(/^(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?/);
  if (m) {
    const iso = s[4] === "-";
    Object.assign(r, { y: +(iso ? m[1] : m[3]), m: +(m[2]) - 1, d: +(iso ? m[3] : m[1]), H: +(m[4] || 0), M: +(m[5] || 0), S: +(m[6] || 0), ok: true });
  } else if ((m = s.match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?/))) {
    Object.assign(r, { H: +m[1], M: +m[2], S: +(m[3] || 0), ok: true });
  } else if (kind !== "time") {
    // empty: today, time 00:00
  }
  return r;
}

/**
 * Calendar and clock. kind: "date" | "datetime" | "time".
 * opts: {rect, value, kind, onPick(text), onNull(), onClose()}
 */
export function datePicker(opts) {
  document.querySelectorAll(".dp-pop").forEach((p) => p._close?.());
  const st = parseValue(opts.value, opts.kind);
  let view = { y: st.y, m: st.m };
  const showDate = opts.kind !== "time", showTime = opts.kind !== "date";
  const pop = h("div.dp-pop", { tabindex: -1 });
  const title = h("span.dp-title");
  const grid = h("div.dp-grid");
  const num = (val, max, label) => {
    const i = h("input.input.xs.dp-num", { type: "number", min: 0, max, value: pad(val), title: label });
    i.addEventListener("change", () => { i.value = pad(Math.max(0, Math.min(max, +i.value || 0))); });
    return i;
  };
  const hh = num(st.H, 23, "hours"), mm = num(st.M, 59, "minutes"), ss = num(st.S, 59, "seconds");
  const text = () => {
    const d = `${pad(st.y, 4)}-${pad(st.m + 1)}-${pad(st.d)}`;
    const t = `${pad(+hh.value)}:${pad(+mm.value)}:${pad(+ss.value)}`;
    return opts.kind === "date" ? d : opts.kind === "time" ? t : `${d} ${t}`;
  };
  const drawCal = () => {
    title.textContent = `${MONTHS[view.m]} ${view.y}`;
    grid.innerHTML = "";
    DAYS.forEach((d) => grid.append(h("span.dp-dow", d)));
    const first = new Date(view.y, view.m, 1);
    const offset = (first.getDay() + 6) % 7;
    const days = new Date(view.y, view.m + 1, 0).getDate();
    const today = new Date();
    for (let i = 0; i < offset; i++) grid.append(h("span"));
    for (let d = 1; d <= days; d++) {
      const sel = st.y === view.y && st.m === view.m && st.d === d && st.ok;
      const isToday = today.getFullYear() === view.y && today.getMonth() === view.m && today.getDate() === d;
      const b = h(`button.dp-day${sel ? ".sel" : ""}${isToday ? ".today" : ""}`, { type: "button" }, d);
      b.addEventListener("click", () => {
        Object.assign(st, { y: view.y, m: view.m, d, ok: true });
        if (!showTime) { finish(); return; }
        drawCal();
      });
      b.addEventListener("dblclick", () => finish());
      grid.append(b);
    }
  };
  const nav = (dm) => { view.m += dm; if (view.m < 0) { view.m = 11; view.y--; } if (view.m > 11) { view.m = 0; view.y++; } drawCal(); };
  const close = () => { pop.remove(); document.removeEventListener("mousedown", outside, true); document.removeEventListener("keydown", key, true); opts.onClose?.(); };
  const finish = () => { const t = text(); close(); opts.onPick(t); };
  const outside = (e) => { if (!pop.contains(e.target)) close(); };
  const key = (e) => {
    if (!document.body.contains(pop)) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "Enter" && !e.target.closest(".dp-pop input")) { e.preventDefault(); e.stopPropagation(); finish(); }
    else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); finish(); }
  };
  pop._close = close;
  if (showDate) {
    pop.append(h("div.dp-head",
      h("button.ibtn", { type: "button", title: "Previous year", on: { click: () => { view.y--; drawCal(); } } }, "«"),
      h("button.ibtn", { type: "button", title: "Previous month", on: { click: () => nav(-1) } }, "‹"),
      title,
      h("button.ibtn", { type: "button", title: "Next month", on: { click: () => nav(1) } }, "›"),
      h("button.ibtn", { type: "button", title: "Next year", on: { click: () => { view.y++; drawCal(); } } }, "»")), grid);
    drawCal();
  }
  if (showTime) pop.append(h("div.dp-time", h("span.muted", "Time"), hh, h("b", ":"), mm, h("b", ":"), ss));
  pop.append(h("div.dp-foot",
    h("button.btn.xs", { type: "button", on: { click: () => {
      const n = new Date();
      Object.assign(st, { y: n.getFullYear(), m: n.getMonth(), d: n.getDate(), ok: true });
      hh.value = pad(n.getHours()); mm.value = pad(n.getMinutes()); ss.value = pad(n.getSeconds());
      if (opts.kind === "date") { finish(); return; }
      view = { y: st.y, m: st.m };
      if (showDate) drawCal();
    } } }, opts.kind === "date" ? "Today" : "Now"),
    opts.onNull ? h("button.btn.xs", { type: "button", title: "Set NULL", on: { click: () => { close(); opts.onNull(); } } }, "NULL") : null,
    h("span.spacer"),
    h("button.btn.xs", { type: "button", on: { click: close } }, "Cancel"),
    h("button.btn.xs.primary", { type: "button", on: { click: finish } }, "OK")));
  pop.addEventListener("mousedown", (e) => { if (!e.target.closest("input")) e.preventDefault(); });
  place(pop, opts.rect);
  setTimeout(() => { document.addEventListener("mousedown", outside, true); document.addEventListener("keydown", key, true); }, 0);
  return { close };
}

/**
 * Foreign key lookup list under a cell editor.
 * opts: {rect, load(q) → Promise<{columns, rows, key}>, onPick(value)}
 * returns a controller {update(q), move(d), pick() → bool, close(), isOpen()}
 */
export function lookupList(opts) {
  const pop = h(`div.fk-pop${opts.wide ? ".wide" : ""}`);
  let rows = [], cols = [], keyIdx = 0, sel = -1, seq = 0, open = true, loading = false, pendingPick = null, compSet = new Set();
  const body = h("div.fk-body", h("div.muted.pad-s", "loading…"));
  const head = h("div.fk-head.small", opts.title || "");
  let searchCol = null;
  pop.append(head, body);
  pop.addEventListener("mousedown", (e) => e.preventDefault());
  place(pop, opts.rect);
  const draw = () => {
    body.innerHTML = "";
    if (!rows.length) { body.append(h("div.muted.pad-s", "no matching rows")); return; }
    const t = h("table.fk-table", h("thead", h("tr", cols.map((c, i) => (compSet.has(i)
      ? h("th.computed", { title: "computed column (ƒx) of this table – shown, not searched" }, h("span.fx-mark", "ƒx"), c)
      : h(`th${i === keyIdx ? ".key" : ""}${searchCol && c === searchCol ? ".searched" : ""}`,
        { title: searchCol ? (c === searchCol ? "searched column" : "not searched") : "searched" }, c))))));
    const tb = h("tbody");
    rows.forEach((r, i) => {
      const tr = h(`tr${i === sel ? ".sel" : ""}`, r.map((v, j) => (compSet.has(j) ? h("td.computed", v === null ? "" : String(v))
        : h(`td${j === keyIdx ? ".key" : ""}${v === null ? ".null" : ""}`, v === null ? "NULL" : String(v)))));
      tr.addEventListener("mousedown", (e) => { e.preventDefault(); sel = i; ctl.pick(); });
      tb.append(tr);
    });
    t.append(tb);
    body.append(t);
    body.querySelector("tr.sel")?.scrollIntoView({ block: "nearest" });
  };
  const ctl = {
    async update(q) {
      const my = ++seq;
      loading = true;
      pop.classList.add("loading");
      try {
        const r = await opts.load(q);
        if (my !== seq || !open) return;
        cols = r.columns; rows = r.rows; keyIdx = Math.max(0, cols.indexOf(r.key));
        compSet = new Set(r.computedCols || []);
        sel = opts.select ? opts.select(rows, keyIdx) : rows.length ? 0 : -1;
        loading = false;
        pop.classList.remove("loading");
        draw();
        place(pop, opts.rect);
        if (pendingPick) { const f = pendingPick; pendingPick = null; ctl.pickOr(f); }
      } catch (e) {
        if (my === seq) { loading = false; pendingPick = null; pop.classList.remove("loading"); body.innerHTML = ""; body.append(h("div.errbox.pad-s", e.message)); }
      }
    },
    move(d) { if (!rows.length) return; sel = Math.max(0, Math.min(rows.length - 1, sel + d)); draw(); },
    setTitle(text, col) {
      head.textContent = text;
      head.className = "fk-head small" + (col ? " key-only" : " all");
      searchCol = col || null;
    },
    /** Enter: the selected row, or fallback() when no row is selected; while the list is loading, after it loaded */
    pickOr(fallback) {
      if (loading) { pendingPick = fallback || (() => {}); return; }
      if (!ctl.pick()) { ctl.close(); fallback?.(); }
    },
    isLoading: () => loading,
    pick() {
      if (sel < 0 || !rows[sel]) return false; const v = rows[sel][keyIdx]; ctl.close(); opts.onPick(v); return true; },
    close() { if (!open) return; open = false; pop.remove(); },
    isOpen: () => open,
    hasSelection: () => open && sel >= 0,
  };
  return ctl;
}

/** small card with the referenced row (hover over a foreign key cell) */
export function rowPreview(rect, title, data) {
  document.querySelectorAll(".fk-preview").forEach((p) => p.remove());
  const pop = h("div.fk-preview");
  pop.append(h("div.fk-ptitle", title));
  if (!data.rows.length) pop.append(h("div.muted", "the referenced row does not exist"));
  else {
    const r = data.rows[0];
    const t = h("table");
    data.columns.slice(0, 14).forEach((c, i) => t.append(h("tr", h("th", c), h(`td${r[i] === null ? ".null" : ""}`, r[i] === null ? "NULL" : String(r[i]).slice(0, 120)))));
    pop.append(t);
    if (data.columns.length > 14) pop.append(h("div.muted.small", `… ${data.columns.length - 14} more columns`));
  }
  place(pop, rect);
  return pop;
}

function hexDump(bytes, max = 65536) {
  const lines = [];
  const n = Math.min(bytes.length, max);
  for (let i = 0; i < n; i += 16) {
    const chunk = bytes.slice(i, Math.min(i + 16, n));
    const hex = Array.from(chunk, (b) => b.toString(16).padStart(2, "0")).join(" ");
    const asc = Array.from(chunk, (b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : ".")).join("");
    lines.push(`${i.toString(16).padStart(8, "0")}  ${hex.padEnd(47)}  ${asc}`);
  }
  if (bytes.length > max) lines.push(`… ${bytes.length - max} more bytes`);
  return lines.join("\n");
}

/** viewer for the content of a BLOB cell: info from the "blob" API */
export function blobViewer(title, info) {
  if (info.null) { toast("The value is NULL", "info"); return; }
  const bin = Uint8Array.from(atob(info.b64 || ""), (c) => c.charCodeAt(0));
  const isImg = /^image\//.test(info.mime);
  const pages = [];
  if (isImg) pages.push(["Image", () => h("div.blob-img", h("img", { src: `data:${info.mime};base64,${info.b64}`, alt: title }))]);
  if (info.text !== undefined) pages.push(["Text", () => h("pre.blob-text", info.text)]);
  pages.push(["Hex", () => h("pre.blob-hex", hexDump(bin))]);
  const body = h("div.blob-body");
  const tabs = h("div.subtabs");
  const show = (i) => { [...tabs.children].forEach((b, j) => b.classList.toggle("active", i === j)); body.innerHTML = ""; body.append(pages[i][1]()); };
  pages.forEach(([l], i) => tabs.append(h("div.subtab", { on: { click: () => show(i) } }, l)));
  const size = info.size < 10240 ? `${info.size} B` : info.size < 10485760 ? `${(info.size / 1024).toFixed(1)} KB` : `${(info.size / 1048576).toFixed(1)} MB`;
  const ext = { "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp", "image/webp": "webp", "image/svg+xml": "svg",
    "application/pdf": "pdf", "application/zip": "zip", "application/gzip": "gz", "text/plain": "txt" }[info.mime] || "bin";
  modal({
    title: `${title} – ${info.label}, ${size}${info.truncated ? " (first 10 MB shown)" : ""}`, width: 860, cls: "blob-dlg",
    body: h("div.blob-wrap", tabs, body),
    buttons: [
      { label: "⇩ Download", click: () => { download(`${title.replace(/[^\w.-]+/g, "_")}.${ext}`, new Blob([bin], { type: info.mime })); return false; } },
      { label: "Close", primary: true },
    ],
  });
  show(0);
}
