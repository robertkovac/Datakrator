"""Qt: what DB Workbench (up to 1.59) kept under its own names goes to the names of Datakrator the first time –
the settings (QSettings: window places, the desktop interface) and the web storage of the window
(python -m datakrator.window: the settings of the page). The old ones stay as they were."""
from __future__ import annotations

import os
import shutil

OLD_ORG = "dbworkbench"


def copy_settings(old: tuple, new: tuple):
    """QSettings(*old) → QSettings(*new) when the new ones are empty"""
    from PySide6.QtCore import QSettings
    n = QSettings(*new)
    if n.allKeys():
        return
    o = QSettings(*old)
    for k in o.allKeys():
        n.setValue(k, o.value(k))
    n.sync()


def copy_web_storage(app, old_app_name: str, old_profile: str, new_profile: str):
    """the storage of a QWebEngineProfile of the old names (AppDataLocation/QtWebEngine/<name>) to the new ones"""
    from PySide6.QtCore import QStandardPaths
    loc = QStandardPaths.StandardLocation.AppDataLocation
    new_base = QStandardPaths.writableLocation(loc)
    org, name = app.organizationName(), app.applicationName()
    app.setOrganizationName(OLD_ORG)
    app.setApplicationName(old_app_name)
    try:
        old_base = QStandardPaths.writableLocation(loc)
    finally:
        app.setOrganizationName(org)
        app.setApplicationName(name)
    old = os.path.join(old_base, "QtWebEngine", old_profile)
    new = os.path.join(new_base, "QtWebEngine", new_profile)
    if os.path.isdir(old) and not os.path.exists(new):
        try:
            shutil.copytree(old, new, ignore=shutil.ignore_patterns("Cache", "Code Cache", "GPUCache"))
        except OSError:
            shutil.rmtree(new, ignore_errors=True)
