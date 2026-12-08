# NEXT-STEPS — media_grabber repo (Home Assistant add-ons)

This repo holds two HA apps: `media_grabber/` (BBC iPlayer + YouTube
downloader to a NAS, split-tunnel UK VPN) and `photo_manager/` (NAS photo
dedupe, darktable developing, Google Photos upload). Work top to bottom.
Keep both apps' test suites green (see README.md for how to run them).
Decisions and blockers go in DECISIONS.md as [open] entries.

## First night — inventory

- [ ] Run both apps' pytest suites; fix trivial failures; record the state
      of each app in this file.
- [ ] Read photo_manager/DOCS.md and media_grabber/DOCS.md; list anything
      documented but unimplemented, or implemented but undocumented.

## photo_manager

- [ ] Verify the duplicate flow end to end in tests: CR2 scan → report →
      checksum-verified quarantine move with thumbnails. Never delete
      outright — quarantine only.
- [ ] The darktable overnight developing stays OFF until Stephen enables
      it — do NOT enable it. File a DECISIONS.md [open] entry summarising
      what enabling would do and what it needs from him.
- [ ] Review the Google Photos missing-upload detection (Takeout
      comparison) for gaps; propose fixes here before implementing
      anything that uploads.

## media_grabber (downloader)

- [ ] Progress the browse/queue design: a get_iplayer catalogue page with
      a queue (episode / whole series) feeding an HA grabber queue, with
      Jellyfin for playback. The Proton UK tunnel config is NOT on this
      machine and must never be requested as a credential — build
      everything that does not need the tunnel; tunnel-dependent steps go
      to DECISIONS.md.
