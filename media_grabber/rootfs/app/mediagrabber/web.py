"""Flask app (served via HA ingress + LAN port 8099) wiring storage, VPN, queue, PVR and HA publishing."""
from __future__ import annotations

import ipaddress
import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from .downloads import Downloads
from .browser import RemoteBrowser, derive_context
from .ha import HAClient
from .jellyfin import Jellyfin
from .jobs import JobQueue
from .storage import Storage, disk
from .usage import UsageScanner
from .vpn import ConfigError, Vpn

log = logging.getLogger("mediagrabber")
STATIC = Path(__file__).parent / "static"


class Services:
    def __init__(self, cfg, mounts_file="/proc/self/mounts"):
        self.cfg = cfg
        self.storage = Storage(cfg, mounts_file)
        self.vpn = Vpn(cfg)
        self.dl = Downloads(cfg, self.vpn)
        self.ha = HAClient(cfg)
        self.last_finished = None
        self.versions = {}
        self.jobs = JobQueue(cfg, self.prepare, self.on_finish)
        self.jellyfin = Jellyfin(cfg)
        self.usage = UsageScanner(cfg, on_done=self.publish)
        self.browser = RemoteBrowser(cfg, self.vpn)
        self.next_pvr = None
        self.pvr_running = False

    # --- checks -----------------------------------------------------------
    def iplayer_block_reason(self) -> str | None:
        if not self.cfg.opt("iplayer_requires_uk_vpn"):
            return None
        if not self.vpn.configured:
            return "UK VPN is not set up yet — add your WireGuard config on the VPN tab"
        if not self.vpn.running():
            return "UK VPN tunnel is not running — see the VPN tab"
        country = self.vpn.check_exit().get("country")
        if country != "GB":
            return f"VPN exit is {country or 'unknown'}, not the UK — iPlayer would refuse it"
        return None

    def preflight(self, job) -> str | None:
        nas = self.storage.status()
        if not nas["healthy"]:
            return "Storage not ready: " + "; ".join(nas["problems"])
        if not nas.get("writable"):
            return "Storage is full"
        try:
            self.storage.ensure_dirs()
        except OSError as exc:
            return f"Cannot create download folders: {exc}"
        if job["kind"] == "iplayer":
            return self.iplayer_block_reason()
        if job["kind"] == "link" and self.cfg.opt("vpn_for_youtube") and self.vpn.configured \
                and not self.vpn.running():
            return "VPN tunnel (used for links) is not running"
        return None

    def usage_targets(self) -> list[dict]:
        out = [{"path": c["path"], "name": c["name"],
                "label": f"{c['usage']} storage · {c['source']}", "free_gb": c.get("free_gb")}
               for c in self.storage.candidates(with_space=True)]
        try:
            ha = disk(self.cfg.media_root)
        except Exception:  # noqa: BLE001
            ha = {}
        out.append({"path": str(self.cfg.media_root), "name": "Home Assistant media folder",
                    "label": "HA's own disk (network storage inside it is skipped)",
                    "free_gb": ha.get("free_gb")})
        return out

    def build_cmd(self, spec: dict) -> list[str]:
        t = spec["type"]
        if t == "iplayer":
            return self.dl.iplayer_cmd(spec["target"], series=spec.get("series", False),
                                       subtitles=spec.get("subtitles", False),
                                       force=spec.get("force", False))
        if t == "pvr":
            return self.dl.pvr_cmd(spec["entry"])
        if t == "link":
            return self.dl.ytdlp_cmd(spec["url"], audio_only=spec.get("audio_only", False),
                                     playlist=spec.get("playlist", False),
                                     force=spec.get("force", False))
        raise ValueError(f"unknown job type {t}")

    def prepare(self, job):
        """Called by a worker just before running: check storage/VPN, then build the command
        against the download location selected *now*."""
        err = self.preflight(job)
        if err:
            return err, None
        job["target"] = str(self.cfg.base_path)
        if job.get("spec"):
            return None, self.build_cmd(job["spec"])
        if job.get("cmd"):  # job queued by v0.1.x
            return None, job["cmd"]
        return "Job has nothing to run", None

    def storage_watch_loop(self):
        """Stop running downloads if their storage disappears or HA's disk gets too full."""
        bad_checks = 0
        while True:
            time.sleep(15)
            running = self.jobs.running_ids()
            if not running:
                continue
            st = self.storage.status(probe=False)
            if st["healthy"]:
                bad_checks = 0
                continue
            bad_checks += 1
            if bad_checks < 3:   # ~45 s of continuous trouble before stopping anything
                log.info("Storage check failed (%d/3), not stopping downloads yet: %s",
                         bad_checks, "; ".join(st["problems"]))
                continue
            still_mounted = {c["path"] for c in self.storage.candidates()}
            reason = "Stopped: " + "; ".join(st["problems"])
            for jid in running:
                job = self.jobs.jobs.get(jid)
                target = job and job.get("target")
                if target and target != st["path"] and target in still_mounted:
                    continue  # user switched location; this job's own NAS is still fine
                log.warning("%s (%s)", reason, job["title"] if job else jid)
                self.jobs.cancel(jid, error=reason)

    def on_finish(self, job):
        self.last_finished = job
        if job["status"] == "failed":
            tail = [l for l in job["log"][-15:] if "%" not in l][-10:]
            log.warning("FAILED %s after %d attempt(s): %s\n    %s", job["title"],
                        job.get("attempt", 1), job.get("error"), "\n    ".join(tail) or "(no output)")
        elif job["status"] == "done":
            log.info("Done: %s → %s", job["title"], ", ".join(job.get("files", [])[-1:]) or "?")
        self.ha.event("media_grabber_finished", {
            "title": job["title"], "status": job["status"], "kind": job["kind"],
            "error": job.get("error"), "files": job.get("files", [])})
        self.publish()
        self.jellyfin.notify_finished(job)

    def publish(self):
        try:
            self.ha.publish(self.storage.status(), self.vpn.status(), self.jobs.counts(),
                            self.last_finished, self.jobs.recent())
            self.ha.publish_usage(self.usage.summary())
        except Exception:  # noqa: BLE001
            log.exception("publish failed")

    # --- background loops -------------------------------------------------
    def publisher_loop(self):
        while True:
            self.publish()
            time.sleep(60)

    def queue_pvr(self) -> int:
        n = 0
        ids = []
        for entry in self.dl.pvr_list():
            key = f"pvr:{entry['id']}"
            if self.jobs.find_active("iplayer", key):
                continue
            self.jobs.add("iplayer", f"Series recording: {entry['name']}",
                          {"type": "pvr", "entry": entry}, {"key": key, "pvr": entry["id"]})
            ids.append(entry["id"])
            n += 1
        if ids:
            self.dl.pvr_mark_run(ids)
        return n

    def check_series_soon(self, delay: float = 0):
        """Run a series check (index refresh + queue) shortly, instead of waiting for the timer."""
        self.next_pvr = min(self.next_pvr or float("inf"), time.time() + delay)

    def pvr_loop(self):
        if self.next_pvr is None:
            self.next_pvr = time.time() + 300  # first run five minutes after start-up
        while True:
            time.sleep(10)
            self.pvr_tick()

    def pvr_tick(self) -> str:
        """One pass of the series-check timer. Returns what it did (for logs/tests)."""
        if self.next_pvr is None or time.time() < self.next_pvr:
            return "waiting"
        reason = self.iplayer_block_reason()
        if reason:
            log.info("Series check postponed 5 min: %s", reason)
            self.next_pvr = time.time() + 300   # try again soon, not in 4 hours
            return "postponed"
        self.next_pvr = time.time() + 3600 * int(self.cfg.opt("pvr_interval_hours"))
        self.pvr_running = True
        try:
            self.dl.refresh_index()             # find episodes released since last time
            n = self.queue_pvr() if self.dl.pvr_list() else 0
            if n:
                log.info("Series check queued %d recordings", n)
        finally:
            self.pvr_running = False
        return "ran"

    def queue_iplayer(self, target: str, title: str, series=False, subtitles=False, force=False):
        """Queue an iPlayer/Sounds download. Returns (job, error)."""
        try:
            target = self.dl.normalise_iplayer_target(target)
        except ValueError as exc:
            return None, str(exc)
        if self.jobs.find_active("iplayer", target):
            return None, "Already in the queue"
        job = self.jobs.add("iplayer", (title or target)[:200],
                            {"type": "iplayer", "target": target, "series": bool(series),
                             "subtitles": bool(subtitles), "force": bool(force)},
                            {"key": target, "series": bool(series), "force": bool(force)})
        return job, None

    def update_tools(self):
        if self.cfg.opt("auto_update_tools") and shutil.which("pip"):
            for cmd in (["pip", "install", "-q", "-U", "yt-dlp[default]"],
                        ["/usr/local/bin/update_get_iplayer.sh"]):
                if Path(cmd[0]).exists() or shutil.which(cmd[0]):
                    try:
                        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                        log.info("%s -> %s", cmd[-1], (r.stdout or r.stderr).strip()[-200:])
                    except Exception as exc:  # noqa: BLE001
                        log.warning("update %s failed: %s", cmd, exc)
        self.versions = self.tool_versions()

    def tool_versions(self) -> dict:
        v = {}
        try:
            v["yt-dlp"] = subprocess.run([self.cfg.yt_dlp, "--version"], capture_output=True,
                                         text=True, timeout=30).stdout.strip()
        except Exception:  # noqa: BLE001
            v["yt-dlp"] = None
        gip = shutil.which(self.cfg.get_iplayer) or self.cfg.get_iplayer
        try:
            m = re.search(r"^my \$version = ([\d.]+);", Path(gip).read_text(errors="replace"), re.M)
            v["get_iplayer"] = m.group(1) if m else None
        except OSError:
            v["get_iplayer"] = None
        return v

    def start(self):
        threading.Thread(target=self.vpn.supervise, daemon=True).start()
        self.jobs.start_workers(int(self.cfg.opt("max_concurrent_downloads")))
        threading.Thread(target=self.publisher_loop, daemon=True).start()
        threading.Thread(target=self.storage_watch_loop, daemon=True).start()
        threading.Thread(target=self.pvr_loop, daemon=True).start()
        threading.Thread(target=self.update_tools, daemon=True).start()


