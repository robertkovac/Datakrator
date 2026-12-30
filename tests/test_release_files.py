"""tools/ci/check_release_files.py and release_notes.py: what the release job checks and writes."""
import io
import os
import struct
import sys
import tarfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ci"))
import check_release_files as C  # noqa: E402
import release_notes as N  # noqa: E402

V = "1.60.0"
MB = 1024 * 1024


def _exe(version, size):
    info = "ProductVersion".encode("utf-16-le") + b"\x00\x00" + f"{version}.0".encode("utf-16-le") + b"\x00\x00"
    return b"MZ" + b"\x00" * 100 + info + b"\x00" * (size - 102 - len(info))


def make(folder, version=V, bad=()):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"Datakrator-Setup-{version}.exe"), "wb") as f:
        f.write(_exe("1.59.0" if "setup-version" in bad else version, 31 * MB))
    with zipfile.ZipFile(os.path.join(folder, f"Datakrator-{version}-portable.zip"), "w") as z:
        z.writestr("Datakrator/Datakrator.exe", _exe(version, 2000))
        z.writestr("Datakrator/portable.txt", "x")
        if "no-kit" not in bad:
            z.writestr("Datakrator/firebird/fbclient.dll", "x")
            z.writestr("Datakrator/firebird/fb25/gbak.exe", "x")
    with open(os.path.join(folder, f"Datakrator-{version}-x86_64.AppImage"), "wb") as f:
        f.write(b"\x7fELF\x02\x01\x01\x00" + (b"XX\x00" if "appimage" in bad else b"AI\x02") + b"\x00" * (61 * MB))
    with tarfile.open(os.path.join(folder, f"Datakrator-{version}-linux-x86_64.tar.gz"), "w:gz") as t:
        data = b"elf"
        ti = tarfile.TarInfo("Datakrator/Datakrator")
        ti.size = len(data)
        t.addfile(ti, io.BytesIO(data))
    with open(os.path.join(folder, f"Datakrator-{version}-macos-arm64.dmg"), "wb") as f:
        f.write(b"\x00" * (41 * MB) + b"koly" + struct.pack(">I", 4) + b"\x00" * 504)


def test_all_right(tmp_path, capsys):
    make(tmp_path)
    assert C.main([str(tmp_path), V]) == 0
    assert "all there and right" in capsys.readouterr().out


def test_without_the_dmg_yet(tmp_path):
    make(tmp_path)
    os.remove(tmp_path / f"Datakrator-{V}-macos-arm64.dmg")
    assert C.main([str(tmp_path), V]) == 1                       # (missing)
    assert C.main([str(tmp_path), V, "--without", "dmg"]) == 0  # (the job release before macOS is done)


def test_what_is_wrong_is_said(tmp_path, capsys):
    make(tmp_path, bad=("setup-version", "no-kit", "appimage"))
    (tmp_path / "Datakrator-1.59.0-portable.zip").write_bytes(b"old")
    assert C.main([str(tmp_path), V]) == 1
    out = capsys.readouterr().out
    assert "its version is 1.59.0.0, not 1.60.0" in out
    assert "Datakrator/firebird/fbclient.dll is missing" in out
    assert "not an AppImage" in out
    assert "not of this version: Datakrator-1.59.0-portable.zip" in out


def test_only_the_dmg(tmp_path):
    make(tmp_path)
    (tmp_path / f"Datakrator-{V}-macos-arm64.dmg").write_bytes(b"\x00" * 1000)
    assert C.main([str(tmp_path), V, "--only", "dmg"]) == 1
    assert C.main([str(tmp_path), V, "--only", "setup"]) == 0


def test_release_notes_from_readme():
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    import datakrator
    t = N.notes(datakrator.__version__, readme)
    assert t.startswith(f"### Novo v {datakrator.__version__}")
    assert "**Novo v" not in t, "only this version"
    assert f"Datakrator-Setup-{datakrator.__version__}.exe" in t and "SHA256SUMS.txt" in t
    assert N.section(readme, "0.0.1") == ""


def test_section_short_and_long_version():
    r = "**Novo v 1.60 – a**\n* x\n\n**Novo v 1.6 – b**\n* y\n**Novo v 1.59 – c**\n* z\n"
    assert N.section(r, "1.60.0").splitlines() == ["**Novo v 1.60 – a**", "* x"]
    assert N.section(r, "1.6.0").splitlines() == ["**Novo v 1.6 – b**", "* y"]
    assert N.section(r, "1.59").startswith("**Novo v 1.59")
