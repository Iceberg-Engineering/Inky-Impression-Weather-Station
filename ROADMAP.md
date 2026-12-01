# Roadmap

Status values: `done`, `in review`, `in progress`, `blocked`, `planned`.
Update the status column when an item merges. One PR per item.

## Round 1: v2 rework (agreed 2026-10-19)

| # | Item | Status | PR | Notes |
|---|---|---|---|---|
| 1 | Core: `config.json`, provider interface (Yr, SMHI), 800×480 layouts, clock, sunrise/sunset, night theme | in review | #1 (draft) | Running on the Pi. |
| 2 | Buttons, info screen, systemd, installer, Tailscale join, WiFi fallback hotspot | in review | #1 (draft) | Buttons register on hardware. Hotspot tested at the office. |
| 3 | Flask + htmx dashboard: locations, display settings, WiFi list, System tab, light/dark | in review | #1 (draft) | Works on hardware. |
| 4 | CadQuery enclosure: bezel, back, stand, cable hooks (STEP/3MF) | in review | #1 (draft) | Printed 2026-11-04; fit not reported yet. Button side (right, seen from back) to confirm. |
| 5 | Panel draws on hardware | blocked | none | Owner to check header solder joints and seating. Software ruled out. |
| 6 | Independent review of PR #1, fixes, repo URL update, `CHANGELOG.md`, merge | planned | #1 | Rebase on `main` first. |
| 7 | Release `v2.0.0` | planned | none | Breaking: OpenWeather and the old scripts removed. |
| 8 | Pin the WiFi MAC (`cloned-mac-address permanent`) in `wifi.add()` and `add-wifi.sh` | planned | none | Needed for routers with MAC allow lists. |
| 9 | Pre-handover setup for the remote unit (Tailscale, WiFi, spare SD card, dashboard password, contact) | planned | none | Mostly owner actions, guided by README. |

## Round 2

To be filled from the full project review (security, performance,
reliability, code quality, accessibility/UX, cost, ops) after round 1.
