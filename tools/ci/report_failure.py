"""A failed run of the workflow Build → an issue on GitHub; a later successful run closes it.

    python tools/ci/report_failure.py --result failure|success|cancelled

The last job of .github/workflows/build.yml runs it (not for pull requests: they show their result themselves).
On failure it lists the jobs that failed, their failed steps and the end of their logs, and opens an issue
"Build failed: <branch or tag>" with the label ci-failure – or, when one is open already, adds a comment to it (no
pile of issues for one broken branch). On success the open issue of that branch gets a comment and is closed.

It uses the REST API of GitHub with the token of the run (GITHUB_TOKEN; permissions: issues write, actions read) and
the variables GitHub sets in every run (GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_REF_NAME, GITHUB_SHA …).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

LABEL = "ci-failure"
LOG_LINES = 80
LOG_CHARS = 6000
_TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z ")


class _KeepRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # (not followed here: Api.call fetches it without the token)
        return None


_NO_REDIRECT = urllib.request.build_opener(_KeepRedirect)


class Api:
    def __init__(self):
        self.base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.token = os.environ["GITHUB_TOKEN"]

    def call(self, method, path, body=None, raw=False):
        url = path if path.startswith("http") else f"{self.base}/repos/{self.repo}{path}"
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                                              "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "datakrator-ci"})
        try:
            with _NO_REDIRECT.open(req, timeout=60) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            # the logs answer with a redirect to a signed address of their storage: fetched without the token
            # (it must not leave GitHub, and the storage refuses a request that carries it)
            if e.code not in (301, 302, 303, 307, 308) or not e.headers.get("Location"):
                raise
            loc = urllib.parse.urljoin(url, e.headers["Location"])
            with urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": "datakrator-ci"}), timeout=60) as r:
                data = r.read()
        if raw:
            return data.decode("utf-8", "replace")
        return json.loads(data) if data else None


def log_tail(text: str) -> str:
    """the end of a job's log, without the time stamps; the lines GitHub marked as errors first"""
    lines = [_TS.sub("", ln.rstrip()) for ln in text.splitlines()]
    errors = [ln.replace("##[error]", "") for ln in lines if "##[error]" in ln]
    tail = [ln for ln in lines if not ln.startswith(("##[group]", "##[endgroup]"))][-LOG_LINES:]
    out = ("\n".join(["Errors:"] + errors[-10:] + ["", "End of the log:"]) if errors else "") + "\n".join(tail)
    out = out[-LOG_CHARS:].replace("```", "ʼʼʼ")
    return out


def run_info() -> dict:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo = os.environ["GITHUB_REPOSITORY"]
    run = os.environ["GITHUB_RUN_ID"]
    return {"ref": os.environ.get("GITHUB_REF_NAME", "?"), "sha": os.environ.get("GITHUB_SHA", "")[:10],
            "event": os.environ.get("GITHUB_EVENT_NAME", ""), "workflow": os.environ.get("GITHUB_WORKFLOW", "Build"),
            "run": run, "url": f"{server}/{repo}/actions/runs/{run}", "attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1")}


def failed_jobs(api: Api, run: str) -> list:
    jobs = api.call("GET", f"/actions/runs/{run}/jobs?per_page=100").get("jobs", [])
    out = []
    for j in jobs:
        if j.get("conclusion") != "failure":
            continue
        steps = [s["name"] for s in j.get("steps") or [] if s.get("conclusion") == "failure"]
        try:
            log = log_tail(api.call("GET", f"/actions/jobs/{j['id']}/logs", raw=True))
        except urllib.error.URLError as e:
            log = f"(the log could not be read: {e})"
        out.append({"name": j["name"], "url": j.get("html_url") or "", "steps": steps, "log": log})
    return out


def body_for(info: dict, jobs: list) -> str:
    parts = [f"The workflow **{info['workflow']}** failed on `{info['ref']}` (commit `{info['sha']}`, {info['event']}).",
             f"Run: {info['url']}" + (f" (attempt {info['attempt']})" if info["attempt"] != "1" else ""), ""]
    if not jobs:
        parts.append("No job reported a failure of its own (a job may have been stopped or skipped) – see the run.")
    for j in jobs:
        parts.append(f"### {j['name']}" + (f" – [log]({j['url']})" if j["url"] else ""))
        if j["steps"]:
            parts.append("Failed step: " + ", ".join(f"**{s}**" for s in j["steps"]))
        parts += ["<details><summary>The end of the log</summary>", "", "```text", j["log"], "```", "</details>", ""]
    parts.append("_This issue is closed by itself when a run on this branch succeeds._")
    return "\n".join(parts)[:60000]


def find_issue(api: Api, title: str):
    q = urllib.parse.urlencode({"labels": LABEL, "state": "open", "per_page": 100})
    return next((i for i in api.call("GET", f"/issues?{q}") or [] if i.get("title") == title and "pull_request" not in i), None)


def report(result: str) -> dict:
    api = Api()
    info = run_info()
    title = f"Build failed: {info['ref']}"
    issue = find_issue(api, title)
    if result == "failure":
        body = body_for(info, failed_jobs(api, info["run"]))
        if issue:
            api.call("POST", f"/issues/{issue['number']}/comments", {"body": "It failed again.\n\n" + body})
            return {"action": "commented", "issue": issue["number"]}
        try:
            api.call("POST", "/labels", {"name": LABEL, "color": "d73a4a", "description": "A run of the workflow Build failed"})
        except urllib.error.HTTPError as e:
            if e.code != 422:                       # (422: the label is there already)
                raise
        new = api.call("POST", "/issues", {"title": title, "body": body, "labels": [LABEL]})
        return {"action": "opened", "issue": new["number"]}
    if result == "success" and issue:
        api.call("POST", f"/issues/{issue['number']}/comments",
                 {"body": f"Fixed: the run {info['url']} on `{info['ref']}` (commit `{info['sha']}`) succeeded."})
        api.call("PATCH", f"/issues/{issue['number']}", {"state": "closed", "state_reason": "completed"})
        return {"action": "closed", "issue": issue["number"]}
    return {"action": "none"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True, choices=["failure", "success", "cancelled", "skipped"])
    a = ap.parse_args()
    r = report(a.result)
    print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
