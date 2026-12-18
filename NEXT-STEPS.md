# NEXT-STEPS — media_grabber repo (Home Assistant add-ons)

This repo holds two HA apps: `media_grabber/` (BBC iPlayer + YouTube
downloader to a NAS, split-tunnel UK VPN) and `photo_manager/` (NAS photo
dedupe, darktable developing, Google Photos upload). Work top to bottom.
Keep both apps' test suites green (see README.md for how to run them).
Decisions and blockers go in DECISIONS.md as [open] entries.

## First night — inventory

- [x] Run both apps' pytest suites; fix trivial failures; record the state
      of each app in this file.
- [x] Read photo_manager/DOCS.md and media_grabber/DOCS.md; list anything
      documented but unimplemented, or implemented but undocumented.

### Suite state (2026-12-08, overnight agent)

- media_grabber: 30 passed, 2 skipped (skips are the live-Chromium
  browser tests — no Chromium on this machine, expected).
- photo_manager: 180 passed.
- Environment notes for future runs on this machine: there is no system
  `python`/`pip`/`pytest`, so tests run from per-app venvs
  (`media_grabber/.venv`, `photo_manager/.venv`, git-ignored globally)
  built with a throwaway uv binary in /tmp. /tmp is a 3.5 GB tmpfs and
  the develop tests stop with `low_space` below `develop_min_free_gb`
  (5 GB), so run pytest with `TMPDIR` on the main disk, e.g.
  `TMPDIR=/home/frame-tv-pc/.tmp-pytest .venv/bin/python -m pytest -q tests`.
  The 47 failures seen without that were purely environmental — no code
  changes were needed.
- Both apps are substantially complete and match their DOCS (see audit
  below). No failures to fix.

### DOCS audit (2026-12-08)

Nothing documented was found unimplemented in either app. Implemented
but undocumented (minor; DOCS is deliberately slim, CHANGELOG covers
most of these):

- media_grabber: the iPlayer search tab itself (DOCS describes the
  Chromium Browse tab but never the text search + Download/+ Series
  buttons); Links tab; Queue tab; Series tab; Library tab; automatic
  retry (3 attempts); Force option; queue surviving restarts.
- photo_manager: the Takeout selection cap (first 5000 only, silently);
  photos without EXIF dates always read as "missing"; "Already there"
  can mean the camera JPEG rather than the developed version is in
  Google (see Takeout proposals below).

## photo_manager

- [x] Verify the duplicate flow end to end in tests: CR2 scan → report →
      checksum-verified quarantine move with thumbnails. Never delete
      outright — quarantine only. (2026-12-08: verified, no changes
      needed. `tests/test_quarantine.py` covers scan → duplicate groups →
      `/api/duplicates` → verify (CRC32 re-read) → move → listing →
      restore → forget-missing, including: move refused on any mismatch
      even if verify was skipped; one copy must always stay; 25-file
      cap; quarantine name clashes never overwrite; moves blocked while
      a scan/develop runs; cross-volume copy-check-remove with bad-copy
      rollback; restore never overwrites. Thumbnails of quarantined
      photos are covered in `tests/test_thumbs_google.py`. Nothing in
      the codebase deletes user files — quarantine + restore only.)
- [x] The darktable overnight developing stays OFF until Stephen enables
      it — do NOT enable it. File a DECISIONS.md [open] entry summarising
      what enabling would do and what it needs from him. (2026-12-08:
      confirmed still off by default — `processing_enabled` defaults to
      False and any odd saved value means off; `test_automatic_…` and
      `test_toggle_persists_…` pin this. DECISIONS.md entry filed; the
      switch was not touched.)
- [x] Review the Google Photos missing-upload detection (Takeout
      comparison) for gaps; propose fixes here before implementing
      anything that uploads. (2026-12-08: reviewed; proposals below.
      Nothing implemented — all touch upload-adjacent matching.)

### Takeout proposals (2026-12-08, not yet agreed — do not implement blindly)

