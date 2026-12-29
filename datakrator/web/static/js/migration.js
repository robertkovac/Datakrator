// Structure changes that the database can not make directly: the findings (data that does not fit, dependent
// objects) with the choices how to resolve them, and the process in steps (built by the server: core/migrate.py),
// run one step after another while the database stays in use.
import { h, api, toast, modal, confirmDlg } from "./util.js";
import { App } from "./shared.js";

const fmt = (n) => Number(n || 0).toLocaleString("en-US");
const LEVEL = { error: ["⛔", "Needs a decision"], warning: ["⚠", "Warning"], info: ["ℹ", "Note"] };
const PHASE = { prepare: "Preparation", copy: "Copy", verify: "Check", switch: "Switch", restore: "Restore", check: "Check" };

/**
 * Show the plan of a structure change and run it. plan = first answer of api structure_plan.
 * Resolves true when every step ran.
 */
export function migrationDialog(conn, obj, changes, plan) {
  return new Promise((resolve) => {
    const choices = {};
    const options = {};
    let cur = plan;
    let running = false, done = false, failedAt = -1, savedPath = "";
    const status = {};                 // step id → {state: run|ok|error, rows, error}
    const body = h("div.mig");
    let dlg;

    const replan = async () => {
      try {
        cur = await api("structure_plan", { conn, obj, changes, options: { ...options, choices } });
        for (const k of Object.keys(status)) delete status[k];
        failedAt = -1;
        render();
      } catch (e) { toast(e.message, "error"); }
    };

    // ---------------------------------------------------------------- findings
    function issueCard(it) {
      const [ico, label] = LEVEL[it.level] || LEVEL.info;
      const blocking = it.level === "error" && (it.action === "stop" || it.blocking);
      const card = h(`div.mig-issue.${it.level}${blocking ? ".blocking" : ""}`,
        h("div.mig-issue-head", h("span.mig-ico", ico), h("b", it.column || label), h("span.mig-msg", it.message)));
      if (it.sample?.rows?.length) {
        card.append(h("table.mig-sample",
          h("tr", it.sample.columns.map((c) => h("th", c))),
          it.sample.rows.map((r) => h("tr", r.map((v) => h("td", v === null ? h("i.muted", "NULL") : v))))));
      }
      if (it.show_sql) {
        card.append(h("button.btn.xs.mig-showall", { on: { click: () => App.openQuery(conn, it.show_sql) } },
          it.count > 5 ? `Show all ${fmt(it.count)} rows in the SQL editor` : "Open in the SQL editor"));
      }
      if (it.actions?.length) {
        const name = "mig-" + it.id;
        const opts = h("div.mig-actions", it.actions.map(([val, text]) => {
          const inp = h("input", { type: "radio", name, value: val, checked: it.action === val, disabled: running,
            on: { change: () => { choices[it.id] = { ...(choices[it.id] || {}), action: val, value: valInp?.value ?? it.value }; replan(); } } });
          return h("label.chk", inp, text);
        }));
        let valInp = null;
        if (it.value_needed) {
          valInp = h("input.input.sm.mig-value", { value: it.value ?? "", placeholder: "value", disabled: running,
            on: { change: () => { choices[it.id] = { action: "fill", value: valInp.value }; replan(); } } });
          opts.append(h("label.chk.mig-valrow", h("span.muted", "Value:"), valInp,
            h("small.muted", "text is quoted automatically; a number or an expression like CURRENT_DATE is used as it is")));
        }
        card.append(opts);
      }
      return card;
    }

    // ---------------------------------------------------------------- steps
    function stepRow(st, i) {
      const s = status[st.id] || {};
      const icon = s.state === "ok" ? "✔" : s.state === "error" ? "✖" : s.state === "run" ? "⏳" : String(i + 1);
      const sql = h("pre.mig-sql", { hidden: !s.open && s.state !== "error" }, st.sql.join(";\n\n") + (st.verify ? `;\n\n-- check before COMMIT (must be 0):\n${st.verify}` : ""));
      const row = h(`div.mig-step.${s.state || "todo"}`,
        h("div.mig-step-head", { on: { click: () => { s.open = sql.hidden; status[st.id] = s; sql.hidden = !sql.hidden; } } },
          h("span.mig-num", icon),
          h("span.mig-phase", PHASE[st.phase] || st.phase),
          h("b", st.title),
          st.kind === "repeat" ? h("span.mig-tag", "in batches") : null,
          st.tx ? h("span.mig-tag", "transaction") : null,
          h("span.spacer"),
          s.rows ? h("span.mig-rows", `${fmt(s.rows)} rows`) : null,
          h("span.mig-caret", "▾")),
        st.why ? h("div.mig-why", st.why) : null,
        s.error ? h("pre.errbox.mig-err", s.error) : null,
        sql);
      return row;
    }

    // ---------------------------------------------------------------- layout
    function render() {
      const blocked = cur.blocked;
      const decisions = cur.issues.filter((i) => i.level === "error");
      const others = cur.issues.filter((i) => i.level !== "error");
      const hasCopy = cur.steps.some((s) => s.kind === "repeat");
      const head = cur.mode === "direct"
        ? h("div.mig-summary.ok", h("b", "The change can be made directly."), h("span", `${cur.steps.length} step${cur.steps.length === 1 ? "" : "s"}.`))
        : h(`div.mig-summary${blocked ? ".blocked" : ""}`,
          h("b", blocked ? "The change needs your decision before it can run." : "This change can not be made with one ALTER statement."),
          h("span", blocked ? "Choose below how to handle the findings marked ⛔ – the plan is updated at once."
            : `The program prepared a process in ${cur.steps.length} step${cur.steps.length === 1 ? "" : "s"} that keeps the data and the dependent objects; the database can stay in use.`));
      const optsBox = h("div.mig-options",
        hasCopy || options.online === false ? h("label.chk", h("input", { type: "checkbox", checked: options.online !== false, disabled: running,
          on: { change: (e) => { options.online = e.target.checked; replan(); } } }),
        "Keep working during the change (a trigger keeps the new column in sync, the data is copied in batches)") : null,
        hasCopy ? h("label.chk.mig-batch", "Rows per batch", h("input.input.sm", { type: "number", min: 100, step: 1000, value: cur.batch, disabled: running,
          on: { change: (e) => { options.batch = +e.target.value || 10000; replan(); } } })) : null,
        h("label.chk", h("input", { type: "checkbox", checked: !!cur.backup, disabled: running,
          on: { change: (e) => { options.backup = e.target.checked; replan(); } } }),
        "Copy the affected columns into a backup table first", cur.backup ? h("code.mig-bak", cur.backup) : null));
      body.replaceChildren(...[
        head,
        decisions.length ? h("section.mig-sec", h("div.mig-h", "Findings that need a decision"), ...decisions.map(issueCard)) : null,
        others.length ? h("section.mig-sec", h("div.mig-h", "Notes"), ...others.map(issueCard)) : null,
        cur.notes?.length ? h("div.mig-notes", cur.notes.map((n) => h("div", "ℹ ", n))) : null,
        h("section.mig-sec", h("div.mig-h", "Options"), optsBox),
        h("section.mig-sec", h("div.mig-h", `Process – ${cur.steps.length} step${cur.steps.length === 1 ? "" : "s"}`),
          h("div.mig-steps", cur.steps.map(stepRow)),
          failedAt >= 0 && cur.cleanup?.length && !cur.steps.slice(0, failedAt).some((s) => s.phase === "switch")
            ? h("div.mig-cleanup", h("span", "The process stopped before the switch – the old columns are untouched. "),
              h("button.btn.xs", { on: { click: cleanup } }, "Remove what was added"))
            : null),
        savedPath ? h("div.mig-saved.muted", "The whole process (with the sources of every dropped object) was saved to ", h("code", savedPath)) : null,
      ].filter(Boolean));
      const [, stepBtn, runBtn] = foot();
      runBtn.disabled = stepBtn.disabled = running || done || blocked || !cur.steps.length;
      runBtn.textContent = failedAt >= 0 ? "▶ Retry and continue" : "▶ Run all steps";
      stepBtn.textContent = failedAt >= 0 ? "Retry this step" : "Run the next step";
    }
    const foot = () => [...dlg.el.querySelectorAll(".modal-foot .btn")].slice(1);

    // ---------------------------------------------------------------- running
    const nextIndex = () => cur.steps.findIndex((s) => status[s.id]?.state !== "ok");
    async function runStep(i) {
      const st = cur.steps[i];
      const s = status[st.id] = { state: "run", rows: 0 };
      render();
      try {
        for (;;) {
          const r = await api("migration_step", { conn, step: st });
          s.rows += r.rows || 0;
          if (!r.more) break;
          render();
        }
        s.state = "ok";
        failedAt = -1;
        return true;
      } catch (e) {
        s.state = "error";
        s.error = e.message;
        failedAt = i;
        return false;
      } finally { render(); }
    }
    async function start(all) {
      if (running) return;
      if (!savedPath) {
        try { savedPath = (await api("migration_save", { table: cur.table, script: cur.script })).path; } catch { /* not essential */ }
      }
      running = true;
      render();
      try {
        for (let i = nextIndex(); i >= 0; i = nextIndex()) {
          if (!(await runStep(i))) return;
          if (!all) break;
        }
        if (nextIndex() < 0) {
          done = true;
          toast(`Structure of ${cur.table} changed (${cur.steps.length} step${cur.steps.length === 1 ? "" : "s"})`, "ok", 6000);
        }
      } finally {
        running = false;
        render();
        if (done) { dlg.el.querySelector(".mig-summary").replaceWith(h("div.mig-summary.ok", h("b", "Done."), h("span", "Every step ran without errors."))); }
      }
    }
    async function cleanup() {
      if (!(await confirmDlg("Remove what was added", "Drop the new columns and the sync trigger that the process added? The old columns and the data are untouched.", "Remove"))) return;
      try {
        await api("migration_step", { conn, step: { id: "cleanup", kind: "sql", sql: cur.cleanup } });
        toast("Removed – the table is as before", "ok");
        for (const k of Object.keys(status)) delete status[k];
        failedAt = -1;
        render();
      } catch (e) { toast(e.message, "error"); }
    }

    dlg = modal({
      title: `Structure change: ${obj.name}`, width: 980, cls: "mig-dlg", body,
      onClose: () => resolve(done),
      buttons: [
        { label: "Close", click: async () => {
          if (running) return false;
          if (!done && Object.values(status).some((s) => s.state === "ok")
              && !(await confirmDlg("Stop the process", "Some steps ran already. Close anyway? You can finish the remaining steps from the saved script.", "Close"))) return false;
        } },
        { label: "Open the script in the SQL editor", click: () => { App.openQuery(conn, cur.script); return false; } },
        { label: "Run the next step", click: () => { start(false); return false; } },
        { label: "▶ Run all steps", primary: true, click: () => { start(true); return false; } },
      ],
    });
    render();
  });
}
