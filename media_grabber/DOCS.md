# Media Grabber

Download BBC iPlayer / BBC Sounds programmes (get_iplayer) and YouTube or other
non-DRM video (yt-dlp) straight to your NAS, from a panel in the Home Assistant
sidebar.

## Before you start

1. **Add your NAS** in *Settings → System → Storage → Add network storage*
   (usage **Media** or **Share**, any name). Media Grabber finds it
   automatically — nothing to type in. If you add more than one, choose which
   to use on the add-on's **Storage** tab. You can also choose **Home
   Assistant storage** (`/media/MediaGrabber` on HA's own disk).
2. **Add a UK WireGuard config** on the add-on's **VPN** tab (iPlayer only
   works from UK IP addresses). For Proton VPN: account.protonvpn.com →
   Downloads → WireGuard configuration → GNU/Linux → a UK server, NetShield
   off. Alternatively drop the file in the add-on config folder as
   `wireguard.conf`.

## How the VPN works (split tunnel)

The tunnel runs in userspace (wireproxy) inside this add-on and is exposed as a
proxy on `127.0.0.1` only. Only get_iplayer is pointed at it — Home Assistant,
other add-ons, the web UI and NAS traffic all use your normal connection. No
extra privileges are needed. If the tunnel is down, or its exit isn't in the
UK, iPlayer jobs are refused rather than leaking out on your home IP.

## Browse tab

Browse BBC iPlayer from any device without a VPN: a Chromium browser runs inside
the add-on, routed through the UK tunnel, and the tab shows its screen. Tap or
click, scroll, type (⌨ opens the keyboard on phones), and use the address bar —
type a programme name to search iPlayer.

- **+ Programme** — queue the episode you're looking at.
- **+ Series** — download all episodes available now and record new ones as
  they're released (the programme name is pre-filled; edit it if needed).

Video playback isn't available in this view; it's for finding programmes. The
browser starts when you open the tab and stops after 10 idle minutes (it uses
roughly 300–500 MB of memory while running).

## The other tabs

- **Search** — text search over iPlayer (needs the UK tunnel): each result
  has **Download** for that episode and **+ Series** for the whole series.
- **Links** — paste an iPlayer link or a YouTube/other-video link directly,
  with whole-series and **Force** (download again) options.
- **Queue** — everything waiting, downloading or recently finished, with
  progress, cancel, retry and clear. Failed jobs retry automatically (3
  attempts) and the queue survives add-on restarts.
- **Series** — your recorded series: checked for new episodes every 4
  hours (`pvr_interval_hours`), each recording kept as get_iplayer finds it.
- **Library** — finished downloads on the NAS, newest first, each with a
  **Watch** button once Jellyfin is connected (below).

## Watching with Jellyfin

Media Grabber downloads; Jellyfin plays. To connect them:

1. In Jellyfin, add the NAS `iPlayer` and `YouTube` download folders as
   libraries (the exact paths are shown on the Storage tab).
2. In Jellyfin: Dashboard → Administration → API Keys → New API Key.
3. In this add-on's **Configuration**, set `jellyfin_url` to your server
   address (found on your network at `http://192.168.1.171:8096`, server
   “db21ed7f-jellyfin”) and `jellyfin_api_key` to the key, then restart
   the add-on. Press **Scan now** on the Library tab's Jellyfin card to
   confirm the key is accepted (a bad key shows an error on the card).

Every finished download then asks Jellyfin to scan for new files, and
the Library tab grows a **Watch in Jellyfin** card with an Open button
and a Scan now button, plus a **Watch** button on every file that opens
that programme's Jellyfin page directly (if Jellyfin hasn't picked the
file up yet, it says so — press Scan now and try again). Leave both
options empty to keep Jellyfin out of the picture — downloads work
exactly the same either way, and a Jellyfin outage never breaks them.

## Frame TV library API

The Frame TV library page (built in the frame-tv-pc repo) talks to these
endpoints — this add-on is the backend half:

- `GET /api/tv/summary` — one call with everything the library view polls:
  `iplayer.available` / `block_reason` (whether search and downloads can
  run right now), `queue` (counts plus active jobs with progress),
  `recent` (finished jobs), `library` (files on disk, newest first),
  `index` (programme-index state), `jellyfin` (configured/url/reachable —
  the playback link; never a secret).
- `GET /api/iplayer/search?q=…&type=tv|radio|all` — programme search, up to
  200 rows (`pid`, `name`, `episode`, `channel`, `minutes`, `thumbnail`,
  …). Needs the UK tunnel: without it the call answers 409 with the reason.
