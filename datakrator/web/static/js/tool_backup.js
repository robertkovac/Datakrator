// Backup (dump of a database into an SQL script or a ZIP file) and Restore (the database created again from it).
// Backup:  Database · Tables · File & options · Backup · Result
// Restore: File · Target database · Options · Restore · Report
import { h, api, toast, modal } from "./util.js";
import { fileDialog } from "./filedlg.js";
import { formatIcon } from "./export.js";
import { dbStep, tableStep, optionsStep, runStep, card, lead, chip, badge, stateIcon, fmtN, plural, sideName, htmlReport, saveText, put, add, catalog, logCard , fmtDur } from "./wizard.js";

const fmtSize = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} kB` : n < 1073741824 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(2)} GB`);
const stamp = () => { const d = new Date(), p = (x) => String(x).padStart(2, "0"); return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`; };
const safe = (s) => String(s || "db").replace(/[^\w.-]+/g, "_").replace(/^_+|_+$/g, "") || "db";

const FORMATS = [
  ["sql", "SQL script (text)", "One .sql file: structure, data as INSERT statements, keys, views, procedures, triggers. Readable, can be run in the SQL editor. For the same database system."],
  ["zip", "ZIP archive", "Compressed: the structure as a script and as a description, the data with its types. Smaller and faster; can also be restored into another database system."],
  ["fbk", "Firebird backup (.fbk)", "Firebird's own format (gbak), made by the Firebird server: the whole database exactly as it is, with all its objects, users' rights and settings. The server's messages are shown while it runs.", "firebird"],
];
const FMT_NAME = { sql: "SQL script", zip: "ZIP archive", fbk: "Firebird backup" };
const EXT_RE = /\.(fbk\.zip|fbk|sql|zip)$/i;
const FBK_OPTS = { zip: false, metadata_only: false, no_garbage_collect: false, ignore_checksums: false, ignore_limbo: false, non_transportable: false };

/** a path field with a Browse button (file dialog of this computer) */
function pathField(w, key, { mode, ext, name, label, onPick }) {
  const inp = h("input.input.mono.tool-path", { value: w.s[key] || "", placeholder: mode === "save" ? "Folder and file name" : "Path of the dump file", spellcheck: false });
  inp.addEventListener("change", () => {
    if (inp.value.trim() === (w.s[key] || "")) return;          // e.g. the change event when the field loses the focus
    w.s[key] = inp.value.trim();
    onPick?.(w.s[key]);
    w.refresh();
  });
  const browse = h("button.btn", { type: "button", on: { click: async () => {
    const p = await fileDialog({ mode, title: label, ext, name: name?.() || "", path: w.s[key] || "", recent: false });
    const v = p && typeof p === "object" ? p.path : p;           // save: {path, overwrite}
    if (v && v !== "upload") { inp.value = v; w.s[key] = v; onPick?.(v); w.refresh(); }
  } } }, "Browse…");
  return h("label.field.tool-field", h("span", label), h("div.tool-pathrow", inp, browse));
}

// ================================================================== backup
export function backupTool(w) {
  const ext = () => { const o = w.s.options || {}; return o.format === "fbk" ? (o.fbk?.zip ? ".fbk.zip" : ".fbk") : o.format === "zip" ? ".zip" : ".sql"; };
  const fileName = () => `${safe(w.ctx.conns().find((c) => c.id === w.s.src?.cid)?.name)}_${stamp()}${ext()}`;
  const initOptions = (w) => {
    w.s.options ||= { format: "sql", structure: true, data: true, code: true, drops: false, commit_every: 1000, snapshot: true, strip_definer: true, ...(w.recall("options") || {}) };
    const o = w.s.options;
    o.fbk = { ...FBK_OPTS, ...(o.fbk || {}) };
    if (o.format === "fbk" && w.s.src?.cat?.dialect !== "firebird") o.format = "sql";
    return o;
  };
  const reext = () => { if (w.s.path) w.s.path = w.s.path.replace(EXT_RE, "") + ext(); };
  w.setSteps([
    dbStep({ single: true, labels: { src: "Database" }, hints: { src: "Back up this database" },
      intro: "Choose the database to back up. The backup reads it on its own connection – you can keep working.",
      onChange: (w) => { w.s.tables = null; w.s.path = ""; if (w.s.options) initOptions(w); } }),
    {
      // the format first: what can be chosen after it depends on it (a Firebird backup has no choice of tables)
      id: "format", title: "Format", always: true,       // shown again: the file name as it is now (ZIP option)
      sub: (w) => (w.s.path ? w.s.path.split(/[\\/]/).pop() : (w.s.options?.format || "sql").toUpperCase()),
      render: async (page, w) => {
        const o = initOptions(w);
        const dialect = w.s.src.cat.dialect;
        if (!w.s.path) {
          try {
            const r = await api("files/list", { path: w.recall("folder") || "", ext: [".sql", ".zip", ".fbk"] });
            w.s.path = (r.path.endsWith(r.sep || "/") ? r.path : r.path + (r.sep || "/")) + fileName();
          } catch { w.s.path = ""; }
        } else reext();
        const draw = () => {
          const fmts = h("div.ex-formats.tool-formats", FORMATS.filter((f) => !f[3] || f[3] === dialect).map(([id, t, d]) => h(`button.ex-fmt${o.format === id ? ".on" : ""}`, { type: "button", "data-fmt": id, on: { click: () => {
            if (o.format === id) return;
            o.format = id;
            reext();
            w.remember("options", o);
            w.dirty("options");          // the options belong to the format
            draw();
            w.refresh();
          } } }, formatIcon(id, 44), h("span.ex-fmt-t", h("b", t), h("small", d)))));
          put(page,
            lead(o.format === "fbk" ? "The Firebird server makes the backup of the whole database (all tables – there is nothing to choose) and sends its messages while it runs; then the file is saved here."
              : "The file is written on this computer. Next: the tables and what goes into the backup."),
            h("div.ex-card", h("div.export-h", "Format"), fmts),
            h("div.ex-card", h("div.export-h", "File"), pathField(w, "path", { mode: "save", ext: [".sql", ".zip", ".fbk"], name: fileName, label: "Save to",
              onPick: (p) => { w.remember("folder", p.replace(/[\\/][^\\/]*$/, "")); if (!EXT_RE.test(p)) { w.s.path = p + ext(); } } })));
        };
        draw();
      },
      valid: (w) => ((w.s.path || "").trim() ? null : "Choose the file"),
    },
    tableStep({
      skip: (w) => w.s.options?.format === "fbk",
      skipText: () => "whole database (FBK)",
      intro: "The tables in the backup (all by default). Views, procedures, triggers, sequences and domains are backed up as a whole – choose them in the next step.",
      columns: [
        { head: "Rows", cls: "num", cell: (t) => fmtN(t.rows) },
        { head: "Columns", cls: "num", cell: (t) => String(t.columns.length) },
        { head: "Foreign keys", cls: "num", cell: (t) => (t.fks.length ? String(t.fks.length) : "") },
      ],
    }),
    {
      id: "options", title: "Options", always: true,
      sub: (w) => { const o = w.s.options || {}; return o.format === "fbk" ? (o.fbk?.metadata_only ? "structure only" : "whole database")
        : [o.structure && "structure", o.data && "data", o.code && "code"].filter(Boolean).join(", "); },
      render: (page, w) => {
        const o = initOptions(w);
        const dialect = w.s.src.cat.dialect;
        const draw = () => {
          const chk = (k, label, hint, obj = o) => h("label.tool-check", h("input", { type: "checkbox", checked: !!obj[k], on: { change: (e) => { obj[k] = e.target.checked; if (obj === o.fbk && k === "zip") reext(); w.remember("options", o); draw(); w.refresh(); } } }),
            h("span", h("b", label), hint ? h("span.cd-help", hint) : null));
          const fbk = o.format === "fbk";
          put(page,
            lead(fbk ? "Options of the Firebird backup (gbak). The server's messages are shown while it runs."
              : "A backup is consistent: the data of all tables is read in one transaction (as at the moment the backup starts)."),
            fbk ? h("div.ex-options.tool-options",
              h("div.ex-card", h("div.export-h", "File"),
                chk("zip", "Compress (ZIP)", "The .fbk file packed in a .zip – usually several times smaller. Restore reads it as it is.", o.fbk),
                chk("metadata_only", "Structure only", "Without the data of the tables.", o.fbk)),
              h("div.ex-card", h("div.export-h", "Options of the server (gbak)"),
                chk("no_garbage_collect", "No garbage collection", "Faster; old record versions are not cleaned up during the backup.", o.fbk),
                chk("ignore_checksums", "Ignore checksum errors", "For a damaged database.", o.fbk),
                chk("ignore_limbo", "Ignore limbo transactions", "Two-phase transactions that were not finished.", o.fbk),
                chk("non_transportable", "Non-transportable format", "Only for a server on the same kind of computer.", o.fbk))) :
            h("div.ex-options.tool-options",
              h("div.ex-card", h("div.export-h", "Contents"),
                chk("structure", "Structure", "Tables with keys, indexes and constraints; domains, sequences."),
                chk("data", "Data", "The rows of the tables."),
                chk("code", "Views, procedures, functions, triggers")),
              h("div.ex-card", h("div.export-h", "Options"),
                chk("snapshot", "Consistent snapshot", "All tables as at one moment."),
                o.format === "sql" ? chk("drops", "DROP statements before CREATE", "The script removes the objects first (run it on a database that has them).") : null,
                o.format === "sql" ? h("label.field.tool-field", h("span", "COMMIT after every … rows"),
                  h("input.input", { type: "number", min: 1, value: o.commit_every, on: { input: (e) => { o.commit_every = Number(e.target.value) || 1000; w.remember("options", o); } } })) : null,
                dialect === "mysql" ? chk("strip_definer", "Without DEFINER", "Views and routines can be restored by another user.") : null)),
            h("div.muted.tool-note", "File: ", h("span.mono", w.s.path || "")));
        };
        draw();
      },
      valid: (w) => {
        const o = w.s.options || {};
        if (!(w.s.path || "").trim()) return "Choose the file (step Format)";
        if (o.format !== "fbk" && !o.structure && !o.data && !o.code) return "Choose what goes into the backup";
        return null;
      },
      next: "▶ Back up",
    },
    runStep({
      title: "Backup",
      openLog: (w) => w.s.options?.format === "fbk",
      start: async (w) => {
        const o = w.s.options;
        if (o.format === "fbk") {
          const counts = Object.fromEntries(w.s.src.cat.tables.filter((t) => typeof t.rows === "number").map((t) => [t.name, t.rows]));
          return (await api("tools/start", { tool: "backup", source: w.s.src.cid, cfg: {
            format: "fbk", path: w.s.path, zip: !!o.fbk.zip, options: { ...o.fbk, counts: o.fbk.metadata_only ? null : counts } } })).job;
        }
        const { fbk, ...opts } = o;
        return (await api("tools/start", { tool: "backup", source: w.s.src.cid, cfg: {
          schema: w.s.src.schema || null, tables: w.s.tables?.length === w.s.src.cat.tables.length ? null : w.s.tables,
          options: { ...opts, path: w.s.path } } })).job;
      },
      done: (w, res) => { w.s.res = res; },
    }),
    { id: "result", title: "Result", noBack: true, always: true,
      sub: (w) => (w.s.res ? fmtSize(w.s.res.size) : ""),
      render: (page, w) => {
        const r = w.s.res;
        if (!r) { add(page, h("div.tool-error", "No result")); return; }
        const kinds = Object.entries(r.object_kinds || {}).map(([k, n]) => `${n} ${k}${n === 1 ? "" : "s"}`).join(", ");
        add(page,
          h("div.tool-done", h("div.tool-done-ico", "✓"), h("div",
            h("b", "The backup is ready"),
            h("div.mono.tool-donepath", r.path),
            h("div.muted", `${FMT_NAME[r.format] || r.format}${r.zip ? " (ZIP)" : ""} · ${fmtSize(r.size)} · ${fmtDur(r.seconds)}`))),
          h("div.tool-chips", chip("tables", r.tables, "info"), chip("rows", r.rows, "ok"),
            r.format === "fbk" ? chip("messages of the server", r.messages, "muted") : chip("views, procedures …", r.objects, "info")),
          r.format === "fbk" && r.mode === "stream" ? h("div.muted.tool-note", "The server could not write the file directly, so the backup came through the connection – the server sends no messages then.") : null,
          kinds ? h("div.muted.tool-note", kinds) : null,
          card("Rows per table", h("div.tool-rowlist", Object.entries(r.per_table).map(([n, c]) => h("div", h("span", n), h("span.num", fmtN(c)))))),
          logCard(w, { title: r.format === "fbk" ? "Messages of the server" : "Log", path: logPathFor(r.path, "backup.log"), fallback: r.server_messages || [] }));
      },
      // in the footer: the log keeps the height of the page
      buttons: (w) => (w.s.res ? [
        h("button.btn", { type: "button", on: { click: () => w.go(w.steps.findIndex((x) => x.id === "format"), true) } }, "Back up again…"),
        h("button.btn.primary", { type: "button", on: { click: () => w.ctx.openTool("restore", { path: w.s.res.path }) } }, "Restore from this file…"),
      ] : []),
    },
  ]);
}

/** a log file next to the given file: /dir/name.fbk.zip → /dir/name.log */
const logPathFor = (p, fallbackName) => (p ? p.replace(/(\.fbk)?\.\w+$/i, "") + ".log" : fallbackName);

// ================================================================== restore
export function restoreTool(w) {
  const loadInfo = async (w) => {
    if (!w.s.path) { w.s.info = null; return; }
    w.s.info = await api("tools/dumpinfo", { path: w.s.path });
  };
  w.setSteps([
    {
      id: "file", title: "File",
      sub: (w) => (!w.s.info ? "" : w.s.info.format === "fbk" ? "Firebird backup" : `${w.s.info.format === "zip" ? "ZIP" : "SQL"} · ${plural(w.s.info.tables.length, "table")}`),
      render: async (page, w) => {
        const box = h("div.tool-dumpinfo");
        const show = async () => {
          put(box, w.s.path ? h("div.tool-wait", "Reading the file…") : null);
          try { await loadInfo(w); } catch (e) { put(box, h("div.tool-error", e.message)); w.s.info = null; w.refresh(); return; }
          put(box, w.s.info ? infoView(w.s.info) : null);
          w.dirty("target", "options");
          w.refresh();
        };
        add(page, lead("Choose a dump made with Backup (an .sql or .zip file), or a Firebird backup (.fbk, also packed in a .zip)."),
          h("div.ex-card", h("div.export-h", "Dump file"), pathField(w, "path", { mode: "open", ext: [".sql", ".zip", ".fbk", ".gbk"], label: "File", onPick: () => show() })),
          box);
        if (w.s.path) await show();
      },
      valid: (w) => {
        const i = w.s.info;
        if (!i) return "Choose the dump file";
        if (i.foreign) return "The file is not a Datakrator dump – open it in the SQL editor to run it";
        if (!i.complete) return "The dump is not complete (the end of the file is missing)";
        return null;
      },
    },
    dbStep({ single: true, title: "Target database", labels: { src: "Target" }, hints: { src: "The database is created in this connection" },
      intro: "Choose the database to restore into – an empty one is best – or create a new SQLite / Firebird database.",
      extra: (w, picked) => h("button.tool-db.tool-newdb", { type: "button", on: { click: () => newDatabase(w, picked) } },
        h("span.tool-plus", "+"), h("span.tool-dbt", h("b", "New database…"), h("small", "SQLite file or Firebird database"))),
      valid: (w) => {
        const i = w.s.info;
        if (i?.format === "fbk" && w.s.src?.cat && w.s.src.cat.dialect !== "firebird") return "A Firebird backup (.fbk) can only be restored into a Firebird database – choose one, or create a new Firebird database";
        if (i?.format === "sql" && i.source?.dialect && w.s.src?.cat && i.source.dialect !== w.s.src.cat.dialect) {
          return `This SQL dump is for ${i.source.dialect}; the target is ${w.s.src.cat.dialect}. Use a ZIP dump to restore into another database system.`;
        }
        return null;
      },
      onChange: (w) => w.dirty("options") }),
    optionsStep({
      defaults: { structure: true, data: true, code: true, existing: "stop", on_error: "continue", batch: 1000,
        page_size: "0", deactivate_indexes: false, no_validity: false, one_at_a_time: false, metadata_only: false },
      sub: (o, w) => (w.s.info?.format === "fbk" ? "replace the database" : { stop: "stop on existing", drop: "drop & create", append: "add rows", replace: "replace rows" }[o.existing]),
      spec: (w) => {
        const i = w.s.info || { tables: [] };
        if (i.format === "fbk") {
          return [
            { title: "The database", wide: true, note: `${sideName(w, "src")} is replaced entirely by the database in the backup – everything in it now is lost. The Firebird server does it only when nobody else is connected to the database; this program's own connection is closed for the time of the restore and opened again afterwards.`, items: [] },
            { title: "Page size", items: [{ key: "page_size", type: "select", label: "Page size of the database", options: [["0", "As in the backup"], ["4096", "4 kB"], ["8192", "8 kB"], ["16384", "16 kB"], ["32768", "32 kB"]] }] },
            { title: "Options of the server (gbak)", items: [
              { key: "deactivate_indexes", type: "check", label: "Indexes inactive", hint: "Faster; activate them afterwards." },
              { key: "no_validity", type: "check", label: "Without validity checks", hint: "Data that breaks a CHECK / NOT NULL rule is restored anyway." },
              { key: "one_at_a_time", type: "check", label: "Commit after each table", hint: "Tables restored so far stay if a later one fails." },
              { key: "metadata_only", type: "check", label: "Structure only", hint: "Without the data." },
            ] },
          ];
        }
        const have = new Set((w.s.src?.cat?.tables || []).map((t) => t.name.toUpperCase()));
        const clash = i.tables.filter((t) => have.has(t.name.toUpperCase())).map((t) => t.name);
        const cross = i.source?.dialect && w.s.src?.cat && i.source.dialect !== w.s.src.cat.dialect;
        return [
          { title: "What is restored", items: [
            { key: "structure", type: "check", label: "Structure", hint: "Tables, keys, indexes, domains, sequences." },
            { key: "data", type: "check", label: "Data" },
            { key: "code", type: "check", label: "Views, procedures, functions, triggers", hint: cross ? `Not possible from ${i.source.dialect} into ${w.s.src.cat.dialect} – they are listed in the report.` : "Created in the order they need each other." },
          ] },
          { title: "Errors", items: [{ key: "on_error", type: "radio", options: [["continue", "Continue", "Every error is listed in the report."], ["stop", "Stop at the first error"]] }] },
          { title: clash.length ? `Tables that exist in the target (${clash.length})` : "Tables that exist in the target", wide: true,
            note: clash.length ? clash.slice(0, 30).join(", ") + (clash.length > 30 ? " …" : "") : "None of the tables of the dump is in the target database.",
            items: [{ key: "existing", type: "radio", options: [
              ["stop", "Stop", "Nothing is changed if a table exists."],
              ["drop", "Drop and create again", "Their data is lost – replaced by the dump."],
              ["append", "Keep them, add the rows", "Rows of the dump are inserted."],
              ["replace", "Keep them, replace the rows", "Their rows are deleted, then the rows of the dump inserted."],
            ] }] },
        ];
      },
    }),
    runStep({
      title: "Restore",
      openLog: (w) => w.s.info?.format === "fbk",
      start: async (w) => {
        if (w.s.info?.format === "fbk") {
          const ok = await new Promise((res) => modal({ title: "Replace the database", width: 500, onClose: (v) => res(v === true),
            body: h("div", h("p", `${sideName(w, "src")} is replaced by the database in ${w.s.path.split(/[\\/]/).pop()} – its current content is lost.`),
              h("p.muted", "Open results of this connection are closed; the connection is opened again after the restore. Stopping the restore halfway leaves the database unusable.")),
            buttons: [{ label: "Cancel", value: false }, { label: "Replace the database", danger: true, value: true }] }));
          if (!ok) throw new Error("Cancelled – nothing was changed");
          const o = w.s.options;
          return (await api("tools/start", { tool: "restore", source: w.s.src.cid, cfg: { format: "fbk", path: w.s.path, options: {
            page_size: Number(o.page_size) || 0, deactivate_indexes: !!o.deactivate_indexes, no_validity: !!o.no_validity,
            one_at_a_time: !!o.one_at_a_time, metadata_only: !!o.metadata_only } } })).job;
        }
        const clash = (w.s.info?.tables || []).filter((t) => (w.s.src.cat.tables || []).some((x) => x.name.toUpperCase() === t.name.toUpperCase()));
        if (clash.length && w.s.options.existing === "drop") {
          const ok = await new Promise((res) => modal({ title: "Drop existing tables", width: 480, onClose: (v) => res(v === true),
            body: h("p", `${clash.length} table(s) of ${sideName(w, "src")} are dropped and created again from the dump – their current data is lost.`),
            buttons: [{ label: "Cancel", value: false }, { label: "Drop and restore", danger: true, value: true }] }));
          if (!ok) throw new Error("Cancelled – nothing was changed");
        }
        return (await api("tools/start", { tool: "restore", source: w.s.src.cid, cfg: { path: w.s.path, schema: w.s.src.schema || null, options: w.s.options } })).job;
      },
      done: async (w, res) => {
        w.s.res = res;
        if (res?.format === "fbk") await w.ctx.reloadConns?.();     // the connection was closed and opened again
        w.ctx.refreshTree?.(w.s.src.cid);
        w.s.cat = null;
      },
    }),
    { id: "report", title: "Report", noBack: true, always: true,
      sub: (w) => (w.s.res ? (w.s.res.errors_total ? `${w.s.res.errors_total} errors` : "done") : ""),
      render: (page, w) => add(page, w.s.res?.format === "fbk" ? fbkReport(w, w.s.res) : restoreReport(w, w.s.res)),
      buttons: (w) => [h("button.btn", { type: "button", on: { click: () => w.go(2, true) } }, "Restore again…")],
    },
  ]);
}

