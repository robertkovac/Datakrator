"""tools/ci/check_glibc.py: the newest glibc that the ELF files of a folder need (the AppImage and older systems)."""
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "ci"))
import check_glibc as G  # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("objdump"),
                                reason="Linux with objdump")


def test_newest_glibc_and_the_limit(tmp_path, capsys):
    ls = shutil.which("ls")
    shutil.copy(ls, tmp_path / "prog")
    (tmp_path / "notes.txt").write_text("not a program")
    v = G.needs(str(tmp_path / "prog"))
    assert v and G._ver(v) >= (2, 2)
    assert G.main([str(tmp_path), "--max", "99.0"]) == 0
    assert f"the newest glibc they need: {v}" in capsys.readouterr().out
    assert G.main([str(tmp_path), "--max", "2.0"]) == 1
    assert "would not start on older systems" in capsys.readouterr().out


def test_no_programs(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert G.main([str(tmp_path), "--max", "2.35"]) == 1


def test_versions_compare_as_numbers():
    assert G._ver("2.38") > G._ver("2.4") and G._ver("2.3.4") > G._ver("2.3")
