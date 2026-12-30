"""For the tests with Firebird servers: a database file that a server made belongs to the user of the server
(firebird, root) – as an ordinary user (GitHub Actions: runner) the test can not chmod it itself; then with sudo
(without a password: the runners of GitHub have it), else the test is skipped."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest


def open_to_all(path: str, mode: int = 0o666):
    try:
        os.chmod(path, mode)
        return
    except PermissionError:
        pass
    if shutil.which("sudo"):
        r = subprocess.run(["sudo", "-n", "chmod", f"{mode:o}", path], capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return
    pytest.skip(f"{path} belongs to the user of the Firebird server and can not be opened to the test (no sudo)")
