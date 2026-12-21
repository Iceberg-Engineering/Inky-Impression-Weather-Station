# Roadmap

Status values: `done`, `in review`, `in progress`, `blocked`, `planned`.
Update the status column when an item merges. One PR per item.

## Round 1: v2 rework (agreed 2026-10-19)

| # | Item | Status | PR | Notes |
|---|---|---|---|---|
| 1 | Core: `config.json`, provider interface (Yr, SMHI), 800×480 layouts, clock, sunrise/sunset, night theme | done | #1 | Running on the Pi. |
| 2 | Buttons, info screen, systemd, installer, Tailscale join, WiFi fallback hotspot | done | #1 | Buttons register on hardware. Hotspot tested at the office. |
| 3 | Flask + htmx dashboard: locations, display settings, WiFi list, System tab, light/dark | done | #1 | Works on hardware. |
| 4 | CadQuery enclosure: bezel, back, stand, cable hooks (STEP/3MF) | done | #1 | Printed 2026-11-04; fit not reported yet. Button side (right, seen from back) to confirm. |
| 5 | Panel draws on hardware | done | #6 | Cause: the Pi Zero was mounted on the Inky's header flipped and turned 180°. Remounted correctly, the panel draws clean images, including the WiFi setup screen (2026-12-19). `i2cdetect -y 1` shows the ID chip at 0x50 (confirmed 2026-12-21). |
| 6 | Independent review of PR #1, fixes, repo URL update, `CHANGELOG.md`, merge | done | #1, #4 | Merged 2026-12-13 without the independent review (waived by the owner); the first full project review, after round 1, covers it. |
| 7 | Release `v2.0.0` | planned | none | Breaking: OpenWeather and the old scripts removed. |
| 8 | Pin the WiFi MAC (`cloned-mac-address permanent`) in `wifi.add()` and `add-wifi.sh` | planned | none | Needed for routers with MAC allow lists. |
| 9 | Pre-handover setup for the remote unit (Tailscale, WiFi, spare SD card, dashboard password, contact) | in progress | #9 | Mostly owner actions, guided by README. Tailscale joined and SSH over it works (2026-12-21); confirming key expiry is disabled, WiFi, spare SD card, dashboard password and contact still to do. |
| 10 | Low-flash redraws: set times, change rule, partial refresh | done | #7 | Plan: `docs/plans/2026-12-20-low-flash.md`. Needs `inky>=2.7.1`; owner confirms on the Pi. |
| 11 | Enclosure: pocket cap over the reworked Pi (35 mm), USB through the cap, table stand only | in review | to be filled in | Plan: `docs/plans/2026-12-21-pi-pocket.md`. Reprint back, cap and stand; owner checks print fit. |
| 12 | Two places at once (Jämför layout) | in review | #10 | Plan: `docs/plans/2026-12-21-compare-layout.md`. Owner checks the panel on the Pi. |

## Round 2

To be filled from the full project review (security, performance,
reliability, code quality, accessibility/UX, cost, ops) after round 1.
