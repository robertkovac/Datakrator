// Import from a file: the sheets of a workbook (.xlsx, .xlsm, .ods, .xls) or a CSV / TSV file into tables of a
// database. The file is opened as a temporary connection of the server (not saved, not in the navigator); the rest
// are the steps of the data pump – tables (sheets) with target names and the mapping of their columns, options
// (add / replace / update or insert / only new rows), order & checks with the types of new tables, run and report.
// Steps: File · Target · Sheets · Options · Order & checks · Import · Report
import { h, api } from "./util.js";
import { fileDialog } from "./filedlg.js";
import { dbStep, lead, put, card, badge, fmtN, plural, catalog } from "./wizard.js";
import { pumpSteps } from "./tool_pump.js";

const EXT = [".xlsx", ".xlsm", ".ods", ".xls", ".csv", ".tsv", ".txt", ".tab"];
const isCsv = (p) => /\.(csv|tsv|txt|tab)$/i.test(p || "");

function fileStep() {
  return {
    id: "file", title: "File",
    sub: (w) => (w.s.src?.name ? `${w.s.src.name}${w.s.src.cat ? ` · ${plural(w.s.src.cat.tables.length, "table")}` : ""}` : ""),
    render: (page, w) => {
      const st = (w.s.file ||= { path: w.recall("file")?.path || "", header: "auto", delimiter: "auto", encoding: "auto" });
      const path = h("input.input.mono.imp-path", { value: st.path, placeholder: "/path/to/workbook.xlsx or data.csv", spellcheck: false,
        on: { change: () => { st.path = path.value.trim(); opened(null); draw(); } } });
      const browse = h("button.btn", { type: "button", on: { click: async () => {
        const p = await fileDialog({ mode: "open", title: "Workbook or CSV file to import", ext: EXT, recent: false });
        const v = p && typeof p === "object" ? p.path : p;
        if (v && v !== "upload") { st.path = v; path.value = v; opened(null); draw(); open(); }
      } } }, "Browse…");
      const sel = (key, label, options, help) => {
        const s = h("select.input", options.map(([v, l]) => h("option", { value: v, selected: st[key] === v }, l)));
        s.addEventListener("change", () => { st[key] = s.value; opened(null); draw(); });
        return h("label.field.tool-field", h("span", label), s, help ? h("span.cd-help", help) : null);
      };
      const preview = h("div.imp-preview");
      const opened = (src) => { w.s.src = src; w.s.tables = null; w.s.map = {}; w.s.plan = null; w.dirty(...w.steps.slice(1).map((x) => x.id)); };
      const open = async () => {
        if (!st.path) return;
        try {
          const r = await w.withBusy("Reading the file…", () => api("tools/import_source", { path: st.path, header: st.header, delimiter: st.delimiter, encoding: st.encoding }));
          const src = { cid: r.id, name: r.name, schema: null };
          src.cat = await catalog(w, r.id, null);
          src.info = r;
          opened(src);
          w.remember("file", { path: st.path });
          draw();
          w.refresh();
        } catch (e) { put(preview, h("div.tool-error", e.message)); }
      };
      const draw = () => {
        const csv = isCsv(st.path);
        const src = w.s.src;
        put(page,
          lead("Choose the file. Every sheet of a workbook (or every table of the workbook – Insert ▸ Table) and a CSV file become a table that can be imported; the names of the columns are found in the first row of names (a title above the data is skipped), the types from the values."),
          h("div.imp-file", h("label.field.tool-field", h("span", "File (.xlsx, .xlsm, .ods, .xls, .csv, .tsv)"), h("div.imp-row", path, browse))),
          h("div.imp-opts",
            csv ? [
              sel("delimiter", "Delimiter", [["auto", "auto"], [",", ","], [";", ";"], ["tab", "tab"], ["|", "|"]]),
              sel("encoding", "Encoding", [["auto", "auto (UTF-8, else Windows-1250)"], ["utf-8", "UTF-8"], ["cp1250", "Windows-1250"], ["latin-1", "Latin-1"]]),
              sel("header", "First row", [["auto", "auto"], ["names of the columns", "names of the columns"], ["data", "data"]]),
            ] : sel("header", "Names of the columns", [["auto", "auto"], ["first row", "first row"], ["none", "none (A, B, C …)"]],
              "auto: the tables of the workbook as they are, on other sheets the first row of names")),
          h("div.tool-actions", h("button.btn.primary", { type: "button", disabled: !st.path, on: { click: open } }, src ? "Read again" : "Read the file")),
          preview);
        if (src?.cat) {
          put(preview, card(`${src.name}: ${plural(src.cat.tables.length, "table")}`,
            src.info?.errors?.length ? src.info.errors.map((e) => h("div.tool-line.warn", "! " + e)) : null,
            h("div.imp-tables", src.cat.tables.map((t) => h("div.imp-t", h("b", t.name), h("small.muted", ` ${plural(t.columns.length, "column")}`),
              h("small.muted", src.info?.tables?.[t.name]?.source ? ` · ${src.info.tables[t.name].source}` : ""),
              src.info?.tables?.[t.name]?.rows !== undefined ? badge(`${fmtN(src.info.tables[t.name].rows)} rows`, "info") : null,
              h("div.imp-cols", t.columns.map((c) => h("span.imp-col", c.name, h("small.muted", ` ${c.type}`)))))))));
        }
      };
      draw();
      if (st.path && !w.s.src) open();
    },
    valid: (w) => {
      if (!w.s.file?.path) return "Choose the file";
      if (!w.s.src?.cat) return "Read the file first";
      if (!w.s.src.cat.tables.length) return "The file has no table with data";
      return null;
    },
  };
}

export function importTool(w) {
  w.setSteps(pumpSteps(w, {
    first: [fileStep(), dbStep({
      side: "dst", title: "Target", labels: { dst: "Target" }, hints: { dst: "The tables are created in / written to this database" },
      intro: "Choose the database to import into. Connections that are not open are connected when you choose them.",
      onChange: (w) => { w.s.plan = null; w.s.map = {}; },
    })],
    tableTitle: "Sheets",
    tableIntro: "Choose the sheets / tables to import. A table with the same name in the target database is filled, otherwise it is created (the name can be changed). Open one to map its columns to the columns of an existing table, choose the columns of a new one, or filter the rows (an SQL condition, e.g. Cena > 0).",
    runTitle: "Import", reportTitle: "Import", nextReview: "▶ Start the import", again: "Import again…",
  }));
}