function infoView(i) {
  if (i.format === "fbk") {
    return h("div.tool-review",
      h("div.tool-sumrow",
        h("div.tool-sum", formatIcon("fbk", 36)),
        h("div.tool-sum", h("b", "Firebird backup"), h("small", i.zip ? `${i.inner} in a ZIP` : "made by gbak / the Firebird server")),
        h("div.tool-sum", h("b", fmtSize(i.fbk_size)), h("small", i.zip ? `${fmtSize(i.size)} packed` : "size"))),
      h("div.muted.tool-note", "The Firebird server restores it, with its own messages. Next: the Firebird database it replaces – or a new one."));
  }
  if (i.foreign) return h("div.tool-error", "This file is not a Datakrator dump. You can open it in the SQL editor and run it.");
  const rows = i.tables.reduce((a, t) => a + (t.rows || 0), 0);
  const kinds = {};
  for (const o of i.objects) kinds[o.type] = (kinds[o.type] || 0) + 1;
  return h("div.tool-review",
    i.complete ? null : h("div.tool-error", "The end of the file is missing – the backup was interrupted. It can not be restored."),
    h("div.tool-sumrow",
      h("div.tool-sum", formatIcon(i.format, 36)),
      h("div.tool-sum", h("b", i.source.name || "Database"), h("small", `${i.source.dialect || ""} ${i.source.server ? "· " + i.source.server : ""}`)),
      h("div.tool-sum", h("b", i.created ? new Date(i.created).toLocaleString() : "–"), h("small", "created")),
      h("div.tool-sum", h("b", plural(i.tables.length, "table")), h("small", `${fmtN(rows)} rows`)),
      h("div.tool-sum", h("b", plural(i.objects.length, "object")), h("small", Object.entries(kinds).map(([k, n]) => `${i.type_labels?.[k] || k}: ${n}`).join(" · ") || "–")),
      h("div.tool-sum", h("b", fmtSize(i.size)), h("small", i.format === "zip" ? "ZIP – also for another database system" : "SQL script"))),
    card("Tables", h("div.tool-rowlist", i.tables.map((t) => h("div", h("span", t.name), h("span.num", fmtN(t.rows)))))));
}

