// Search in database: a text or value in all tables and in the code of views, procedures, triggers …
// Steps: Database · Search for · Where · Search · Results
import { h, api, iconEl } from "./util.js";
import { dbStep, tableStep, optionsStep, runStep, chip, badge, stateIcon, fmtN, plural, sideName, put, add, logCard , fmtDur } from "./wizard.js";

const DEFAULTS = { text: "", match: "contains", case: false, kinds: "text", objects: true, samples: 20 };

export function searchTool(w) {
  w.setSteps([
    dbStep({ single: true, onChange: (w) => { w.s.tables = null; } }),
    optionsStep({
      id: "what", title: "Search for", key: "options", defaults: DEFAULTS,
      sub: (o) => (o.text ? `“${o.text}”` : ""),
      intro: "What to find. Texts are found in text columns; numbers, dates … too when you choose all columns.",
      spec: () => [
        { title: "Text or value", wide: true, items: [
          { key: "text", type: "text", label: "Find", placeholder: "e.g. Novak, 1002.50, 2025-03-01" },
          { key: "match", type: "radio", options: [["contains", "Contains"], ["exact", "Whole value"], ["starts", "Starts with"], ["ends", "Ends with"]] },
        ] },
        { title: "How", items: [
          { key: "case", type: "check", label: "Match upper / lower case" },
          { key: "kinds", type: "select", label: "Columns", options: [["text", "Text columns"], ["all", "All columns (numbers, dates … as text)"]] },
        ] },
        { title: "Also", items: [
          { key: "objects", type: "check", label: "Source code of views, procedures, functions, triggers …" },
          { key: "samples", type: "number", label: "Rows shown per table", min: 1, max: 500 },
        ] },
      ],
    }),
    tableStep({
      title: "Where", counts: true,
      intro: "The tables to search in (all by default).",
      columns: [
        { head: "Rows", cls: "num", cell: (t) => fmtN(t.rows) },
        { head: "Text columns", cls: "num", cell: (t) => String(t.columns.filter((c) => c.fam === "char" || c.fam === "text").length) },
      ],
    }),
    runStep({
      title: "Search",
      start: async (w) => (await api("tools/start", { tool: "search", source: w.s.src.cid, cfg: {
        schema: w.s.src.schema || null, tables: w.s.tables, options: w.s.options } })).job,
      openLog: () => true,
      done: (w, res) => { w.s.res = res; },
    }),
    { id: "results", title: "Results", noBack: true, always: true,
      sub: (w) => (w.s.res ? `${fmtN(w.s.res.summary.rows)} rows, ${w.s.res.summary.objects} objects` : ""),
      render: (page, w) => add(page, resultsView(w)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(1, true) } }, "New search…")],
    },
  ]);
  // the text is required
  const what = w.steps[1];
  what.valid = (w) => ((w.s.options?.text || "").trim() ? null : "Enter the text to search for");
}

