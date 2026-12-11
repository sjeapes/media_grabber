"""Jellyfin playback plumbing, tested against a fake Jellyfin HTTP server."""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "rootfs" / "app"))

from mediagrabber import config  # noqa: E402
from mediagrabber.web import Services, create_app  # noqa: E402


class FakeJellyfin:
    """A tiny Jellyfin stand-in: system info + library refresh + item search, recording calls."""
    KEY = "good-key"

    def __init__(self):
        self.hits = []          # (method, path, query-dict)
        self.mode = "ok"        # ok | refresh500 | html | noid
        self.items = []         # canned /Items results (tests set what they need)
        self.public_id = "srv-1"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj="__none__"):
                body = b"" if obj == "__none__" else json.dumps(obj).encode()
                self.send_response(code)
                if code != 204:
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _route(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                outer.hits.append((self.command, u.path, q))
                if u.path == "/System/Info":
                    if q.get("api_key", [""])[0] != FakeJellyfin.KEY:
                        return self._send(401, {"error": "unauthorised"})
                    if outer.mode == "html":
                        return self._send(200, {"nope": True})
                    return self._send(200, {"ProductName": "Jellyfin Server",
                                            "ServerName": "Testbox", "Version": "10.9.1"})
                if u.path == "/Library/Refresh":
                    if q.get("api_key", [""])[0] != FakeJellyfin.KEY:
                        return self._send(401, {"error": "unauthorised"})
                    if outer.mode == "refresh500":
                        return self._send(500, {"error": "boom"})
                    return self._send(204)
                if u.path == "/System/Info/Public":
                    if outer.mode == "noid":
                        return self._send(500, {"error": "boom"})
                    return self._send(200, {"Id": outer.public_id,
                                            "ServerName": "Testbox", "Version": "10.9.1"})
                if u.path == "/Items":
                    if q.get("api_key", [""])[0] != FakeJellyfin.KEY:
                        return self._send(401, {"error": "unauthorised"})
                    term = q.get("SearchTerm", [""])[0].lower()
                    found = [i for i in outer.items if term and term in i["Name"].lower()]
                    return self._send(200, {"Items": found, "TotalRecordCount": len(found)})
                return self._send(404, {})

            do_GET = _route
            do_POST = _route

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def refreshes(self):
        return [h for h in self.hits if h[1] == "/Library/Refresh"]


@pytest.fixture
def fake():
    f = FakeJellyfin()
    f.thread.start()
    yield f
    f.server.shutdown()
    f.thread.join()
    f.server.server_close()


@pytest.fixture
def jenv(tmp_path, monkeypatch):
    media = tmp_path / "media"
    nas = media / "NAS"
    nas.mkdir(parents=True)
    (tmp_path / "share").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    mounts = tmp_path / "mounts"
    mounts.write_text(f"overlay / overlay rw 0 0\n/dev/sda8 {media} ext4 rw 0 0\n"
                      f"//192.168.1.50/media {nas} cifs rw 0 0\n")
    (data / "options.json").write_text(json.dumps({"low_space_gb": 1}))
    monkeypatch.setenv("MG_DATA_DIR", str(data))
    monkeypatch.setenv("MG_MEDIA_ROOT", str(media))
    monkeypatch.setenv("MG_SHARE_ROOT", str(tmp_path / "share"))
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    cfg = config.load()
    svc = Services(cfg, mounts_file=str(mounts))
    app = create_app(svc)
    app.testing = True
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "172.30.32.2"
    return {"svc": svc, "c": client, "cfg": cfg, "nas": nas}


def use(env, fake, key=FakeJellyfin.KEY):
    env["cfg"].options["jellyfin_url"] = fake.url
    env["cfg"].options["jellyfin_api_key"] = key


def done_job():
    return {"id": "j1", "title": "Bluey — Stickbird", "status": "done", "kind": "iplayer",
            "attempt": 1, "error": None, "files": ["/nas/iPlayer/Bluey.mp4"],
            "log": ["INFO: Downloaded: /nas/iPlayer/Bluey.mp4"], "finished": time.time()}


def wait_for(fn, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


# --- setup ------------------------------------------------------------------
def test_unconfigured_everything_is_inert(jenv):
    svc, c = jenv["svc"], jenv["c"]
    assert svc.jellyfin.configured is False
    st = c.get("/api/jellyfin").json
    assert st["configured"] is False and st["url"] is None
    assert "Configuration" in st["setup_error"]
    # no server exists at all: notifying must not raise, wait or need the network
    svc.jellyfin.notify_finished(done_job())
    assert c.post("/api/jellyfin/test").status_code == 409
    assert c.post("/api/jellyfin/scan").status_code == 409
    assert c.get("/api/status").json["jellyfin"]["configured"] is False


def test_url_must_be_http(jenv):
    jenv["cfg"].options.update(jellyfin_url="myserver:8096", jellyfin_api_key="k")
    assert jenv["svc"].jellyfin.configured is False
    r = jenv["c"].post("/api/jellyfin/test")
    assert r.status_code == 409 and "http://" in r.json["error"]


def test_key_is_required(jenv, fake):
    jenv["cfg"].options["jellyfin_url"] = fake.url
    r = jenv["c"].post("/api/jellyfin/test")
    assert r.status_code == 409 and "API key" in r.json["error"]
    assert fake.hits == []


# --- connection test ----------------------------------------------------------
def test_test_connection_ok(jenv, fake):
    use(jenv, fake)
    r = jenv["c"].post("/api/jellyfin/test").json
    assert r["ok"] is True and r["version"] == "10.9.1" and r["server"] == "Testbox"
    st = jenv["c"].get("/api/jellyfin").json
    assert st["reachable"] is True and st["version"] == "10.9.1" and st["last_error"] is None


def test_wrong_key_says_so(jenv, fake):
    use(jenv, fake, key="wrong")
    r = jenv["c"].post("/api/jellyfin/test").json
    assert r["ok"] is False and "API key" in r["error"]
    assert "wrong" not in r["error"]


def test_unreachable_server_says_so(jenv):
    jenv["cfg"].options.update(jellyfin_url="http://127.0.0.1:9", jellyfin_api_key="k")
    r = jenv["c"].post("/api/jellyfin/test").json
    assert r["ok"] is False and "Couldn't reach Jellyfin" in r["error"]


def test_not_a_jellyfin_server_says_so(jenv, fake):
    use(jenv, fake)
    fake.mode = "html"
    r = jenv["c"].post("/api/jellyfin/test").json
    assert r["ok"] is False and "doesn't look like a Jellyfin server" in r["error"]


# --- library refresh ------------------------------------------------------------
def test_finished_download_triggers_a_refresh(jenv, fake):
    use(jenv, fake)
    jenv["svc"].on_finish(done_job())
    assert wait_for(lambda: fake.refreshes()), "no refresh reached Jellyfin"
    method, _, query = fake.refreshes()[0]
    assert method == "POST" and query.get("api_key") == [FakeJellyfin.KEY]


def test_failed_and_cancelled_jobs_trigger_nothing(jenv, fake):
    use(jenv, fake)
    for status in ("failed", "cancelled"):
        j = done_job()
        j["status"] = status
        jenv["svc"].on_finish(j)
    time.sleep(0.5)
    assert fake.refreshes() == []


def test_manual_scan_endpoint(jenv, fake):
    use(jenv, fake)
    r = jenv["c"].post("/api/jellyfin/scan").json
    assert r["ok"] is True and len(fake.refreshes()) == 1
    assert jenv["c"].get("/api/jellyfin").json["last_refresh"] is not None


def test_refresh_failure_is_recorded_not_raised(jenv, fake):
    use(jenv, fake)
    fake.mode = "refresh500"
    r = jenv["svc"].jellyfin.refresh_library()
    assert r["ok"] is False and "500" in r["error"]
    st = jenv["svc"].jellyfin.status()
    assert st["last_error"] and st["last_refresh"] is None
    jenv["svc"].on_finish(done_job())     # a finished download still completes fine
    assert wait_for(lambda: len(fake.refreshes()) >= 2)


def test_key_never_leaks_into_status_errors_or_logs(jenv, fake, caplog):
    use(jenv, fake)
    st = jenv["c"].get("/api/jellyfin").json
    ok = jenv["c"].post("/api/jellyfin/test").json
    scan = jenv["c"].post("/api/jellyfin/scan").json
    full = jenv["c"].get("/api/status").json
    use(jenv, fake, key="wrong")
    bad = jenv["c"].post("/api/jellyfin/test").json
    blob = json.dumps([st, ok, scan, full, bad]) + caplog.text
    assert FakeJellyfin.KEY not in blob and "wrong" not in blob


# --- per-file watch links -------------------------------------------------------
def test_watch_link_prefers_the_exact_filename(jenv, fake):
    use(jenv, fake)
    fake.items = [
        {"Id": "item-1", "Name": "Bluey — Stickbird (extras)",
         "Path": "/media/iPlayer/Something Else.mkv"},
        {"Id": "item-2", "Name": "Bluey — Stickbird",
         "Path": "/media/iPlayer/Bluey — Stickbird.mp4"},
    ]
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey — Stickbird.mp4"}).json
    assert r["ok"] is True and r["title"] == "Bluey — Stickbird"
    assert r["url"] == f"{fake.url}/web/index.html#/details?id=item-2&serverId=srv-1"


def test_watch_link_falls_back_to_the_first_search_hit(jenv, fake):
    use(jenv, fake)
    fake.items = [{"Id": "item-9", "Name": "Bluey — Stickbird",
                   "Path": "/media/iPlayer/Renamed By Jellyfin.mkv"}]
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey — Stickbird.mp4"}).json
    assert r["ok"] is True and r["url"].endswith("#/details?id=item-9&serverId=srv-1")


def test_watch_link_sends_a_name_search(jenv, fake):
    use(jenv, fake)
    jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey — Stickbird.mp4"})
    hits = [h for h in fake.hits if h[1] == "/Items"]
    assert len(hits) == 1
    _, _, q = hits[0]
    assert q["SearchTerm"] == ["Bluey — Stickbird"]
    assert q["Recursive"] == ["true"] and q["Limit"] == ["10"]
    assert "Episode" in q["IncludeItemTypes"][0] and q["Fields"] == ["Path"]


def test_watch_link_missing_file_points_at_scan(jenv, fake):
    use(jenv, fake)
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Never Downloaded.mp4"}).json
    assert r["ok"] is False
    assert "isn't in Jellyfin yet" in r["error"] and "Scan now" in r["error"]


def test_watch_link_without_server_id_still_opens(jenv, fake):
    use(jenv, fake)
    fake.mode = "noid"
    fake.items = [{"Id": "item-3", "Name": "Bluey", "Path": "/media/Bluey.mp4"}]
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey.mp4"}).json
    assert r["ok"] is True
    assert r["url"] == f"{fake.url}/web/index.html#/details?id=item-3"
    assert "serverId" not in r["url"]


def test_watch_link_caches_the_server_id(jenv, fake):
    use(jenv, fake)
    fake.items = [{"Id": "item-3", "Name": "Bluey", "Path": "/media/Bluey.mp4"}]
    for _ in range(2):
        assert jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey.mp4"}).json["ok"]
    assert len([h for h in fake.hits if h[1] == "/System/Info/Public"]) == 1


def test_watch_link_wrong_key_says_so_without_the_key(jenv, fake):
    use(jenv, fake, key="wrong")
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey.mp4"}).json
    assert r["ok"] is False and "API key" in r["error"]
    assert "wrong" not in r["error"] and FakeJellyfin.KEY not in r["error"]


def test_watch_link_needs_setup_and_a_filename(jenv, fake):
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "Bluey.mp4"})
    assert r.status_code == 409 and "Configuration" in r.json["error"]
    use(jenv, fake)
    r = jenv["c"].get("/api/jellyfin/watch")
    assert r.status_code == 400 and "file=" in r.json["error"]
    r = jenv["c"].get("/api/jellyfin/watch", query_string={"file": "  "})
    assert r.status_code == 400
    assert fake.hits == []
