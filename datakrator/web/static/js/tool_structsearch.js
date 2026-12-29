// Search in structure: objects by name – tables, views, columns, indexes, keys, constraints, triggers, procedures …
// Steps: Database · Search for · Search · Results
import { h, api, iconEl } from "./util.js";
import { dbStep, optionsStep, runStep, chip, badge, fmtN, plural, sideName, put , fmtDur } from "./wizard.js";

const KINDS = [["table", "Tables"], ["view", "Views"], ["column", "Columns"], ["index", "Indexes"], ["primary key", "Primary keys"],
  ["foreign key", "Foreign keys"], ["unique", "Unique constraints"], ["check", "Check constraints"], ["trigger", "Triggers"],
  ["procedure", "Procedures"], ["function", "Functions"], ["sequence", "Sequences"], ["domain", "Domains"], ["other", "Other objects"]];
const LABEL = Object.fromEntries(KINDS);
const ICON = { table: "table", view: "view", column: "column", index: "index", "primary key": "pk", "foreign key": "fk", unique: "index",
  check: "pk", trigger: "trigger", procedure: "procedure", function: "function", sequence: "sequence", domain: "domain", other: "folder" };
const DEFAULTS = { text: "", match: "contains", case: false, types_in_columns: false, ...Object.fromEntries(KINDS.map(([k]) => ["k_" + k, true])) };

export function structSearchTool(w) {
  w.setSteps([
    dbStep({ single: true, onChange: () => {} }),
    optionsStep({
      id: "what", title: "Search for", defaults: DEFAULTS,
      sub: (o) => (o.text ? `“${o.text}”` : ""),
      intro: "A name or a part of it. Wildcards: * any characters, ? one character (e.g. CUST*_ID).",
      spec: () => [
        { title: "Name", wide: true, items: [
          { key: "text", type: "text", label: "Find", placeholder: "e.g. customer, *_ID, IX_*" },
          { key: "match", type: "radio", options: [["contains", "Contains"], ["exact", "Whole name"], ["starts", "Starts with"], ["ends", "Ends with"], ["pattern", "Wildcards * ?"]] },
        ] },
        { title: "Kinds of objects", items: KINDS.slice(0, 7).map(([k, l]) => ({ key: "k_" + k, type: "check", label: l })) },
        { title: " ", items: [...KINDS.slice(7).map(([k, l]) => ({ key: "k_" + k, type: "check", label: l })),
          { key: "case", type: "check", label: "Match upper / lower case" },
          { key: "types_in_columns", type: "check", label: "Also the types of columns", hint: "e.g. find every BLOB or NUMERIC(18,4) column." }] },
      ],
    }),
    runStep({
      title: "Search",
      start: async (w) => {
        const o = w.s.options;
        return (await api("tools/start", { tool: "structsearch", source: w.s.src.cid, cfg: { schema: w.s.src.schema || null, options: {
          text: o.text, match: o.match, case: o.case, types_in_columns: o.types_in_columns, kinds: KINDS.map(([k]) => k).filter((k) => o["k_" + k]) } } })).job;
      },
      done: (w, res) => { w.s.res = res; },
    }),
    { id: "results", title: "Results", noBack: true, always: true,
      sub: (w) => (w.s.res ? plural(w.s.res.hits.length, "hit") : ""),
      render: (page, w) => page.append(resultsView(w)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(1, true) } }, "New search…")],
    },
  ]);
  w.steps[1].valid = (w) => {
    const o = w.s.options || {};
    if (!(o.text || "").trim()) return "Enter the name to search for";
    if (!KINDS.some(([k]) => o["k_" + k])) return "Choose at least one kind of object";
    return null;
  };
}

