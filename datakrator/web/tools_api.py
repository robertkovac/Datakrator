"""API of the Tools menu (schema compare, data compare, data pump, search in database).

A tool runs in a background thread on its own connections (opened with the settings of the saved connection and the
password used for it in this session), so that the user's tabs keep working and their transactions are not mixed
with the tool's. The browser starts a job, polls its progress (items, counters, log) and reads the result at the end.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time

from ..core import backup, datacmp, fbk, datapump, dbsearch, dbtools as T, schemacmp, structsearch
from ..core import model as M


TOOLS = ("schema", "datacmp", "pump", "search")


def _safe_close(s):
    try:
        s.close()
    except Exception:      # noqa: BLE001
        pass


class ToolsApi:
    MAX_JOBS = 12

    # ------------------------------------------------------------------ helpers
    def _jobs(self) -> dict:
        if not hasattr(self, "_tool_jobs"):
            self._tool_jobs = {}
            self._tool_lock = threading.Lock()
        return self._tool_jobs

    def _tool_params(self, cid):
        s = self.sessions.get(cid)
        if s is None:
            raise self._err("Unknown connection")
        if not s.connected:
            raise self._err(f"Connect to '{s.cfg.get('name')}' first")
        params = dict(getattr(s, "params", None) or s.cfg.get("params") or {})
        return s.cfg, params

    def _err(self, msg):
        from .server import ApiError as E
        return E(msg)

    def _open(self, cid, extra=None):
        cfg, params = self._tool_params(cid)
        if extra:
            params.update(extra)
        return T.open_copy(cfg, params, autocommit=False)

    def _job(self, jid):
        j = self._jobs().get(jid)
        if j is None:
            raise self._err("The tool run is no longer available")
        return j

    def _start(self, tool, title, fn, conns: list, cfg: dict, extra=None, params=None):
        jobs = self._jobs()
        with self._tool_lock:
            done = [k for k, j in jobs.items() if j["progress"].done]
            for k in done[:max(0, len(jobs) - self.MAX_JOBS)]:
                jobs.pop(k, None)
        p = T.Progress(title)
        jid = secrets.token_hex(8)
        job = {"id": jid, "tool": tool, "progress": p, "cfg": cfg, "conns": conns, "created": time.time(), **(extra or {})}
        jobs[jid] = job
        cids = list(conns)

        def work(progress):
            ds = []
            progress.drivers = ds          # a cancel interrupts their running statement
            try:
                for c in cids:
                    progress.set_phase("Connecting")
                    ds.append(self._open(c, (params or {}).get(c)))
                return fn(progress, *ds)
            finally:
                for d in ds:
                    T.close_quietly(d)
        T.run_in_thread(p, work)
        return {"job": jid}

    # ------------------------------------------------------------------ catalogue
    def api_tools_tables(self, body):
        """tables of a connection with columns, key and foreign keys (for the steps that choose tables)"""
        s = self.sess(body["conn"])
        schema = body.get("schema") or None
        out = []
        with s.lock:
            d = s.driver
            try:
                for name, t in T.read_tables(d, schema):
                    if isinstance(t, Exception):
                        out.append({"name": name, "error": str(t)})
                        continue
                    out.append({"name": name, "pk": t.pk,
                                "columns": [{"name": c.name, "type": c.type, "pk": c.pk, "nullable": c.nullable,
                                             "computed": bool(c.computed), "autoinc": c.autoinc, "fam": t.types[c.name.upper()].fam}
                                            for c in t.columns],
                                "fks": [{"name": f.name, "columns": f.columns, "ref_table": f.ref_table} for f in t.fks]})
            finally:
                T.end_read(d)
        return {"tables": out, "dialect": d.dialect, "schemas": self._schemas(s), "types": [t for t in d.object_types if t != M.INDEX],
                "type_labels": {t: M.TYPE_LABELS.get(t, t) for t in d.object_types}}

    def _schemas(self, s):
        d = s.driver
        if not d.supports_schemas:
            return None
        try:
            default = d.default_schema() if callable(d.default_schema) else d.default_schema
            return {"list": s.meta.schemas(), "default": default}
        except Exception:      # noqa: BLE001
            return None

    def api_tools_count(self, body):
        """number of rows of tables (shown in the table lists, read after the list itself)"""
        s = self.sess(body["conn"])
        schema = body.get("schema") or None
        out = {}
        with s.lock:
            for n in body.get("tables") or []:
                out[n] = T.count_rows(s.driver, n, schema, "")
        return {"counts": out}

    # ------------------------------------------------------------------ import from a file
    def api_tools_import_source(self, body):
        """a workbook or a CSV file as a temporary connection (not saved, not in the navigator) – the source of the
        import, which then runs as a data pump"""
        import hashlib
        from .server import WebSession
        path = os.path.abspath(os.path.expanduser((body.get("path") or "").strip().strip('"')))
        if not os.path.isfile(path):
            raise self._err(f"The file {path} does not exist")
        low = path.lower()
        if low.endswith((".csv", ".tsv", ".txt", ".tab")):
            driver = "csv"
            params = {"folder": os.path.dirname(path), "only": os.path.basename(path), "delimiter": body.get("delimiter") or "auto",
                      "encoding": body.get("encoding") or "auto", "header": body.get("header") or "auto"}
        elif low.endswith((".xlsx", ".xlsm", ".ods", ".xls")):
            driver = "excel"
            header = body.get("header") or "auto"
            params = {"file": path, "header": header if header in ("auto", "first row", "none") else "auto"}
        else:
            raise self._err("Choose a workbook (.xlsx, .xlsm, .ods, .xls) or a CSV / TSV file")
        cid = "import-" + hashlib.sha1(json.dumps([path, params], sort_keys=True).encode()).hexdigest()[:16]
        old = self.sessions.get(cid)
        if old is not None:
            _safe_close(old)
        cfg = {"id": cid, "name": os.path.basename(path), "driver": driver, "params": params, "transient": True, "autocommit": True}
        s = WebSession(cfg)
        self.sessions[cid] = s
        try:
            self.api_connect({"id": cid})
        except Exception:
            self.sessions.pop(cid, None)
            raise
        d = s.driver
        return {"id": cid, "name": cfg["name"], "driver": driver, "errors": list(getattr(d, "load_errors", []) or []),
                "tables": {k: {"source": v.get("source"), "rows": v.get("rows")} for k, v in d.tables_info.items()}}

    # ------------------------------------------------------------------ plans (no changes)
    def api_tools_plan(self, body):
        tool = body.get("tool")
        cfg = body.get("cfg") or {}
        src = self._open(body["source"])
        dst = self._open(body["target"]) if body.get("target") else None
        try:
            if tool == "pump":
                return datapump.public_plan(datapump.plan(src, dst, cfg, count=bool(body.get("count", True))))
            if tool == "datacmp":
                return datacmp.plan(src, dst, cfg)
            raise self._err("Unknown tool")
        finally:
            T.close_quietly(src)
            T.close_quietly(dst)

    # ------------------------------------------------------------------ runs
    def api_tools_start(self, body):
        tool = body.get("tool")
        cfg = body.get("cfg") or {}
        s_id, t_id = body.get("source"), body.get("target")
        names = {k: self.sessions[k].cfg.get("name") for k in (s_id, t_id) if k in self.sessions}
        if tool == "schema":
            return self._start(tool, f"Schema compare {names.get(s_id)} → {names.get(t_id)}",
                               lambda p, a, b: schemacmp.compare(p, a, b, cfg), [s_id, t_id], cfg)
        if tool == "datacmp":
            return self._start(tool, f"Data compare {names.get(s_id)} → {names.get(t_id)}",
                               lambda p, a, b: datacmp.compare(p, a, b, cfg), [s_id, t_id], cfg)
        if tool == "pump":
            if s_id == t_id and (cfg.get("source_schema") or None) == (cfg.get("target_schema") or None):
                tables = {(t.get("target") or t["source"]).upper() for t in cfg.get("tables") or []}
                if any(t["source"].upper() in tables for t in cfg.get("tables") or []):
                    raise self._err("Source and target are the same tables – choose another target database, schema or table names")
            return self._start(tool, f"Data pump {names.get(s_id)} → {names.get(t_id)}",
                               lambda p, a, b: datapump.run(p, a, b, cfg), [s_id, t_id], cfg)
        if tool == "structsearch":
            return self._start(tool, f"Search in the structure of {names.get(s_id)}", lambda p, a: structsearch.search(p, a, cfg), [s_id], cfg)
        if tool == "backup" and cfg.get("format") == "fbk":
            scfg, params = self._tool_params(s_id)
            if scfg.get("driver") != "firebird":
                raise self._err("The Firebird backup format is only for Firebird databases")
            opts = dict(cfg.get("options") or {}, path=cfg.get("path") or "", zip=bool(cfg.get("zip")))
            return self._start(tool, f"Backup of {names.get(s_id)}", lambda p: fbk.backup(p, params, opts, names.get(s_id) or ""),
                               [], cfg)
        if tool == "restore" and cfg.get("format") == "fbk":
            return self._fbk_restore(s_id, cfg, names.get(s_id))
        if tool == "backup":
            snap = {}
            s = self.sessions.get(s_id)
            if s and s.cfg.get("driver") == "firebird" and (cfg.get("options") or {}).get("snapshot", True):
                snap = {s_id: {"isolation": "snapshot"}}       # the data of all tables as at one moment
            return self._start(tool, f"Backup of {names.get(s_id)}", lambda p, a: backup.backup(p, a, cfg, names.get(s_id) or ""),
                               [s_id], cfg, params=snap)
        if tool == "restore":
            s = self.sessions.get(s_id)
            if s and s.connected and s.driver.dialect == "firebird":
                # this program's own connection to the database: its transaction ended, not counted as another user
                with s.lock:
                    for rid in list(s.results):
                        T._try(lambda: s.close_result(rid), None)
                    T._try(s.driver.commit, None)
                    own = T._try(lambda: s.driver.scalar("SELECT CURRENT_CONNECTION FROM RDB$DATABASE"), None)
                    T._try(s.driver.commit, None)
                cfg = dict(cfg, own_attachments=[own])
            return self._start(tool, f"Restore into {names.get(s_id)}", lambda p, a: backup.restore(p, a, cfg), [s_id], cfg)
        if tool == "search":
            return self._start(tool, f"Search in {names.get(s_id)}", lambda p, a: dbsearch.search(p, a, cfg), [s_id], cfg)
        raise self._err("Unknown tool")

    def api_tools_status(self, body):
        j = self._job(body["job"])
        snap = j["progress"].snapshot(int(body.get("since") or 0))
        snap["tool"] = j["tool"]
        if snap["done"] and body.get("result"):
            snap["result"] = self._public_result(j)
        return snap

    def _public_result(self, j):
        r = j["progress"].result
        if r is None:
            return None
        if isinstance(r, dict):
            return {k: v for k, v in r.items() if not k.startswith("_")}
        return r

    def api_tools_result(self, body):
        j = self._job(body["job"])
        if not j["progress"].done:
            raise self._err("The tool is still running")
        return {"result": self._public_result(j), "error": j["progress"].error}

    # ------------------------------------------------------------------ Firebird: ODS of a file, upgrade
    def api_firebird_ods(self, body):
        """the ODS of a database file (the connection dialog): who made it, who opens it here, can it be upgraded"""
        from ..core import fbupgrade as U
        from ..drivers import firebird as fbm
        path = str(body.get("path") or "").strip().strip('"')
        remote = bool(str(body.get("host") or "").strip()) and not body.get("embedded")
        ods = fbm.read_ods(path) if path and os.path.isfile(path) else None
        if not ods:
            return {"ods": None}
        out = {"ods": ods, "label": fbm.ods_label(ods), "made_by": fbm.ODS_MADE_BY.get(ods, ""),
               "opened_by": fbm.ODS_OPENED_BY.get(ods, ""), "remote": remote}
        if not remote:
            # without a server the engine next to the client library opens it: the kit, else the installed Firebird
            kit = fbm.fb_kit()
            if kit and (fbm._CLIENT is None or fbm._KIT):
                out["engine"], out["opens"] = "the Firebird kit of the program", ods in (kit.get("ods") or [])
            else:
                inst = next((t for t in U.find_tools() if t["source"] == "installed"), None)
                if inst:
                    out["engine"], out["opens"] = f"the Firebird of this computer ({inst['name']})", ods in inst["ods"]
        try:
            pl = U.plan(path)
            out["upgrade"] = {"target": pl["target"], "label": pl["target_label"]}
        except U.UpgradeError:
            out["upgrade"] = None
        return out

    def api_firebird_upgrade_plan(self, body):
        from ..core import fbupgrade as U
        src = str(body.get("src") or "").strip().strip('"')
        try:
            pl = U.plan(src)
        except U.UpgradeError as e:
            return {"error": str(e)}
        pl["dst"] = U.default_target(src, pl["target"])
        pl["tools"] = [{k: t[k] for k in ("name", "version", "ods", "source")} for t in U.find_tools()]
        return pl

    def api_firebird_upgrade_start(self, body):
        from ..core import fbupgrade as U
        src = str(body.get("src") or "").strip().strip('"')
        dst = str(body.get("dst") or "").strip().strip('"')
        if not src or not dst:
            raise self._err("Choose the file and the new file")
        jobs = self._jobs()
        p = T.Progress("Upgrade " + os.path.basename(src))
        jid = secrets.token_hex(8)
        jobs[jid] = {"id": jid, "tool": "fbupgrade", "progress": p, "cfg": {}, "conns": [], "created": time.time()}

        def work(progress):
            try:
                r = U.run(progress, src, dst, str(body.get("user") or "SYSDBA"), str(body.get("password") or ""),
                          int(body["page_size"]) if body.get("page_size") else None)
            except U.UpgradeError as e:
                raise RuntimeError(str(e)) from e
            self.__dict__.setdefault("_saved_files", set()).add(os.path.abspath(r["dst"]))
            return r
        T.run_in_thread(p, work)
        return {"job": jid}

    def api_tools_cancel(self, body):
        j = self._job(body["job"])
        p = j["progress"]
        p.cancelled = True
        threading.Thread(target=p.interrupt, daemon=True).start()     # a driver's cancel may take a moment
        return {"ok": True}

    def api_tools_sync(self, body):
        """data compare → make the target like the source (applied, or as a script)"""
        j = self._job(body["job"])
        if j["tool"] != "datacmp" or not j["progress"].done or not isinstance(j["progress"].result, dict):
            raise self._err("Compare the data first")
        res = j["progress"].result
        cfg = dict(body.get("cfg") or {})
        cfg.setdefault("source_schema", j["cfg"].get("source_schema"))
        cfg.setdefault("target_schema", j["cfg"].get("target_schema"))
        s_id, t_id = j["conns"]
        title = "Synchronisation script" if cfg.get("script") else "Synchronising the data"
        return self._start("datasync", title, lambda p, a, b: datacmp.sync(p, a, b, res, cfg), [s_id, t_id], cfg)

    # ------------------------------------------------------------------ backup / restore
    def _fbk_restore(self, s_id, cfg, name):
        """a Firebird backup replaces the database of the connection: this program's own connection is closed first
        (the server replaces a database only when nobody is attached) and opened again afterwards"""
        scfg, params = self._tool_params(s_id)
        if scfg.get("driver") != "firebird":
            raise self._err("A Firebird backup (.fbk) can only be restored into a Firebird database")
        s = self.sessions[s_id]
        with s.lock:
            s.close()
        opts = dict(cfg.get("options") or {}, target="replace")
        path = cfg.get("path") or ""

        def run(progress):
            try:
                try:
                    r = fbk.restore(progress, params, opts, path)
                except RuntimeError as e:
                    if "might be in use" in str(e) or "in use" in str(e).lower():
                        raise RuntimeError(f"The database is used by other connections (other programs or users) – "
                                           f"the server replaces it only when nobody is connected. ({e})") from e
                    raise RuntimeError(f"{e} The database '{name}' is not complete – repeat the restore (with a complete "
                                       "backup) before using it.") from e
            finally:
                try:
                    with s.lock:
                        if not s.connected:
                            self.api_connect({"id": s_id, "password": params.get("password")})
                    progress.log(f"Connected to '{name}' again")
                except Exception as e:      # noqa: BLE001
                    progress.log(f"Could not connect to '{name}' again: {e}", "warn")
            r["reconnected"] = s.connected
            return r
        return self._start("restore", f"Restore into {name}", run, [], cfg)

    def api_tools_dumpinfo(self, body):
        """what a dump file contains"""
        path = str(body.get("path") or "")
        try:
            is_fbk = os.path.isfile(path) and fbk.fbk_in(path)[0]
        except Exception:      # noqa: BLE001
            is_fbk = False
        if is_fbk:
            i = fbk.info(path)
            return {"format": "fbk", "foreign": False, "complete": True, "size": i["size"], "fbk_size": i["fbk_size"],
                    "zip": i["zip"], "inner": i["inner"], "created": None, "source": {"dialect": "firebird"}, "options": {},
                    "tables": [], "objects": [], "type_labels": {}}
        try:
            info = backup.read_info(str(body.get("path") or ""))
        except (ValueError, OSError) as e:
            raise self._err(str(e))
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The file can not be read as a dump: {e}")
        return {"format": info.get("file_format"), "foreign": bool(info.get("foreign")), "complete": info.get("complete"),
                "size": info.get("size"), "created": info.get("created"), "source": info.get("source") or {},
                "options": info.get("options") or {},
                "tables": [{"name": t["name"], "rows": t.get("rows"), "columns": len(t.get("columns") or [])} for t in info.get("tables") or []],
                "objects": [{"type": o["type"], "name": o["name"]} for o in info.get("objects") or []],
                "type_labels": {t: M.TYPE_LABELS.get(t, t) for t in {o["type"] for o in info.get("objects") or []}}}

    def api_tools_createdb(self, body):
        """a new empty database (SQLite file or Firebird database), saved as a connection and connected"""
        from ..core import config
        kind = body.get("driver")
        params = dict(body.get("params") or {})
        try:
            p = backup.create_database(kind, params)
        except ImportError:
            raise self._err("The Firebird driver (firebird-driver) is not installed")
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The database could not be created: {e}")
        cfg = config.new_connection(kind, body.get("name") or os.path.basename(params.get("database") or "new"))
        cfg["params"].update({k: v for k, v in p.items() if v is not None})
        cfg["save_password"] = bool(body.get("save_password", True))
        saved = self.api_save_connection({"cfg": cfg})
        info = self.api_connect({"id": saved["id"], "password": params.get("password")})
        return info

    # ------------------------------------------------------------------ Firebird trace & audit
    def _fb_params(self, cid):
        cfg, params = self._tool_params(cid)
        if cfg.get("driver") != "firebird":
            raise self._err("Trace and audit are available for Firebird databases")
        return cfg, params

    def _own_attachment(self, cid):
        s = self.sessions.get(cid)
        try:
            return int(s.driver.conn.info.id)
        except Exception:      # noqa: BLE001
            return None

    def _traces(self) -> dict:
        if not hasattr(self, "_trace_jobs"):
            self._trace_jobs = {}
        return self._trace_jobs

    def api_trace_attachments(self, body):
        """the connections of the database (for the choice of one connection)"""
        from ..core import fbtrace
        cid = body.get("conn")
        self._fb_params(cid)
        d = self._open(cid)
        try:
            rows = fbtrace.attachments(d)
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The connections can not be read: {e}")
        finally:
            T.close_quietly(d)
        own = self._own_attachment(cid)
        rows = [r for r in rows if not r["own"]]          # (the connection that just read the list)
        for r in rows:
            r["main"] = r["id"] == own
        return {"attachments": rows, "own": own}

    def api_trace_start(self, body):
        from ..core import fbtrace
        cid = body.get("conn")
        cfg, params = self._fb_params(cid)
        opts = dict(body.get("opts") or {})
        scope = body.get("scope") or "all"
        if scope == "own":
            own = self._own_attachment(cid)
            if not own:
                raise self._err("The connection of this program is not known – connect again")
            opts["connection_id"] = own
        elif scope == "one":
            opts["connection_id"] = int(body.get("connection_id") or 0)
            if not opts["connection_id"]:
                raise self._err("Choose a connection")
        else:
            opts["connection_id"] = 0
        traces = self._traces()
        for k in [k for k, j in traces.items() if not j.running]:
            traces.pop(k, None)
        job = fbtrace.TraceJob(params, params.get("database") or "", opts)
        try:
            job.start()
        except ImportError:
            raise self._err("The Firebird driver (firebird-driver) is not installed")
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The trace could not be started: {e}")
        tid = secrets.token_hex(8)
        traces[tid] = job
        return {"trace": tid, "session_id": job.session_id, "config": job.cfg, "connection_id": opts["connection_id"]}

    def api_trace_events(self, body):
        j = self._traces().get(body.get("trace"))
        if j is None:
            return {"events": [], "total": 0, "running": False, "error": None, "gone": True}
        return j.read(int(body.get("since") or 0))

    def api_trace_stop(self, body):
        j = self._traces().get(body.get("trace"))
        if j is not None:
            threading.Thread(target=j.stop, daemon=True).start()
        return {"ok": True}

    def api_trace_parse_file(self, body):
        """a saved trace / an audit log opened in the list of events"""
        from ..core import fbtrace
        path = str(body.get("path") or "")
        if not os.path.isfile(path):
            raise self._err(f"The file {path} does not exist")
        try:
            r = fbtrace.parse_file(path)
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))
        if not r["total"]:
            raise self._err("The file has no events of a Firebird trace or audit")
        r["name"] = os.path.basename(path)
        return r

    # ---- named baselines of the trace: saved sessions to compare with (~/.datakrator/trace-baselines/<name>.log)
    def _baseline_dir(self):
        from ..core import config
        d = os.path.join(config.CONFIG_DIR, "trace-baselines")
        os.makedirs(d, exist_ok=True)
        return d

    def _baseline_path(self, name):
        import re as _re
        n = _re.sub(r"[^\w .,()+-]", "_", (name or "").strip())[:80].strip(" .")
        if not n:
            raise self._err("Give the baseline a name")
        return os.path.join(self._baseline_dir(), n + ".log")

    def api_trace_baselines(self, body):
        out = []
        d = self._baseline_dir()
        for f in sorted(os.listdir(d)):
            if f.endswith(".log"):
                st = os.stat(os.path.join(d, f))
                out.append({"name": f[:-4], "saved": int(st.st_mtime * 1000), "size": st.st_size})
        return {"baselines": sorted(out, key=lambda x: -x["saved"]), "folder": d}

    def api_trace_baseline_save(self, body):
        text = str(body.get("text") or "")
        if not text.strip():
            raise self._err("The list has no events to keep as a baseline")
        path = self._baseline_path(body.get("name"))
        if os.path.exists(path) and not body.get("replace"):
            raise self._err(f"A baseline named {os.path.basename(path)[:-4]} exists already")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return {"name": os.path.basename(path)[:-4]}

    def api_trace_baseline_open(self, body):
        path = self._baseline_path(body.get("name"))
        if not os.path.isfile(path):
            raise self._err("The baseline does not exist any more")
        r = self.api_trace_parse_file({"path": path})
        r["name"] = os.path.basename(path)[:-4]
        return r

    def api_trace_baseline_delete(self, body):
        path = self._baseline_path(body.get("name"))
        if os.path.isfile(path):
            os.unlink(path)
        return {}

    def api_audit_status(self, body):
        from ..core import fbtrace
        cid = body.get("conn")
        cfg, params = self._fb_params(cid)
        try:
            st = fbtrace.audit_status(params)
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The server's configuration can not be read: {e}")
        opts = dict(body.get("opts") or {})
        if st.get("local"):
            st["setup_text"] = fbtrace.setup_text(params.get("database") or "", opts, st["default_log"],
                                                  os.path.dirname(st["firebird_conf"]))
        else:
            st["setup_text"] = fbtrace.setup_text(params.get("database") or "", opts, "<log folder>/dbw_audit.log",
                                                  "<folder of firebird.conf>")
        return st

    def api_audit_enable(self, body):
        from ..core import fbtrace
        cfg, params = self._fb_params(body.get("conn"))
        try:
            return fbtrace.audit_enable(params, params.get("database") or "", dict(body.get("opts") or {}),
                                        body.get("log") or None)
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))

    def api_audit_disable(self, body):
        from ..core import fbtrace
        cfg, params = self._fb_params(body.get("conn"))
        try:
            return fbtrace.audit_disable(params)
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))

    def api_audit_read(self, body):
        """new events of the audit log (a tail: from the last part of the file on, then as it grows)"""
        from ..core import fbtrace
        path = str(body.get("path") or "")
        if not path:
            raise self._err("No log file")
        tails = getattr(self, "_audit_tails", None)
        if tails is None:
            tails = self._audit_tails = {}
        key = body.get("tail")
        t = tails.get(key)
        if t is None or t.path != path:
            for k in [k for k, v in tails.items() if time.time() - v.seen > 120]:
                tails.pop(k, None)
            cfg, params = self._fb_params(body.get("conn"))
            st = fbtrace.audit_status(params)       # only a log file the server's audit writes
            if path not in [x["path"] for x in st.get("logs") or []]:
                raise self._err("This file is not a log of the server's audit")
            key = secrets.token_hex(8)
            t = tails[key] = fbtrace.AuditTail(path, start_at_end=True)
        r = t.read(int(body.get("since") or 0))
        r["tail"] = key
        return r

    # ------------------------------------------------------------------ Firebird GTT mirror
    def _mirrors(self) -> dict:
        if not hasattr(self, "_gtt_mirrors"):
            self._gtt_mirrors = {}
        return self._gtt_mirrors

    def api_gtt_list(self, body):
        from ..core import fbgtt
        cid = body.get("conn")
        self._fb_params(cid)
        d = self._open(cid)
        try:
            return {"tables": fbgtt.list_gtts(d)}
        except Exception as e:      # noqa: BLE001
            raise self._err(f"The temporary tables can not be read: {e}")
        finally:
            T.close_quietly(d)

    def api_gtt_analyze(self, body):
        from ..core import fbgtt
        cid = body.get("conn")
        self._fb_params(cid)
        d = self._open(cid)
        try:
            info = fbgtt.analyze(d, str(body.get("table") or ""))
            info.pop("routines", None)
            return info
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))
        finally:
            T.close_quietly(d)

    def api_gtt_start(self, body):
        from ..core import fbgtt
        cid = body.get("conn")
        cfg, params = self._fb_params(cid)
        table = str(body.get("table") or "")
        if body.get("scope") == "own":
            att = self._own_attachment(cid)
        else:
            att = int(body.get("connection_id") or 0)
        if not att:
            raise self._err("Choose the connection to follow")
        d = self._open(cid)
        try:
            info = fbgtt.analyze(d, table)
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))
        finally:
            T.close_quietly(d)
        mirrors = self._mirrors()
        for k in [k for k, m in mirrors.items() if m.stopped and time.time() - m.seen > 600]:
            mirrors.pop(k, None)
        own = self._own_attachment(cid)
        shared = body.get("target", "workbench") == "workbench" and att != own
        if shared:
            # into the connection of Datakrator: its SQL editor (and everything that uses the connection) sees the rows
            s = self.sessions.get(cid)
            if s is None or not s.connected:
                raise self._err("Connect to the database in Datakrator first – the mirrored rows go to its connection")
            drv = s.driver
            m = fbgtt.Mirror(params, table, att, info, driver=drv, lock=s.lock,
                             alive=lambda: s.driver is drv and s.connected)
        else:
            m = fbgtt.Mirror(params, table, att, info)
        try:
            m.start(clear=bool(body.get("clear", True)))
        except Exception as e:      # noqa: BLE001
            m.stop()
            raise self._err(f"The mirror could not be started: {e}")
        mid = secrets.token_hex(8)
        mirrors[mid] = m
        return {"mirror": mid, "connection_id": att, "kind": info["kind"], "config": m.trace.cfg, "shared": shared}

    def api_gtt_state(self, body):
        m = self._mirrors().get(body.get("mirror"))
        if m is None:
            return {"gone": True, "running": False, "log": [], "rows": [], "columns": [], "transactions": []}
        try:
            have = body.get("have")
            return m.state(int(body.get("since") or 0), body.get("view") or None,
                           have=(int(have[0]), str(have[1])) if isinstance(have, list) and len(have) == 2 else None)
        except Exception as e:      # noqa: BLE001
            return {"error": str(e), "running": False, "log": [], "rows": [], "columns": [], "transactions": []}

    def api_gtt_run(self, body):
        m = self._mirrors().get(body.get("mirror"))
        if m is None:
            raise self._err("The mirror is no longer running")
        try:
            return m.run(int(body.get("n") or 0))
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))

    def api_gtt_query(self, body):
        m = self._mirrors().get(body.get("mirror"))
        if m is None:
            raise self._err("The mirror is no longer there – start it again")
        try:
            return m.query(body.get("view") or None, str(body.get("sql") or ""))
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))

    def api_gtt_clear(self, body):
        m = self._mirrors().get(body.get("mirror"))
        if m is None:
            raise self._err("The mirror is no longer there")
        try:
            return {"deleted": m.clear()}
        except Exception as e:      # noqa: BLE001
            raise self._err(str(e))

    def api_gtt_stop(self, body):
        m = self._mirrors().get(body.get("mirror"))
        if m is not None:
            threading.Thread(target=m.stop, daemon=True).start()
        return {"ok": True}
