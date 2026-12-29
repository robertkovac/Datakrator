// Help ▸ About Datakrator (the version, where the data and the log are, what the databases need and what is missing,
// with the links to install it) and Help ▸ Check for updates (the newest release on GitHub, the installer in one click).
import { h, modal, toast, api, storage, dbIcon, TRADEMARK_NOTICE } from "./util.js";
import { getSettings } from "./settings.js";

const KIND = { installed: "installed", portable: "portable (the data next to the program)", source: "from the source code" };
const SHELL = { pywebview: "a window of its own", appmode: "a window of Edge / Chrome (app mode)", browser: "in the browser" };

const link = (href, text) => h("a", { href, target: "_blank", rel: "noopener noreferrer" }, text);

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied – paste it into the message", "ok", 2500); }
  catch (e) { toast("It can not be copied here: " + e.message, "error"); }
}

export async function showAbout(drivers = []) {
  const host = h("div.about-host", h("p.muted", "Looking at the program and the drivers…"));
  modal({
    title: "About Datakrator", width: 640, cls: "about-dlg", body: h("div",
      h("div.about-brand", h("img.about-wordmark", { alt: "Datakrator – Rule your data",
        src: `/static/brand/wordmark-${document.documentElement.dataset.theme === "dark" ? "dark" : "light"}.svg` })),
      h("p.about-author", "Author: ", h("b", "Robert Kovač"), h("span.muted", " · © 2026 Robert Kovač")),
      host,
      h("div.about-types", drivers.map((d) => h("span.about-type", { title: d.name }, dbIcon(d.key, 26)))),
      h("h4", "Trademarks"),
      h("p.about-tm", TRADEMARK_NOTICE)),
    buttons: [
      { label: "Copy the report", click: async () => { if (host._text) await copyText(host._text); return false; } },
      { label: "Check for updates…", click: () => { checkUpdates({ manual: true }); } },
      { label: "Close", primary: true },
    ],
  });
  let r;
  try { r = await api("app/about"); } catch (e) { host.replaceChildren(h("p.error", e.message)); return; }
  host._text = r.text;
  const row = (k, v, cls = "") => h("tr", h("th", k), h(`td${cls}`, v));
  const comps = (group) => r.components.filter((c) => c.group === group).map((c) =>
    h(`tr.about-comp.${c.status}`, { "data-name": c.name },
      h("td.about-st", c.status === "ok" ? "✓" : "✗"),
      h("td", c.name),
      h("td.muted", c.detail || "", c.link ? [" ", link(c.link, "Download…")] : null)));
  const missing = r.components.filter((c) => c.status !== "ok").length;
  host.replaceChildren(
    h("table.about-info", h("tbody",
      row("Version", h("b", r.version)),
      row("Program", `${KIND[r.kind] || r.kind}, ${SHELL[r.shell] || r.shell}`),
      row("System", `${r.os}, Python ${r.python}`),
      row("Data", h("code.about-path", r.paths.data)),
      row("Log", h("code.about-path", r.paths.log)),
      row("Program folder", h("code.about-path", r.paths.program)))),
    h("h4", "Drivers and components", missing ? h("small.muted", ` – ${missing} not installed (needed only for those databases)`) : null),
    h("table.about-comps", h("tbody",
      h("tr.about-grp", h("td", { colspan: 3 }, "Python modules (in the program)")), comps("Python"),
      h("tr.about-grp", h("td", { colspan: 3 }, "This computer")), comps("System"))),
    ...(r.odbc?.length ? [h("p.muted.about-odbc", "ODBC drivers: " + r.odbc.join(", "))] : []));
}

// ------------------------------------------------------------------ updates
const LAST_KEY = "updateLastCheck";

export async function checkUpdates({ manual = false } = {}) {
  const s = getSettings();
  let info;
  try { info = await api("app/check_update", { repo: s.updateRepo || "" }); }
  catch (e) { if (manual) modal({ title: "Check for updates", width: 480, body: h("p.confirm-text", e.message), buttons: [{ label: "Close", primary: true }] }); return null; }
  storage(LAST_KEY, Date.now());
  if (!info.newer) {
    if (manual) toast(`This is the newest version (${info.current})`, "ok", 4000);
    return info;
  }
  if (!manual && storage("updateSkip") === info.latest) return info;     // (the user said: not this one)
  showUpdate(info, manual);
  return info;
}

function showUpdate(info, manual) {
  const status = h("p.update-status.muted");
  const what = info.can_install ? "Download and install" : info.asset ? "Download" : null;
  const buttons = [];
  if (!manual) buttons.push({ label: "Skip this version", click: () => { storage("updateSkip", info.latest); } });
  if (info.page) buttons.push({ label: "Release page", click: () => { window.open(info.page, "_blank", "noopener"); return false; } });
  buttons.push({ label: "Later" });
  if (what) buttons.push({ label: what, primary: true, click: async (close) => { await install(info, status, close); return false; } });
  modal({
    title: "A new version", width: 560, cls: "update-dlg", body: h("div",
      h("p", "Datakrator ", h("b", info.latest), ` is out – you have ${info.current}.`),
      info.notes ? h("pre.update-notes", info.notes) : null,
      info.asset ? h("p.muted", `${info.asset.name} (${(info.asset.size / 1048576).toFixed(1)} MB)`,
        !info.can_install ? "" : info.kind === "appimage"
          ? " – the new AppImage takes the place of this one (the same file name) and starts; your data stay."
          : " – the program closes, the installer replaces it and starts it again; your data stay.") :
        h("p.muted", "The release has no file for this program – open its page."),
      status),
    buttons,
  });
}

async function install(info, status, close) {
  status.textContent = "Downloading…";
  status.classList.remove("error");
  let r;
  try { r = await api("app/update_install", { repo: getSettings().updateRepo || "" }, { timeout: 600000 }); }
  catch (e) { status.textContent = e.message; status.classList.add("error"); return; }
  if (r.started) {
    status.textContent = r.restart ? "The new version starts – this one closes now." : "The installer runs – the program closes now.";
    setTimeout(() => { try { window.close(); } catch (_) { /* */ } }, 1200);
    return;
  }
  close();
  toast(`Saved: ${r.path}`, "ok", 10000, [{ label: "Open the folder", click: () => api("os/open", { path: r.path }) }]);
}

// once a day at the start, quietly (a notice only when there is a new version)
export function autoCheckUpdates() {
  const s = getSettings();
  if (!s.checkUpdates) return;
  const last = Number(storage(LAST_KEY)) || 0;
  if (Date.now() - last < 20 * 3600 * 1000) return;
  setTimeout(() => checkUpdates({ manual: false }), 4000);
}