def create_app(svc: Services) -> Flask:
    app = Flask(__name__, static_folder=None)
    cfg = svc.cfg

    @app.before_request
    def only_ingress():
        if request.path == "/healthz":
            return None
        if request.remote_addr in cfg.allowed_clients:
            return None
        # LAN port (8099) is for local traffic only: private-network
        # clients (home LAN, docker NAT gateway) may use the API directly.
        try:
            if ipaddress.ip_address(request.remote_addr or "").is_private:
                return None
        except ValueError:
            pass
        abort(403)

    def body():
        return request.get_json(silent=True) or {}

    def bad(msg, code=400):
        return jsonify({"error": msg}), code

    @app.get("/")
    def index():
        resp = send_from_directory(STATIC, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/api/status")
    def status():
        return jsonify({
            "nas": svc.storage.status(), "vpn": svc.vpn.status(), "index": svc.dl.index,
            "counts": svc.jobs.counts(), "versions": svc.versions,
            "jellyfin": svc.jellyfin.status(),
            "iplayer_block": svc.iplayer_block_reason(), "next_pvr": svc.next_pvr,
            "ha_connected": svc.ha.enabled,
            "options": {k: cfg.opt(k) for k in ("tv_quality", "youtube_format",
                                                  "pvr_interval_hours", "vpn_for_youtube",
                                                  "iplayer_requires_uk_vpn", "low_space_gb",
                                                  "local_min_free_gb")}})

    @app.post("/api/nas/check")
    def nas_check():
        return jsonify(svc.storage.status(force_probe=True))

    # --- disk usage (read-only) ------------------------------------------
    @app.get("/api/usage")
    def usage():
        st = svc.storage.status(probe=False)
        return jsonify({**svc.usage.summary(), "root": svc.usage.children(""),
                        "targets": svc.usage_targets(), "default": st.get("path")})

    @app.get("/api/usage/children")
    def usage_children():
        node = svc.usage.children(request.args.get("rel", ""))
        return jsonify(node) if node else bad("Not in the last scan", 404)

    @app.post("/api/usage/scan")
    def usage_scan():
        path = str(body().get("path", ""))
        targets = {t["path"]: t for t in svc.usage_targets()}
        if path not in targets:
            return bad("Choose one of the listed storage locations")
        try:
            d = disk(path)
        except Exception:  # noqa: BLE001
            d = None
        if not svc.usage.start(path, d):
            return bad("A scan is already running", 409)
        return jsonify(svc.usage.summary())

    @app.post("/api/usage/cancel")
    def usage_cancel():
        svc.usage.cancel()
        return jsonify({"ok": True})

    @app.get("/api/storage/options")
    def storage_options():
        local = svc.storage.cfg.local_path
        try:
            from .storage import disk
            ha = disk(svc.cfg.media_root if svc.cfg.media_root.exists() else svc.cfg.data_dir)
        except Exception:  # noqa: BLE001
            ha = None
        return jsonify({"choice": svc.storage.choice,
                        "candidates": svc.storage.candidates(with_space=True),
                        "local": {"path": str(local), "ha_disk": ha,
                                  "min_free_gb": svc.cfg.opt("local_min_free_gb")}})

    @app.post("/api/storage/select")
    def storage_select():
        try:
            st = svc.storage.set_choice(str(body().get("choice", "")))
        except ValueError as exc:
            return bad(str(exc))
        svc.publish()
        return jsonify(st)

    @app.get("/api/files")
    def files():
        return jsonify(svc.storage.recent_files())

    # --- iPlayer ------------------------------------------------------------
    @app.get("/api/iplayer/search")
    def search():
        reason = svc.iplayer_block_reason()
        if reason:
            return bad(reason, 409)
        try:
            return jsonify(svc.dl.search(request.args.get("q", ""), request.args.get("type", "tv")))
        except subprocess.TimeoutExpired:
            return bad("Search timed out — the programme index may still be building", 504)
        except RuntimeError as exc:
            return bad(str(exc), 502)

    @app.post("/api/iplayer/refresh")
    def refresh():
        reason = svc.iplayer_block_reason()
        if reason:
            return bad(reason, 409)
        if svc.dl.index["running"]:
            return jsonify(svc.dl.index)
        threading.Thread(target=svc.dl.refresh_index, daemon=True).start()
        return jsonify({**svc.dl.index, "running": True})

    @app.post("/api/iplayer/download")
    def iplayer_download():
        b = body()
        job, err = svc.queue_iplayer(b.get("target", ""), b.get("title"), b.get("series"),
                                     b.get("subtitles"), b.get("force"))
        if err:
            return bad(err, 409 if err == "Already in the queue" else 400)
        return jsonify(svc.jobs.public(job)), 201

    # --- links (yt-dlp) -----------------------------------------------------
    @app.post("/api/link/download")
    def link_download():
        b = body()
        try:
            url = svc.dl.check_url(b.get("url", ""))
        except ValueError as exc:
            return bad(str(exc))
        if svc.jobs.find_active("link", url):
            return bad("Already in the queue", 409)
        job = svc.jobs.add("link", url, {"type": "link", "url": url,
                                         "audio_only": bool(b.get("audio_only")),
                                         "playlist": bool(b.get("playlist")),
                                         "force": bool(b.get("force"))},
                           {"key": url, "audio_only": bool(b.get("audio_only")),
                            "force": bool(b.get("force"))})
        return jsonify(svc.jobs.public(job)), 201

    # --- queue ------------------------------------------------------------
    @app.get("/api/jobs")
    def jobs():
        return jsonify(svc.jobs.list())

    @app.post("/api/jobs/<jid>/cancel")
    def cancel(jid):
        return jsonify({"ok": svc.jobs.cancel(jid)})

    @app.post("/api/jobs/<jid>/retry")
    def retry(jid):
        job = svc.jobs.retry(jid)
        return (jsonify(svc.jobs.public(job)), 201) if job else bad("Cannot retry that job", 409)

    @app.post("/api/jobs/clear")
    def clear():
        svc.jobs.clear_finished()
        return jsonify({"ok": True})

    # --- PVR ----------------------------------------------------------------
    @app.get("/api/pvr")
    def pvr_list():
        return jsonify(svc.dl.pvr_list())

    @app.post("/api/pvr")
    def pvr_add():
        b = body()
        try:
            item = svc.dl.pvr_add(b.get("name", ""), b.get("query", ""), b.get("type", "tv"),
                                  bool(b.get("subtitles")))
        except ValueError as exc:
            return bad(str(exc))
        svc.check_series_soon()   # look for episodes now rather than at the next 4-hourly run
        return jsonify(item), 201

    @app.delete("/api/pvr/<pid>")
    def pvr_delete(pid):
        return jsonify({"ok": svc.dl.pvr_delete(pid)})

    @app.post("/api/pvr/run")
    def pvr_run():
        reason = svc.iplayer_block_reason()
        if reason:
            return bad(reason, 409)
        svc.check_series_soon()   # refreshes the iPlayer list first, then queues
        return jsonify({"scheduled": True, "running": svc.pvr_running})

    # --- remote browser (Browse tab) --------------------------------------
    def browser_call(fn, *a, **kw):
        try:
            return None, fn(*a, **kw)
        except (ConnectionError, TimeoutError, RuntimeError, ValueError) as exc:
            return str(exc), None

    @app.post("/api/browser/start")
    def browser_start():
        b = body()
        err = svc.browser.ensure(b.get("w"), b.get("h"))
        if err:
            return bad(err, 409)
        return jsonify(svc.browser.state())

    @app.get("/api/browser/state")
    def browser_state():
        svc.browser.touch()
        return jsonify(svc.browser.state())

    @app.get("/api/browser/frame")
    def browser_frame():
        try:
            after = int(request.args.get("after", 0))
        except ValueError:
            after = 0
        got = svc.browser.get_frame(after, timeout=12) if svc.browser.alive() else None
        if not got:
            return ("", 204)
        seq, data = got
        resp = app.response_class(data, mimetype="image/jpeg")
        resp.headers["X-Seq"] = str(seq)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/browser/resize")
    def browser_resize():
        b = body()
        err, size = browser_call(svc.browser.resize, b.get("w", 1280), b.get("h", 800))
        return bad(err, 409) if err else jsonify({"size": list(size)})

    @app.post("/api/browser/nav")
    def browser_nav():
        b = body()
        action = b.get("action")
        br = svc.browser
        fn = {"back": lambda: br.history(-1), "forward": lambda: br.history(1),
              "reload": br.reload, "home": lambda: br.navigate(br.home)}.get(action)
        err, _ = browser_call(fn) if fn else browser_call(br.navigate, str(b.get("url", "")))
        return bad(err, 409) if err else jsonify(br.state())

    @app.post("/api/browser/input")
    def browser_input():
        b = body()
        t = b.get("type")
        br = svc.browser
        x, y = float(b.get("x", 0)), float(b.get("y", 0))
        if t in ("down", "up", "move", "click"):
            err, _ = browser_call(br.mouse, t, x, y, b.get("button", "left"))
        elif t == "wheel":
            err, _ = browser_call(br.wheel, x, y, float(b.get("dx", 0)), float(b.get("dy", 0)))
        elif t == "key":
            err, _ = browser_call(br.key, str(b.get("key", "")))
        elif t == "text":
            err, _ = browser_call(br.text, str(b.get("text", "")))
        else:
            err = "unknown input"
        return bad(err, 409) if err else jsonify({"ok": True})

    @app.get("/api/browser/context")
    def browser_context():
        err, info = browser_call(svc.browser.page_info)
        if err:
            return bad(err, 409)
        return jsonify(derive_context(info))

    @app.post("/api/browser/add")
    def browser_add():
        b = body()
        err, info = browser_call(svc.browser.page_info)
        if err:
            return bad(err, 409)
        ctx = derive_context(info)
        mode = b.get("mode")
        subs = bool(b.get("subtitles"))
        done = []
        if mode == "programme":
            if not ctx["can_add_programme"]:
                return bad("Open an episode page first")
            job, e = svc.queue_iplayer(ctx["episode_target"], ctx["title"], subtitles=subs)
            if e:
                return bad(e, 409)
            return jsonify({"message": f"Queued “{job['title']}”", "context": ctx}), 201
        if mode != "series":
            return bad("mode must be programme or series")
        name = str(b.get("name") or ctx["programme_name"]).strip()
        if len(name) < 3:
            return bad("Enter the programme name to record")
        if b.get("download_existing", True):
            if ctx["series_pid"]:
                job, e = svc.queue_iplayer(ctx["series_pid"], f"All episodes: {name}", series=True,
                                           subtitles=subs)
                done.append("all available episodes queued" if job else e)
            elif ctx["episode_target"]:
                job, e = svc.queue_iplayer(ctx["episode_target"], ctx["title"], subtitles=subs)
                done.append("this episode queued" if job else e)
        if b.get("record_new", True):
            existing = [p for p in svc.dl.pvr_list() if p["query"].lower() == name.lower()]
            if existing:
                done.append("already recording new episodes")
            else:
                svc.dl.pvr_add(name, name, ctx["type"], subs)
                done.append("new episodes will be recorded")
                svc.check_series_soon(60)
        return jsonify({"message": f"{name}: " + "; ".join(done), "context": ctx}), 201

    # --- Jellyfin -----------------------------------------------------
    @app.get("/api/jellyfin")
    def jellyfin_get():
        return jsonify(svc.jellyfin.status())

    @app.post("/api/jellyfin/test")
    def jellyfin_test():
        if not svc.jellyfin.configured:
            return bad(svc.jellyfin.setup_error(), 409)
        return jsonify(svc.jellyfin.test_connection())

    @app.post("/api/jellyfin/scan")
    def jellyfin_scan():
        if not svc.jellyfin.configured:
            return bad(svc.jellyfin.setup_error(), 409)
        return jsonify(svc.jellyfin.refresh_library())

    @app.get("/api/jellyfin/watch")
    def jellyfin_watch():
        if not svc.jellyfin.configured:
            return bad(svc.jellyfin.setup_error(), 409)
        name = (request.args.get("file") or "").strip()
        if not name:
            return bad("Give the file to find: /api/jellyfin/watch?file=<name>", 400)
        return jsonify(svc.jellyfin.watch_for(name))

    # --- Frame TV library -----------------------------------------------
    @app.get("/api/tv/summary")
    def tv_summary():
        """One call for the Frame TV library page: whether iPlayer can run
        right now, what is queued/downloading, what finished recently, what
        is on disk ready to watch, and where to play it (Jellyfin)."""
        block = svc.iplayer_block_reason()
        active = [j for j in svc.jobs.list() if j["status"] in ("queued", "running")]
        return jsonify({
            "iplayer": {"available": block is None, "block_reason": block},
            "index": dict(svc.dl.index),
            "queue": {"counts": svc.jobs.counts(), "active": active},
            "recent": svc.jobs.recent(),
            "library": svc.storage.recent_files(),
            "jellyfin": svc.jellyfin.status()})

    # --- VPN ------------------------------------------------------------
    @app.get("/api/vpn")
    def vpn_get():
        return jsonify(svc.vpn.status())

    @app.post("/api/vpn")
    def vpn_set():
        text = body().get("config", "")
        try:
            svc.vpn.save_config(text)
        except ConfigError as exc:
            return bad(f"That doesn't look like a WireGuard config: {exc}")
        return jsonify(svc.vpn.status())

    @app.delete("/api/vpn")
    def vpn_delete():
        svc.vpn.delete_config()
        return jsonify(svc.vpn.status())

    @app.post("/api/vpn/check")
    def vpn_check():
        svc.vpn.check_exit(force=True)
        return jsonify(svc.vpn.status())

    return app
