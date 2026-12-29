"""Does the built program open its window and show its page? (the workflow runs it on Linux, without a screen)

    python tools/ci/check_window.py dist/Datakrator-1.59.0-x86_64.AppImage [--shell pywebview] [--expect pywebview]

It starts the program with a data folder of its own (DBW_HOME), Qt without a screen (QT_QPA_PLATFORM=offscreen when
there is no DISPLAY), waits for its server (desktop.json), asks it which window it has and whether the page talks to
it (desktop/raise: shell, page_idle), then closes the main window (desktop/close) – the program must end by itself.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request


def post(port, token, api, body=None, timeout=5):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{api}", data=json.dumps(body or {}).encode(),
                                 headers={"X-DBW-Token": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("program")
    ap.add_argument("--shell", default="pywebview")
    ap.add_argument("--expect", default="pywebview")
    ap.add_argument("--wait", type=float, default=120)
    a = ap.parse_args()
    home = tempfile.mkdtemp(prefix="dbw-window-")
    env = dict(os.environ, DBW_HOME=home, APPIMAGE_EXTRACT_AND_RUN="1")
    if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        env["QT_QPA_PLATFORM"] = "offscreen"
    log = open(os.path.join(home, "program.out"), "w")
    p = subprocess.Popen([a.program, "--shell", a.shell], env=env, stdout=log, stderr=subprocess.STDOUT)
    rep = {"program": a.program, "ok": False}
    try:
        lock = os.path.join(home, "desktop.json")
        t0 = time.time()
        while not os.path.isfile(lock):
            if p.poll() is not None or time.time() - t0 > a.wait:
                raise RuntimeError(f"the program did not start its server (exit {p.poll()})")
            time.sleep(0.5)
        with open(lock, encoding="utf-8") as f:
            d = json.load(f)
        rep["started_s"] = round(time.time() - t0, 1)
        r = {}
        while time.time() - t0 < a.wait:
            r = post(d["port"], d["token"], "desktop/raise")
            if r.get("page_idle") is not None and r["page_idle"] < 15:
                break
            if p.poll() is not None:
                raise RuntimeError(f"the program ended (exit {p.returncode})")
            time.sleep(1)
        rep.update(shell=r.get("shell"), page_idle=r.get("page_idle"), page_s=round(time.time() - t0, 1))
        if r.get("page_idle") is None:
            raise RuntimeError(f"the page did not talk to the server (window: {r.get('shell') or 'none'})")
        if r.get("shell") != a.expect:
            raise RuntimeError(f"the window is {r.get('shell')!r}, not {a.expect!r}")
        info = post(d["port"], d["token"], "app/about")
        rep["about_shell"] = info.get("shell")
        post(d["port"], d["token"], "desktop/close", {"wid": "main"})
        p.wait(timeout=30)
        rep["exit"] = p.returncode
        rep["ok"] = True
    except Exception as e:  # noqa: BLE001
        rep["error"] = str(e)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        log.close()
        with open(os.path.join(home, "program.out"), encoding="utf-8", errors="replace") as f:
            rep["output_tail"] = f.read()[-1500:]
        for name in ("logs/desktop.log",):
            fp = os.path.join(home, name)
            if os.path.isfile(fp):
                with open(fp, encoding="utf-8", errors="replace") as f:
                    rep["log_tail"] = f.read()[-2000:]
        shutil.rmtree(home, ignore_errors=True)
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
