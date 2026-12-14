# DECISIONS — questions for Stephen

Format: `## [open] <date> - <short question>` with Context, Options and
a recommendation. The overnight agent never picks these itself — when
Stephen answers, mark the entry `[answered]` with his reply and act on it.

## [open] 2026-12-11 - The NUC's disk is full — please free at least 5 GB

Context: the root disk is 100% full (`/` 116 GB, 109 GB used, 905 MB
free, checked 2026-12-11). Two consequences: (1) the photo_manager test
suite can't run green here — its develop tests stop with `low_space`
below `develop_min_free_gb` (5 GB), so 47 tests fail on the clean tree
with no code change involved (verified tonight); (2) a full system disk
will soon break other things (updates, browsers, logs). The agent freed
nothing: the space is all yours, and it never deletes your files. The
biggest items under home are `RetroArch` (74 GB), `.config` (12 GB),
`android-sdk` (4.8 GB), `.gradle` (1.4 GB) and `.cache` (1.1 GB).
media_grabber is unaffected — its suite runs on /tmp (see NEXT-STEPS)
and is fully green including the live-Chromium tests.

Options: (a) you free ≥5 GB (whatever you can spare — e.g. trim
RetroArch ROMs/caches, old SDKs, or `.cache`) and the agent re-runs the
photo_manager suite next night; (b) you point the agent at a specific
folder it may clear (it will list names first and only clear what you
name); (c) leave it — photo_manager stays on its last green run until
the disk has room.
Recommendation: (a) — nothing here is safe for the agent to choose
alone, and 5 GB restores the safety net for all photo_manager work.

## [open] 2026-12-10 - Takeout matching: which of the five fixes do you want?

Context: the Takeout comparison (which photos are already in Google
Photos) has five known gaps, reviewed 2026-12-08 and re-verified tonight
— none of them is implemented, and all touch upload-adjacent matching,
so nothing was changed without your call. (1) "Already there" can mean
the camera JPEG is in Google, not the developed version: `normalise()`
strips `_developed`, so a same-name camera JPEG uploaded years ago marks
the RAW done and the better developed JPEG is never sent. (2) The
5000-photo selection cap is silent: `takeout.resolve()` truncates and
the UI never says "first 5000 of N". (3) Video sidecars can false-match:
a same-stem video in Google (e.g. `IMG_0001.MOV` from the same camera,
same day) marks the CR2 as uploaded. (4) Photos dated from file time
(no EXIF) always read as "missing", so re-uploading can put duplicates
in Google. (5) Unconfirmed, needs real data: the 2-second "possibly"
window assumes Google's `photoTakenTime` equals the EXIF wall clock read
as UTC — if Google applies a timezone offset, renamed files silently
drop from "possibly" to "missing" (safe direction, just noisier).

Options: (a) implement the safe display-only fixes now — (2) "first 5000
of N" notice and (4) a distinct "no capture date, check before
uploading" flag — and leave the matching-behaviour changes (1) and (3)
for your call below; (b) also fix the matching: (1) show a per-photo
"matched as ‹title›" note plus an "upload developed versions anyway"
choice, and (3) ignore video/container sidecars when matching stills;
(c) leave everything as is.
Recommendation: (b), but in two steps — ship (2)+(4) first (purely
informational, cannot change what gets uploaded), then (1)+(3) once
you've said which developed-version behaviour you want. (5) needs one
real Takeout export to check against; no code change either way.

## [open] 2026-12-08 - Jellyfin: server found, but the API key needs you

Context: the server IS where you said — `http://192.168.1.171:8096`
(Jellyfin Server 12.4.0, name “db21ed7f-jellyfin”, setup already done).
But creating an API key needs a Jellyfin admin login, and the agent has no
Jellyfin or HA credentials and must never handle any — every key/library
endpoint answers 401 without one (verified tonight). For the same reason it
can't write the URL/key into the add-on Configuration or add libraries
itself (add-on config lives on your HA box, not in this repo).

