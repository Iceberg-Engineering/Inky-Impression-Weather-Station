# Handoff: Inky Impression Weather Station

This file carries the project over from the earlier agent setup (a Claude
project with a planning thread) to agents run under
[herdr](https://herdr.dev). It is meant to be read once, top to bottom, by
any agent or person picking the work up. Day-to-day rules for agents live in
[`AGENTS.md`](AGENTS.md); status per item lives in [`ROADMAP.md`](ROADMAP.md).

Snapshot date: 2026-12-01 (panel row updated 2026-12-21).

## 1. Goal

A configurable weather station on a **Pimoroni Inky Impression 7.3"**
(Spectra 6, 800×480, 2025 edition with four buttons on the back) driven by a
**Raspberry Pi Zero 2 W**. It is a fork of Rainer Bunger's OpenWeather
project, reworked almost completely.

The owner (Linus) defined "done" as:

1. a web dashboard for configuration;
2. switching location with the buttons on the back;
3. a night and day mode;
4. a mechanical enclosure that prints on a Bambu H2D.

The first unit will live in the home of a **non-technical user**. Everything
must therefore work headless and zero-touch, recover from WiFi changes on its
own, and be reachable for remote support over **Tailscale**.

## 2. Decisions already made

| Topic | Decision | Why |
|---|---|---|
| Weather providers | **Yr / MET Norway** (default) and **SMHI**, chosen per location. OpenWeather dropped. | No API key needed. OpenWeather's 7-day One Call is now paid. Klart has no public API. |
| MET Norway identification | Send a real `contact` in the User-Agent; never send the `you@example.com` placeholder (MET returns 403 for it). | Found on hardware, 2026-10-26. |
| Locations | Any number, stored in `config.json`; each has its own provider, changeable in place from the dashboard. | Owner request. |
| Layouts | `overview` (now, next 12 h, 7 days), `week` (8 day tiles) and `compare` ("Jämför": the active place and the next in the list, 5 days each; one place falls back to overview; full redraws only). | Owner picked two stacked bands, 2026-12-21. Plan: `docs/plans/2026-12-21-compare-layout.md`. Versions before the low-flash release (PR #7) stop if `compare` is saved (the config check rejects it): switch to `overview` or `week` before rolling back to them. From PR #7 on, an unknown layout shows the overview. |
| Clock | Interval (default every 15 min) or set times, plus button presses. The header shows when the forecast was fetched, never the current time; the info screen says when it was drawn. | A full refresh takes ~30 s and flashes. |
| Night mode | `auto` (sunset to sunrise, NOAA equations incl. midnight sun / polar night), `on`, `off`. | |
| Buttons | A next location, B previous, C next layout, D refresh; hold D 3 s for an info screen (WiFi, IP, Tailscale name, dashboard URL). BCM pins 5, 6, 16, 24. Presses within 1.5 s merge into one redraw. | |
| Dashboard | Flask + **htmx**, no build step, served by the station on port 8080. Concept "A" (light cards, live panel image as hero) with a bottom tab bar on phones and a System tab (last update, WiFi signal in %, Tailscale, version, log). Light/dark follows the OS with a manual toggle. | Lightest option for a Pi Zero; picked by owner 2026-10-27. Mock-ups in [`docs/handoff/`](docs/handoff). |
| WiFi | NetworkManager via `nmcli`, any number of saved networks with priorities. If none is reachable for 2 min, open a **Vaderstation-setup** hotspot (dashboard at `http://10.42.0.1:8080`) and retry saved networks every 10 min. The MAC must never randomise (routers with MAC allow lists): **not implemented yet**, see open work. | Non-technical user; real router trouble during bring-up. |
| Remote support | `deploy/tailscale.sh <auth key>` joins the tailnet with Tailscale SSH; disable key expiry in the admin console. | |
| Last-resort access | Optional `deploy/usb-gadget.sh`: Pi data port becomes a USB network link (`10.55.0.1`). | |
| Install | Raspberry Pi OS **Lite 64-bit**, Bookworm or later (the owner's Pi runs Trixie). `deploy/install.sh` creates a `weather` service user, venv, two services (`weather-station`, `weather-netwatch`), enables SPI/I2C, unattended upgrades, 50 MB journal cap. Config lives in `/opt/weather-station/state/config.json` (service-owned so the dashboard can save). | |
| Panel detection | If the board's ID EEPROM can't be read, fall back to the 7.3" Spectra 6 driver (`display.model: "spectra73"` forces it). | Found on hardware, 2026-11-09. |
| SD card | 32–64 GB **High Endurance**, keep a cloned spare to post to the user if a card dies. | |
| Enclosure | Parametric **CadQuery** (`enclosure/enclosure.py`), exported to STEP and 3MF. Five parts: bezel (M3 heat-set inserts), back shell (flexure buttons, stand keyholes, vents, an opening for the Pi), a screw-on pocket cap over the Pi with the USB opening, desk stand, cable hook (print 1, PETG). 193 × 130 × 32 mm, 44 mm at the cap. Table stand only; no wall hanging. | Owner prints on a Bambu H2D; files are slicer-neutral. |

## 3. Where things are

### Repository

`https://github.com/Iceberg-Engineering/Inky-Impression-Weather-Station`
(moved from `lisberg/` on 2026-11-17; old URLs in README and PR #1 still say
`lisberg` and redirect).

- **`main`** still holds the original fork (`weather.py`, `once.py`,
  OpenWeather). Nothing of the rework has merged yet.
- **PR #1**, branch `claude/project-thread-h0varp`, *draft*: the whole v2
  rework, 25 commits. Package `station/`, `deploy/`, `enclosure/`, `tests/`
  (37 pytest tests), CI in `.github/workflows/test.yml`, README rewritten.
  The Pi at the owner's home runs this branch from `/opt/weather-station`.
- No releases or tags exist yet. No `CHANGELOG.md`, design doc or roadmap
  existed before this handoff; `ROADMAP.md` is new.

*(2026-12-13: PR #1 merged to `main` without the planned independent review,
the repo URLs now read `Iceberg-Engineering/`, and `CHANGELOG.md` exists. No
release or tag yet. The status lives in [`ROADMAP.md`](ROADMAP.md).)*

### Files from the old project's shared folder

| What | Where now |
|---|---|
| Enclosure print files `bezel`, `back`, `stand`, `cable_hook` (`.3mf` + `.step`) | Already in PR #1 at `enclosure/out/`, byte-identical to the shared-folder copies. |
| Latest enclosure renders (front, back, back flat, back on stand) | [`docs/handoff/enclosure-*.png`](docs/handoff) |
| Dashboard redesign screenshots (desktop/phone × light/dark) | [`docs/handoff/dashboard-*.png`](docs/handoff) |
| Interactive dashboard concept canvas | Was a claude.ai artifact; not portable. The screenshots above show the chosen design. |
| Owner's chat screenshots (SD card listing, error pages, router lists) | Not carried over; they were one-off troubleshooting images. |

## 4. Status

| Area | State |
|---|---|
| Software (steps 1–3 of the plan) | Written, tested in CI with sample data and fake `nmcli`, and **running on the real Pi**: service starts, buttons register, dashboard works (add/remove/reorder locations, change provider in place), Yr and SMHI fetch live data. |
| Panel | **Working (2026-12-19).** The blank or erratic panel was not a solder or contact fault. The Pi Zero 2 W had been mounted on the Inky's header flipped over and turned 180°. Mounted correctly, the panel draws clean images, including the WiFi setup screen (a normal Spectra 6 redraw: about 30 s of colour flashing, then a sharp picture). Correct mounting: the Pi's flat side faces outward, its chip side faces the Inky, and its USB ports point down toward the bottom edge. `sudo i2cdetect -y 1` now shows the ID chip at 0x50 (confirmed 2026-12-21). The ID-chip fallback in `station/display.py` stays; it is harmless. |
| Enclosure (step 4) | All owner measurements are in. Parts were printed on 2026-11-04; **fit not yet reported back** (check glass drops in with ≤0.5 mm play, window doesn't cover the image). Open question: seen from the back, are the buttons on the **right** edge? The model assumes right. |
| Deployment to the remote home | In progress. Tailscale is joined and SSH over it works (2026-12-21); confirm key expiry is disabled. Adding the target WiFi and the rest of the handover checklist (README "Setting it up for someone else") still to do. |
| Merge / release | PR #1 is a draft. Not reviewed by an independent agent yet, not merged, no tag. |

## 5. Open work, in suggested order

1. **Get the panel drawing.** Done 2026-12-19. The cause was the Pi Zero
   mounted flipped and turned 180°, not a hardware fault. The ID chip answers
   at 0x50 (`sudo i2cdetect -y 1`, confirmed 2026-12-21).
2. **Confirm enclosure fit** from the owner's print, and the button side.
   Adjust `Board` values in `enclosure/enclosure.py`, regenerate `out/`.
3. **Bring PR #1 to mergeable**: rebase on `main`, run the independent
   review (Gunvor, then Sigvard), fix findings, update repo URLs from
   `lisberg/` to `Iceberg-Engineering/`, add `CHANGELOG.md` with a
   plain-language entry, mark ready. PR #1 covers four plan steps in one
   PR because it predates the one-PR-per-item rule; ask the owner before
   splitting it.
4. **Release v2.0.0** after merge (breaking: OpenWeather and the old scripts
   are gone).
5. **Pin the WiFi MAC address.** Set `802-11-wireless.cloned-mac-address permanent` on every
   connection created by `station/wifi.py` `add()` and `deploy/add-wifi.sh`, so
   routers with MAC allow lists keep accepting the Pi. Today it is only set by
   hand (it was suggested for the owner's hand-made WiFi profile).
6. **Pre-handover checklist** for the remote unit: Tailscale with key expiry
   disabled, target WiFi pre-loaded, a cloned spare SD card, dashboard
   password decision, real `contact` set.
7. **First full project review** (security, performance, reliability, code
   quality, accessibility/UX, cost, ops) by fresh agents to seed the next
   roadmap round.

Ideas mentioned but not committed to: STL export of the enclosure; a
12 × 8 mm cable slot that the micro-USB plug passes through; USB gadget mode
enabled by default.

## 6. Owner's working rules

These are Linus's standing rules. They apply to every agent.

- **Peer review per PR.** Every PR gets an independent, context-free review
  agent first. Author and reviewer iterate until both are satisfied, *then*
  it goes to Linus.
- **Project review per roadmap round.** After each round, fresh agents do a
  full review (security, performance, reliability, code quality,
  accessibility/UX, cost, ops) to feed the next roadmap.
- **Feedback watcher.** One agent watches incoming user feedback and
  investigates each ticket.
  *(2026-12-13: no routines for now; there is no feedback channel to watch
  yet.)*
- **Git.** Merge with **Rebase and merge**, never squash. Keep PR branches
  rebased on `main`; never merge `main` into them. After resolving a rebase,
  check for leftover conflict markers (`git grep -n '^<<<<<<<\|^>>>>>>>'`)
  before pushing.
- **Commits** use Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`
  …; `!` for breaking changes).
- **Releases** are tagged with semantic versioning: features bump minor,
  fixes bump patch, breaking changes bump major.
- **One PR per roadmap item.** Every user-visible PR adds a plain-language
  entry to `CHANGELOG.md`.
- **Planning.** Keep `ROADMAP.md`'s status column (and the design doc's
  build-status table, once one exists) up to date as work merges.
- **Secrets.** When asking Linus to add a dashboard/CI secret, remind him to
  choose type *Secret* (not *Text*) and paste it on one line.
- **Deploys.** If merging to `main` deploys something, say so when the PR is
  ready; Linus's merge is the go-ahead. (Today nothing auto-deploys: the Pi
  pulls with `deploy/update.sh`.)
- **Approval needed** for: commit/push, hardware actions (flashing an SD
  card, anything run on the Pi), merging.
  *(2026-12-13: the owner lets the team commit, push and open PRs without
  asking. Merging, tags and hardware actions still need approval.)*
- Keep personal details (names of relatives, home network names, MAC
  addresses, e-mail) **out of this public repository**.

## 7. Agent team

> **2026-12-13:** the team below was replaced by one built with the herdr
> teams plugin. It is defined in [`team/`](team) (roster and checks in
> `team/team.toml`, each member's text in `team/members/`); `agents/`,
> `agent-names.md` and `tools/gen_agents.py` are gone. The new roster keeps
> Börje, Ulf, Tore, Gunvor, Sigvard, Ingvar and Arne, and adds Hjalmar
> (hardware and enclosure) and Ingrid (designer). Start with plain `claude`
> in the repo. The text below is kept as the 2026-12-01 record.

The role definitions are in [`agents/`](agents) (single source of truth),
with names, tiers and models in [`agent-names.md`](agent-names.md). Generated
Claude Code copies are in `.claude/agents/`. Herdr itself has no agent
definition format: it runs existing CLIs (Claude Code, Codex, Pi, …) in
panes, and each CLI reads its own files. Claude Code reads `CLAUDE.md` (which
points to `AGENTS.md`) and `.claude/agents/`; Codex and most others read
`AGENTS.md`.

To start: open the repo in herdr, launch the leader (Börje) in one pane with
this file and `AGENTS.md` as context, and let it delegate.
