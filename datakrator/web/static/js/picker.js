// Object picker: a button with the object name that opens a searchable list of all objects of the same type(s),
// plus a "New…" button. Also used as a dialog by the Editors menu.
import { h, api, esc, iconEl, iconSvg, modal } from "./util.js";
import { App } from "./shared.js";

/** all objects of the given types in a schema (cached per connection until the navigator is refreshed) */
export async function listObjects(conn, types, schema) {
  App.pickerCache ||= new Map();
  const key = `${conn}|${schema || ""}|${types.join(",")}`;
  if (!App.pickerCache.has(key)) {
    const out = [];
    for (const otype of types) {
      try {
        const r = await api("tree", { conn, node: { kind: "folder", otype, schema: schema || null } });
        out.push(...r.map((x) => x.obj));
      } catch { /* type not supported */ }
    }
    App.pickerCache.set(key, out);
  }
  return App.pickerCache.get(key);
}
export function clearPickerCache(conn) {
  if (!App.pickerCache) return;
  for (const k of [...App.pickerCache.keys()]) if (!conn || k.startsWith(conn + "|")) App.pickerCache.delete(k);
}

const label = (t) => ({ "materialized view": "materialized views", index: "indexes" }[t] || t + "s");

/** searchable list; opts: {conn, types, schema, current:{name,type}, onPick(obj), onNew?, newLabel} – returns {el, focus} */
function objectList(opts, close) {
  const search = h("input.input.sm", { type: "search", placeholder: `Type to filter ${opts.types.map(label).join(" and ")}…` });
  const list = h("div.tp-list", h("div.muted.pad-s", "loading…"));
  const newBtn = opts.onNew ? h("button.btn.sm.tp-new", { on: { mousedown: (e) => { e.preventDefault(); close(); opts.onNew(); } } }, opts.newLabel || "＋ New…") : null;
  const el = h("div.tp-body", search, list, newBtn);
  let items = [], sel = 0, shown = [], loaded = false, enterPending = false;
  const cur = opts.current || {};
  const render = () => {
    const q = search.value.trim().toLowerCase();
    shown = items.filter((o) => !q || o.name.toLowerCase().includes(q)).slice(0, 500);
    sel = Math.min(sel, Math.max(0, shown.length - 1));
    list.innerHTML = "";
    shown.forEach((o, i) => {
      const nm = q ? esc(o.name).replace(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "i"), "<mark>$1</mark>") : esc(o.name);
      list.append(h(`div.tp-item${i === sel ? ".sel" : ""}${o.name === cur.name && o.type === cur.type ? ".cur" : ""}`,
        { on: { mousedown: (e) => { e.preventDefault(); pick(o); } } },
        h("span", { html: `<span class="ico k-${o.type.replace(/\s/g, "_")}">${iconSvg(o.type)}</span>` }), h("span.tp-label", { html: nm }),
        opts.types.length > 1 ? h("span.tp-type", o.type) : null));
    });
    if (!shown.length) list.append(h("div.muted.pad-s", items.length ? "no match" : `no ${opts.types.map(label).join(" or ")}`));
  };
  const pick = (o) => { close(); if (o.name !== cur.name || o.type !== cur.type) opts.onPick(o); };
  search.addEventListener("input", () => { sel = 0; render(); });
  search.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      sel = Math.max(0, Math.min(shown.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
      render();
      list.children[sel]?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") { e.preventDefault(); if (!loaded) enterPending = true; else if (shown[sel]) pick(shown[sel]); }
    else if (e.key === "Escape") close();
  });
  listObjects(opts.conn, opts.types, opts.schema).then((r) => { items = r; loaded = true; render(); if (enterPending && shown[0]) pick(shown[0]); })
    .catch((e) => { list.innerHTML = ""; list.append(h("div.errbox.pad-s", e.message)); });
  return { el, focus: () => search.focus() };
}

/** popup under a button */
export function openPickerPopup(btn, opts) {
  document.querySelectorAll(".tp-pop").forEach((p) => p.remove());
  const pop = h("div.tp-pop");
  const close = () => { pop.remove(); document.removeEventListener("mousedown", outside, true); };
  const outside = (e) => { if (!pop.contains(e.target) && !btn.contains(e.target)) close(); };
  const l = objectList(opts, close);
  pop.append(l.el);
  document.body.append(pop);
  const r = btn.getBoundingClientRect();
  pop.style.left = Math.min(r.left, innerWidth - 330) + "px";
  pop.style.top = r.bottom + 3 + "px";
  setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
  l.focus();
}

/** the picker button + "New…" button for the toolbar of an object form */
export function objectBar(opts) {
  const cur = opts.current || {};
  const btn = h("button.table-picker", { type: "button", title: `Open another ${opts.types[0]}${opts.types.length > 1 ? " or " + opts.types.slice(1).join(" / ") : ""}` },
    iconEl(cur.type || opts.types[0]), h("span.tp-name", cur.name || `new ${opts.types[0]}`), h("span.tp-arrow", "▾"));
  btn.addEventListener("click", (e) => { e.stopPropagation(); openPickerPopup(btn, { ...opts, onNew: null }); });
  const nb = opts.onNew ? h("button.btn.xs.objbar-new", { type: "button", title: `Create a new ${opts.newType || opts.types[0]}`, on: { click: () => opts.onNew() } }, "＋ New…") : null;
  return h("span.objbar", btn, nb);
}

/** dialog used by the Editors menu: choose an existing object or create a new one */
export function chooseObjectDialog(opts) {
  let dlg;
  const l = objectList({ ...opts, onPick: (o) => opts.onPick(o) }, () => dlg?.close());
  dlg = modal({ title: opts.title, width: 420, body: h("div.tp-dialog", l.el), buttons: [{ label: "Cancel" }] });
  setTimeout(() => l.focus(), 30);
  return dlg;
}