function resultsView(w) {
  const r = w.s.res;
  const found = r.tables.filter((t) => t.rows);
  const errors = r.tables.filter((t) => t.state === "error");
  const items = [...found.map((t) => ({ kind: "table", t })), ...r.objects.map((o) => ({ kind: "object", o }))];
  let current = items[0];
  const rx = new RegExp(r.options.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), r.options.case ? "g" : "gi");
  const mark = (s) => {
    const text = String(s ?? "");
    const out = [];
    let last = 0;
    for (const m of text.matchAll(rx)) { out.push(text.slice(last, m.index), h("mark", m[0])); last = m.index + m[0].length; }
    out.push(text.slice(last));
    return out;
  };
  const left = h("div.tool-master.tree");
  const right = h("div.tool-detail");
  const drawLeft = () => put(left, 
    found.length ? h("div.tool-group", h("div.tool-gh", iconEl("table"), h("b", "Tables"), h("small.muted", ` ${found.length}`)),
      found.map((t) => h(`div.tool-mrow${current?.t === t ? ".on" : ""}`, { on: { click: () => { current = { kind: "table", t }; drawLeft(); drawRight(); } } },
        stateIcon("ok"), h("span.tool-mname", t.table), h("span.tool-mcounts", badge(fmtN(t.rows), "warn"))))) : null,
    r.objects.length ? h("div.tool-group", h("div.tool-gh", iconEl("procedure"), h("b", "Code"), h("small.muted", ` ${r.objects.length}`)),
      r.objects.map((o) => h(`div.tool-mrow${current?.o === o ? ".on" : ""}`, { on: { click: () => { current = { kind: "object", o }; drawLeft(); drawRight(); } } },
        iconEl(o.type), h("span.tool-mname", o.name), h("span.tool-mcounts", h("small.muted", plural(o.count, "line")))))) : null,
    items.length ? null : h("div.tool-empty", `“${r.options.text}” was not found`));
  const drawRight = () => {
    if (!current) { put(right, ); return; }
    if (current.kind === "table") {
      const t = current.t;
      const sel = t.samples[current.row || 0] ? current.row || 0 : 0;
      // the row by its primary key; a table without one by the values of the shown columns
      const matchOf = (smp) => {
        const cols = t.key.length ? t.key : t.sample_columns;
        return Object.fromEntries(cols.map((c) => [c, smp.values[t.sample_columns.indexOf(c)]]).filter(([, v]) => t.key.length || (v !== null && typeof v !== "object")));
      };
      const openRow = async (i) => {
        const smp = t.samples[i];
        const obj = { name: t.table, type: "table", schema: w.s.src.schema || null };
        if (!smp) { w.ctx.openObject(w.s.src.cid, obj, "Data"); return; }
        await w.ctx.openRow(w.s.src.cid, obj, matchOf(smp), "🔍 FOUND ROW");
      };
      const pick = (i, tr) => {           // only the marking changes: a double click stays on the same row element
        current.row = i;
        tr.parentElement.querySelectorAll("tr.on").forEach((x) => x.classList.remove("on"));
        tr.classList.add("on");
      };
      put(right, 
        h("div.tool-dhead", h("div", iconEl("table"), " ", h("b", t.table), h("div.muted.tool-note", `${plural(t.rows, "row")} · ` + t.columns.map((c) => `${c.column}: ${fmtN(c.rows)}`).join(" · "))),
          h("div", h("button.btn.sm", { type: "button", on: { click: () => w.ctx.openQuery(w.s.src.cid, t.sql) } }, "Open in SQL editor"), " ",
            h("button.btn.sm.primary.tool-openrow", { type: "button", title: "Open the table and go to the chosen row (double click on a row does the same)", disabled: !t.samples.length,
              on: { click: () => openRow(current.row ?? sel) } }, "Open in table"))),
        h("div.tool-rows", h("table.tool-grid.tool-pickrows", h("thead", h("tr", t.sample_columns.map((c) => h(`th${t.key.includes(c) ? ".key" : ""}`, c)))),
          h("tbody", t.samples.map((s, ri) => h(`tr${ri === sel ? ".on" : ""}`, { title: "Click: choose · double click: open in the table", on: { click: (e) => pick(ri, e.currentTarget), dblclick: () => openRow(ri) } },
            s.values.map((v, i) => h(`td${t.key.includes(t.sample_columns[i]) ? ".key" : ""}`, v === null ? h("i.muted", "NULL") : s.hit.includes(i) ? mark(v) : String(v)))))))),
        t.rows > t.samples.length ? h("div.muted.tool-note", `The first ${t.samples.length} of ${fmtN(t.rows)} rows – “Open in SQL editor” shows all.`) : null);
    } else {
      const o = current.o;
      put(right, 
        h("div.tool-dhead", h("div", iconEl(o.type), " ", h("b", o.name), h("span.muted", ` ${o.label}`)),
          h("button.btn.sm", { type: "button", on: { click: () => w.ctx.openObject(w.s.src.cid, { name: o.name, type: o.type, schema: o.schema, parent: o.parent }) } }, "Open")),
        h("div.tool-codelines", o.lines.map((l) => h("div.tool-codeline", h("span.n", String(l.line)), h("code", mark(l.text))))));
    }
  };
  drawLeft();
  drawRight();
  return h("div.tool-results",
    r.cancelled ? h("div.tool-note.warn", `The search was cancelled – the results of the ${fmtN(r.summary.searched)} table${r.summary.searched === 1 ? "" : "s"} searched until then.`) : null,
    h("div.tool-chips", chip("tables with hits", r.summary.tables, "warn"), chip("rows", r.summary.rows, "info"), chip("objects", r.summary.objects, "info"),
      chip("tables searched", r.summary.searched, "muted"), errors.length ? chip("tables with errors", errors.length, "err") : null,
      h("span.muted.tool-time", `${fmtDur(r.seconds)} · ${sideName(w, "src")}`)),
    errors.length ? h("details.tool-errrows", h("summary", "Tables that could not be searched"), errors.map((t) => h("div.tool-line.err", `${t.table}: ${t.message}`))) : null,
    h("div.tool-split", left, right),
    logCard(w, { title: "Log", path: `search-${(sideName(w, "src") || "db").replace(/[^\w.-]+/g, "_")}-${new Date().toISOString().slice(0, 10)}.log` }));
}
