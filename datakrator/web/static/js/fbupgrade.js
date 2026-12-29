// Firebird: which Firebird made a database file (its ODS) – the hint under "Database path" in the connection dialog –
// and Tools ▸ Upgrade a Firebird database file: a backup with the Firebird that opens the old file, a restore with the
// newest one (gbak -b / gbak -c, without a server); the old file stays as it is.
import { h, modal, toast, api } from "./util.js";
import { fileDialog } from "./filedlg.js";

// ------------------------------------------------------------------ the hint in the connection dialog
export function attachOdsHint(inputs) {
  const db = inputs.database?.inp;
  if (!db) return;
  const field = db.closest(".cd-field") || db.parentElement;
  const hint = h("div.cd-ods", { hidden: true });
  field.append(hint);
  let timer = 0, seq = 0;
  const update = async () => {
    const my = ++seq;
    const path = db.value.trim();
    if (!path) { hint.hidden = true; return; }
    let r;
    try {
      r = await api("firebird/ods", { path, host: inputs.host?.inp.value || "", embedded: !!inputs.embedded?.inp.checked });
    } catch (_) { return; }
    if (my !== seq) return;
    if (!r.ods) { hint.hidden = true; return; }
    const parts = [h("b", r.label)];
    let cls = "info";
    if (r.remote) {
      parts.push(` – through the server: it must be ${r.opened_by || r.made_by || "a matching Firebird"}.`);
    } else if (r.engine) {
      cls = r.opens ? "ok" : "warn";
      parts.push(r.opens ? ` – ${r.engine} opens it without a server.` : ` – ${r.engine} can not open it without a server` +
        (r.opened_by ? ` (it needs ${r.opened_by}).` : "."));
    } else if (r.opened_by) {
      parts.push(` – opened by ${r.opened_by}.`);
    }
    if (r.upgrade) {
      parts.push(" ", h("button.btn.xs.cd-ods-up", { type: "button", title: `A copy as ${r.upgrade.label} – the file stays as it is`,
        on: { click: (e) => { e.preventDefault(); upgradeDialog(path, (dst) => { db.value = dst; db.dispatchEvent(new Event("input", { bubbles: true })); }); } } },
      `Upgrade to ${r.upgrade.label}…`));
    }
    hint.className = `cd-ods ${cls}`;
    hint.replaceChildren(...parts);
    hint.hidden = false;
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(update, 350); };
  db.addEventListener("input", later);
  db.addEventListener("change", later);
  inputs.host?.inp.addEventListener("input", later);
  inputs.embedded?.inp.addEventListener("change", later);
  later();
}