- `POST /api/iplayer/download` — queue an episode or, with `"series": true`,
  a whole series: `{"target": "<pid or iPlayer link>", "title": "…",
  "series": false, "subtitles": false, "force": false}`.
- `POST /api/pvr` — also record future episodes of a series: `{"name": "…",
  "query": "…", "type": "tv", "subtitles": false}`.
- `GET /api/jobs`, `POST /api/jobs/<id>/cancel`, `POST /api/jobs/<id>/retry`,
  `POST /api/jobs/clear` — full queue control.
- Playback of finished downloads goes through Jellyfin (above); the TV page
  finds the server address in `tv/summary → jellyfin.url`.
- `GET /api/jellyfin/watch?file=<name>` — the Jellyfin page for one file
  from `tv/summary → library[].name`: answers
  `{"ok": true, "url": "…/web/index.html#/details?id=…", "title": "…"}` to
  open in a browser, or `{"ok": false, "error": "…"}` when Jellyfin
  doesn't have the file yet (409 while Jellyfin is unconfigured, 400
  without a name). Call it when the viewer presses play, not while
  polling — it asks Jellyfin each time.

All iPlayer access — search included — always goes through the UK VPN.
The TV page should check `iplayer.available` before offering search and
queue actions, and show `block_reason` when the tunnel is down: queueing
while it is down is allowed, but the download itself only ever runs with
a UK exit — without one the job fails (after retries) rather than
touching iPlayer from the home IP.

The TV page calls these endpoints directly over the LAN at
`http://<home-assistant>:8099` (the add-on exposes port 8099 and
accepts private-network clients there; anything outside the LAN gets
403).

## Storage safety

- Media Grabber never falls back from a missing NAS to Home Assistant's disk
  on its own. If the chosen NAS isn't mounted, downloads pause (and any running
  download is stopped) until it's back or you pick another location.
- Home Assistant storage is opt-in, and downloads there stop when HA's disk
  has less than `local_min_free_gb` free, so Home Assistant itself keeps
  working.
- The **Storage** tab shows the location, free space and a write test.

## Space tab (what's using the space?)

Pick a storage location and press **Scan**. Media Grabber walks it once
(read-only) and shows an expandable folder tree with sizes, the largest
files, and any recycle-bin or snapshot folders. If the NAS reports much more
used space than the scan finds, the rest is usually snapshots, the NAS recycle
bin, or other shares on the same volume — check those in the NAS's own
storage manager. Scanning a large NAS over the network can take a while.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `iplayer_folder` / `youtube_folder` | `iPlayer` / `YouTube` | Sub-folders on the NAS |
| `low_space_gb` | `50` | Warn below this much free space |
| `local_min_free_gb` | `8` | With Home Assistant storage selected, stop downloads below this much free space on HA's disk |
| `tv_quality` | `fhd,hd,sd` | get_iplayer `--tv-quality` |
| `youtube_format` | ≤1080p | yt-dlp `-f` format |
| `max_concurrent_downloads` | `1` | Parallel downloads |
| `pvr_interval_hours` | `4` | How often series recordings are checked |
| `iplayer_requires_uk_vpn` | `true` | Turn off only if HA itself is in the UK |
| `vpn_for_youtube` | `false` | Also send yt-dlp through the tunnel |
| `auto_update_tools` | `true` | Update yt-dlp and get_iplayer on each start |
| `jellyfin_url` / `jellyfin_api_key` | *empty* | Jellyfin server address + API key; empty disables the integration |

## Home Assistant entities and events

- `binary_sensor.media_grabber_nas_problem` — storage problem; attributes include `location`, `mode` (`nas`/`local`), `needs_choice`, `network_storage_found`
- `sensor.media_grabber_nas_free` (GB free at the current location)
- `sensor.media_grabber_disk_usage` — GB found by the last Space scan; attributes `top_level`, `biggest_subfolders`, `largest_files`, `recycle_bins`, `storage_used_gb`
- `binary_sensor.media_grabber_uk_vpn`
- `sensor.media_grabber_queue`
- `sensor.media_grabber_last_download`
- Event `media_grabber_finished` with `title`, `status`, `kind`, `error`, `files`

Example: notify when a download fails —

```yaml
triggers:
  - trigger: event
    event_type: media_grabber_finished
    event_data: { status: failed }
actions:
  - action: notify.mobile_app_pixel_8a
    data:
      title: Media Grabber
      message: "{{ trigger.event.data.title }} failed: {{ trigger.event.data.error }}"
```

## Not supported

ITVX, Channel 4, My5, STV and the paid streaming services use DRM-protected
streams; this add-on does not download them.

BBC content is for personal use and requires a TV Licence.
