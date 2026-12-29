// Open / save SQL files with their real paths on this computer (the server reads and writes them) and the list of
// recently used files.
import { h, api, modal, toast, confirmDlg, iconEl } from "./util.js";

const fmtSize = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} kB` : `${(n / 1048576).toFixed(1)} MB`);
const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" }) : "");

export async function recentFiles() {
  try { return (await api("files/recent", {})).files || []; } catch { return []; }
}

/**
 * mode "open": resolves the chosen path, "upload" (pick a file in the browser instead) or null;
 * mode "save": resolves the path to write (existing file confirmed) or null.
 * mode "folder": resolves the chosen folder or null.
 * opts: {mode, title, name (save: suggested file name), path (start folder or file),
 *        ext (list of file extensions to show, default SQL files), recent (false = no list of recent SQL files)}
 */
let nativeOff = false;      // the system dialog could not be shown once: the built-in one from then on

/** extensions [".sql", ".zip"] → Qt filter "Files (*.sql *.zip);;All files (*)" */
function qtFilter(ext) {
  const list = ext && ext.length ? ext : null;
  return list ? `Files (${list.map((e) => "*" + e).join(" ")});;All files (*)` : "All files (*)";
}

/**
 * The file dialog: the dialog of the operating system (shown by the server, which runs on this computer), else – no
 * desktop, no toolkit, the browser on another computer, opts.native === false – the built-in one.
 * Resolves like the built-in dialog (see below).
 */
export async function fileDialog(opts) {
  if (opts.native !== false && !nativeOff) {
    const save = opts.mode === "save";
    const ext = opts.ext || [".sql", ".txt", ".ddl"];
    let start = opts.path || "";
    // save: the folder of the current path with the suggested name, or the current file when the path names one
    if (save && opts.name && !/\.\w{1,12}$/.test(start.split(/[\\/]/).pop())) start = start ? (/[\\/]$/.test(start) ? start : start + "/") + opts.name : opts.name;
    const r = await api("files/native", { mode: opts.mode || "open", title: opts.title || (save ? "Save SQL file" : opts.mode === "folder" ? "Choose a folder" : "Open SQL file"),
      filter: qtFilter(opts.ext && !opts.ext.length ? null : ext), path: start }).catch(() => ({ unsupported: true }));
    if (!r.unsupported) {
      if (!r.path) return null;
      if (!save) return r.path;
      let path = r.path;
      // the system dialog asks before replacing a file; without an extension the first one of the list is added
      if (ext.length && !/\.[\w]{1,12}$/.test(path.split(/[\\/]/).pop())) path += ext[0];
      return { path, overwrite: true };
    }
    nativeOff = true;
  }
  return builtinDialog(opts);
}

function builtinDialog(opts) {
  const save = opts.mode === "save";
  const folder = opts.mode === "folder";
  const sqlFiles = !opts.ext;
  const showRecent = opts.recent !== false && sqlFiles && !folder;
  const recentDirs = folder ? (opts.recentFolders || []).filter(Boolean) : [];      // (choosing a folder: the last ones used)
  return new Promise((resolve) => {
    let cur = null, result = null, selFile = null, seq = 0, typing = false;
    const pathInp = h("input.input.sm.mono.fd-path", { spellcheck: false, autocomplete: "off", title: "Folder – type a path and press Enter" });
    const list = h("div.fd-list", h("div.muted.pad-s", "loading…"));
    const nameInp = h("input.input.sm.mono.fd-name", { value: opts.name || "", autofocus: save, spellcheck: false, autocomplete: "off", placeholder: "file name.sql" });
    const recentBox = h("div.fd-recent", h("div.muted.pad-s", "loading…"));
    const allChk = h("input", { type: "checkbox", checked: !!(opts.ext && !opts.ext.length) });   // no filter: all files
    const sep = () => cur?.sep || "/";
    const join = (dir, name) => (dir.endsWith(sep()) ? dir + name : dir + sep() + name);

    const load = async (path) => {
      const my = ++seq;
      typing = false;
      try {
        const r = await api("files/list", { path, all: allChk.checked, ext: opts.ext || null });
        if (my !== seq) return;          // a newer folder was asked for meanwhile
        cur = r;
        if (!typing) pathInp.value = r.path;    // do not overwrite a path being typed
        selFile = null;
        list.innerHTML = "";
        if (r.parent) list.append(h("div.fd-row.dir", { on: { dblclick: () => load(r.parent), click: () => load(r.parent) } }, iconEl("folder"), h("span.fd-n", ".."), h("span"), h("span")));
        for (const d of r.dirs) {
          list.append(h("div.fd-row.dir", { title: d, on: { click: () => load(join(r.path, d)) } }, iconEl("folder"), h("span.fd-n", d), h("span"), h("span")));
        }
        for (const f of r.files) {
          const row = h(`div.fd-row.file${folder ? ".dim" : ""}`, { title: f.name, "data-name": f.name }, iconEl(sqlFiles ? "sql" : "conn"), h("span.fd-n", f.name), h("span.fd-s", fmtSize(f.size)), h("span.fd-t", fmtTime(f.mtime)));
          if (folder) { list.append(row); continue; }
          row.addEventListener("click", () => {
            list.querySelectorAll(".fd-row.sel").forEach((x) => x.classList.remove("sel"));
            row.classList.add("sel");
            selFile = f.name;
            nameInp.value = f.name;
          });
          row.addEventListener("dblclick", () => { selFile = f.name; nameInp.value = f.name; done(); });
          list.append(row);
        }
        if (!r.dirs.length && !r.files.length) list.append(h("div.muted.pad-s", sqlFiles ? "no folders or SQL files here" : "no folders or matching files here"));
      } catch (e) { if (my === seq) toast(e.message, "error"); }
    };
    const drawRecent = async () => {
      const files = await recentFiles();
      recentBox.innerHTML = "";
      if (!files.length) { recentBox.append(h("div.muted.pad-s.small", "no recently used files yet")); return; }
      for (const f of files) {
        const row = h(`div.fd-rec${f.exists ? "" : ".missing"}`, { title: f.exists ? f.path : `${f.path} – the file does not exist any more` },
          h("div.fd-rn", f.name), h("div.fd-rd", f.dir),
          h("button.ibtn.fd-x", { title: "Remove from the list", on: { click: async (e) => { e.stopPropagation(); await api("files/forget", { path: f.path }); drawRecent(); } } }, "×"));
        row.addEventListener("click", () => {
          if (save) { load(f.dir); nameInp.value = f.name; return; }
          if (!f.exists) { toast("The file does not exist any more", "error"); return; }
          result = f.path; dlg.close();
        });
        recentBox.append(row);
      }
    };
    const done = async () => {
      if (!cur) return;
      if (folder) { result = cur.path; dlg.close(); return; }
      let name = nameInp.value.trim() || selFile;
      if (!name) { toast(save ? "Type a file name" : "Choose a file", "info"); return; }
      if (save && sqlFiles && !/\.(sql|txt|ddl)$/i.test(name)) name += ".sql";
      const path = /^([a-z]:)?[\\/]/i.test(name) ? name : join(cur.path, name);
      if (save && cur.files.some((f) => f.name.toLowerCase() === name.toLowerCase())) {
        if (!(await confirmDlg("Replace file", `${name} already exists. Replace it?`, "Replace", true))) return;
        result = { path, overwrite: true };
      } else result = save ? { path, overwrite: false } : path;
      dlg.close();
    };
    pathInp.addEventListener("input", () => { typing = true; });
    pathInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); load(pathInp.value); } });
    nameInp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); done(); } });
    allChk.addEventListener("change", () => load(cur?.path));
    const dlg = modal({
      title: opts.title || (save ? "Save SQL file" : folder ? "Choose a folder" : "Open SQL file"), width: showRecent || recentDirs.length ? 860 : 680, cls: "file-dlg",
      body: h("div.fd" + (showRecent || recentDirs.length ? "" : ".no-side"),
        showRecent ? h("div.fd-side", h("div.fd-h", "Recent files"), recentBox) : null,
        recentDirs.length ? h("div.fd-side", h("div.fd-h", "Recent folders"), h("div.fd-recent",
          ...recentDirs.map((d) => h("div.fd-rec.fd-recdir", { title: d, on: { click: () => load(d), dblclick: () => { result = d; dlg.close(); } } },
            h("div.fd-rn", "📁 " + (d.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || d)), h("div.fd-rd", d))))) : null,
        h("div.fd-main",
          h("div.fd-bar",
            h("button.btn.xs", { title: "Up one folder", on: { click: () => cur?.parent && load(cur.parent) } }, "↑"),
            h("button.btn.xs", { title: "Home folder", on: { click: () => load(cur?.home || "~") } }, "⌂"),
            pathInp),
          h("div.fd-cols", h("span", "Name"), h("span", "Size"), h("span", "Modified")),
          list,
          folder ? h("div.fd-foot", h("span.small", "The folder shown above is chosen."))
            : h("div.fd-foot", h("span.small", save ? "File name" : "File"), nameInp,
              h("label.small.fd-all", allChk, " all files")))),
      onClose: () => resolve(result),
      buttons: [
        !save && sqlFiles && !folder ? { label: "Upload from this computer…", cls: "left", click: () => { result = "upload"; } } : null,
        { label: "Cancel" },
        { label: save ? "Save" : folder ? "Choose this folder" : "Open", primary: true, keep: true, click: () => { done(); return false; } },
      ].filter(Boolean),
    });
    if (showRecent) drawRecent();
    load(opts.path || "");
  });
}