What to do (all in your own UIs, nothing to send back): (1) in Jellyfin:
Dashboard → Administration → API Keys → New API Key; (2) in the Media
Grabber add-on **Configuration**, set `jellyfin_url` to
`http://192.168.1.171:8096` and `jellyfin_api_key` to the key, restart the
add-on, then press **Scan now** on the Library tab's Jellyfin card (a bad
key shows an error on the card); (3) in
Jellyfin, add the NAS `iPlayer` and `YouTube` download folders as libraries
(use the paths as the Jellyfin container sees them — the Storage tab shows
the NAS side; if Jellyfin can't see the NAS mount, that needs fixing first).

Still to verify afterwards (needs the VPN tunnel too): download one thing
and confirm it appears in Jellyfin without a manual scan, proving the
refresh hook works. The add-on only ever asks Jellyfin to scan / tests the
key — it has no library-management call, so step (3) stays a UI job.

Options: (a) you wire the URL + key and libraries as above; (b) skip
Jellyfin and keep the Library tab as the catalogue (leave both options
empty).
Recommendation: (a) — the server is up and the plumbing is idle-when-empty,
so connecting it is all upside; playback is the missing half of the design.

## [open] 2026-12-08 - Darktable one-folder trial needs you to press the button

Context: the one-folder trial (agreed 2026-12-08) can't run from here: this
machine has no darktable, no NAS mount and no CR2 files — darktable only
exists inside the Photo Manager add-on container, and the agent has no way
to reach the add-on UI (no HA access, and it must never handle credentials).
Nothing was changed: overnight developing is still OFF by default and was
not touched.

What to do (about 2 minutes of clicking, then it develops one folder): in
the Photo Manager add-on, Develop tab: (1) under **Which photos** press
**Choose a folder…** and pick ONE small folder inside the photo folder;
(2) leave **Automatic overnight developing** OFF; (3) press **Develop now**
(it works with the switch off). Optionally first use **Try it on one photo**
to preview the look without saving anything. To undo the scoping afterwards,
press **All photos**.

Please report back: which folder, how many JPEGs came out vs failed, and —
the important part — how the JPEGs look next to the camera's own pictures
(too dark/bright/saturated?). If the look is wrong, say so before anything
overnight is switched on; the Look preset (Standard/Sigmoid/Classic/Minimal
under **Look and quality**) is the thing we'd change first.

Options: (a) you run the trial as above and report back; (b) skip the trial
and stay on manual **Develop now** per folder.
Recommendation: (a) — the trial is exactly what the decision asked for, and
only your eyes can judge the look.

## [answered] 2026-12-08 - Turn on darktable overnight developing?

Decision (Stephen, 2026-12-08): Option (c) - trial it on ONE folder first. Run the one-folder trial, report the results and how the JPEGs look, and leave overnight developing OFF until Stephen confirms.

Context: Photo Manager's developing (CR2 → JPEG with darktable) is
finished and tested but switched OFF, as instructed — `processing_enabled`
defaults to False, anything odd saved means off, and the scheduler does
nothing while off (pinned by tests). "Develop now" already works with the
switch off, so nothing is blocked.

What turning it on does: every night 01:00–06:00 (times configurable via
`develop_start_hour`/`develop_end_hour`) it scans for new CR2s and develops
each once with the "Standard (filmic)" look at quality 92 into
`PhotoManager/Processed` (mirroring the photo folder), skipping nothing.
Each photo is developed on a private copy, the JPEG is validated and
renamed into place, existing files are never overwritten, RAWs are never
touched, and it stops if the NAS drops below `develop_min_free_gb` (5 GB).
First run on a big library will take several nights (it resumes nightly).

What it needs from Stephen: (1) say go / no-go; (2) optionally first try
"Develop only one folder" + "Try it on one photo" on the Develop tab and
confirm the look suits him; (3) confirm the JPEG destination (separate
folder vs next to each RAW).

Options: (a) leave off, keep manual "Develop now"; (b) turn on with
defaults; (c) turn on after a scoped trial.

Recommendation: (c) — run one folder first, glance at the JPEGs, then
switch on overnight developing.

## [answered] 2026-12-08 - Jellyfin: server address, API key and library folders?

Decision (Stephen, 2026-12-08): The agent should autodetect the Jellyfin server (check the Home Assistant box first - Jellyfin is believed to run there), create an API key itself, and wire the URL and key into the add-on config. Stephen explicitly authorises the agent to create the Jellyfin API key for this task.

Context: Media Grabber now has Jellyfin plumbing (v0.5.0): when
`jellyfin_url` and `jellyfin_api_key` are set in the add-on Configuration,
each finished download triggers a Jellyfin library refresh, and the
Library tab gets an "Open in Jellyfin" button. Empty = everything is off
and downloads are unaffected. The agent built and tested this against a
fake server — no real Jellyfin was reachable, and the agent must never
handle credentials, so Stephen does the connecting.

What it needs from Stephen (all in his own UIs, nothing to send back):
(1) the Jellyfin server's base URL as seen from this machine
(e.g. `http://<host>:8096`) into `jellyfin_url`; (2) a Jellyfin API key
(Dashboard → Administration → API Keys → New API Key) into
`jellyfin_api_key`; (3) in Jellyfin, add the NAS `iPlayer` and `YouTube`
download folders as libraries (the exact paths are shown on the Storage
tab); (4) download one thing and confirm it appears in Jellyfin
(preferably without a manual scan, proving the refresh hook works).

Options: (a) wire it up as above; (b) skip Jellyfin and keep the Library
tab as the catalogue (leave both options empty).

Recommendation: (a) — the plumbing is done and idle-when-empty, so there
is no cost to connecting it; playback is the missing half of the design.

## [answered] 2026-12-08 - Should iPlayer search work without the VPN (cached index)?

Decision (Stephen, 2026-12-08): iPlayer always needs the VPN - search and downloads stay VPN-gated; no cached or off-VPN search.

Context: the iPlayer search tab currently refuses to search unless the UK
tunnel is up with a UK exit — same rule as downloads. get_iplayer keeps a
local programme index, so search *could* work offline against the cached
list once one refresh has happened. The agent did not build this: it
couldn't verify get_iplayer's offline behaviour without the tunnel, and
there is a design principle at stake ("iPlayer traffic never leaves on the
home IP") — a wrong guess would either leak requests or return confusing
empty results.

Options: (a) keep search VPN-gated (status quo — simplest, consistent);
(b) allow search against the cached index with the proxy removed and a
clear "results may be stale / refresh needs the VPN" note; (c) read-only
cached catalogue page separate from search (browsing only, no download
buttons until the VPN is up).

Recommendation: (a) for now — revisit (b) after the tunnel exists and the
offline behaviour can be verified for real. If Stephen often browses from
outside the home network, (c) is the nicer long-term shape.

## [answered] 2026-12-08 - How should the Frame TV page reach the media_grabber API?

Decision (Stephen, 2026-12-08): The Frame TV reaches this API proxied through Home Assistant ingress (implemented in the frame-tv-pc repo); support that from the API side if needed. No new LAN port on the add-on.

Context: The TV library backend is done in this repo (`GET /api/tv/summary`,
search, queue endpoints — see media_grabber DOCS "Frame TV library API"),
but the add-on only serves its API over Home Assistant ingress: the Flask
app refuses every client except the Supervisor and loopback. The TV page
runs in Chromium on the NUC (a different host, served from the NUC
webhook), so it cannot call the API directly today. The agent could not
verify HA ingress authentication from here (no HA instance reachable, and
it must never handle credentials), so this needs Stephen.

Options: (a) the NUC backend proxies media_grabber calls through the HA
ingress URL using its HA credential — no add-on change, if ingress
accepts that credential from a LAN client (needs verifying against the
real HA); (b) the add-on grows a LAN port (`ports:` in config.yaml) plus
an IP-allowlist option, so the NUC calls it directly — small build, but a
new network surface to keep safe.

Recommendation: (a) if it works — no new attack surface, and the NUC
already needs an HA token for cameras; fall back to (b) if ingress won't
authenticate a LAN client.

Update (2026-12-14, overnight agent): Stephen implemented fallback (b)
himself on 2026-12-13 (commits `bba1e6e` v0.6.1: `ports:` mapping for
8099/tcp; `fc86cda` v0.6.2: private-network clients accepted, all other
non-ingress clients still 403, test updated). The ingress proxy is no
longer needed for the TV page; DOCS/CHANGELOG now describe the LAN
route. Any device on the home LAN can now queue/cancel downloads via
port 8099 — that is the accepted trade-off of the fallback Stephen
chose, not something for the agent to revisit.
