"""Memory use of Datakrator in typical work steps.

Needs a running server (default http://localhost:8765) whose start page has a "Demo SQLite" connection, a table
`velika` (many rows) in that database, Playwright and Chrome. After every step a garbage collection is forced, then
the JS heap, DOM nodes, event listeners, the memory of the page's renderer process, of all Chrome processes and of
the server process are printed (MB). At the end the tabs are closed again – what stays is held by the program.

    python3 tools/measure_memory.py [--url http://localhost:8765] [--server-pid PID] [--json out.json]
"""
import argparse
import json
import os
import subprocess
import time

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:8765/")
ap.add_argument("--server-pid", type=int, default=None)
ap.add_argument("--chrome", default="/usr/bin/google-chrome")
ap.add_argument("--json", default=None)
ap.add_argument("--snapshot", default=None, help="write a heap snapshot after the last step")
args = ap.parse_args()


def rss_mb(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def pss_mb(pid):
    """proportional set size – shared libraries divided among the processes that use them (fair sum)"""
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return rss_mb(pid)


def chrome_processes():
    out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True).stdout
    procs = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        exe = cmd.split(" ", 1)[0]
        if exe.endswith(("/chrome", "/google-chrome", "/chrome_crashpad_handler")) or "/opt/google/chrome/" in exe:
            kind = "renderer" if "--type=renderer" in cmd else "gpu" if "--type=gpu" in cmd else \
                "utility" if "--type=utility" in cmd else "zygote" if "--type=zygote" in cmd else "browser"
            procs.append((int(pid), kind))
    return procs