// ------------------------------------------------------------------ Tools ▸ Upgrade a Firebird database file
export function upgradeDialog(src0 = "", onDone = null) {
  const src = h("input.input.fbu-src", { value: src0, placeholder: "the old database file, e.g. C:\\data\\company.fdb", spellcheck: false });
  const dst = h("input.input.fbu-dst", { placeholder: "the new file (made by the upgrade)", spellcheck: false });
  const user = h("input.input.fbu-user", { value: "SYSDBA", style: "width: 160px" });
  const pass = h("input.input.fbu-pass", { type: "password", placeholder: "(usually not needed without a server)", style: "width: 240px", autocomplete: "new-password" });
  const planEl = h("div.fbu-plan.muted", "Choose the file.");
  const bar = h("div.fbu-bar", h("div.fbu-fill"));
  const phase = h("div.fbu-phase.muted");
  const log = h("pre.fbu-log", { hidden: true });
  let dstTouched = false, planOk = false, job = null, timer = 0;
  dst.addEventListener("input", () => { dstTouched = true; });

  const browse = (inp, mode) => h("button.btn", { type: "button", on: { click: async () => {
    const r = await api("files/native", { mode, title: mode === "save" ? "The new file" : "The old database file",
      filter: "Firebird databases (*.fdb *.gdb *.ib);;All files (*)", path: inp.value.trim() }).catch(() => ({ unsupported: true }));
    let f = r.unsupported ? await fileDialog({ mode, title: "Firebird database", path: inp.value.trim(), recent: false, ext: ["fdb", "gdb", "ib"], native: false }) : r.path;
    if (typeof f === "string" && f && f !== "upload") { inp.value = f; inp.dispatchEvent(new Event("input", { bubbles: true })); if (inp === src) refresh(); }
  } } }, "Browse…");

  async function refresh() {
    clearTimeout(t0);
    if (job) return;                       // (while it runs – and its result is not replaced by a late plan)
    const path = src.value.trim();
    planOk = false;
    if (!path) { planEl.textContent = "Choose the file."; planEl.className = "fbu-plan muted"; return; }
    const r = await api("firebird/upgrade_plan", { src: path }).catch((e) => ({ error: e.message }));
    if (r.error) { planEl.className = "fbu-plan warn"; planEl.textContent = r.error; return; }
    planOk = true;
    if (!dstTouched || !dst.value.trim()) dst.value = r.dst;
    planEl.className = "fbu-plan ok";
    planEl.replaceChildren(
      h("div", h("b", r.made_by), "  →  ", h("b", r.target_label)),
      h("div.muted", `Backup: ${r.backup.name} (${r.backup.version}) · restore: ${r.restore.name} (${r.restore.version})`),
      h("div.muted", "The old file stays as it is; the new one is a new file. Nobody may use the old file meanwhile (no server on it)."));
  }
  let t0 = 0;
  src.addEventListener("change", refresh);
  src.addEventListener("input", () => { clearTimeout(t0); t0 = setTimeout(refresh, 400); });

  async function poll(close, startBtn) {
    let since = 0;
    const tick = async () => {
      let s;
      try { s = await api("tools/status", { job, since, result: true }, { raw: true }); }      // (raw: a failed run has "error")
      catch (e) { phase.textContent = e.message; timer = setTimeout(tick, 1500); return; }
      since = s.log_count;
      for (const [, level, text] of s.log) log.append(h(`span.l-${level}`, text + "\n"));
      log.scrollTop = log.scrollHeight;
      const items = s.items || [];
      const done = items.filter((i) => i.state === "ok").length;
      bar.firstChild.style.width = `${s.done ? 100 : Math.max(8, done * 50 + (items.some((i) => i.state === "run") ? 20 : 0))}%`;
      phase.textContent = s.done ? "" : s.phase || "…";
      if (!s.done) { timer = setTimeout(tick, 500); return; }
      startBtn.textContent = "Upgrade";
      startBtn.disabled = false;
      job = null;
      if (s.error) {
        bar.classList.add("err");
        planEl.className = "fbu-plan warn";
        planEl.textContent = s.error;
        return;
      }
      const r = s.result;
      bar.classList.add("ok");
      planEl.className = "fbu-plan ok";
      planEl.replaceChildren(h("div", "Done: ", h("b", r.dst)), h("div.muted", `${r.from} → ${r.label}, ${(r.size / 1048576).toFixed(1)} MB, ${r.seconds} s`));
      toast(`Upgraded: ${r.dst}`, "ok", 8000, [{ label: "Open the folder", click: () => api("os/open", { path: r.dst }) }]);
      if (onDone) { onDone(r.dst); close(); }
    };
    tick();
  }

  modal({
    title: "Upgrade a Firebird database file", width: 720, cls: "fbu-dlg",
    body: h("div.fbu",
      h("p.muted", "A newer Firebird does not open the files of an older one: the file is backed up with a Firebird that opens it and " +
        "restored with the newest one (gbak, without a server). Firebird 1.5 – 2.5 files need the Firebird 2.5 of the kit."),
      h("label.fbu-row", h("span", "Old file"), h("div.cd-file", src, browse(src, "open"))),
      planEl,
      h("label.fbu-row", h("span", "New file"), h("div.cd-file", dst, browse(dst, "save"))),
      h("div.fbu-row2", h("label", h("span", "User"), user), h("label", h("span", "Password"), pass)),
      bar, phase, log),
    onClose: () => { if (job) api("tools/cancel", { job }).catch(() => {}); clearTimeout(timer); },
    buttons: [
      { label: "Close" },
      { label: "Upgrade", primary: true, cls: "fbu-start", click: async (close, btn) => {
        const startBtn = btn || document.querySelector(".fbu-dlg .modal-foot button.primary");
        if (job) { await api("tools/cancel", { job }).catch(() => {}); return false; }
        clearTimeout(t0);
        if (!planOk) { await refresh(); if (!planOk) return false; }
        log.replaceChildren(); log.hidden = false;
        bar.className = "fbu-bar"; bar.firstChild.style.width = "4%";
        try {
          job = (await api("firebird/upgrade_start", { src: src.value.trim(), dst: dst.value.trim(), user: user.value.trim(), password: pass.value })).job;
        } catch (e) { planEl.className = "fbu-plan warn"; planEl.textContent = e.message; return false; }
        startBtn.textContent = "Cancel";
        poll(close, startBtn);
        return false;
      } },
    ],
  });
  if (src0) refresh();
}
