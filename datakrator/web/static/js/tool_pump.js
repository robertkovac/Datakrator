// Data pump: copy table data from one database to another, parents before the tables that reference them.
// Steps: Databases · Tables · Options · Order & checks · Copy · Report
import { h, api, toast } from "./util.js";
import { App } from "./shared.js";
import { dbStep, tableStep, optionsStep, runStep, card, lead, chip, badge, stateIcon, fmtN, plural, sideName, sideKind, htmlReport, saveText , put, add , fmtDur } from "./wizard.js";

const DEFAULTS = {
  mode: "append", create_missing: true, create_fks: true, create_indexes: true, batch: 1000, on_error: "stop",
  max_errors: 100, disable_triggers: false, reset_sequences: true, empty_as_null: false, trim: false, verify: true,
};
const MODE_LABEL = { append: "Add the rows", replace: "Replace all rows", merge: "Update or insert", missing: "Only new rows" };

/** the target is a folder of CSV files or a workbook (changes allowed): a file of a target table open in another
 *  program (Excel, LibreOffice) – the rows could not be written to it. Returns the text, or "" */
async function targetBusy(w) {
  const c = App.conn(w.s.dst?.cid);
  if (!(c?.driver === "csv" || c?.driver === "excel") || !c.params?.write) return "";
  const names = (w.s.plan?.tables || []).filter((t) => !t.skip && t.exists).map((t) => t.target);
  if (!names.length) return "";
  let r = null;
  try { r = await api("filedb/status", { conn: w.s.dst.cid, sql: names.map((n) => `"${n}"`).join(" ") }); } catch { return ""; }
  const busy = r?.busy || [];
  return busy.length ? busy.map(([f, prog]) => `${f} is open in ${prog}`).join(", ") : "";
}

async function lockCheck(page, w) {
  const busy = await targetBusy(w);
  const had = page.querySelector(".tool-lockwarn");
  had?.remove();
  if (!busy) {
    if (had) {
      clearTimeout(page._lockAgain);
      w.refresh?.();
      toast(`${had.dataset.files || "The file"} is closed – the rows can be written now`, "ok", 5000);
    }
    return;
  }
  // looked at again every 3 s while it is shown (and the step is shown): it goes away by itself once the file is closed there
  clearTimeout(page._lockAgain);
  page._lockAgain = setTimeout(() => { if (page.isConnected && !page.closest("[hidden]") && page.querySelector(".tool-lockwarn")) lockCheck(page, w); }, 3000);
  const bar = h("div.tool-lockwarn.lock-bar", { "data-files": busy.split(" is open in")[0] }, h("span", `⚠ ${busy} – the rows can not be written to the file until it is closed there (that program would overwrite them).`),
    h("button.btn.sm", { type: "button", on: { click: async () => { await lockCheck(page, w); w.refresh?.(); } } }, "Check again"));
  page.prepend(bar);
}

export function pumpTool(w) {
  w.setSteps(pumpSteps(w, { first: [dbStep({ onChange: (w) => { w.s.tables = null; w.s.map = {}; w.s.plan = null; } })] }));
}