1. "Already there" can mean the camera JPEG is in Google, not the
   developed version. `normalise()` strips `_developed`, so a
   same-name camera JPEG uploaded years ago marks the RAW as done and
   the (better) developed JPEG is never sent. Proposal: document this
   clearly on the page, and consider a per-photo "matched as ‹title›"
   note or an "upload developed versions anyway" choice. Needs
   Stephen's call on which behaviour he wants.
2. The 5000-photo selection cap (`MAX_SELECT`) is silent:
   `takeout.resolve()` truncates and the UI never says so. Proposal:
   return the pre-truncation count and show "first 5000 of N" with a
   prompt to run again for the rest.
3. Video sidecars can false-match: a same-stem video in Google
   (e.g. `IMG_0001.MOV` from the same camera, taken the same day)
   marks the CR2 as uploaded. Proposal: ignore sidecars with
   video/container extensions when matching stills (denylist, so an
   unknown stills format still matches rather than silently skipping).
4. Photos dated from file time (no EXIF) always read as "missing", so
   re-exporting/uploading can put duplicates in Google. Proposal: flag
   them distinctly in the gallery ("no capture date — can't be
   matched, check before uploading") rather than lumping them with
   genuinely missing photos.
5. Unconfirmed, needs real data: the 2-second "possibly" window
   assumes Google's `photoTakenTime` equals the EXIF wall clock read
   as UTC. If Google interprets EXIF times with a timezone offset,
   renamed files will silently drop from "possibly" to "missing"
   (safe direction — they get uploaded — but noisier). Worth checking
   against one real Takeout export one day; no code change proposed.

## media_grabber (downloader)

- [x] Progress the browse/queue design: a get_iplayer catalogue page with
      a queue (episode / whole series) feeding an HA grabber queue, with
      Jellyfin for playback. The Proton UK tunnel config is NOT on this
      machine and must never be requested as a credential — build
      everything that does not need the tunnel; tunnel-dependent steps go
      to DECISIONS.md. (2026-12-08: catalogue page, queue and HA queue
      sensor already existed — verified. Built the missing tunnel-free
      part: Jellyfin plumbing in v0.5.0, tested against a fake server.
      Tunnel-dependent verification + the offline-search question filed
      in DECISIONS.md. Future work, not started: per-file "watch this"
      deep links into Jellyfin — needs a real server to verify the URL
      scheme, so left for after Stephen connects his.)

### media_grabber state (2026-12-08)

Already in place (verified by reading the code + green suite): iPlayer
text search with per-result Download (episode) and + Series buttons,
paste-a-link with whole-series/force options, persistent queue with
workers/retries/progress, Series (PVR) recordings with 4-hourly checks,
Chromium Browse tab over the tunnel, Library (recent files) tab, and
the HA side (`sensor.media_grabber_queue`,
`sensor.media_grabber_last_download`, `media_grabber_finished` event).
The download step already sits behind a clean tunnel boundary:
`Services.prepare()` refuses iPlayer work unless the tunnel is up with
a UK exit, and command building (`build_cmd`) is separate from queueing —
so everything built tonight runs unchanged once the tunnel exists.

Tonight's build (tunnel-free): Jellyfin playback plumbing —
`jellyfin_url` / `jellyfin_api_key` add-on options (empty = off),
automatic Jellyfin library refresh when a download finishes
(fire-and-forget, never breaks downloads), a status/test/scan API, and
Library-tab "Open in Jellyfin" integration. No Jellyfin server is
reachable from this machine, so the live path is tested against a fake
HTTP server and needs one real-server check by Stephen (DECISIONS.md).

Still tunnel-dependent: any real download/PVR/exit-check verification.
The offline-search question is ANSWERED (2026-12-08, Stephen): iPlayer
always needs the VPN, no cached search — acted on by verifying every
iPlayer path is gated (search/refresh/PVR-run refuse without the tunnel;
queued downloads fail at prepare without get_iplayer ever running, pinned
by `test_queued_iplayer_download_never_runs_without_vpn`). Adding a PVR
entry stays ungated deliberately: it stores a local name/query and makes
no iPlayer access until the VPN-gated series check runs.

## iPlayer library, search and queue for the Frame TV (added 2026-12-08 - Stephen)

The Frame TV needs an iPlayer library view with search and a way to add programmes to the media_grabber download queue (episode or whole series). The backend/API side lives in this repo: a searchable programme index (via get_iplayer), queue endpoints the TV page calls, and queue/download status for the library view. iPlayer access - search included - always goes through the UK VPN (decided 2026-12-08; no cached off-VPN search). The TV-side page lives in the frame-tv-pc repo. Finished downloads play back via Jellyfin, as already plumbed.

### Backend state (2026-12-08, overnight agent — v0.5.1, tunnel-free, suite green)

- [x] Searchable index: `GET /api/iplayer/search` (already existed, VPN-gated per the decision).
- [x] Queue endpoints: `POST /api/iplayer/download` (episode, or whole series with `"series": true`) and `POST /api/pvr` (record future episodes) — already existed, unchanged.
- [x] New `GET /api/tv/summary`: one poll returning `iplayer.available`/`block_reason`, active queue with progress, recent jobs, on-disk library, index state, and Jellyfin playback info (no secrets — tested). Full contract in media_grabber DOCS "Frame TV library API".
- Left for the frame-tv-pc repo: the TV page itself. Open question filed in DECISIONS.md: how the NUC reaches this API (HA-ingress proxy vs a new LAN port) — the endpoints work unchanged under either.

## Darktable trial, duplicate detection review, Jellyfin autodetect (Stephen, 2026-12-08)

1. Darktable: run the one-folder trial from DECISIONS (one folder only), report the results and how the JPEGs look; overnight developing stays OFF until Stephen confirms.
2. Duplicate detection: review the dedupe logic and validate that the suggested default for which copy to keep vs quarantine is actually correct - state the rule and the evidence for it, and fix the default if it is wrong. Expand the duplicate review view to 100 items so Stephen can process the backlog faster when he goes to select.
3. Jellyfin: autodetect the server (start with the Home Assistant box - Jellyfin is believed to run there, port 8096), create an API key (Stephen authorised this on 2026-12-08), put the URL and key into the add-on config, add the iPlayer and YouTube download folders as Jellyfin libraries via the API if possible, and verify a finished download shows up in Jellyfin.
4. TV API route (decided 2026-12-08): the Frame TV reaches this API proxied through Home Assistant ingress; the proxy is implemented in the frame-tv-pc repo - support it from the API side if anything is needed.

### Status (2026-12-08, overnight agent — suite green: photo_manager 184 passed, media_grabber 45 passed + 2 skipped)

1. Darktable trial: BLOCKED from here — this machine has no darktable, no NAS
   mount and no CR2 files (darktable only exists inside the add-on image),
   and the add-on UI is unreachable without HA access. DECISIONS.md [open]
   entry filed with exact click-steps (Develop tab → Which photos →
   Choose a folder… → Develop now, switch stays OFF) and what to report
   back. Overnight developing untouched, still OFF.
2. Dedupe: DONE in photo_manager v0.4.1. The old default (keep the
   alphabetically-first copy) was safe — group members are byte-identical
   (sha256) and the move re-verifies CRC32 — but arbitrary: it could suggest
   keeping a stray re-import over the library's own copy. New rule, pinned
   by tests: prefer the copy next to its camera JPEG (quarantining the other
   leaves no orphan JPEG behind — the only hard evidence in the schema),
   then the copy in the most-populated folder, then shortest path, then
   alphabetical. Pairs are marked “RAW+JPEG pair” in the review. Duplicate
   review loads 100 groups at a time (was 10; server cap 50 → 100).
3. Jellyfin: server AUTODETECTED at `http://192.168.1.171:8096` (Jellyfin
   Server 12.4.0, “db21ed7f-jellyfin”, setup complete) — first guess right.
   Key creation + config wiring + library setup BLOCKED: every key/library
   endpoint is 401 without a Jellyfin admin login, and the agent has no
   credentials and must never handle any (add-on config also lives on the
   HA box, not in this repo). DECISIONS.md [open] entry filed; media_grabber
   DOCS now names the found server. End-to-end verify (a finished download
   appearing) additionally needs the VPN tunnel.
4. TV ingress: NOTHING NEEDED API-side (verified by reading web.py): the
   ingress proxy arrives from the Supervisor address already in
   `allowed_clients`, and no endpoint reads headers/host/cookies or
   redirects — the TV endpoints work unchanged under the proxy. Proxy work
   stays in the frame-tv-pc repo; live check still needs the real HA.

## Overnight 2026-12-10 (agent — suite green, no code changes)

All earlier items remain done and all `[answered]` DECISIONS entries
already acted on; no new commits from Stephen since Dec 8. Tonight:

- Suites re-run, both green, same as Dec 8: media_grabber 45 passed +
  2 skipped (live-Chromium skips, expected), photo_manager 184 passed.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin"). Key creation / config wiring /
  library setup still blocked on Stephen per the Dec 8 [open] entry —
  no credentials handled, nothing touched.
- Takeout proposals (five gaps, Dec 8): re-verified still unimplemented
  in `takeout.py`; filed one grouped DECISIONS.md [open] entry
  (2026-12-10) for Stephen's call instead of implementing blindly.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial (needs his eyes + the add-on UI), Jellyfin wiring, any real
  download/PVR/exit-check verification, per-file Jellyfin deep links
  (need a real server URL scheme to verify against).

## Overnight 2026-12-11 (agent — media_grabber green + v0.6.0, photo_manager environmentally red)

No new commits from Stephen since Dec 10; all `[answered]` entries already
acted on; the three `[open]` entries (Takeout fixes, Jellyfin key,
darktable trial) still await him. New `[open]` entry tonight: the disk
is full (DECISIONS.md 2026-12-11).

- Environment: the root disk is 100% full (`/` 116 GB, 905 MB free).
  media_grabber now runs with `TMPDIR=/tmp` (the 3.5 GB tmpfs): that gives
  the >1 GB free its `writable` check needs AND a profile dir the snap
  Chromium can write to (snap confinement denies it anywhere under home,
  which is why the browser tests failed with a home-disk TMPDIR). Bonus:
  the 2 live-Chromium tests now RUN and pass here for the first time.
  photo_manager cannot go green on this machine tonight: its develop
  tests need 5 GB free and neither `/` (905 MB) nor /tmp (3.5 GB) has it
  — 47 fail with `low_space` on the untouched tree, same as Dec 8's
  environmental 47. Nothing of Stephen's was deleted to make room.
- Suites: media_grabber **55 passed** (47 + 8 new, zero skips);
  photo_manager 137 passed + 47 environmentally failed (disk-full, no
  code touched). The v0.6.0 commit below changes media_grabber only and
  its suite is fully green; photo_manager is untouched with identical
  pre-existing failures before and after.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin"). Key/config/library wiring still
  blocked on Stephen per the Dec 8 [open] entry — nothing touched.
- Built (tunnel-free) media_grabber v0.6.0: per-file **Watch** buttons.
  The item-URL shape (`/web/index.html#/details?id=…&serverId=…`) was
  verified read-only against the real server's own web-client bundle, no
  login needed. New `GET /api/jellyfin/watch?file=<name>` (409 unsetup,
  400 unnamed, else a watch URL or a "not in Jellyfin yet — Scan now"
  message; never a secret), name-stem search with exact-filename
  preference, Library-tab buttons, 8 fake-server tests. DOCS documents
  the endpoint (incl. the Frame TV "call on play-press, not on poll"
  rule) and now also describes the Search/Links/Queue/Series/Library
  tabs, closing the Dec 8 DOCS-audit gap for media_grabber.
- Still blocked on Stephen / the tunnel, unchanged: darktable trial,
  Jellyfin key/config/library wiring, any real download/PVR/exit-check
  verification, one real-server click of a Watch button (needs the key
  wired + a scanned library).

## Overnight 2026-12-12 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 11; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Disk recovered: `/` now 44% used with 62 GB free (was 100% full Dec 11)
  — someone freed ~61 GB. Nothing of Stephen's was touched by the agent.
  The Dec 11 disk-full `[open]` entry is left for Stephen to close.
- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk)
  — the 47 environmental `low_space` failures are gone with the disk room.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click.