function restoreReport(w, r) {
  if (!r) return h("div.tool-error", "No report");
  const rows = r.tables.reduce((a, t) => a + (t.rows || 0), 0);
  const box = h("div.tool-report",
    h("div.tool-done", h(`div.tool-done-ico${r.errors_total ? ".warn" : ""}`, r.errors_total ? "!" : "✓"), h("div",
      h("b", r.errors_total ? `Restored with ${r.errors_total} error${r.errors_total === 1 ? "" : "s"}` : "The database is restored"),
      h("div.muted", `${sideName(w, "src")} · ${fmtDur(r.seconds)}${r.same_system ? "" : " · from another database system"}`))),
    h("div.tool-chips", chip("tables", r.tables.length, "info"), chip("rows", rows, "ok"), chip("errors", r.errors_total, r.errors_total ? "err" : "muted"),
      r.skipped.length ? chip("not created (other system)", r.skipped.length, "warn") : null,
      r.code ? chip("views, procedures …", r.code.total - r.code.failed, "info") : null),
    card("Tables", h("div.tool-rtable", r.tables.map((t) => h(`div.tool-rrow2.${t.expected !== null && t.expected !== undefined && t.rows !== t.expected ? "warn" : "ok"}`,
      stateIcon(t.expected !== null && t.expected !== undefined && t.rows !== t.expected ? "warn" : "ok"), h("b", t.name),
      h("span.num", fmtN(t.rows)), h("span.muted", t.expected !== null && t.expected !== undefined && t.rows !== t.expected ? `of ${fmtN(t.expected)}` : ""))))),
    r.errors.length ? card(`Errors${r.errors.length < r.errors_total ? ` (first ${r.errors.length})` : ""}`,
      ...r.errors.map((e) => h("details.tool-errrows", h("summary", h("b", e.what), " – ", e.error), e.sql ? h("pre.tool-sql", e.sql) : null))) : null,
    r.skipped.length ? card("Not created – written for another database system", h("div.muted.tool-note", r.skipped.join(", "))) : null,
    h("div.tool-actions", h("button.btn", { type: "button", on: { click: () => saveText(`restore-${new Date().toISOString().slice(0, 10)}.html`, htmlReport(
      `Restore of ${r.path} into ${sideName(w, "src")}`, [
        ["Tables", r.tables.map((t) => [t.name, t.rows, t.expected ?? ""]), ["Table", "Rows", "In the dump"]],
        ["Errors", r.errors.map((e) => [e.what, e.error, e.sql]), ["What", "Error", "Statement"]],
        ["Not created", r.skipped.map((x) => [x]), ["Object"]],
      ]), "text/html;charset=utf-8") } }, "Save the report (HTML)")));
  return box;
}

