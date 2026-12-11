"""Jellyfin playback plumbing: tell Jellyfin when new downloads land, link out to watch them.

Everything here is optional: with no `jellyfin_url` / `jellyfin_api_key` in the
add-on options the client is inert and downloads are unaffected. The server is only
ever contacted directly (never through the VPN tunnel) — it is a local player, not
a source — and a Jellyfin outage can never break or delay a download: refreshes run
in a background thread, and failures are only logged and shown on the Library tab.

The API key is sent to the Jellyfin server but never appears in any status, log
message or error shown in the UI, so take care to keep it that way.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("mediagrabber.jellyfin")


class JellyfinError(Exception):
    """Why a Jellyfin call failed; the message is shown to the user (never contains the key)."""


class Jellyfin:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._reachable = None
        self._version = None
        self._last_refresh = None
        self._last_error = None
        self._server_id = None

    # --- setup ----------------------------------------------------------
    @property
    def url(self) -> str:
        """The server address, normalised ("" when unset)."""
        return str(self.cfg.opt("jellyfin_url") or "").strip().rstrip("/")

    @property
    def api_key(self) -> str:
        return str(self.cfg.opt("jellyfin_api_key") or "").strip()

    def url_error(self) -> str | None:
        if not self.url:
            return "Add your Jellyfin server address in the add-on's Configuration first"
        if not self.url.lower().startswith(("http://", "https://")):
            return "That Jellyfin address needs to start with http:// or https://"
        return None

    @property
    def configured(self) -> bool:
        return self.url_error() is None and bool(self.api_key)

    def setup_error(self) -> str | None:
        """Why Jellyfin isn't usable right now, or None when it is."""
        err = self.url_error()
        if err:
            return err
        if not self.api_key:
            return "Add your Jellyfin API key in the add-on's Configuration first"
        return None

    def status(self) -> dict:
        with self._lock:
            return {"configured": self.configured, "url": self.url or None,
                    "setup_error": self.setup_error(),
                    "reachable": self._reachable, "version": self._version,
                    "last_refresh": self._last_refresh, "last_error": self._last_error}

    # --- HTTP -----------------------------------------------------------
    def _call(self, method: str, path: str, body: dict | None = None,
              timeout: float = 15, params: dict | None = None) -> tuple[int, bytes]:
        query = {"api_key": self.api_key}
        if params:
            query.update({k: v for k, v in params.items() if v is not None})
        url = f"{self.url}{path}?{urllib.parse.urlencode(query)}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "User-Agent": "media-grabber", "Accept": "application/json"})
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            raise JellyfinError(f"Couldn't reach Jellyfin at {self.url} ({exc})") from None

    @staticmethod
    def _json(body: bytes) -> dict:
        try:
            v = json.loads(body or b"{}")
            return v if isinstance(v, dict) else {}
        except ValueError:
            return {}

    # --- actions ----------------------------------------------------------
    def test_connection(self) -> dict:
        """Check the address answers and the key is accepted. Never raises."""
        err = self.setup_error()
        if err:
            return {"ok": False, "error": err}
        try:
            code, body = self._call("GET", "/System/Info", timeout=10)
        except JellyfinError as exc:
            return self._failed(str(exc))
        if code in (401, 403):
            return self._failed("Jellyfin refused the API key — check it in the "
                                "add-on's Configuration")
        if code >= 400:
            return self._failed(f"Jellyfin said: HTTP {code}")
        info = self._json(body)
        if "Version" not in info and info.get("ProductName") != "Jellyfin Server":
            return self._failed(f"That doesn't look like a Jellyfin server ({self.url})")
        with self._lock:
            self._reachable, self._version, self._last_error = True, info.get("Version"), None
        return {"ok": True, "version": info.get("Version"),
                "server": info.get("ServerName") or "Jellyfin"}

    def refresh_library(self) -> dict:
        """Ask Jellyfin to scan for new files (it scans in its own time). Never raises."""
        err = self.setup_error()
        if err:
            return {"ok": False, "error": err}
        try:
            code, _ = self._call("POST", "/Library/Refresh", timeout=20)
        except JellyfinError as exc:
            return self._failed(str(exc))
        if code in (401, 403):
            return self._failed("Jellyfin refused the API key — check it in the "
                                "add-on's Configuration")
        if code >= 400:
            return self._failed(f"Jellyfin wouldn't start a scan: HTTP {code}")
        with self._lock:
            self._reachable, self._last_refresh, self._last_error = True, time.time(), None
        return {"ok": True, "scanning": True}

    def _failed(self, error: str) -> dict:
        log.warning("Jellyfin: %s", error)
        with self._lock:
            self._reachable, self._last_error = False, error
        return {"ok": False, "error": error}

    # --- per-file watch links -------------------------------------------
    def server_id(self) -> str | None:
        """The server Id from the public endpoint (needs no key). Cached; None when unknown."""
        with self._lock:
            if self._server_id is not None:
                return self._server_id
        try:
            req = urllib.request.Request(f"{self.url}/System/Info/Public",
                                         headers={"User-Agent": "media-grabber",
                                                  "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                info = self._json(r.read())
        except Exception:  # noqa: BLE001 - server id is a nicety, not a need
            return None
        sid = info.get("Id") or None
        with self._lock:
            self._server_id = sid
        return sid

    def watch_url(self, item_id: str) -> str:
        """The Jellyfin web address for one library item.

        The `#/details?id=…&serverId=…` shape is what the server's own web
        client builds (verified against this network's server, 12.4.0). The
        server id is left off when it couldn't be read — the client then
        opens the item on whichever server it is connected to.
        """
        frag = f"#/details?id={urllib.parse.quote(item_id, safe='')}"
        sid = self.server_id()
        if sid:
            frag += f"&serverId={urllib.parse.quote(sid, safe='')}"
        return f"{self.url}/web/index.html{frag}"

    def find_item(self, filename: str) -> dict | None:
        """Find the Jellyfin library item for one of our files.

        Searches by the file's name stem (Jellyfin may see the NAS under a
        different path than this add-on, so the name is matched, not the
        path) and prefers an exact file-name hit. Raises JellyfinError with
        a user-safe message; returns None when Jellyfin simply has no match.
        """
        stem = filename.rsplit(".", 1)[0].strip()
        if not stem:
            return None
        code, body = self._call("GET", "/Items", timeout=15, params={
            "Recursive": "true", "SearchTerm": stem,
            "IncludeItemTypes": "Movie,Episode,Video",
            "Fields": "Path", "Limit": "10"})
        if code in (401, 403):
            raise JellyfinError("Jellyfin refused the API key — check it in the "
                                "add-on's Configuration")
        if code >= 400:
            raise JellyfinError(f"Jellyfin said: HTTP {code}")
        items = self._json(body).get("Items") or []
        if not isinstance(items, list):
            return None
        want = filename.lower()
        for item in items:
            path = str(item.get("Path") or "")
            if path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower() == want:
                return item
        return items[0] if items else None

    def watch_for(self, filename: str) -> dict:
        """A watch link for one file, or why there isn't one. Never raises."""
        err = self.setup_error()
        if err:
            return {"ok": False, "error": err}
        if not (filename or "").strip():
            return {"ok": False, "error": "Tell Jellyfin which file to find first"}
        try:
            item = self.find_item(filename.strip())
        except JellyfinError as exc:
            return self._failed(str(exc))
        if not item or not item.get("Id"):
            return {"ok": False, "error": (
                f"“{filename.strip()}” isn't in Jellyfin yet — press Scan now, "
                "wait for the scan, and try again")}
        with self._lock:
            self._reachable, self._last_error = True, None
        return {"ok": True, "url": self.watch_url(item["Id"]),
                "title": item.get("Name") or filename.strip()}

    def notify_finished(self, job: dict):
        """Refresh Jellyfin after a finished download, in the background.

        Only successful downloads trigger a scan, and only when Jellyfin is set
        up. Fire-and-forget: this never raises and never waits for the server.
        """
        if job.get("status") != "done" or not self.configured:
            return
        threading.Thread(target=self.refresh_library, daemon=True,
                         name="jellyfin-refresh").start()