def server_pid():
    if args.server_pid:
        return args.server_pid
    out = subprocess.run(["pgrep", "-f", "datakrator.web"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


SPID = server_pid()
results = []


def measure(page, cdp, step):
    # references held by the automation (element handles of Playwright, the DevTools console) – a normal browser has none
    for g in ("console", "playwright", ""):
        try:
            cdp.send("Runtime.releaseObjectGroup", {"objectGroup": g})
        except Exception:
            pass
    try:
        cdp.send("Runtime.discardConsoleEntries")
    except Exception:
        pass
    cdp.send("HeapProfiler.collectGarbage")
    time.sleep(0.4)
    cdp.send("HeapProfiler.collectGarbage")
    m = {x["name"]: x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
    procs = chrome_processes()
    renderers = [pss_mb(p) for p, k in procs if k == "renderer"]
    r = {
        "step": step,
        "js_heap": m.get("JSHeapUsedSize", 0) / 1048576,
        "dom_nodes": int(m.get("Nodes", 0)),
        "listeners": int(m.get("JSEventListeners", 0)),
        "renderer": max(renderers) if renderers else 0,
        "chrome_all": sum(pss_mb(p) for p, _ in procs),
        "server": rss_mb(SPID) if SPID else 0,
        "tabs": page.locator("#tabbar .tab").count(),
    }
    results.append(r)
    print(f"{step:<52} heap {r['js_heap']:7.1f}  nodes {r['dom_nodes']:7d}  listeners {r['listeners']:6d}  "
          f"renderer {r['renderer']:7.1f}  chrome {r['chrome_all']:7.1f}  server {r['server']:6.1f}  tabs {r['tabs']}", flush=True)


A = ".tab-page.active"


def menu(page, top, item):
    page.click(f"#menubar .mb-item[data-menu='{top}']")
    page.locator(".ctx-menu .item").first.wait_for()
    page.click(f".ctx-menu .item:has(.lbl:text-is('{item}'))")


def run_query(page, sql):
    ta = page.locator(f"{A} .sqled textarea >> nth=0")
    ta.fill(sql)
    page.click(f"{A} button:has-text('Run')")
    page.locator(f"{A} .vs-bottom .grid-rows .row").first.wait_for(timeout=60000)
    page.wait_for_timeout(300)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=args.chrome, args=["--no-sandbox", "--js-flags=--expose-gc"])
    page = b.new_page(viewport={"width": 1500, "height": 900}, bypass_csp=True)    # the test's own waits use eval
    cdp = page.context.new_cdp_session(page)
    cdp.send("Performance.enable")
    page.goto(args.url)
    page.locator(".welcome").first.wait_for()
    page.wait_for_timeout(500)
    measure(page, cdp, "0  start page")
    page.click(".welcome .card:has-text('Demo SQLite')")
    page.locator(f"{A} .sqled textarea").first.wait_for()
    page.wait_for_function("!document.querySelector('#tree .tcount.counting')", timeout=30000)
    measure(page, cdp, "1  connected (navigator, 1 query tab)")

    page.click("#tree .trow:has-text('Tables')")
    page.dblclick("#tree .trow:has(.tlabel:text-is('velika'))")
    page.locator(f"{A} .grid-rows .row").first.wait_for(timeout=60000)
    page.wait_for_timeout(500)
    measure(page, cdp, "2  table velika open (first page of rows)")

    page.click(f"{A} .grid-status button:has-text('Load all')")
    page.wait_for_function("[...document.querySelectorAll('.tab-page.active .grid-status button')].every(b => !b.textContent.includes('Load') || b.offsetParent === null)",
                           timeout=300000)
    page.wait_for_timeout(1500)
    measure(page, cdp, "3  table velika: Load all (300.000 rows)")

    page.click(".tab:has(.lbl:text-is('Query 1'))")
    run_query(page, "select * from velika where id <= 20000")
    measure(page, cdp, "4  query 20.000 rows")

    for i in range(10):
        menu(page, "Editors", "New query (SQL editor)")
        page.locator(f"{A} .sqled textarea").first.wait_for()
        run_query(page, f"select * from velika where id > {i * 1000} limit 1000")
    measure(page, cdp, "5  + 10 query tabs with 1.000 rows each")

    page.locator(f"{A} .sqled textarea >> nth=0").fill("select v.naziv, k.naziv from velika v inner join kupci k on k.id = v.kupec_id")
    page.click(f"{A} .seg button:has-text('Design')")
    page.locator(f"{A} .qd-table").first.wait_for(timeout=30000)
    page.wait_for_timeout(500)
    measure(page, cdp, "6  design view")

    # computed column with a lookup into the big table (loads up to 200.000 rows of it)
    page.dblclick("#tree .trow:has(.tlabel:text-is('kupci'))")
    page.locator(f"{A} .grid-rows .row").first.wait_for()
    page.click(f"{A} button:has-text('ƒx')")
    page.locator(".modal .formula-input").first.wait_for()
    page.locator(".modal input.input >> nth=0").fill("Postavk")
    page.fill(".modal .formula-input", "=COUNTIF(velika[kupec_id], [@id])")
    page.wait_for_timeout(500)
    page.click(".modal .modal-foot button:has-text('Add column')")
    page.wait_for_function("![...document.querySelectorAll('.tab-page.active .grid-rows .c')].some(c => c.textContent.includes('#N/A'))", timeout=120000)
    page.wait_for_timeout(1500)
    measure(page, cdp, "7  computed column with a lookup into velika")

    # close every tab (answering "Discard" to unsaved changes)
    for _ in range(80):
        dlg = page.locator(".modal-back .modal-foot button, .modal .modal-foot button")
        if dlg.count():
            btn = dlg.filter(has_text="Discard")
            (btn.first if btn.count() else dlg.last).click()
            page.wait_for_timeout(200)
            continue
        n = page.locator("#tabbar .tab").count()
        if n == 0 or (n == 1 and page.locator("#tabbar .tab .lbl").first.inner_text() == "Start"):
            break
        page.evaluate("document.querySelector('#tabbar .tab:last-child .x').click()")
        page.wait_for_timeout(250)
    page.wait_for_timeout(1500)
    measure(page, cdp, "8  all tabs closed again")
    if args.snapshot:
        chunks = []
        cdp.on("HeapProfiler.addHeapSnapshotChunk", lambda e: chunks.append(e["chunk"]))
        cdp.send("HeapProfiler.takeHeapSnapshot", {"reportProgress": False})
        open(args.snapshot, "w").write("".join(chunks))
    if args.json:
        json.dump(results, open(args.json, "w"), indent=1)
    b.close()
