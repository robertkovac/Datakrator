# The program in app mode (datakrator.desktop --shell appmode): Edge / Chrome without toolbars, a profile of its own.
# Here Chrome runs headless (DBW_APPMODE_BROWSER = a wrapper). Checks: the server only on 127.0.0.1 and the port kept;
# the page of the window loads and knows it is in app mode; a second start brings the copy that runs to the front and
# ends; when the browser ends (the window is closed), the program ends by itself and removes its lock file.
# HOME=/tmp/dbwtest/home python3 tests/desktop_appmode.py
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.join(os.path.expanduser("~"), ".datakrator")
LOCK = os.path.join(HOME, "desktop.json")
failed = []


def check(cond, msg):
    if not cond:
        failed.append(msg)
    print("OK" if cond else "FAIL", msg, flush=True)


def wait(pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
    return False


def post(port, token, api, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{api}", data=json.dumps(body or {}).encode(),
                                 headers={"X-DBW-Token": token, "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


env = dict(os.environ, DBW_APPMODE_BROWSER="/tmp/chrome_headless.sh", DBW_APPMODE_IDLE="6")
# DBW_DESKTOP_EXE: the packaged program (PyInstaller) instead of python -m datakrator.desktop
CMD = [os.environ["DBW_DESKTOP_EXE"]] if os.environ.get("DBW_DESKTOP_EXE") else [sys.executable, "-m", "datakrator.desktop"]
SHELL_ARGS = [] if os.environ.get("DBW_DESKTOP_EXE") else ["--shell", "appmode"]     # (packaged: auto – no web view here)
if os.path.exists(LOCK):
    os.unlink(LOCK)
p = subprocess.Popen(CMD + SHELL_ARGS, cwd=ROOT, env=env)
try:
    check(wait(lambda: os.path.exists(LOCK)), "the program started (its lock file)")
    d = json.load(open(LOCK))
    port, token = d["port"], d["token"]
    check(oct(os.stat(LOCK).st_mode & 0o777) == "0o600", "the lock file (with the token) only for this user")
    html = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
    check('content="appmode"' in html, "the page is told it is in app mode")
    docs = urllib.request.urlopen(f"http://127.0.0.1:{port}/static/docs/sl/index.html", timeout=5).read().decode()
    js = urllib.request.urlopen(f"http://127.0.0.1:{port}/static/js/app.js", timeout=5).read().decode()
    check("Datakrator" in docs and "IN_SHELL" in js, "the user guide and the scripts of the page are there")
    # the window (headless Chrome) loaded the page: its requests reach the server
    def chrome_asks():
        return post(port, token, "windows/list") is not None and time.time() - os.path.getmtime(LOCK) > 0
    first = post(port, token, "windows/list")
    check(isinstance(first.get("windows"), list), "the server answers with the token")
    time.sleep(4)
    r = post(port, token, "desktop/raise")
    check(r.get("shell") == "appmode" and r.get("page_idle") is not None and r["page_idle"] < 4,
          f"the page in the window of the browser asks the server (the last time {r.get('page_idle')} s ago)")
    # a second start: it finds this copy and ends at once
    t0 = time.time()
    r = subprocess.run(CMD + SHELL_ARGS, cwd=ROOT, env=env, timeout=30)
    check(r.returncode == 0 and time.time() - t0 < 15, f"a second start ends at once ({time.time() - t0:.1f} s)")
    check(p.poll() is None, "the first copy still runs")
    # the window of the browser is closed (here: its process ends) → the program ends by itself
    chrome = subprocess.run(["pgrep", "-f", "appmode-profile"], capture_output=True, text=True).stdout.split()
    check(len(chrome) > 0, f"the browser of the app mode runs ({len(chrome)} processes)")
    for pid in chrome:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (ProcessLookupError, ValueError):
            pass
    check(wait(lambda: p.poll() is not None, 40), "the window closed: the program ended by itself")
    check(not os.path.exists(LOCK), "its lock file is gone")
    with open(os.path.join(HOME, "desktop-port")) as f:
        check(int(f.read()) == port, f"the port is kept for the next start ({port})")
finally:
    if p.poll() is None:
        p.kill()
    subprocess.run(["pkill", "-9", "-f", "appmode-profile"])
print("APPMODE OK" if not failed else f"APPMODE FAILED: {failed}", flush=True)
sys.exit(1 if failed else 0)