function resultsView(w) {
  const r = w.s.res;
  const show = new Set(Object.keys(r.counts));
  const o = r.options;
  let current = null;
  const left = h("div.tool-master.tree");
  const right = h("div.tool-detail");
  const chips = h("div.tool-chips");
  const rxText = o.text.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".");
  const rx = new RegExp(o.match === "pattern" || /[*?]/.test(o.text) ? rxText : o.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), o.case ? "g" : "gi");
  const mark = (s) => {
    const text = String(s ?? "");
    if (o.match === "pattern" || /[*?]/.test(o.text)) return h("mark", text);
    const out = [];
    let last = 0;
    for (const m of text.matchAll(rx)) { if (!m[0]) break; out.push(text.slice(last, m.index), h("mark", m[0])); last = m.index + m[0].length; }
    out.push(text.slice(last));
    return out;
  };
  const drawChips = () => put(chips, ...KINDS.filter(([k]) => r.counts[k]).map(([k, l]) => chip(l.toLowerCase(), r.counts[k], "info", show.has(k), () => {
    show.has(k) ? show.delete(k) : show.add(k);
    drawChips();
    drawLeft();
  })), h("span.muted.tool-time", `${fmtDur(r.seconds)} · ${fmtN(r.searched.tables)} tables, ${fmtN(r.searched.views)} views · ${sideName(w, "src")}`));
  const drawLeft = () => {
    const groups = KINDS.map(([k]) => [k, r.hits.filter((x) => x.kind === k && show.has(k))]).filter(([, l]) => l.length);
    put(left, ...groups.map(([k, list]) => h("div.tool-group",
      h("div.tool-gh", iconEl(ICON[k]), h("b", LABEL[k]), h("small.muted", ` ${list.length}`)),
      list.map((x) => h(`div.tool-mrow${x === current ? ".on" : ""}`, { on: { click: () => { current = x; drawLeft(); drawRight(); } } },
        iconEl(ICON[k]), h("span.tool-mname", x.table && x.kind !== "trigger" ? [h("span.muted", x.table + "."), mark(x.name)] : mark(x.name)),
        h("small.muted.tool-mcounts", x.kind === "column" ? (x.detail || "").split(" · ")[0] : (x.kind === "trigger" && x.table ? x.table : "")))))),
    groups.length ? null : h("div.tool-empty", `“${o.text}” was not found`));
  };
  const drawRight = () => {
    const x = current;
    if (!x) { put(right, h("div.tool-empty", r.hits.length ? "Choose a hit on the left" : "Nothing found")); return; }
    const sameTable = x.table ? r.hits.filter((y) => y !== x && (y.table === x.table || (y.kind === "table" && y.name === x.table))) : [];
    const open = (sub) => w.ctx.openObject(w.s.src.cid, { name: x.object, type: x.otype || "table", schema: x.schema || null, parent: x.parent || undefined }, sub);
    put(right,
      h("div.tool-dhead", h("div", iconEl(ICON[x.kind]), " ", h("b", x.name), " ", badge(LABEL[x.kind].replace(/s$/, ""), "new"),
        x.table ? h("div.muted.tool-note", `${x.kind === "trigger" ? "on" : "in"} ${x.table}`) : null),
        h("div.tool-actions",
          x.otype === "table" || x.otype === "view" ? [
            h("button.btn.sm", { type: "button", on: { click: () => open(x.otype === "table" ? "Structure" : "Columns") } }, x.otype === "table" ? "Open the structure" : "Open the columns"),
            h("button.btn.sm", { type: "button", on: { click: () => open(undefined) } }, "Open the data")]
            : h("button.btn.sm", { type: "button", on: { click: () => open(undefined) } }, "Open"))),
      x.detail ? h("div.tool-detailbox", h("code", x.detail)) : null,
      sameTable.length ? h("div", h("div.export-h", `Other hits in ${x.table}`), h("div.tool-rowlist",
        sameTable.map((y) => h("div", { on: { click: () => { current = y; drawLeft(); drawRight(); } } }, h("span", iconEl(ICON[y.kind]), " ", y.name), h("span.muted", LABEL[y.kind]))))) : null);
  };
  drawChips();
  current = r.hits[0] || null;
  drawLeft();
  drawRight();
  return h("div.tool-results", chips, h("div.tool-split", left, right));
}