## Overnight 2026-12-13 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 12; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Disk steady: `/` 44% used with 62 GB free, same as Dec 12. The Dec 11
  disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click.

## Overnight 2026-12-14 (agent — both suites green, docs for Stephen's LAN port)

New since Dec 13: two daytime commits from Stephen himself implementing
TV-route fallback (b) — `bba1e6e` (v0.6.1: `ports:` mapping exposing the
API on LAN 8099/tcp) and `fc86cda` (v0.6.2: Flask accepts
private-network clients, other non-ingress clients still 403, test
updated). No new `[answered]` entries to act on; the already-answered
TV-route entry now carries an update note recording that Stephen chose
(b) himself. The ingress proxy is no longer needed for the TV page.

- Suites, both fully green on Stephen's tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running, incl. his
  updated ingress test); photo_manager **184 passed**
  (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Built (tunnel-free, docs only): CHANGELOG 0.6.1/0.6.2 entries (his
  commits had none), a DOCS "Frame TV library API" line naming the
  direct-LAN route (`http://<home-assistant>:8099`), and the one-word
  `web.py` docstring fix ("ingress + LAN port 8099"). No behaviour
  changed — the LAN surface is Stephen's own code, left exactly as is.
- Disk healthy: `/` 34% used with 73 GB free (was 44%/62 GB Dec 12).
  The Dec 11 disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched — silent 5000 cap and `_developed` stripping still as
  described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click. New possible follow-up (his side): point the frame-tv-pc TV
  page at the LAN port instead of the ingress proxy.

## Overnight 2026-12-15 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 14; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Disk healthy: `/` 34% used with 73 GB free, same as Dec 14. The Dec 11
  disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click, frame-tv-pc TV page pointing at the LAN port (his side).

## Overnight 2026-12-16 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 14; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Disk healthy: `/` 34% used with 73 GB free, same as Dec 14. The Dec 11
  disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- iPlayer VPN gating: pinned by
  `test_queued_iplayer_download_never_runs_without_vpn` (green) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click, frame-tv-pc TV page pointing at the LAN port (his side).

## Overnight 2026-12-17 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 14; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Disk healthy: `/` 37% used with 70 GB free (was 34%/73 GB Dec 14).
  The Dec 11 disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- iPlayer VPN gating: pinned by
  `test_queued_iplayer_download_never_runs_without_vpn` (green) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click, frame-tv-pc TV page pointing at the LAN port (his side).

## Overnight 2026-12-18 (agent — both suites green, no code changes)

No new commits from Stephen since Dec 14; all `[answered]` entries already
acted on; no new `[answered]` entries to act on. No code changes tonight:
every NEXT-STEPS item is done and everything remaining needs Stephen or
the tunnel.

- Suites, both fully green on the untouched tree: media_grabber
  **55 passed** (`TMPDIR=/tmp`, live-Chromium tests running); photo_manager
  **184 passed** (`TMPDIR=/home/frame-tv-pc/.tmp-pytest` on the main disk).
- Disk healthy: `/` 37% used with 70 GB free, same as Dec 17. The Dec 11
  disk-full `[open]` entry is left for Stephen to close.
- Jellyfin re-probed read-only: still up at `http://192.168.1.171:8096`
  (Server 12.4.0, "db21ed7f-jellyfin", setup complete). Key/config/library
  wiring still blocked on Stephen per the Dec 8 `[open]` entry — nothing
  touched, no credentials handled.
- Takeout matching: re-verified still unimplemented (`takeout.py`
  untouched since 0.4.0 — silent 5000 cap and `_developed` stripping
  still as described); the five-gap grouped `[open]` entry still awaits
  Stephen's call.
- Darktable overnight developing: confirmed still OFF by default
  (`processing_enabled` defaults to False; green suite pins it) — untouched.
- iPlayer VPN gating: pinned by
  `test_queued_iplayer_download_never_runs_without_vpn` (green) — untouched.
- Still blocked on Stephen / the tunnel, unchanged: darktable one-folder
  trial, Jellyfin wiring, Takeout fixes decision, disk-entry close-out,
  any real download/PVR/exit-check verification, one real-server Watch
  click, frame-tv-pc TV page pointing at the LAN port (his side).
