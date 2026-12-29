"""tools/ci/report_failure.py against a GitHub of our own: a failed run opens an issue (the failed jobs, steps and the
end of their logs), a second failure comments on it, a success closes it; the label is made once."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "ci"))
import report_failure as R  # noqa: E402

LOG = "\n".join([
    "2027-01-05T10:00:00.1234567Z ##[group]Run python -m pytest -q -ra tests",
    "2027-01-05T10:00:01.0000000Z ....F....",
    "2027-01-05T10:00:02.0000000Z FAILED tests/test_fb_ods.py::test_kit - AssertionError: ```boom```",
    "2027-01-05T10:00:02.5000000Z ##[error]Process completed with exit code 1.",
    "2027-01-05T10:00:03.0000000Z ##[endgroup]",
])


class FakeGitHub:
    def __init__(self):
        self.issues, self.comments, self.labels, self.calls = [], [], [], []
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, raw=None, headers=None):
                body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
                self.send_response(code)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_GET(self):
                gh.calls.append(("GET", self.path, self.headers.get("Authorization")))
                p = self.path
                if p.startswith("/repos/me/dbw/actions/runs/42/jobs"):
                    self._send(200, {"jobs": [
                        {"id": 1, "name": "tests", "conclusion": "failure", "html_url": "https://gh/job/1",
                         "steps": [{"name": "Get the code", "conclusion": "success"}, {"name": "pytest – all of it", "conclusion": "failure"}]},
                        {"id": 2, "name": "windows", "conclusion": "success", "steps": []},
                        {"id": 3, "name": "macos", "conclusion": "cancelled", "steps": []}]})
                elif p == "/repos/me/dbw/actions/jobs/1/logs":
                    self._send(302, headers={"Location": f"http://127.0.0.1:{gh.port}/blob/1.txt"})
                elif p == "/blob/1.txt":
                    if self.headers.get("Authorization"):          # (like the storage of GitHub: no token there)
                        self._send(400, {"message": "the token must not come here"})
                    else:
                        self._send(200, raw=LOG.encode())
                elif p.startswith("/repos/me/dbw/issues?"):
                    self._send(200, [i for i in gh.issues if i["state"] == "open"])
                else:
                    self._send(404, {"message": "Not Found"})

            def do_POST(self):
                b = self._body()
                gh.calls.append(("POST", self.path, b))
                if self.path == "/repos/me/dbw/labels":
                    if b["name"] in gh.labels:
                        self._send(422, {"message": "already_exists"})
                    else:
                        gh.labels.append(b["name"])
                        self._send(201, b)
                elif self.path == "/repos/me/dbw/issues":
                    i = {"number": len(gh.issues) + 7, "title": b["title"], "body": b["body"], "labels": b["labels"], "state": "open"}
                    gh.issues.append(i)
                    self._send(201, i)
                elif self.path.endswith("/comments"):
                    gh.comments.append((int(self.path.split("/")[-2]), b["body"]))
                    self._send(201, {"id": 1})
                else:
                    self._send(404, {})

            def do_PATCH(self):
                b = self._body()
                gh.calls.append(("PATCH", self.path, b))
                n = int(self.path.split("/")[-1])
                for i in gh.issues:
                    if i["number"] == n:
                        i["state"] = b["state"]
                self._send(200, {"number": n})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def gh(monkeypatch):
    g = FakeGitHub()
    for k, v in {"GITHUB_API_URL": f"http://127.0.0.1:{g.port}", "GITHUB_REPOSITORY": "me/dbw", "GITHUB_TOKEN": "t0k",
                 "GITHUB_RUN_ID": "42", "GITHUB_REF_NAME": "main", "GITHUB_SHA": "0123456789abcdef", "GITHUB_EVENT_NAME": "push",
                 "GITHUB_SERVER_URL": "https://github.com", "GITHUB_WORKFLOW": "Build", "GITHUB_RUN_ATTEMPT": "1"}.items():
        monkeypatch.setenv(k, v)
    yield g
    g.httpd.shutdown()


def test_failure_opens_then_comments_then_success_closes(gh):
    assert R.report("failure") == {"action": "opened", "issue": 7}
    i = gh.issues[0]
    assert i["title"] == "Build failed: main" and i["labels"] == ["ci-failure"] and gh.labels == ["ci-failure"]
    b = i["body"]
    assert "**Build** failed on `main` (commit `0123456789`, push)" in b and "https://github.com/me/dbw/actions/runs/42" in b
    assert "### tests – [log](https://gh/job/1)" in b and "Failed step: **pytest – all of it**" in b
    assert "Errors:\nProcess completed with exit code 1." in b and "FAILED tests/test_fb_ods.py::test_kit" in b
    assert "2027-01-05T" not in b and "```boom```" not in b and "ʼʼʼboomʼʼʼ" in b     # (no time stamps; no fence breaks)
    assert "### windows" not in b and "### macos" not in b
    assert all(c[2] == "Bearer t0k" for c in gh.calls if c[0] == "GET" and c[1].startswith("/repos"))
    # the same branch fails again: a comment, no second issue (the label is not made again – 422 is fine)
    assert R.report("failure") == {"action": "commented", "issue": 7}
    assert len(gh.issues) == 1 and gh.comments[-1][0] == 7 and gh.comments[-1][1].startswith("It failed again.")
    # a run that succeeds closes it
    assert R.report("success") == {"action": "closed", "issue": 7}
    assert gh.issues[0]["state"] == "closed" and "Fixed: the run https://github.com/me/dbw/actions/runs/42" in gh.comments[-1][1]
    assert R.report("success") == {"action": "none"}
    assert R.report("cancelled") == {"action": "none"}


def test_another_branch_has_its_own_issue(gh, monkeypatch):
    R.report("failure")
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.59.0")
    assert R.report("failure") == {"action": "opened", "issue": 8}
    assert [i["title"] for i in gh.issues] == ["Build failed: main", "Build failed: v1.59.0"]


def test_log_tail_limits():
    long = "\n".join(f"2027-01-05T10:00:00Z line {n}" for n in range(500))
    t = R.log_tail(long)
    assert t.splitlines()[-1] == "line 499" and len(t.splitlines()) == R.LOG_LINES and "Errors:" not in t
    assert len(R.log_tail("x" * 20000)) <= R.LOG_CHARS


def test_workflows_use_no_retired_runners():
    """GitHub retires runner images: a job on one ends with "The configuration '…' is not supported"."""
    import glob
    import os
    import re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    retired = {"macos-12", "macos-13", "macos-14", "ubuntu-20.04", "windows-2019"}
    for wf in glob.glob(os.path.join(root, ".github", "workflows", "*.yml")):
        for label in re.findall(r"runs-on:\s*([\w.-]+)", open(wf, encoding="utf-8").read()):
            assert label not in retired, f"{os.path.basename(wf)}: {label} is retired"
