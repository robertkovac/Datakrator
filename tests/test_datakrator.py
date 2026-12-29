"""Datakrator (1.60): the name, the author, the icons of the program, the installer's way from DB Workbench, the page."""
import os
import re
import struct
import xml.etree.ElementTree as ET

import datakrator
from datakrator.web import about

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "datakrator", "web", "static")


def test_name_and_author():
    assert datakrator.__app_name__ == "Datakrator"
    assert datakrator.__author__ == "Robert Kovač"
    assert "Robert Kovač" in datakrator.__copyright__


def test_about_text_has_the_author():
    r = {"version": "1.60.0", "kind": "source", "shell": "browser", "python": "3", "os": "Linux", "author": "Robert Kovač",
         "paths": {"data": "d", "log": "l", "program": "p"}, "components": []}
    t = about.as_text(r)
    assert t.startswith("Datakrator 1.60.0") and "Author: Robert Kovač" in t


def test_icons_of_the_program():
    for name in ("favicon.svg", "icon.svg", "brand/logo.svg", "brand/icon.svg", "brand/mark.svg", "brand/splash.svg",
                 "brand/wordmark-dark.svg", "brand/wordmark-light.svg"):
        ET.parse(os.path.join(STATIC, name))                         # (well-formed SVG)
    # (read from the headers – the tests need no Pillow: a PNG has its size at byte 16, an ICO a list of its images)
    with open(os.path.join(STATIC, "icon.png"), "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) == (256, 256)
    with open(os.path.join(STATIC, "icon.ico"), "rb") as f:
        data = f.read()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1) and count >= 2
    sizes = {(data[6 + 16 * i] or 256, data[7 + 16 * i] or 256) for i in range(count)}      # (0 means 256)
    assert (16, 16) in sizes and (256, 256) in sizes, sizes
    assert os.path.isfile(os.path.join(ROOT, "branding", "datakrator.icns"))


def test_no_old_name_left_in_the_program():
    hits = []
    for folder, _, files in os.walk(os.path.join(ROOT, "datakrator")):
        if "__pycache__" in folder:
            continue
        for f in files:
            if f.endswith((".py", ".js", ".html", ".css")):
                text = open(os.path.join(folder, f), encoding="utf-8").read()
                for m in re.finditer(r"DB ?Workbench", text):
                    line = text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.start())]
                    if f in ("home.py", "qtmigrate.py") or "1.59" in line or "dbworkbench" in line or "copy_web_storage" in line:
                        continue                                  # (the way from DB Workbench: its old names)
                    if "QSettings" not in line and "Od DB Workbencha" not in line and "From DB Workbench" not in line \
                            and "called <i>DB Workbench" not in line and "imenoval <i>DB Workbench" not in line \
                            and "DBWorkbench.exe" not in line and "stare bližnjice <i>DB Workbench" not in line \
                            and "old <i>DB Workbench" not in line and "Program Files\\DB Workbench" not in line:
                        hits.append(f"{f}: {line.strip()[:100]}")
    assert not hits, hits


def test_installer_goes_from_db_workbench():
    raw = open(os.path.join(ROOT, "tools", "packaging", "datakrator.iss"), "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf"), "UTF-8 with BOM (Inno Setup reads č, š, ž then)"
    s = raw.decode("utf-8-sig")
    assert '#define AppName "Datakrator"' in s and '#define AppExe "Datakrator.exe"' in s
    assert "AppId={{8E1F4C2A-5B7D-4E39-9A61-3C0D2F7B9E45}" in s, "the same AppId: it updates DB Workbench"
    assert 'Name: "{app}\\DBWorkbench.exe"' in s and 'Name: "{autodesktop}\\DB Workbench.lnk"' in s
    assert "WasDbWorkbench and WizardSilent" in s and "HadDbWorkbench := FileExists" in s
    assert "AppPublisher=Robert Kovač" in s
    # the [InstallDelete] section is there also without the Firebird kit
    assert s.index("[InstallDelete]") < s.index("#ifdef WithFirebirdKit\n; the component deselected")


