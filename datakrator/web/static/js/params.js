// Values for :named query parameters – asked before a query runs, remembered per query (tab / workspace) and in a
// history per parameter name for re-use.
import { h, api, modal, promptDlg, storage, toast, iconEl } from "./util.js";
import { datePicker, lookupList } from "./cellpickers.js";
import { addComputed } from "./grid.js";

const HKEY = "paramHistory";
const TYPES = [["auto", "Auto"], ["text", "Text"], ["int", "Integer"], ["dec", "Decimal"], ["date", "Date"], ["ts", "Timestamp"], ["bool", "Boolean"], ["null", "NULL"]];

function history() { return storage(HKEY) || {}; }
function remember(name, value) {
  if (value === "" || value === null || value === undefined) return;
  const hst = history();
  const k = name.toUpperCase();
  hst[k] = [String(value), ...(hst[k] || []).filter((x) => x !== String(value))].slice(0, 12);
  storage(HKEY, hst);
}

/** the value sent to the database for a typed text */
export function convertParam(text, type) {
  const t = String(text ?? "");
  switch (type) {
    case "null": return null;
    case "text": return t;
    case "int": { const n = parseInt(t, 10); return Number.isNaN(n) ? null : n; }
    case "dec": { const n = parseFloat(t.replace(",", ".")); return Number.isNaN(n) ? null : n; }
    case "date": case "ts": return t.trim() || null;
    case "bool": {
      const v = t.trim().toLowerCase();
      if (!v) return null;
      return ["1", "true", "t", "yes", "y", "da", "d", "on"].includes(v);
    }
    default:
      if (t.trim() === "") return null;
      if (/^-?\d+$/.test(t.trim()) && Math.abs(+t) < Number.MAX_SAFE_INTEGER) return parseInt(t, 10);
      if (/^-?\d+[.,]\d+$/.test(t.trim())) return parseFloat(t.replace(",", "."));
      return t;
  }
}

const PLACEHOLDER = { auto: "value (empty = NULL)", text: "text", int: "whole number", dec: "number, e.g. 12.5", date: "YYYY-MM-DD",
  ts: "YYYY-MM-DD hh:mm:ss", bool: "true / false", null: "" };

function setLabel(st, names) {
  const keys = names.map((n) => n.toUpperCase());
  const parts = Object.entries(st.values).sort(([a], [b]) => (keys.indexOf(a) + 1 || 99) - (keys.indexOf(b) + 1 || 99))
    .map(([k, v]) => `${(names.find((n) => n.toUpperCase() === k) || k.toLowerCase())}=${v.type === "null" ? "NULL" : v.value === "" ? "∅" : v.value}`);
  const vals = parts.join(", ");
  const when = st.used ? st.used.replace("T", " ").slice(0, 16) : "";
  return st.name ? `★ ${st.name}  —  ${vals}` : `${vals}   ·   ${when}`;
}

/** sets that have values for these parameters: complete ones first, named before recent */
export function matchingSets(sets, names) {
  const keys = names.map((n) => n.toUpperCase());
  return (sets || [])
    .map((st, i) => ({ st, i, hit: keys.filter((k) => k in st.values).length }))
    .filter((x) => x.hit > 0)
    .sort((a, b) => (b.hit === keys.length) - (a.hit === keys.length) || b.hit - a.hit || !!b.st.name - !!a.st.name || a.i - b.i)
    .map((x) => x.st)
    .slice(0, 40);
}

/**
 * Ask for the values of the parameters. saved: {name: {value, type, manual}} of this query;
 * types: {NAME: {type, sql_type, source}} guessed by the server from where the parameter stands.
 * Resolves {values: {name: value}, saved: {name: {value, type, manual}}} or null (cancelled).
 * Every run is remembered as a set of values (shared by all queries) that can be chosen again.
 */
