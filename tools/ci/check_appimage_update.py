"""The AppImage updates itself (the workflow runs it on Linux, without a screen):

    python tools/ci/check_appimage_update.py dist/Datakrator-1.59.0-x86_64.AppImage

A copy of the AppImage runs with a GitHub of our own (DBW_UPDATE_URL) that offers version 99 – the same AppImage
with a mark at its end. Download and install: the copy must put the new file in its own place (the same name), end,
and the new one must start (--wait-pid), take over the data folder and show its page; then it is closed.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_window import post  # noqa: E402

MARK = b"\n# DBW update test: version 99\n"


def serve(payload: bytes):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            if self.path == "/latest":
                body = json.dumps({"tag_name": "v99.0.0", "html_url": base, "body": "test", "assets": [
                    {"name": "Datakrator-99.0.0-x86_64.AppImage", "browser_download_url": base + "/ai", "size": len(payload)},
                    {"name": "SHA256SUMS.txt", "browser_download_url": base + "/sums", "size": 99}]}).encode()
            elif self.path == "/ai":
                body = payload
            elif self.path == "/sums":
                body = f"{hashlib.sha256(payload).hexdigest()}  Datakrator-99.0.0-x86_64.AppImage\n".encode()
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def wait_lock(lock, not_pid=None, seconds=120):
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            with open(lock, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("pid") != not_pid:
                post(d["port"], d["token"], "info")
                return d
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError("no running copy (desktop.json)")


def wait_page(d, seconds=120):
    t0 = time.time()
    while time.time() - t0 < seconds:
        r = post(d["port"], d["token"], "desktop/raise")
        if r.get("page_idle") is not None and r["page_idle"] < 15:
            return r
        time.sleep(1)
    raise RuntimeError("the page did not talk to the server")


def main() -> int:
    src = sys.argv[1]
    work = tempfile.mkdtemp(prefix="dbw-update-")
    app = os.path.join(work, "Datakrator.AppImage")
    shutil.copy2(src, app)
    payload = open(src, "rb").read() + MARK
    srv = serve(payload)
    home = os.path.join(work, "home")
    env = dict(os.environ, DBW_HOME=home, APPIMAGE_EXTRACT_AND_RUN="1", DBW_UPDATE_URL=f"http://127.0.0.1:{srv.server_address[1]}/latest")
    if not env.get("DISPLAY"):
        env["QT_QPA_PLATFORM"] = "offscreen"
    out = open(os.path.join(work, "out.txt"), "w")
    p = subprocess.Popen([app], env=env, stdout=out, stderr=subprocess.STDOUT)
    rep = {"ok": False}
    new_pid = None
    try:
        lock = os.path.join(home, "desktop.json")
        d = wait_lock(lock)
        wait_page(d)
        chk = post(d["port"], d["token"], "app/check_update", {}, timeout=30)
        rep["check"] = {k: chk.get(k) for k in ("kind", "latest", "newer", "can_install")}
        if chk.get("kind") != "appimage" or not chk.get("can_install"):
            raise RuntimeError(f"the AppImage can not update itself: {rep['check']}")
        r = post(d["port"], d["token"], "app/update_install", {}, timeout=300)
        rep["install"] = r
        p.wait(timeout=60)
        rep["old_exit"] = p.returncode
        if not open(app, "rb").read().endswith(MARK):
            raise RuntimeError("the AppImage was not replaced")
        d2 = wait_lock(lock, not_pid=d["pid"])
        new_pid = d2["pid"]
        r2 = wait_page(d2)
        rep["new_copy"] = {"pid": new_pid, "shell": r2.get("shell")}
        post(d2["port"], d2["token"], "desktop/close", {"wid": "main"})
        t0 = time.time()
        while time.time() - t0 < 30 and os.path.exists(f"/proc/{new_pid}"):
            time.sleep(0.5)
        rep["ok"] = True
    except Exception as e:  # noqa: BLE001
        rep["error"] = str(e)
    finally:
        if p.poll() is None:
            p.kill()
        if new_pid and os.path.exists(f"/proc/{new_pid}"):
            os.kill(new_pid, 9)
        srv.shutdown()
        out.close()
        log = os.path.join(home, "logs", "desktop.log")
        if os.path.isfile(log):
            rep["log_tail"] = open(log, encoding="utf-8", errors="replace").read()[-1500:]
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
