// Schema compare: every difference between the structures of two databases and the script that makes the target
// like the source. Steps: Databases · Objects · Options · Compare · Results
import { h, api, toast, iconEl } from "./util.js";
import { dbStep, optionsStep, runStep, card, lead, chip, badge, stateIcon, fmtN, plural, sideName, diffView, htmlReport, saveText , put, add } from "./wizard.js";

const DEFAULTS = {
  ignore_case: true, ignore_column_order: true, ignore_defaults: false, ignore_constraint_names: true, ignore_collation: true,
  ignore_whitespace: true, ignore_comments: false, include_drops: false, drop_columns: false,
};
const ST = { same: "Same", different: "Different", only_source: "Only in source", only_target: "Only in target" };
const KIND = { only_source: "only in source", only_target: "only in target", changed: "different" };

export function schemaTool(w) {
  const types = (w) => {
    const a = w.s.src?.cat?.types || [], b = new Set(w.s.dst?.cat?.types || []);
    return a.filter((t) => b.has(t));
  };
  w.setSteps([
    dbStep({ onChange: (w) => { w.s.types = null; } }),
    {
      id: "objects", title: "Objects",
      sub: (w) => (w.s.types ? plural(w.s.types.length, "kind") : ""),
      render: (page, w) => {
        const all = types(w);
        const saved = w.recall("types");
        w.s.types ||= all.filter((t) => !saved || saved.includes(t));
        const labels = { ...(w.s.src.cat.type_labels || {}), ...(w.s.dst.cat.type_labels || {}) };
        const grid = h("div.tool-kinds");
        const draw = () => put(grid, ...all.map((t) => {
          const on = w.s.types.includes(t);
          const n = t === "table" ? `${w.s.src.cat.tables.length} / ${w.s.dst.cat.tables.length}` : "";
          return h(`button.tool-kind${on ? ".on" : ""}`, { type: "button", on: { click: () => {
            w.s.types = on ? w.s.types.filter((x) => x !== t) : [...w.s.types, t];
            w.remember("types", w.s.types);
            draw();
            w.refresh();
          } } }, h("span.tool-kchk", on ? "✓" : ""), iconEl(t), h("span.tool-kt", h("b", labels[t] || t), n ? h("small.muted", `${n} (source / target)`) : null));
        }));
        draw();
        const onlyIn = [...(w.s.src.cat.types || []).filter((t) => !all.includes(t)), ...(w.s.dst.cat.types || []).filter((t) => !all.includes(t))];
        add(page, lead("Choose what to compare. Tables are compared with their columns, keys, foreign keys, indexes and constraints; views, procedures, triggers … by their source code."),
          h("div.tool-tbar", h("button.btn.sm", { type: "button", on: { click: () => { w.s.types = [...all]; draw(); w.refresh(); } } }, "All"),
            h("button.btn.sm", { type: "button", on: { click: () => { w.s.types = ["table"]; draw(); w.refresh(); } } }, "Only tables")),
          grid,
          onlyIn.length ? h("div.muted.tool-note", `Only one of the databases has: ${[...new Set(onlyIn)].map((t) => labels[t] || t).join(", ")} – not compared.`) : null);
      },
      valid: (w) => (w.s.types?.length ? null : "Choose at least one kind of object"),
    },
    optionsStep({
      defaults: DEFAULTS,
      sub: (o) => (o.include_drops ? "with drops" : "no drops"),
      intro: "What counts as a difference, and what the synchronisation script may do.",
      spec: () => [
        { title: "Names and tables", items: [
          { key: "ignore_case", type: "check", label: "Ignore upper / lower case of names" },
          { key: "ignore_constraint_names", type: "check", label: "Ignore names of keys, indexes and constraints", hint: "Only their columns count (names the database made up are always ignored)." },
          { key: "ignore_column_order", type: "check", label: "Ignore the order of columns" },
          { key: "ignore_defaults", type: "check", label: "Ignore default values" },
          { key: "ignore_collation", type: "check", label: "Ignore collations" },
        ] },
        { title: "Code (views, procedures, triggers …)", items: [
          { key: "ignore_whitespace", type: "check", label: "Ignore spaces, empty lines and the letter case of keywords" },
          { key: "ignore_comments", type: "check", label: "Ignore comments" },
        ] },
        { title: "Synchronisation script (target ← source)", wide: true, note: "Changes a database can not make with one ALTER (shorter texts, key columns, columns used by views …) get the whole process of the structure editor in the script.", items: [
          { key: "include_drops", type: "check", label: "Drop objects that are only in the target" },
          { key: "drop_columns", type: "check", label: "Drop columns that are only in the target", hint: "Their data is lost." },
        ] },
      ],
    }),
    runStep({
      title: "Compare",
      start: async (w) => (await api("tools/start", { tool: "schema", source: w.s.src.cid, target: w.s.dst.cid, cfg: {
        source_schema: w.s.src.schema || null, target_schema: w.s.dst.schema || null, options: { ...w.s.options, types: w.s.types } } })).job,
      done: (w, res) => { w.s.res = res; },
    }),
    { id: "results", title: "Results", noBack: true, always: true,
      sub: (w) => (w.s.res ? `${w.s.res.counts.different + w.s.res.counts.only_source + w.s.res.counts.only_target} differences` : ""),
      render: (page, w) => add(page, resultsView(w)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(3, true) } }, "↻ Compare again")],
    },
  ]);
}

