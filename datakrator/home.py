"""The data folder of the program: ~/.datakrator (or DBW_HOME – the portable program: the folder data next to it).

Up to 1.59 the program was DB Workbench and its data was in ~/.dbworkbench. The first time Datakrator starts and
~/.datakrator is not there yet, that folder is copied – connections, workspaces, settings, the window's web storage
(the theme and the other settings of the page), trace baselines, migrations … – without the logs and the caches of
the web view. The old folder stays as it was (an older version still finds its data there); it can be deleted later.
"""
from __future__ import annotations

import os
import shutil

OLD_NAME, NAME = ".dbworkbench", ".datakrator"
_SKIP = {"logs", "Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache", "GrShaderCache",
         "ShaderCache", "Crashpad", "desktop.json"}   # (desktop.json: the lock of a copy that runs – not of this one)


def migrate(old: str, new: str) -> bool:
    """copies the old data folder to the new one when only the old one is there; True when it did"""
    if os.path.exists(new) or not os.path.isdir(old):
        return False
    tmp = f"{new}.copying-{os.getpid()}"
    try:
        shutil.copytree(old, tmp, symlinks=True, ignore=lambda d, names: [n for n in names if n in _SKIP],
                        ignore_dangling_symlinks=True)
        with open(os.path.join(tmp, "MIGRATED.txt"), "w", encoding="utf-8") as f:
            f.write(f"Copied from {old} by Datakrator (formerly DB Workbench). The old folder can be deleted.\n")
        os.rename(tmp, new)                              # (two copies starting at once: one of them wins)
        return True
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False


def default_home(copy_old: bool = True) -> str:
    """DBW_HOME, else ~/.datakrator (made from ~/.dbworkbench the first time – copy_old)"""
    if os.environ.get("DBW_HOME"):
        return os.path.abspath(os.path.expanduser(os.environ["DBW_HOME"]))
    user = os.path.expanduser("~")
    new = os.path.join(user, NAME)
    if copy_old:
        migrate(os.path.join(user, OLD_NAME), new)
    return new