function fbkReport(w, r) {
  return h("div.tool-report",
    h("div.tool-done", h("div.tool-done-ico", "✓"), h("div",
      h("b", "The database is restored"),
      h("div.mono.tool-donepath", r.database),
      h("div.muted", `${sideName(w, "src")} · Firebird backup · ${fmtDur(r.seconds)}${r.reconnected ? " · connected again" : ""}`))),
    h("div.tool-chips", chip("tables", r.objects?.tables ?? r.tables.length, "info"), chip("rows", r.rows, "ok"),
      ...["views", "procedures", "triggers", "generators", "domains", "indexes"].filter((k) => r.objects?.[k]).map((k) => chip(k, r.objects[k], "info")),
      chip("messages of the server", r.messages, "muted")),
    r.objects ? h("div.muted.tool-note", "Counted in the restored database after the restore.") : null,
    r.mode === "stream" ? h("div.muted.tool-note", "The server could not read the file directly, so the backup was sent through the connection – the server sends no messages then.") : null,
    r.tables.length ? card("Rows per table", h("div.tool-rowlist", r.tables.map((t) => h("div", h("span", t.name), h("span.num", fmtN(t.rows)))))) : null,
    logCard(w, { title: "Messages of the server", path: logPathFor(w.s.path, "restore.log").replace(/\.log$/, "-restore.log"), fallback: r.server_messages || [] }));
}

