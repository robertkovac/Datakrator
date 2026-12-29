"""Help ▸ Check for updates: the newest release of the program on GitHub (its Releases page – what the workflow
.github/workflows/build-windows.yml publishes for each version), and in one click its installer: downloaded to the
data folder, checked against SHA256SUMS.txt of the release, then started; the program closes for it."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

from .. import __version__
from ..core import config

try:                                       # written by the build (the workflow): the repository the program came from
    from .._build import UPDATE_REPO       # type: ignore
except Exception:  # noqa: BLE001
    UPDATE_REPO = ""

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
UA = {"User-Agent": f"Datakrator/{__version__}", "Accept": "application/vnd.github+json"}


class UpdateError(Exception):
    pass


def default_repo() -> str:
    return os.environ.get("DBW_UPDATE_REPO") or UPDATE_REPO


def vtuple(v: str) -> tuple:
    """'v1.57.0' → (1, 57, 0); a pre-release ('1.58.0-rc1') counts before its release"""
    v = (v or "").strip().lstrip("vV")
    main, _, pre = v.partition("-")
    nums = tuple(int(x) for x in re.findall(r"\d+", main)[:4])
    return nums + ((0, pre) if pre else (1, ""))


def kind() -> str:
    if os.environ.get("APPIMAGE"):              # (the AppImage – also a portable one: it replaces itself)
        return "appimage"
    if os.environ.get("DBW_PORTABLE"):
        return "portable"
    return "installed" if getattr(sys, "frozen", False) else "source"


def appimage_writable() -> bool:
    """the folder of the running AppImage can take the new one (written next to it, then put in its place)"""
    path = os.environ.get("APPIMAGE") or ""
    return bool(path) and os.access(os.path.dirname(os.path.abspath(path)) or ".", os.W_OK)


def _url(repo: str) -> str:
    if os.environ.get("DBW_UPDATE_URL"):        # (tests: a server of their own)
        return os.environ["DBW_UPDATE_URL"]
    if not REPO_RE.match(repo or ""):
        raise UpdateError("No place to look for updates – set the GitHub repository (owner/name) in Settings ▸ General")
    return f"https://api.github.com/repos/{repo}/releases/latest"


def _get(url: str, timeout: float = 15):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout)   # noqa: S310 – https (or the test server)


def pick_asset(assets: list, k: str, plat: str | None = None, machine: str | None = None) -> dict | None:
    """the file of the release for this program: Windows – the installer (…Setup….exe) or the portable ZIP;
    Linux – the AppImage; macOS – the .dmg of this processor (arm64 / x86_64)"""
    import platform as _pf
    plat = plat or os.environ.get("DBW_UPDATE_PLATFORM") or sys.platform      # (tests: another system)
    machine = (machine or _pf.machine() or "").lower()
    arm = machine in ("arm64", "aarch64")

    def score(a):
        n = (a.get("name") or "").lower()
        if plat.startswith("win"):
            if "linux" in n or "macos" in n:
                return 0
            if k == "portable":
                return 2 if n.endswith(".zip") and "portable" in n else 0
            if n.endswith(".exe") and "setup" in n:
                return 2
            return 1 if n.endswith(".exe") else 0
        if plat == "darwin":
            if not n.endswith(".dmg"):
                return 0
            if ("arm64" in n) == arm or ("x86_64" in n) == (not arm):
                return 2
            return 0 if ("arm64" in n or "x86_64" in n) else 1
        if n.endswith(".appimage"):
            return 2 if (("aarch64" in n) == arm) else 0
        return 1 if n.endswith(".tar.gz") and "linux" in n and (("aarch64" in n) == arm) else 0
    best = max(assets or [], key=score, default=None)
    return best if best and score(best) else None


def check(repo: str = "") -> dict:
    repo = repo or default_repo()
    url = _url(repo)
    try:
        with _get(url) as r:
            rel = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError(f"The repository {repo} has no release (or is not public)") from e
        raise UpdateError(f"GitHub answered {e.code}") from e
    except OSError as e:
        raise UpdateError(f"GitHub can not be reached: {getattr(e, 'reason', e)}") from e
    tag = rel.get("tag_name") or rel.get("name") or ""
    k = kind()
    a = pick_asset(rel.get("assets") or [], k)
    sums = next((x for x in rel.get("assets") or [] if (x.get("name") or "").upper() == "SHA256SUMS.TXT"), None)
    newer = vtuple(tag) > vtuple(__version__)
    return {
        "current": __version__, "latest": tag.lstrip("vV"), "newer": newer, "kind": k, "repo": repo,
        "page": rel.get("html_url") or "", "notes": (rel.get("body") or "")[:4000], "published": rel.get("published_at") or "",
        "asset": {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size") or 0} if a else None,
        "sums": sums["browser_download_url"] if sums else None,
        "can_install": (bool(a) and k == "installed" and sys.platform.startswith("win"))
                       or (bool(a) and k == "appimage" and a["name"].lower().endswith(".appimage") and appimage_writable())
                       or bool(os.environ.get("DBW_UPDATE_RUN") and a and k != "appimage"),
    }


def _safe_name(name: str) -> str:
    """the name of a file of the release, as it is: a name with a folder in it (/ or \\ – on any system, not only
    where it is the separator; os.path.basename would cut it off quietly on Windows) is refused"""
    n = name or ""
    if not re.match(r"^[A-Za-z0-9_.+-]+$", n) or n.startswith("."):
        raise UpdateError("The release has a file of a strange name")
    return n


def download(info: dict, progress=None, folder: str | None = None, part: str | None = None) -> str:
    """the file of the release → <data>/updates/<name> (or folder); checked against SHA256SUMS.txt when the release
    has it. part: the file it is written to first (the new AppImage: next to the old one, same file system)"""
    a = info.get("asset") or {}
    if not a.get("url"):
        raise UpdateError("The release has no file for this program")
    name = _safe_name(a["name"])
    folder = folder or os.path.join(config.CONFIG_DIR, "updates")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    part = part or path + ".part"
    h = hashlib.sha256()
    got = 0
    try:
        with _get(a["url"], timeout=60) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, a.get("size") or 0)
    except OSError as e:
        try:
            os.remove(part)
        except OSError:
            pass
        raise UpdateError(f"The download stopped: {getattr(e, 'reason', e)}") from e
    if a.get("size") and got != a["size"]:
        os.remove(part)
        raise UpdateError(f"The download is not whole ({got} of {a['size']} bytes)")
    digest = h.hexdigest()
    if info.get("sums"):
        try:
            with _get(info["sums"]) as r:
                text = r.read(1 << 20).decode("utf-8", "replace")
        except OSError as e:
            os.remove(part)
            raise UpdateError(f"SHA256SUMS.txt can not be read: {e}") from e
        want = {ln.split()[-1].lstrip("*"): ln.split()[0].lower() for ln in text.splitlines() if len(ln.split()) >= 2}
        if want.get(name) and want[name] != digest:
            os.remove(part)
            raise UpdateError("The downloaded file is not the one of the release (SHA-256 differs) – it was removed")
    if part.endswith(".part") and part == path + ".part":
        os.replace(part, path)
        return path
    return part


def replace_appimage(info: dict) -> str:
    """the new AppImage in the place of the running one (the same name: shortcuts and menu entries keep working).
    It is downloaded next to it and checked first; the running program keeps its old file open until it ends."""
    target = os.path.abspath(os.environ["APPIMAGE"])
    tmp = os.path.join(os.path.dirname(target), "." + os.path.basename(target) + ".download")
    try:
        got = download(info, folder=os.path.dirname(target), part=tmp)
        os.chmod(got, 0o755)
        os.replace(got, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return target


def restart_appimage(path: str) -> list:
    """the new AppImage starts and waits until this program has ended (--wait-pid: one copy at a time)"""
    args = [path, "--wait-pid", str(os.getpid())]
    cmd = os.environ.get("DBW_UPDATE_RUN")              # (tests: a command that only records the call)
    if cmd:
        subprocess.Popen([cmd] + args)
    else:
        subprocess.Popen(args, start_new_session=True, close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return args


def run_installer(path: str) -> list:
    """starts the installer – quiet, it closes the program (Inno Setup: CloseApplications) and starts it again"""
    args = [path, "/SILENT", "/SUPPRESSMSGBOXES", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS", "/NORESTART"]
    cmd = os.environ.get("DBW_UPDATE_RUN")              # (tests: a command that only records the call)
    if cmd:
        subprocess.Popen([cmd] + args)
    elif sys.platform.startswith("win"):
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(args, creationflags=flags, close_fds=True)
    else:
        raise UpdateError("The installer runs on Windows only")
    return args
