"""Persistent settings: saved connections, recent files, UI options."""
from __future__ import annotations

import base64
import json
import os
import uuid

# the data of the program (connections, workspace, settings …): ~/.datakrator – or DBW_HOME (the portable program:
# the folder data next to it, set by datakrator.desktop before this module is loaded)
from ..home import default_home  # noqa: E402

CONFIG_DIR = default_home()      # (~/.datakrator; the first time copied from ~/.dbworkbench of DB Workbench)
CONN_FILE = os.path.join(CONFIG_DIR, "connections.json")
SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")

try:  # optional secure storage
    import keyring  # type: ignore
except Exception:  # pragma: no cover
    keyring = None
if os.environ.get("DBW_NO_KEYRING"):      # (the portable program: the passwords go with its data, not to this computer)
    keyring = None

_KEYRING_SERVICE = "datakrator"
_KEYRING_OLD = "dbworkbench"          # (DB Workbench, up to 1.59: a password found only there is copied over)


def _ensure_dir():
    os.makedirs(CONFIG_DIR, exist_ok=True)


def _obf(s: str) -> str:
    return "b64:" + base64.b64encode(s.encode("utf-8")).decode("ascii")


def _deobf(s: str) -> str:
    if s.startswith("b64:"):
        return base64.b64decode(s[4:]).decode("utf-8")
    return s


def load_connections() -> list:
    try:
        with open(CONN_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    for c in data:
        c.setdefault("id", str(uuid.uuid4()))
        p = c.get("params", {})
        if c.get("save_password"):
            if c.get("pw_store") == "keyring" and keyring is not None:
                try:
                    pw = keyring.get_password(_KEYRING_SERVICE, c["id"])
                    if pw is None:
                        pw = keyring.get_password(_KEYRING_OLD, c["id"])
                        if pw is not None:
                            keyring.set_password(_KEYRING_SERVICE, c["id"], pw)
                    p["password"] = pw or ""
                except Exception:
                    p["password"] = ""
            elif "password" in p:
                p["password"] = _deobf(p["password"])
    return data


def save_connections(conns: list):
    _ensure_dir()
    out = []
    for c in conns:
        c = json.loads(json.dumps(c, default=str))
        p = c.setdefault("params", {})
        pw = p.pop("password", "") or ""
        c.pop("pw_store", None)
        if c.get("save_password") and pw:
            stored = False
            if keyring is not None:
                try:
                    keyring.set_password(_KEYRING_SERVICE, c["id"], pw)
                    c["pw_store"] = "keyring"
                    stored = True
                except Exception:
                    pass
            if not stored:
                p["password"] = _obf(pw)
        out.append(c)
    with open(CONN_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(s: dict):
    _ensure_dir()
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)


def new_connection(driver_key: str, name: str = "") -> dict:
    return {"id": str(uuid.uuid4()), "name": name, "driver": driver_key, "params": {},
            "save_password": False, "autocommit": True, "color": ""}


# ------------------------------------------------------------------ workspaces (open tabs, queries …)
WORKSPACE_FILE = os.path.join(CONFIG_DIR, "workspaces.json")


def load_workspaces() -> dict:
    try:
        with open(WORKSPACE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("current", None)
            data.setdefault("saved", {})
            return data
    except (OSError, ValueError):
        pass
    return {"current": None, "saved": {}}


def save_workspaces(data: dict):
    _ensure_dir()
    tmp = WORKSPACE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, WORKSPACE_FILE)


PARAM_SETS_FILE = os.path.join(CONFIG_DIR, "param_sets.json")
MAX_RECENT_SETS = 60


def load_param_sets() -> list:
    """[{id, name|None, values: {NAME: {value, type}}, used, count}] – newest first"""
    try:
        with open(PARAM_SETS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [s for s in data if isinstance(s, dict) and isinstance(s.get("values"), dict)]
    except (OSError, ValueError):
        pass
    return []


def save_param_sets(sets: list):
    _ensure_dir()
    tmp = PARAM_SETS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sets, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PARAM_SETS_FILE)


def _norm_values(values: dict) -> dict:
    return {str(k).upper(): {"value": "" if (v or {}).get("value") is None else str(v.get("value")), "type": (v or {}).get("type") or "auto"}
            for k, v in (values or {}).items()}


def store_param_set(values: dict, name=None, now: str = "") -> list:
    """remember a set of parameter values (the same values again only move it to the top; a name keeps it for good)"""
    import uuid
    sets = load_param_sets()
    vals = _norm_values(values)
    name = (name or "").strip() or None
    same = next((s for s in sets if s["values"] == vals and (name is None or s.get("name") in (None, name))), None)
    if same is None and name:
        same = next((s for s in sets if s.get("name") == name), None)
    if same:
        sets.remove(same)
        same.update(values=vals, used=now, count=int(same.get("count") or 0) + 1)
        if name:
            same["name"] = name
    else:
        same = {"id": uuid.uuid4().hex[:12], "name": name, "values": vals, "used": now, "count": 1}
    sets.insert(0, same)
    recent = [s for s in sets if not s.get("name")]
    for s in recent[MAX_RECENT_SETS:]:
        sets.remove(s)
    save_param_sets(sets)
    return sets


def update_param_set(set_id: str, name=None, delete=False) -> list:
    sets = load_param_sets()
    for s in list(sets):
        if s.get("id") == set_id:
            if delete:
                sets.remove(s)
            else:
                s["name"] = (name or "").strip() or None
    save_param_sets(sets)
    return sets


RECENT_FILES_FILE = os.path.join(CONFIG_DIR, "recent_files.json")
MAX_RECENT_FILES = 15


def load_recent_files() -> list:
    try:
        with open(RECENT_FILES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [p for p in data if isinstance(p, str)]
    except (OSError, ValueError):
        pass
    return []


def touch_recent_file(path: str, remove: bool = False) -> list:
    files = [p for p in load_recent_files() if os.path.normcase(p) != os.path.normcase(path)]
    if not remove:
        files.insert(0, path)
    files = files[:MAX_RECENT_FILES]
    _ensure_dir()
    tmp = RECENT_FILES_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(files, f, ensure_ascii=False, indent=1)
    os.replace(tmp, RECENT_FILES_FILE)
    return files