function resultsView(w) {
  const r = w.s.res;
  const show = new Set(["different", "only_source", "only_target"]);
  let current = r.objects.find((o) => o.status !== "same") || r.objects[0];
  const left = h("div.tool-master.tree");
  const right = h("div.tool-detail");
  const chips = h("div.tool-chips");
  const drawChips = () => put(chips, ...["different", "only_source", "only_target", "same"].map((k) =>
    chip(ST[k].toLowerCase(), r.counts[k], { different: "warn", only_source: "new", only_target: "err", same: "ok" }[k], show.has(k),
      () => { show.has(k) ? show.delete(k) : show.add(k); drawChips(); drawLeft(); })),
    h("span.muted.tool-time", r.same_dialect ? "" : `different systems: ${r.source_dialect} → ${r.target_dialect}`));
  const drawLeft = () => {
    const groups = {};
    for (const o of r.objects) if (show.has(o.status)) (groups[o.type] ||= []).push(o);
    put(left, ...Object.entries(groups).map(([t, list]) => h("div.tool-group",
      h("div.tool-gh", iconEl(t), h("b", list[0].label), h("small.muted", ` ${list.length}`)),
      list.map((o) => h(`div.tool-mrow${o === current ? ".on" : ""}`, { on: { click: () => { current = o; drawLeft(); drawRight(); } } },
        stateIcon({ same: "ok", different: "warn", only_source: "new", only_target: "err" }[o.status]),
        h("span.tool-mname", o.name), h("small.muted.tool-mcounts", o.status === "different" ? plural(o.details.length, "difference") : ST[o.status].toLowerCase()))))),
      Object.keys(groups).length ? null : h("div.tool-empty", "Nothing to show"));
  };
  const drawRight = () => {
    const o = current;
    if (!o) { put(right, h("div.tool-empty", "The structures are the same")); return; }
    put(right, 
      h("div.tool-dhead", h("div", iconEl(o.type), " ", h("b", o.name), " ", badge(ST[o.status], { same: "ok", different: "warn", only_source: "new", only_target: "err" }[o.status]),
        o.source_name && o.target_name && o.source_name !== o.target_name ? h("span.muted", ` (${o.source_name} ↔ ${o.target_name})`) : null)),
      o.details.length ? h("table.tool-grid.det", h("thead", h("tr", h("th", "What"), h("th", "Name"), h("th", "Difference"), h("th", "Source"), h("th", "Target"))),
        h("tbody", o.details.map((d) => h(`tr.${d.kind}`, h("td", d.what), h("td", h("b", d.name || "")), h("td", d.text || KIND[d.kind] || d.kind),
          h("td", h("code", d.source || "")), h("td", h("code", d.target || "")))))) : null,
      o.status === "only_source" ? h("div.tool-note.muted", "Only in the source – the script creates it in the target.") : null,
      o.status === "only_target" ? h("div.tool-note.muted", r.options.include_drops ? "Only in the target – the script drops it." : "Only in the target – kept (dropping is switched off in the options).") : null,
      diffView(o.source_ddl, o.target_ddl, `Source · ${sideName(w, "src")}`, `Target · ${sideName(w, "dst")}`));
  };
  drawChips();
  drawLeft();
  drawRight();
  const notes = r.script_notes?.length ? card("Notes on the script", ...r.script_notes.map((n) => h("div.tool-line.warn", "! " + n))) : null;
  return h("div.tool-results", chips, h("div.tool-split", left, right),
    h("div.tool-actions",
      h("button.btn.primary", { type: "button", on: { click: () => { w.ctx.openQuery(w.s.dst.cid, r.script); toast("The script is open in a new SQL editor of the target database – check it, then run it", "info", 6000); } } }, "Open the synchronisation script in SQL editor"),
      h("button.btn", { type: "button", on: { click: () => saveText(`sync-${new Date().toISOString().slice(0, 10)}.sql`, r.script, "text/plain;charset=utf-8") } }, "Save the script"),
      h("button.btn", { type: "button", on: { click: () => saveText(`schema-compare-${new Date().toISOString().slice(0, 10)}.html`, htmlReport(
        `Schema compare ${sideName(w, "src")} → ${sideName(w, "dst")}`, [
          ["Objects", r.objects.filter((o) => o.status !== "same").map((o) => [o.label, o.name, ST[o.status], o.details.map((d) => `${d.what} ${d.name || ""}: ${d.text || KIND[d.kind]}${d.source || d.target ? ` (${d.source || "—"} ↔ ${d.target || "—"})` : ""}`).join("\n")]),
            ["Kind", "Name", "State", "Differences"]],
          ["Same", r.objects.filter((o) => o.status === "same").map((o) => [o.label, o.name]), ["Kind", "Name"]],
        ]), "text/html;charset=utf-8") } }, "Save the report (HTML)")),
    notes);
}