def test_version_info_and_bundle():
    from tools.packaging import make_version_info  # noqa: F401  (imports cleanly)
    t = open(os.path.join(ROOT, "tools", "packaging", "make_version_info.py"), encoding="utf-8").read()
    assert "'CompanyName', 'Robert Kovač'" in t and "LegalCopyright" in t and "'OriginalFilename', 'Datakrator.exe'" in t
    spec = open(os.path.join(ROOT, "tools", "packaging", "datakrator-desktop.spec"), encoding="utf-8").read()
    assert 'name="Datakrator"' in spec and '"Datakrator.app"' in spec and "Robert Kovač" in spec


def test_presentation_page(tmp_path):
    from tools.site import build_site
    build_site.main()
    for path in ("site/index.html", "site/sl/index.html"):
        s = open(os.path.join(ROOT, path), encoding="utf-8").read()
        assert "Robert Kovač" in s and "{{REPO}}/releases/latest" in s and datakrator.__version__ in s
        for ref in re.findall(r'(?:src|href)="((?:\.\./)?(?:img|brand)/[^"]+)"', s):
            rel = ref.replace("../", "")
            base = os.path.join(ROOT, "site") if rel.startswith("img/") else STATIC
            assert os.path.isfile(os.path.join(base, rel)), ref
    assert os.path.isfile(os.path.join(ROOT, "site", "og.png"))


def test_data_folder_is_copied_from_db_workbench(tmp_path, monkeypatch):
    from datakrator import home
    old = tmp_path / ".dbworkbench"
    (old / "logs").mkdir(parents=True)
    (old / "logs" / "desktop.log").write_text("x")
    (old / "webview" / "Cache").mkdir(parents=True)
    (old / "webview" / "Local Storage").mkdir(parents=True)
    (old / "connections.json").write_text('[{"id": "a"}]')
    (old / "desktop.json").write_text("{}")
    monkeypatch.delenv("DBW_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert home.default_home(copy_old=False) == str(tmp_path / ".datakrator")
    assert not (tmp_path / ".datakrator").exists(), "copy_old=False: nothing copied"
    new = home.default_home()
    assert new == str(tmp_path / ".datakrator")
    assert (tmp_path / ".datakrator" / "connections.json").read_text() == '[{"id": "a"}]'
    assert (tmp_path / ".datakrator" / "webview" / "Local Storage").is_dir()
    assert not (tmp_path / ".datakrator" / "logs").exists() and not (tmp_path / ".datakrator" / "webview" / "Cache").exists()
    assert not (tmp_path / ".datakrator" / "desktop.json").exists(), "the lock of a running DB Workbench is not copied"
    assert (tmp_path / ".datakrator" / "MIGRATED.txt").exists()
    assert (old / "connections.json").exists(), "the old folder stays"
    # a second start: the new folder is there – nothing is copied again
    (old / "connections.json").write_text("[]")
    home.default_home()
    assert (tmp_path / ".datakrator" / "connections.json").read_text() == '[{"id": "a"}]'
    # DBW_HOME (the portable program): no copy
    monkeypatch.setenv("DBW_HOME", str(tmp_path / "data"))
    assert home.default_home() == str(tmp_path / "data") and not (tmp_path / "data").exists()


def test_keyring_password_of_db_workbench(tmp_path, monkeypatch):
    import json
    from datakrator.core import config
    store = {("dbworkbench", "c1"): "tajno"}

    class KR:
        @staticmethod
        def get_password(svc, key):
            return store.get((svc, key))

        @staticmethod
        def set_password(svc, key, pw):
            store[(svc, key)] = pw
    monkeypatch.setattr(config, "keyring", KR)
    f = tmp_path / "connections.json"
    f.write_text(json.dumps([{"id": "c1", "save_password": True, "pw_store": "keyring", "params": {}}]))
    monkeypatch.setattr(config, "CONN_FILE", str(f))
    assert config.load_connections()[0]["params"]["password"] == "tajno"
    assert store[("datakrator", "c1")] == "tajno", "copied to the new name"
    assert store[("dbworkbench", "c1")] == "tajno", "the old one stays"
