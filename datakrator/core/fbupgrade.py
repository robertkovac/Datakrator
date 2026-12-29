"""Upgrade a Firebird database file to a newer ODS (Tools ▸ Upgrade a Firebird database file…).

A newer Firebird never opens the files of an older one in place – the way is a backup with a Firebird that opens the
old file and a restore with the newer one (gbak -b, then gbak -c). Both run without a server (embedded): the file is
read by the engine of the tool, not through a server. The old file stays as it is; the new one is a new file.

Which Firebird does what – they are found here (nothing is installed):
  * the Firebird kit of the program (Windows): gbak of Firebird 5 with the engines of Firebird 5 and 3 – it backs up
    files of Firebird 3, 4, 5 and restores them as ODS 13.1;
  * Firebird 2.5 in the kit (firebird/fb25: gbak + fbembed) – it backs up files of Firebird 1.5 – 2.5 (ODS 10, 11);
  * DBW_FB_TOOLS: more Firebird folders (separated by the path separator) – their gbak and engine;
  * the Firebird installed on this computer (gbak on the PATH, Program Files\\Firebird, /opt/firebird, /usr/bin).
Each folder is asked for its version (gbak -z); its engines say which ODS it opens.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from ..drivers import firebird as fbm

EXE = ".exe" if sys.platform.startswith("win") else ""
# the ODS that the engine of each Firebird opens (the newest is the one its restore makes)
ODS_OF = {2: ["10.0", "10.1", "11.0", "11.1", "11.2"], 3: ["12.0"], 4: ["13.0"], 5: ["13.0", "13.1"]}
_VERSION_CACHE: dict = {}


class UpgradeError(Exception):
    pass


def _vt(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def _gbak_in(root: str) -> str | None:
    for p in (os.path.join(root, "gbak" + EXE), os.path.join(root, "bin", "gbak" + EXE)):
        if os.path.isfile(p):
            return p
    return None


def _env(root: str | None) -> dict:
    env = dict(os.environ)
    if root:
        env["FIREBIRD"] = root
        if sys.platform.startswith("win"):
            env["PATH"] = os.pathsep.join([root, os.path.join(root, "plugins"), env.get("PATH", "")])
        else:
            lib = os.path.join(root, "lib")
            env["LD_LIBRARY_PATH"] = os.pathsep.join(x for x in (lib, env.get("LD_LIBRARY_PATH", "")) if x)
            if sys.platform == "darwin":
                env["DYLD_LIBRARY_PATH"] = lib
    # POSIX: the default lock folder of Firebird (/tmp/firebird) may belong to another user (the server) – then a
    # folder of our own (a server that has the file open holds it exclusively anyway: the embedded gbak can not open it)
    if not sys.platform.startswith("win") and "FIREBIRD_LOCK" not in env:
        d = "/tmp/firebird"
        if os.path.isdir(d) and not os.access(d, os.W_OK | os.X_OK):
            own = os.path.join(tempfile.gettempdir(), f"dbw-firebird-{os.getuid()}")
            os.makedirs(own, exist_ok=True)
            env["FIREBIRD_LOCK"] = own
    return env


def gbak_version(gbak: str, root: str | None) -> tuple | None:
    """(major, minor, text) of a gbak – 'gbak version WI-V5.0.4.1812 Firebird 5.0'"""
    key = (gbak, root)
    if key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    try:
        r = subprocess.run([gbak, "-z"], capture_output=True, text=True, timeout=20, env=_env(root),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        out = ""
    m = re.search(r"[A-Z]{2}-[VT](\d+)\.(\d+)\.(\d+)\.(\d+)", out)
    v = (int(m.group(1)), int(m.group(2)), m.group(0)) if m else None
    _VERSION_CACHE[key] = v
    return v


def _engines_ods(root: str, major: int) -> list:
    """the ODS of the engines in a folder: its own, plus Engine12 / Engine13 put next to it (the kit)"""
    ods = list(ODS_OF.get(major, []))
    plugins = os.path.join(root, "plugins")
    if major >= 4 and (glob.glob(os.path.join(plugins, "*ngine12*")) or glob.glob(os.path.join(plugins, "libEngine12*"))):
        ods.append("12.0")
    return sorted(set(ods), key=_vt)


def find_tools() -> list:
    """the Firebird folders with a gbak, each: name, root, gbak, version, ods (what its engine opens), source"""
    found, seen = [], set()

    def add(root, gbak, source, name=None, ods=None):
        if not gbak or os.path.normcase(os.path.abspath(gbak)) in seen:
            return
        v = gbak_version(gbak, root)
        if not v:
            return
        seen.add(os.path.normcase(os.path.abspath(gbak)))
        found.append({"name": name or f"Firebird {v[0]}.{v[1]}", "root": root, "gbak": gbak, "version": v[2],
                      "major": v[0], "ods": ods or (_engines_ods(root, v[0]) if root else list(ODS_OF.get(v[0], []))),
                      "source": source})

    kit = fbm.fb_kit()
    if kit:
        add(kit["root"], _gbak_in(kit["root"]), "kit", "Firebird kit of the program", kit.get("ods") or None)
        legacy = os.path.join(kit["root"], "fb25")
        if os.path.isdir(legacy):
            add(legacy, _gbak_in(legacy), "kit", "Firebird 2.5 of the kit", ODS_OF[2])
    for root in filter(None, os.environ.get("DBW_FB_TOOLS", "").split(os.pathsep)):
        add(root, _gbak_in(root), "DBW_FB_TOOLS")
    cands = [shutil.which("gbak"), shutil.which("gbak-fb")]
    if sys.platform.startswith("win"):
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                cands += sorted(glob.glob(os.path.join(base, "Firebird", "*", "gbak.exe")), reverse=True)
                cands += sorted(glob.glob(os.path.join(base, "Firebird", "*", "bin", "gbak.exe")), reverse=True)
    else:
        cands += ["/opt/firebird/bin/gbak", "/usr/bin/gbak", "/usr/local/firebird/bin/gbak",
                  "/Library/Frameworks/Firebird.framework/Resources/bin/gbak"]
    for g in filter(None, cands):
        if os.path.isfile(g):
            root = os.path.dirname(os.path.dirname(g)) if os.path.basename(os.path.dirname(g)) == "bin" else os.path.dirname(g)
            # (the gbak of the distribution – /usr/bin – has no Firebird folder of its own)
            add(None if root in ("/usr", "/usr/local") else root, g, "installed")
    return found


def plan(src: str, tools: list | None = None) -> dict:
    """who backs up the file, who restores it, to which ODS – or why it can not be done"""
    ods = fbm.read_ods(src)
    if not ods:
        raise UpgradeError(f"{src} is not a Firebird database file (or it can not be read here)")
    tools = find_tools() if tools is None else tools
    if not tools:
        raise UpgradeError("No Firebird with gbak was found – the Firebird kit of the program (Windows) or an installed "
                           "Firebird is needed")
    restore = max(tools, key=lambda t: (max(_vt(o) for o in t["ods"]), t["source"] == "kit"))
    target = max(restore["ods"], key=_vt)
    full = ods if "." in ods else None

    def opens(t):
        return any(o == ods or (full is None and o.split(".")[0] == ods) for o in t["ods"])
    backup = next((t for t in sorted(tools, key=lambda t: t["source"] != "kit") if opens(t)), None)
    made = fbm.ods_label(ods)
    if _vt(ods if "." in ods else ods + ".99") >= _vt(target):
        raise UpgradeError(f"The file is {made} – the newest Firebird here makes ODS {target}: nothing to upgrade")
    if not backup:
        raise UpgradeError(f"The file is {made}, and no Firebird here opens it: "
                           + ("Firebird 2.5 is needed (the kit of the Windows program has it)." if ods.startswith(("10", "11"))
                              else f"{fbm.ODS_MADE_BY.get(ods, 'its Firebird')} is needed."))
    return {"ods": ods, "made_by": made, "target": target, "target_label": fbm.ods_label(target),
            "backup": {k: backup[k] for k in ("name", "version", "gbak", "root")},
            "restore": {k: restore[k] for k in ("name", "version", "gbak", "root")}}


def default_target(src: str, target_ods: str) -> str:
    base, ext = os.path.splitext(src)
    tag = {"13.1": "fb5", "13.0": "fb4", "12.0": "fb3"}.get(target_ods, "new")
    out = f"{base}_{tag}{ext or '.fdb'}"
    n = 2
    while os.path.exists(out):
        out = f"{base}_{tag}_{n}{ext or '.fdb'}"
        n += 1
    return out


def _run(cmd: list, root, progress, what: str):
    """one gbak, its lines into the log of the run (-v), cancel stops it"""
    shown = [c if i == 0 or cmd[i - 1] != "-password" else "***" for i, c in enumerate(cmd)]
    progress.log(f"{what}: {' '.join(shown)}")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=_env(root), text=True,
                         encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    progress.drivers = []
    tail, n = [], 0
    try:
        for line in p.stdout:
            line = line.rstrip()
            if not line:
                continue
            tail = (tail + [line])[-20:]
            n += 1
            m = re.search(r"(?:writing data for table|restoring data for table|writing table|restoring table) (\S+)", line, re.I)
            if m:
                progress.set_phase(f"{what}: {m.group(1).strip('\"')}")
            if n % 25 == 0 or re.search(r"error|failed|unsupported|gbak:\s*ERROR", line, re.I):
                progress.log(line, "error" if "ERROR" in line else "info")
            if progress.cancelled:
                p.kill()
                break
    finally:
        rc = p.wait()
    if progress.cancelled:
        progress.check()
    if rc != 0:
        # the cause, not gbak's closing line ("Exiting before completion due to errors")
        lines = [re.sub(r"^gbak:\s*(ERROR:)?", "", ln).strip() for ln in tail]
        cause = [ln for ln in lines if ln and not re.search(r"exiting before completion|^-?\s*$", ln, re.I)]
        errs = [ln for ln in cause if not ln.startswith(("readied", "opened file", "transportable"))][-3:]
        msg = " – ".join(errs) if errs else (lines[-1] if lines else f"exit {rc}")
        raise UpgradeError(f"{what} failed: {msg}")
    progress.log(f"{what}: done ({n} lines of gbak)")


def run(progress, src: str, dst: str, user: str = "SYSDBA", password: str = "", page_size: int | None = None) -> dict:
    """backup with the Firebird that opens src, restore with the newest one into dst (a new file)"""
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    if os.path.normcase(src) == os.path.normcase(dst):
        raise UpgradeError("The new file must be another file – the old one stays as it is")
    if os.path.exists(dst):
        raise UpgradeError(f"{dst} exists already")
    progress.set_phase("Looking for Firebird")
    pl = plan(src)
    progress.log(f"{os.path.basename(src)}: {pl['made_by']} → {pl['target_label']}")
    progress.log(f"Backup: {pl['backup']['name']} ({pl['backup']['version']}); restore: {pl['restore']['name']} ({pl['restore']['version']})")
    auth = ["-user", user or "SYSDBA"] + (["-password", password] if password else [])
    fbk = dst + ".fbk.part"
    t0 = time.time()
    try:
        progress.item("backup", name="Backup (gbak -b)", state="run")
        _run([pl["backup"]["gbak"], "-b", "-g", "-v", *auth, src, fbk], pl["backup"]["root"], progress, "Backup")
        progress.item("backup", state="ok", msg=f"{os.path.getsize(fbk) / 1048576:.1f} MB")
        progress.item("restore", name="Restore (gbak -c)", state="run")
        extra = ["-page_size", str(page_size)] if page_size else []
        _run([pl["restore"]["gbak"], "-c", "-v", *extra, *auth, fbk, dst], pl["restore"]["root"], progress, "Restore")
        got = fbm.read_ods(dst)
        if got != pl["target"]:
            raise UpgradeError(f"The new file is {fbm.ods_label(got) or 'not readable'}, not ODS {pl['target']}")
        progress.item("restore", state="ok", msg=fbm.ods_label(got))
    except BaseException:
        progress.item("backup", state="error") if progress.items.get("backup", {}).get("state") == "run" else None
        progress.item("restore", state="error") if progress.items.get("restore", {}).get("state") == "run" else None
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        raise
    finally:
        if os.path.exists(fbk):
            try:
                os.remove(fbk)
            except OSError:
                pass
    progress.log(f"{dst}: {fbm.ods_label(got)}, {os.path.getsize(dst) / 1048576:.1f} MB – {time.time() - t0:.1f} s", "ok")
    return {"src": src, "dst": dst, "ods": got, "label": fbm.ods_label(got), "from": pl["made_by"],
            "size": os.path.getsize(dst), "seconds": round(time.time() - t0, 1)}
