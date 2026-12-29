// Data compare: rows of tables in two databases matched by the key; differences, and the synchronisation of the
// target (applied directly or as a script).
// Steps: Databases · Tables · Options · Compare · Results
import { h, api, toast, confirmDlg } from "./util.js";
import { dbStep, tableStep, optionsStep, runStep, progressView, card, chip, badge, stateIcon, fmtN, plural, sideName, htmlReport, saveText , put, add , fmtDur } from "./wizard.js";

const DEFAULTS = { trim: true, ignore_case: false, empty_null: false, ignore_ms: false, compare_blobs: true, samples: 200 };
const ST_LABEL = { different: "Different", only_source: "Only in source", only_target: "Only in target" };

export function datacmpTool(w) {
  const tmap = (w) => (w.s.map ||= {});
  const targetOf = (w, t) => (w.s.dst?.cat?.tables || []).find((x) => x.name.toUpperCase() === ((tmap(w)[t.name]?.target) || t.name).toUpperCase());
  const keyOf = (w, t) => {
    const m = tmap(w)[t.name];
    if (m?.key?.length) return m.key;
    const tt = targetOf(w, t);
    const k = tt?.pk?.length ? tt.pk : t.pk;
    return (k || []).filter((c) => t.columns.some((x) => x.name.toUpperCase() === c.toUpperCase()) && (!tt || tt.columns.some((x) => x.name.toUpperCase() === c.toUpperCase())));
  };
  const cfg = (w) => ({
    source_schema: w.s.src.schema || null, target_schema: w.s.dst.schema || null,
    tables: (w.s.tables || []).map((n) => {
      const t = w.s.src.cat.tables.find((x) => x.name === n);
      const m = tmap(w)[n] || {};
      const out = { source: n };
      const tt = targetOf(w, t);
      if (tt) out.target = tt.name;
      if (m.key?.length) out.key = m.key;
      if (m.columns) out.columns = m.columns;
      if (m.where) out.where = m.where;
      return out;
    }),
    options: w.s.options,
  });

  w.setSteps([
    dbStep({ onChange: (w) => { w.s.tables = null; w.s.map = {}; } }),
    tableStep({
      intro: "Choose the tables to compare. Rows are matched by the primary key (or the columns you choose); columns with the same name are compared. Open a table to choose the key, the columns and a filter.",
      filterExtra: [{ label: "Only with a match", test: (t, w) => !!targetOf(w, t) }],
      columns: [
        { head: "Rows", cls: "num", cell: (t) => fmtN(t.rows) },
        { head: "In the target", cell: (t, w) => { const x = targetOf(w, t); return x ? h("span.tool-target", badge("found", "ok"), x.name) : badge("missing", "err"); } },
        { head: "Key", cell: (t, w) => { const k = keyOf(w, t); return k.length ? h("code.tool-key", k.join(", ")) : badge("choose a key", "warn"); } },
      ],
      detail: (t, w, redraw) => {
        const m = tmap(w)[t.name] ||= {};
        const tt = targetOf(w, t);
        if (!tt) return h("div.tool-note.muted", "This table is not in the target database – it can not be compared.");
        const common = t.columns.filter((c) => tt.columns.some((x) => x.name.toUpperCase() === c.name.toUpperCase()));
        const key = new Set(keyOf(w, t).map((c) => c.toUpperCase()));
        const sel = new Set((m.columns || common.map((c) => c.name)).map((c) => c.toUpperCase()));
        const only = t.columns.filter((c) => !common.includes(c)).map((c) => c.name);
        const onlyT = tt.columns.filter((c) => !t.columns.some((x) => x.name.toUpperCase() === c.name.toUpperCase())).map((c) => c.name);
        return h("div.tool-dgrid",
          h("div.tool-dside",
            h("label.field.tool-field", h("span", "Only rows where (SQL condition, used on both sides)"),
              h("input.input.sm", { value: m.where || "", placeholder: "e.g. year = 2025", on: { input: (e) => { m.where = e.target.value.trim(); } } })),
            only.length ? h("div.tool-note.muted", `Only in the source: ${only.join(", ")}`) : null,
            onlyT.length ? h("div.tool-note.muted", `Only in the target: ${onlyT.join(", ")}`) : null),
          h("div.tool-cols", h("div.tool-crow.head.k3", h("span", "Column"), h("span", "Key"), h("span", "Compare")),
            common.map((c) => h("div.tool-crow.k3", h("span.tool-cname", c.name, h("small.muted", ` ${c.type}`)),
              h("input", { type: "checkbox", checked: key.has(c.name.toUpperCase()), on: { change: (e) => {
                e.target.checked ? key.add(c.name.toUpperCase()) : key.delete(c.name.toUpperCase());
                m.key = common.filter((x) => key.has(x.name.toUpperCase())).map((x) => x.name);
                redraw();
              } } }),
              h("input", { type: "checkbox", checked: sel.has(c.name.toUpperCase()), on: { change: (e) => {
                e.target.checked ? sel.add(c.name.toUpperCase()) : sel.delete(c.name.toUpperCase());
                m.columns = common.filter((x) => sel.has(x.name.toUpperCase())).map((x) => x.name);
              } } })))));
      },
      valid: (w) => {
        const bad = (w.s.tables || []).map((n) => w.s.src.cat.tables.find((x) => x.name === n)).filter((t) => targetOf(w, t) && !keyOf(w, t).length);
        return bad.length ? `Choose the key columns of ${bad.map((t) => t.name).join(", ")} (open the table)` : null;
      },
    }),
    optionsStep({
      defaults: DEFAULTS,
      sub: (o) => [o.trim && "trim", o.ignore_case && "no case", o.empty_null && "'' = NULL"].filter(Boolean).join(", "),
      intro: "What counts as equal. Values of different database systems are compared by meaning (numbers as numbers, dates as dates).",
      spec: () => [
        { title: "Texts", items: [
          { key: "trim", type: "check", label: "Ignore trailing spaces", hint: "CHAR columns are filled with spaces in some databases." },
          { key: "ignore_case", type: "check", label: "Ignore upper / lower case" },
          { key: "empty_null", type: "check", label: "An empty text equals NULL" },
        ] },
        { title: "Other values", items: [
          { key: "ignore_ms", type: "check", label: "Ignore fractions of seconds" },
          { key: "compare_blobs", type: "check", label: "Compare binary columns (BLOB)", hint: "By their content." },
          { key: "samples", type: "number", label: "Rows shown per table and kind of difference", min: 10, max: 5000 },
        ] },
      ],
    }),
    runStep({
      title: "Compare",
      start: async (w) => {
        w.s.cmpJob = (await api("tools/start", { tool: "datacmp", source: w.s.src.cid, target: w.s.dst.cid, cfg: cfg(w) })).job;
        return w.s.cmpJob;
      },
      done: (w, res) => { w.s.res = res; },
    }),
    {
      id: "results", title: "Results", noBack: true, always: true,
      sub: (w) => { const r = w.s.res; if (!r) return ""; const n = r.tables.filter((t) => t.different || t.only_source || t.only_target).length; return n ? `${n} with differences` : "identical"; },
      render: (page, w) => add(page, resultsView(w)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(3, true) } }, "↻ Compare again")],
    },
  ]);
}