/** a new SQLite / Firebird database for the restore (also saved as a connection) */
function newDatabase(w, picked) {
  const fbOnly = w.s.info?.format === "fbk";        // a Firebird backup goes only into a Firebird database
  let kind = fbOnly ? "firebird" : "sqlite";
  const name = h("input.input", { placeholder: "Name of the connection" });
  const path = h("input.input.mono", { placeholder: "/path/to/new.db", spellcheck: false });
  const host = h("input.input", { value: "localhost" });
  const user = h("input.input", { value: "SYSDBA" });
  const pw = h("input.input", { type: "password", autocomplete: "new-password" });
  const fbBox = h("div.tool-fbnew", h("label.field.tool-field", h("span", "Server (empty = local file / embedded)"), host),
    h("div.export-row2", h("label.field.tool-field", h("span", "User"), user), h("label.field.tool-field", h("span", "Password"), pw)));
  const kinds = h("div.tool-radios.tool-hradios", [["sqlite", "SQLite file"], ["firebird", "Firebird database"]].map(([k, l]) =>
    h(`label.tool-radio${k === kind ? ".on" : ""}`, h("input", { type: "radio", name: "nk", checked: k === kind, on: { change: () => {
      kind = k;
      kinds.querySelectorAll(".tool-radio").forEach((x) => x.classList.toggle("on", x.querySelector("input").checked));
      fbBox.hidden = kind !== "firebird";
      path.placeholder = kind === "sqlite" ? "/path/to/new.db" : "/var/lib/firebird/data/new.fdb";
    } } }), h("span", h("b", l)))));
  fbBox.hidden = kind !== "firebird";
  if (fbOnly) { kinds.style.display = "none"; path.placeholder = "/var/lib/firebird/data/new.fdb"; }
  const browse = h("button.btn", { type: "button", on: { click: async () => {
    const p = await fileDialog({ mode: "save", title: "New database file", ext: kind === "sqlite" ? [".db", ".sqlite", ".sqlite3"] : [".fdb", ".gdb"], name: kind === "sqlite" ? "new.db" : "new.fdb", path: path.value.trim(), recent: false });
    const v = p && typeof p === "object" ? p.path : p;
    if (v && v !== "upload") path.value = v;
  } } }, "Browse…");
  modal({
    title: "New database", width: 560,
    body: h("div.tool-newdb-form", kinds, h("label.field.tool-field", h("span", "Database file"), h("div.tool-pathrow", path, browse)), fbBox,
      h("label.field.tool-field", h("span", "Connection name"), name)),
    buttons: [{ label: "Cancel" }, { label: "Create", primary: true, click: async () => {
      if (!path.value.trim()) { toast("Enter the path of the file", "error"); return false; }
      try {
        const params = kind === "sqlite" ? { database: path.value.trim() }
          : { host: host.value.trim(), database: path.value.trim(), user: user.value.trim(), password: pw.value, charset: "UTF8" };
        const info = await api("tools/createdb", { driver: kind, params, name: name.value.trim() || path.value.trim().split(/[\\/]/).pop() });
        toast(`Database created: ${info.name}`, "info");
        await picked(info.id);
      } catch (e) { toast(e.message, "error", 8000); return false; }
      return true;
    } }],
  });
}