/** the steps of the pump after the choice of the databases (also used by the import from a file) */
export function pumpSteps(w, { first, tableIntro, tableTitle, runTitle = "Copy", reportTitle = "Data pump", nextReview = "▶ Start copying", again = "Copy again…" }) {
  const tmap = (w) => { w.s.map ||= {}; return w.s.map; };
  const targetOf = (w, t) => {
    const m = tmap(w)[t.name];
    const tt = w.s.dst?.cat?.tables || [];
    const want = (m?.target || t.name).toUpperCase();
    return { existing: tt.find((x) => x.name.toUpperCase() === want), name: m?.target || t.name };
  };
  const cfg = (w) => ({
    source_schema: w.s.src.schema || null, target_schema: w.s.dst.schema || null,
    tables: (w.s.tables || []).map((n) => {
      const m = tmap(w)[n] || {};
      const out = { source: n };
      if (m.target) out.target = m.target;
      if (m.where) out.where = m.where;
      if (m.columns) out.columns = Object.entries(m.columns).map(([source, target]) => ({ source, target }));
      if (m.key && m.key.mode !== "source") out.key = m.key;
      const ix = Object.entries(m.indexes || {}).filter(([, v]) => v);
      if (ix.length) out.indexes = ix.map(([c, v]) => ({ columns: [c], unique: v === "unique" }));
      const fks = (m.fks || []).filter((f) => f.column && f.table);
      if (fks.length) out.fks = fks.map((f) => ({ columns: [f.column], ref_table: f.table }));
      return out;
    }),
    options: w.s.options,
  });

  const reviewIndex = first.length + 2;
  return [
    ...first,
    tableStep({
      ...(tableTitle ? { title: tableTitle } : {}),
      intro: tableIntro || "Choose the tables to copy. A table with the same name in the target is filled; a table that is not there is created (with its key, and its foreign keys and indexes after the data). Open a table for its columns and a filter.",
      onChange: (w) => { w.s.plan = null; w.dirty("review"); },
      filterExtra: [{ label: "Only new in target", test: (t, w) => !targetOf(w, t).existing }, { label: "Only existing", test: (t, w) => !!targetOf(w, t).existing }],
      columns: [
        { head: "Rows", cls: "num", cell: (t) => fmtN(t.rows) },
        { head: "Target", cell: (t, w) => { const x = targetOf(w, t); return h("span.tool-target", x.existing ? badge("fills", "ok") : badge("new", "new"), x.existing?.name || x.name); } },
        { head: "Columns", cls: "num", cell: (t, w) => { const m = tmap(w)[t.name]; const n = m?.columns ? Object.values(m.columns).filter(Boolean).length : t.columns.length; return `${n} / ${t.columns.length}` + (m?.where ? " · filter" : ""); } },
      ],
      detail: (t, w, redraw) => {
        const m = tmap(w)[t.name] ||= {};
        const x = targetOf(w, t);
        const tcols = x.existing?.columns || [];
        const where = h("input.input.sm", { value: m.where || "", placeholder: "e.g. created >= '2025-01-01'", on: { input: (e) => { m.where = e.target.value.trim(); w.s.plan = null; w.dirty("review"); } } });
        const tname = h("input.input.sm", { value: m.target || "", placeholder: t.name, on: { change: (e) => { m.target = e.target.value.trim(); w.s.plan = null; w.dirty("review"); redraw(); } } });
        const colRow = (c) => {
          const cur = m.columns ? (m.columns[c.name] ?? "") : (x.existing ? (tcols.find((y) => y.name.toUpperCase() === c.name.toUpperCase())?.name || "") : c.name);
          const set = (v) => {
            m.columns ||= Object.fromEntries(t.columns.map((cc) => [cc.name, x.existing ? (tcols.find((y) => y.name.toUpperCase() === cc.name.toUpperCase())?.name || "") : cc.name]));
            m.columns[c.name] = v;
            w.s.plan = null;
            w.dirty("review");
          };
          let ctl;
          if (x.existing) {
            ctl = h("select.input.sm", [h("option", { value: "" }, "— not copied —"), ...tcols.filter((y) => !y.computed).map((y) => h("option", { value: y.name, selected: y.name === cur }, `${y.name}  (${y.type})`))]);
            ctl.addEventListener("change", () => { set(ctl.value); rowEl.classList.toggle("off", !ctl.value); });
          } else {
            ctl = h("label.tool-inl", h("input", { type: "checkbox", checked: !!cur, on: { change: (e) => { set(e.target.checked ? c.name : ""); rowEl.classList.toggle("off", !e.target.checked); } } }), "copy");
          }
          const rowEl = h(`div.tool-crow${cur ? "" : ".off"}`, h("span.tool-cname", c.name, c.pk ? badge("PK", "pk") : null, c.computed ? badge("computed", "fx") : null),
            h("span.muted", c.type), h("span", "→"), ctl);
          return rowEl;
        };
        // the primary key of a new table: as in the source, none, chosen columns, or a new numbered column
        let keyBox = null;
        if (!x.existing) {
          const k = m.key || { mode: t.columns.some((c) => c.pk) ? "source" : "none" };
          const setKey = (nk) => { m.key = nk; w.s.plan = null; w.dirty("review"); redraw(); };
          const modeSel = h("select.input.sm.tool-keymode", [
            t.columns.some((c) => c.pk) ? h("option", { value: "source", selected: k.mode === "source" }, `As in the source (${t.columns.filter((c) => c.pk).map((c) => c.name).join(", ")})`) : null,
            h("option", { value: "none", selected: k.mode === "none" }, "None"),
            h("option", { value: "columns", selected: k.mode === "columns" }, "Chosen columns"),
            h("option", { value: "new", selected: k.mode === "new" }, "A new column numbered 1, 2, 3 …"),
          ].filter(Boolean));
          modeSel.addEventListener("change", () => setKey(modeSel.value === "new" ? { mode: "new", name: k.name || "ID" }
            : modeSel.value === "columns" ? { mode: "columns", columns: k.columns || [] } : { mode: modeSel.value }));
          keyBox = h("label.field.tool-field", h("span", "Primary key of the new table"), modeSel,
            k.mode === "columns" ? h("div.tool-keycols", t.columns.map((c) => h("label.tool-inl", h("input", { type: "checkbox", checked: (k.columns || []).includes(c.name),
              on: { change: (e) => setKey({ mode: "columns", columns: e.target.checked ? [...(k.columns || []), c.name] : (k.columns || []).filter((n) => n !== c.name) }) } }), c.name))) : null,
            k.mode === "new" ? h("input.input.sm.tool-keyname", { value: k.name || "ID", placeholder: "ID",
              on: { change: (e) => setKey({ mode: "new", name: e.target.value.trim() || "ID" }) } }) : null,
            h("span.cd-help", k.mode === "columns" ? "Their values must be filled and different in every row – the next step checks that."
              : k.mode === "new" ? "The rows get the numbers 1, 2, 3 … in this column (the first column of the table)." : ""));
        }
        // indexes and foreign keys (to tables that are in the target) of a new table
        let extraBox = null;
        if (!x.existing) {
          const change = () => { w.s.plan = null; w.dirty("review"); };
          const ixSel = (c) => {
            const sel = h("select.input.sm", [["", "—"], ["index", "index"], ["unique", "unique index"]].map(([v, l]) =>
              h("option", { value: v, selected: (m.indexes || {})[c.name] === v || (!v && !(m.indexes || {})[c.name]) }, l)));
            sel.addEventListener("change", () => { m.indexes = { ...(m.indexes || {}), [c.name]: sel.value }; change(); });
            return h("div.tool-ixrow", h("span", c.name), sel);
          };
          const targets = (w.s.dst?.cat?.tables || []).filter((tt) => tt.columns.some((c) => c.pk));
          const fkRows = h("div.tool-fks");
          const drawFks = () => {
            put(fkRows, (m.fks || []).map((f, i) => {
              const colSel = h("select.input.sm", [h("option", { value: "" }, "— column —"), ...t.columns.map((c) => h("option", { value: c.name, selected: f.column === c.name }, c.name))]);
              const tabSel = h("select.input.sm", [h("option", { value: "" }, "— table of the target —"),
                ...targets.map((tt) => h("option", { value: tt.name, selected: f.table === tt.name }, `${tt.name} (${tt.columns.filter((c) => c.pk).map((c) => c.name).join(", ")})`))]);
              colSel.addEventListener("change", () => { f.column = colSel.value; change(); });
              tabSel.addEventListener("change", () => { f.table = tabSel.value; change(); });
              return h("div.tool-fkrow", colSel, h("span", "→"), tabSel,
                h("button.btn.sm", { type: "button", title: "Remove", on: { click: () => { m.fks.splice(i, 1); change(); drawFks(); } } }, "✕"));
            }), h("button.btn.sm", { type: "button", disabled: !targets.length, title: targets.length ? "" : "The target has no table with a primary key",
              on: { click: () => { m.fks = [...(m.fks || []), { column: "", table: "" }]; drawFks(); } } }, "＋ Foreign key"));
          };
          drawFks();
          extraBox = h("details.tool-extras", { open: !!(Object.values(m.indexes || {}).some(Boolean) || (m.fks || []).length) },
            h("summary", "Indexes and foreign keys"),
            h("div.tool-ixs", t.columns.map(ixSel)),
            h("div.cd-help", "Foreign keys refer to the primary key of a table of the target. They are added after the data – not when some rows have no pair there (the report says how many)."),
            fkRows);
        }
        return h("div.tool-dgrid",
          h("div.tool-dside",
            h("label.field.tool-field", h("span", "Target table"), x.existing ? h("div", badge("fills", "ok"), " ", x.existing.name) : tname,
              x.existing ? null : h("span.cd-help", "Created in the target. Empty = the same name (in the target's letter case).")),
            keyBox, extraBox,
            h("label.field.tool-field", h("span", "Only rows where (SQL condition of the source)"), where)),
          h("div.tool-cols", h("div.tool-crow.head", h("span", "Column"), h("span", "Type"), h("span"), h("span", x.existing ? "Target column" : "Copy")), t.columns.map(colRow)));
      },
    }),
    optionsStep({
      defaults: DEFAULTS, sub: (o) => MODE_LABEL[o.mode] || "",
      intro: "How the rows are written. The order of the tables is worked out from the foreign keys – see the next step.",
      spec: () => [
        { title: "Rows in the target tables", wide: true, items: [{ key: "mode", type: "radio", redraw: true, options: [
          ["append", "Add the rows", "INSERT every row; rows already in the target stay."],
          ["replace", "Replace all rows", "The rows of the target tables are deleted first (children before parents), then copied."],
          ["merge", "Update or insert", "Rows whose key is in the target are updated, the others inserted."],
          ["missing", "Only new rows", "Only rows whose key is not in the target are inserted."],
        ] }] },
        { title: "Tables that are not in the target", items: [
          { key: "create_missing", type: "check", label: "Create them", hint: "Columns with types of the target database, the primary key." },
          { key: "create_fks", type: "check", label: "Create their foreign keys", hint: "After the data, so that they never block the load." },
          { key: "create_indexes", type: "check", label: "Create their indexes and unique constraints", hint: "After the data (faster load)." },
        ] },
        { title: "Writing", items: [
          { key: "batch", type: "number", label: "Rows per batch", min: 1, max: 100000, hint: "Each batch is committed." },
          { key: "on_error", type: "radio", redraw: true, options: [["stop", "Stop at the first error"], ["skip", "Skip rows that fail", "They are logged with the error."]] },
          { key: "max_errors", type: "number", label: "Stop a table after this many failed rows", min: 1, show: (o) => o.on_error === "skip" },
        ] },
        { title: "Target database", items: [
          { key: "disable_triggers", type: "check", label: "Deactivate triggers during the load", hint: "Firebird, PostgreSQL, SQL Server, Oracle; switched on again at the end." },
          { key: "reset_sequences", type: "check", label: "Identity columns / sequences continue after the copied values" },
          { key: "verify", type: "check", label: "Check the number of rows afterwards" },
        ] },
        { title: "Values", items: [
          { key: "trim", type: "check", label: "Remove trailing spaces of texts" },
          { key: "empty_as_null", type: "check", label: "Write empty texts as NULL" },
        ] },
      ],
    }),
    {
      id: "review", title: "Order & checks", next: nextReview,
      sub: (w) => (w.s.plan ? `${w.s.plan.order.length} tables in order` : ""),
      always: true,
      render: async (page, w) => {
        add(page, h("div.tool-wait", "Checking the tables of both databases…"));
        try {
          w.s.plan = await w.withBusy("Checking…", () => api("tools/plan", { tool: "pump", source: w.s.src.cid, target: w.s.dst.cid, cfg: cfg(w) }));
        } catch (e) {
          put(page, h("div.tool-error", e.message));
          return;
        }
        put(page, reviewView(w, w.s.plan));
        await lockCheck(page, w);
      },
      valid: async (w) => {
        const p = w.s.plan;
        if (!p) return "Check the plan first";
        if (!p.tables.some((t) => !t.skip)) return "No table can be copied – see the problems above";
        const busy = await targetBusy(w);
        if (busy) return `${busy} – close it there first (the rows could not be written to the file)`;
        return null;
      },
    },
    runStep({
      title: runTitle,
      start: async (w) => (await api("tools/start", { tool: "pump", source: w.s.src.cid, target: w.s.dst.cid, cfg: cfg(w) })).job,
      done: (w, res) => { w.s.report = res; },
    }),
    { id: "report", title: "Report", noBack: true, sub: (w) => (w.s.report ? `${fmtN(w.s.report.totals.inserted + w.s.report.totals.updated)} rows written` : ""), always: true,
      render: (page, w) => add(page, reportView(w, w.s.report, reportTitle)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(reviewIndex, true) } }, again)],
    },
  ];
}