export function askParams(names, saved = {}, types = {}, conn = null) {
  return new Promise((resolve) => {
    const hst = history();
    const savedU = Object.fromEntries(Object.entries(saved || {}).map(([k, v]) => [k.toUpperCase(), v]));
    const rows = names.map((name, i) => {
      const prev = savedU[name.toUpperCase()] || {};
      const guess = types[name.toUpperCase()] || null;
      const recent = hst[name.toUpperCase()] || [];
      // no browser suggestion list (earlier values come from the saved sets)
      const val = h("input.input.sm.mono.p-val", { value: prev.value ?? recent[0] ?? "", spellcheck: false, autocomplete: "off",
        name: `dbw-param-${Date.now()}-${i}`, "data-lpignore": "true", "data-form-type": "other" });
      const start = prev.manual && prev.type ? prev.type : guess?.type || prev.type || "auto";
      const type = h("select.input.sm.p-type", TYPES.map(([v, l]) => h("option", { value: v, selected: start === v }, l)));
      const r = { name, val, type, manual: !!prev.manual, guess, lookup: null };
      // calendar for Date / Timestamp, rows of the referenced table for a foreign key column
      const calBtn = h("button.ibtn.p-pick.p-cal", { type: "button", title: "Calendar (Alt+↓)", tabindex: -1 }, iconEl("calendar"));
      const fk = guess?.fk && conn ? guess.fk : null;
      const fkBtn = fk ? h("button.ibtn.p-pick.p-fk", { type: "button", tabindex: -1, title: `Choose from ${fk.table} (Ctrl+Space; again: search in all columns / in one column)` }, "▾") : null;
      r.calendar = () => {
        if (val.disabled) return;
        datePicker({ rect: val.getBoundingClientRect(), value: val.value, kind: type.value === "date" ? "date" : "datetime",
          onPick: (t) => { val.value = t; val.focus(); }, onClose: () => val.focus() });
      };
      r.openLookup = (all) => {
        if (!fk || val.disabled) return;
        r.lookupAll = !!all;
        if (!r.lookup || !r.lookup.isOpen()) {
          r.lookup = lookupList({
            rect: val.getBoundingClientRect(), wide: true,
            load: (q) => api("fk_lookup", { conn, table: fk.table, schema: fk.schema || null, column: fk.column, limit: 100, q, all: true, key_only: !r.lookupAll })
              .then((res) => addComputed(res, conn, fk.table, fk.schema || null)),      // + ƒx columns of that table
            select: (rows, keyIdx) => {
              if (r.lookupAll) return rows.length ? 0 : -1;
              const t = val.value.trim().toLowerCase();
              return rows.findIndex((x) => String(x[keyIdx] ?? "").toLowerCase() === t);
            },
            onPick: (v) => { val.value = v === null ? "" : String(v); val.focus(); },
          });
        }
        r.lookup.setTitle(r.lookupAll ? `${fk.table} – search in all columns · Ctrl+Space: search in ${fk.column} only · ↑↓ Enter to choose · Esc to close`
          : `${fk.table} – search in ${fk.column} only · Ctrl+Space: search in all columns · ↓ Enter to choose`, r.lookupAll ? null : fk.column);
        r.lookup.update(val.value);
      };
      calBtn.addEventListener("click", () => r.calendar());
      // Ctrl+Space / ▾: open the list searched in the key column; in the open list switch all columns ↔ key column
      r.toggleLookup = () => r.openLookup(r.lookup?.isOpen() ? !r.lookupAll : false);
      fkBtn?.addEventListener("click", () => { val.focus(); r.toggleLookup(); });
      val.addEventListener("input", () => { if (fk) r.openLookup(r.lookup?.isOpen() ? r.lookupAll : false); });
      val.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== val) r.lookup?.close(); }, 120));
      val.addEventListener("keydown", (e) => {
        const open = r.lookup?.isOpen();
        if ((e.altKey && e.key === "ArrowDown") || e.key === "F4") {
          e.preventDefault();
          if (/^(date|ts)$/.test(type.value)) r.calendar(); else if (fk) r.toggleLookup();
        } else if ((e.ctrlKey || e.metaKey) && e.key === " " && fk) { e.preventDefault(); r.toggleLookup(); }
        else if (open && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); r.lookup.move(e.key === "ArrowDown" ? 1 : -1); }
        else if (open && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); r.lookup.close(); }
        else if (!open && fk && e.key === "ArrowDown") { e.preventDefault(); r.openLookup(false); }
      });
      const sync = () => {
        val.disabled = type.value === "null";
        val.placeholder = PLACEHOLDER[type.value] ?? "";
        calBtn.style.display = /^(date|ts)$/.test(type.value) ? "" : "none";
        if (val.disabled) r.lookup?.close();
      };
      type.addEventListener("change", () => { r.manual = true; sync(); });
      sync();
      const hint = guess ? h("div.p-hint", { title: "data type guessed from where the parameter is used" },
        guess.source && guess.source !== "CAST" ? guess.source : "", guess.domain ? h("span.p-domain", { title: `domain ${guess.domain} – the type of the parameter is the data type of the domain` }, guess.domain) : null,
        guess.sql_type ? h("span.p-sqltype", (guess.domain ? "= " : "") + guess.sql_type.toLowerCase()) : null,
        fk ? h("span.p-fkref", { title: fk.pk ? "primary key – choose a row of the table (start typing, Ctrl+Space or ▾)"
          : "foreign key – choose a row of the referenced table (start typing, Ctrl+Space or ▾)" }, fk.pk ? " ⚷ choose from the table" : ` → ${fk.table}.${fk.column}`) : null) : null;
      r.el = h("tr", h("td.p-name", h("div.mono", ":" + name), hint), h("td.p-valcell", h("div.p-valwrap", val, fkBtn, calBtn)), h("td.p-typecell", type));
      return r;
    });
    // ---- saved sets
    let sets = [];
    const setSel = h("select.input.sm.p-sets", h("option", { value: "" }, "loading…"));
    const delBtn = h("button.btn.xs", { title: "Delete the chosen set", disabled: true }, "Delete");
    const saveBtn = h("button.btn.xs", { title: "Keep the current values as a named set" }, "Save as…");
    const fillSets = (selectId = "") => {
      const list = matchingSets(sets, names);
      setSel.innerHTML = "";
      setSel.append(h("option", { value: "" }, list.length ? `— choose one of ${list.length} saved set${list.length > 1 ? "s" : ""} —` : "— no saved sets for these parameters —"),
        ...list.map((st) => h("option", { value: st.id, selected: st.id === selectId }, setLabel(st, names))));
      setSel.disabled = !list.length;
      delBtn.disabled = !setSel.value;
    };
    api("param_sets", {}).then((r) => { sets = r.sets || []; fillSets(); }).catch(() => fillSets());
    setSel.addEventListener("change", () => {
      delBtn.disabled = !setSel.value;
      const st = sets.find((x) => x.id === setSel.value);
      if (!st) return;
      for (const r of rows) {
        const v = st.values[r.name.toUpperCase()];
        if (!v) continue;
        r.val.value = v.value ?? "";
        if (v.type && v.type !== "auto") { r.type.value = v.type; r.manual = r.guess ? v.type !== r.guess.type : true; }
        r.val.disabled = r.type.value === "null";
      }
    });
    const current = () => Object.fromEntries(rows.map((r) => [r.name, { value: r.val.value, type: r.type.value }]));
    saveBtn.addEventListener("click", async () => {
      const st = sets.find((x) => x.id === setSel.value);
      const name = await promptDlg("Save parameter set", "Name of the set", st?.name || "");
      if (!name) return;
      try {
        sets = (await api("param_sets/save", { values: current(), name })).sets;
        fillSets(sets.find((x) => x.name === name.trim())?.id);
        toast(`Set "${name.trim()}" saved`, "ok", 1500);
      } catch (e) { toast(e.message, "error"); }
    });
    delBtn.addEventListener("click", async () => {
      if (!setSel.value) return;
      try { sets = (await api("param_sets/update", { id: setSel.value, delete: true })).sets; fillSets(); } catch (e) { toast(e.message, "error"); }
    });
    let ok = false;
    const dlg = modal({
      title: names.length === 1 ? "Query parameter" : `Query parameters (${names.length})`, width: 760, cls: "params-dlg",
      body: h("div",
        h("div.p-setbar", h("span.p-setlbl", "Saved sets"), setSel, saveBtn, delBtn),
        h("table.p-table.p-params", h("colgroup", h("col.p-c-name"), h("col.p-c-val"), h("col.p-c-type")),
          h("thead", h("tr", h("th", "Parameter"), h("th", "Value"), h("th", "Type"))), h("tbody", rows.map((r) => r.el))),
        h("p.muted.small", "The type is guessed from the column the parameter is compared with. Every run is kept as a set of values – choose it above next time.")),
      onClose: () => {
        rows.forEach((r) => r.lookup?.close());
        document.querySelectorAll(".dp-pop").forEach((p) => p._close?.());
        if (!ok) { resolve(null); return; }
        const values = {}, sv = { ...(saved || {}) };
        for (const r of rows) {
          values[r.name] = convertParam(r.val.value, r.type.value);
          sv[r.name] = { value: r.val.value, type: r.type.value, manual: r.manual };
          if (r.type.value !== "null") remember(r.name, r.val.value);
        }
        api("param_sets/save", { values: current() }).catch(() => {});
        resolve({ values, saved: sv });
      },
      buttons: [{ label: "Cancel" }, { label: "▶ Run", primary: true, click: () => { ok = true; } }],
    });
    rows.forEach((r) => r.val.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.defaultPrevented) return;
      e.preventDefault();
      if (r.lookup?.isOpen() && (r.lookup.hasSelection() || r.lookup.isLoading())) {
        r.lookup.pickOr(() => {});          // a row of the list; no row: keep the typed value (next Enter runs)
        return;
      }
      r.lookup?.close();
      ok = true; dlg.close();
    }));
    setTimeout(() => { if (!rows.some((r) => r.val === document.activeElement || r.type === document.activeElement)) { rows[0]?.val.focus(); rows[0]?.val.select(); } }, 30);
  });
}