function resultsView(w) {
  const r = w.s.res;
  if (!r) return h("div.tool-error", "No result");
  const tabs = r.tables;
  const tot = (k) => tabs.reduce((a, t) => a + (t[k] || 0), 0);
  let current = tabs.find((t) => t.different || t.only_source || t.only_target) || tabs[0];
  let filter = null;
  const syncSel = new Set(tabs.filter((t) => t.state === "ok" && (t.different || t.only_source || t.only_target)).map((t) => t.source));
  const left = h("div.tool-master");
  const right = h("div.tool-detail");
  const drawLeft = () => put(left, ...tabs.map((t) => {
    const diff = (t.different || 0) + (t.only_source || 0) + (t.only_target || 0);
    const st = t.state !== "ok" ? t.state : diff ? "warn" : "ok";
    return h(`div.tool-mrow${t === current ? ".on" : ""}`, { on: { click: () => { current = t; filter = null; drawLeft(); drawRight(); } } },
      t.state === "ok" && diff ? h("input", { type: "checkbox", title: "Synchronise this table", checked: syncSel.has(t.source),
        on: { click: (e) => e.stopPropagation(), change: (e) => { e.target.checked ? syncSel.add(t.source) : syncSel.delete(t.source); drawSync(); } } }) : h("span"),
      stateIcon(st), h("span.tool-mname", t.source),
      h("span.tool-mcounts", t.state !== "ok" ? h("small.muted", t.skip || t.message || t.state) : diff
        ? [t.different ? badge(fmtN(t.different), "warn") : null, t.only_source ? badge("+" + fmtN(t.only_source), "new") : null, t.only_target ? badge("−" + fmtN(t.only_target), "err") : null]
        : h("small.muted", "identical")));
  }));
  const drawRight = () => {
    const t = current;
    if (!t) { put(right, ); return; }
    if (t.state !== "ok") { put(right, h("div.tool-note", h("b", t.source), " – ", t.skip || t.message || t.state)); return; }
    const rows = t.rows.filter((x) => !filter || x.status === filter);
    const kset = new Set(t.key_idx);
    const head = h("div.tool-dhead",
      h("div", h("b", t.source), t.target !== t.source ? h("span.muted", ` ↔ ${t.target}`) : null,
        h("div.muted.tool-note", `${fmtN(t.source_rows)} rows in the source, ${fmtN(t.target_rows)} in the target · key ${t.key.join(", ")}` +
          (t.duplicates_target ? ` · ${fmtN(t.duplicates_target)} duplicate keys in the target!` : ""))),
      h("div.tool-chips",
        chip("same", t.same, "ok", false, () => {}),
        chip("different", t.different, "warn", filter === "different", () => { filter = filter === "different" ? null : "different"; drawRight(); }),
        chip("only in source", t.only_source, "new", filter === "only_source", () => { filter = filter === "only_source" ? null : "only_source"; drawRight(); }),
        chip("only in target", t.only_target, "err", filter === "only_target", () => { filter = filter === "only_target" ? null : "only_target"; drawRight(); })));
    const grid = h("div.tool-rows", h("table.tool-grid",
      h("thead", h("tr", h("th", ""), ...t.cols.map((c, i) => h(`th${kset.has(i) ? ".key" : ""}`, c)))),
      h("tbody", rows.map((x) => h(`tr.${x.status}`, h("td.st", { title: ST_LABEL[x.status] }, { different: "≠", only_source: "+", only_target: "−" }[x.status]),
        ...t.cols.map((_c, i) => {
          const sv = x.source?.[i], tv = x.target?.[i];
          if (x.status === "different" && x.diff.includes(i)) return h("td.d", h("div.s", show(sv)), h("div.t", show(tv)));
          return h(`td${kset.has(i) ? ".key" : ""}`, show(x.source ? sv : tv));
        }))))));
    put(right, head, rows.length ? grid : h("div.tool-empty", t.different + t.only_source + t.only_target ? "No rows of this kind" : "The tables are identical"),
      t.sampled ? h("div.muted.tool-note", `Only the first ${fmtN(r.options.samples)} rows of each kind are shown; the synchronisation covers all of them.`) : null);
  };
  // ---- synchronisation
  const sync = h("div.tool-sync");
  const opt = { insert: true, update: true, delete: false };
  const drawSync = () => {
    const chosen = tabs.filter((t) => syncSel.has(t.source));
    const n = (k) => chosen.reduce((a, t) => a + (t[k] || 0), 0);
    const cb = (k, label, cnt) => h("label.tool-inl", h("input", { type: "checkbox", checked: opt[k], on: { change: (e) => { opt[k] = e.target.checked; } } }), `${label} (${fmtN(cnt)})`);
    put(sync, h("div.export-h", "Make the target like the source"),
      h("div.tool-syncrow", h("span.muted", chosen.length ? `${plural(chosen.length, "table")} chosen:` : "Choose tables with differences in the list."),
        cb("insert", "insert missing rows", n("only_source")), cb("update", "update different rows", n("different")), cb("delete", "delete extra rows", n("only_target")),
        h("span.tool-grow"),
        h("button.btn", { type: "button", disabled: !chosen.length, on: { click: () => runSync(true) } }, "Script in SQL editor"),
        h("button.btn.primary", { type: "button", disabled: !chosen.length, on: { click: () => runSync(false) } }, "Synchronise now…")));
  };
  const runSync = async (script) => {
    const chosen = tabs.filter((t) => syncSel.has(t.source)).map((t) => t.source);
    if (!script) {
      const parts = [opt.insert && "insert", opt.update && "update", opt.delete && "delete"].filter(Boolean).join(", ");
      if (!await confirmDlg("Synchronise", `Change the data of ${chosen.length} table(s) in ${sideName(w, "dst")} (${parts})? Deletes go children first, inserts parents first.`, "Synchronise", true)) return;
    }
    let jid;
    try { jid = (await api("tools/sync", { job: w.s.cmpJob, cfg: { tables: chosen, ...opt, script } })).job; }
    catch (e) { toast(e.message, "error"); return; }
    const pv = progressView();
    const m = h("div.tool-syncrun", pv.el);
    sync.append(m);
    const snap = await pv.follow(jid, () => api("tools/cancel", { job: jid }));
    if (snap.error) { toast(snap.error, "error", 8000); return; }
    if (script) {
      m.remove();
      w.ctx.openQuery(w.s.dst.cid, snap.result.script || "-- nothing to do\n");
      toast("The synchronisation script is open in a new SQL editor (target database)", "info");
    } else {
      const s = Object.values(snap.result.stats).reduce((a, x) => ({ i: a.i + x.inserted, u: a.u + x.updated, d: a.d + x.deleted }), { i: 0, u: 0, d: 0 });
      put(m, h("div.tool-line.ok", `✓ ${fmtN(s.i)} inserted, ${fmtN(s.u)} updated, ${fmtN(s.d)} deleted. `,
        h("button.btn.sm", { type: "button", on: { click: () => w.go(3, true) } }, "↻ Compare again")));
    }
  };
  drawLeft();
  drawRight();
  drawSync();
  const same = tabs.filter((t) => t.state === "ok" && !(t.different || t.only_source || t.only_target)).length;
  return h("div.tool-results",
    h("div.tool-chips",
      chip("identical tables", same, "ok"), chip("different rows", tot("different"), "warn"), chip("only in source", tot("only_source"), "new"),
      chip("only in target", tot("only_target"), "err"), h("span.muted.tool-time", `${fmtDur(r.seconds)}`), h("span.tool-grow"),
      h("button.btn.sm", { type: "button", on: { click: () => saveText(`data-compare-${new Date().toISOString().slice(0, 10)}.html`, htmlReport(
        `Data compare ${sideName(w, "src")} → ${sideName(w, "dst")}`, [
          ["Tables", tabs.map((t) => [t.source, t.target || "", t.state, t.source_rows ?? "", t.target_rows ?? "", t.same ?? "", t.different ?? "", t.only_source ?? "", t.only_target ?? "", t.skip || t.message || ""]),
            ["Source", "Target", "State", "Rows (source)", "Rows (target)", "Same", "Different", "Only in source", "Only in target", "Note"]],
          ...tabs.filter((t) => t.rows?.length).map((t) => [`${t.source} – rows`, t.rows.map((x) => [ST_LABEL[x.status], x.key.join(", "),
            x.status === "different" ? x.diff.map((i) => `${t.cols[i]}: ${show(x.source[i])} → ${show(x.target?.[i])}`).join("; ") : ""]), ["", "Key", "Differences (source → target)"]]),
        ]), "text/html;charset=utf-8") } }, "Save the report (HTML)")),
    h("div.tool-split", left, right), sync);
}

function show(v) {
  if (v === null || v === undefined) return h("i.muted", "NULL");
  return String(v);
}