function reviewView(w, p) {
  const byTarget = Object.fromEntries(p.tables.map((t) => [t.target, t]));
  const total = p.tables.filter((t) => !t.skip).reduce((a, t) => a + (t.rows || 0), 0);
  const nNew = p.tables.filter((t) => t.create && !t.skip).length;
  const cyc = {};
  for (const c of p.cyclic) (cyc[c.table] ||= []).push(c);
  const levels = [];
  for (const n of p.order) (levels[p.levels[n]] ||= []).push(n);
  const howCls = { "two passes": "info", "dropped and created again": "warn", "checks off during the load": "info", "created after the data": "ok" };
  return h("div.tool-review",
    h("div.tool-sumrow",
      h("div.tool-sum", h("b", sideName(w, "src")), h("small", sideKind(w, "src", p.source_dialect))), h("div.tool-arrow", "→"),
      h("div.tool-sum", h("b", sideName(w, "dst")), h("small", sideKind(w, "dst", p.target_dialect))),
      h("div.tool-sum", h("b", plural(p.order.length, "table")), h("small", `${nNew} new · ${p.order.length - nNew} existing`)),
      h("div.tool-sum", h("b", plural(total, "row")), h("small", MODE_LABEL[p.options.mode]))),
    p.blocked.length ? card("Not copied", ...p.blocked.map((b) => h("div.tool-line.err", "✕ " + b))) : null,
    p.warnings.length ? card("Check before copying", ...p.warnings.map((b) => h("div.tool-line.warn", "! " + b))) : null,
    card("Order of filling",
      h("div.muted.tool-note", "Parents first: a table is filled after every table it references. " +
        (p.cyclic.length ? "Foreign keys in a cycle (tables that reference each other or themselves) are handled as the badges say." : "")),
      ...p.groups.map((g) => h("div.tool-line.warn", `↻ ${g.join(" ↔ ")} reference each other`)),
      h("div.tool-levels", levels.map((names, lv) => h("div.tool-level",
        h("div.tool-lvh", `Level ${lv + 1}`, h("small.muted", lv === 0 ? "filled first" : `after level ${lv}`)),
        h("div.tool-lvitems", (names || []).map((n) => {
          const t = byTarget[n];
          return h("div.tool-lvitem",
            h("div.tool-lvt", h("b", n), t.create ? badge("new", "new") : badge("fills", "ok"), h("small.muted", `${fmtN(t.rows)} rows`)),
            t.source !== n ? h("small.muted", `from ${t.source}`) : null,
            ...(cyc[n] || []).map((c) => h(`div.tool-cyc.${howCls[c.how] || "info"}`, `${c.columns.join(", ")} → ${c.parent}: ${c.how}`)),
            ...(t.notes || []).slice(0, 4).map((x) => h("small.tool-tnote", x)));
        })))))),
    p.tables.some((t) => t.create) ? card("New tables – column types in the target",
      h("div.tool-types", p.tables.filter((t) => t.create && !t.skip).map((t) => h("details",
        h("summary", h("b", t.target), h("span.muted", ` ${t.columns.filter((c) => !c.skip).length} columns`)),
        h("div.tool-typegrid", t.columns.map((c) => [h("span", c.source), h("span.muted", c.src_type), h("span", "→"), h("span", c.skip ? h("i.muted", c.skip) : c.dst_type), h("small.warnc", c.note || "")])))))) : null);
}

function reportView(w, r, title = "Data pump") {
  if (!r) return h("div.tool-error", "No report");
  const t = r.totals;
  const box = h("div.tool-report");
  const rows = r.tables.map((x) => {
    const errs = x.error_rows?.length ? h("details.tool-errrows", h("summary", `${x.error_rows.length} failed rows (first ones)`),
      x.error_rows.map((e) => h("div.tool-errrow", h("code", e.values.join(" | ")), h("span.err", e.error)))) : null;
    return [h(`div.tool-rrow.${x.state}`, stateIcon(x.state),
      h("span.tool-rname", h("b", x.target), x.created ? badge("created", "new") : null, x.source !== x.target ? h("small.muted", ` from ${x.source}`) : null),
      h("span.num", fmtN(x.read)), h("span.num", fmtN(x.inserted)), h("span.num", fmtN(x.updated)), h("span.num", fmtN(x.skipped)),
      h(`span.num${x.errors ? ".err" : ""}`, fmtN(x.errors)), h("span.num.muted", `${fmtDur(x.seconds)}`),
      h("span.tool-rmsg", x.skip || x.message || ""),
      h("button.ibtn", { type: "button", title: "Open the target table", on: { click: () => w.ctx.openObject(w.s.dst.cid, { name: x.target, type: "table", schema: w.s.dst.schema || null }) } }, "↗")), errs];
  }).flat();
  add(box, 
    h("div.tool-chips", chip("rows read", t.read, "info"), chip("inserted", t.inserted, "ok"), chip("updated", t.updated, "info"),
      chip("skipped", t.skipped, "muted"), chip("failed", t.errors, t.errors ? "err" : "muted"), h("span.muted.tool-time", `${fmtDur(r.seconds)}`)),
    h("div.tool-rtable", h("div.tool-rrow.head", h("span"), h("span", "Table (in the order of filling)"), h("span.num", "Read"), h("span.num", "Inserted"),
      h("span.num", "Updated"), h("span.num", "Skipped"), h("span.num", "Failed"), h("span.num", "Time"), h("span", ""), h("span")), rows),
    h("div.tool-actions", h("button.btn", { type: "button", on: { click: () => {
      saveText(`${title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-${new Date().toISOString().slice(0, 10)}.html`, htmlReport(`${title} ${sideName(w, "src")} → ${sideName(w, "dst")}`, [
        ["Tables", r.tables.map((x) => [x.target, x.source, x.created ? "created" : "", x.state, x.read, x.inserted, x.updated, x.skipped, x.errors, x.seconds, x.skip || x.message || ""]),
          ["Target", "Source", "", "State", "Read", "Inserted", "Updated", "Skipped", "Failed", "Seconds", "Message"]],
        ["Failed rows", r.tables.flatMap((x) => (x.error_rows || []).map((e) => [x.target, e.values.join(" | "), e.error])), ["Table", "Values", "Error"]],
      ]), "text/html;charset=utf-8");
    } } }, "Save the report (HTML)")));
  if (t.errors) toast(`${fmtN(t.errors)} rows failed – see the report`, "error", 6000);
  return box;
}
