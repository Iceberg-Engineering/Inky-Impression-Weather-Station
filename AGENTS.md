# AGENTS.md

Instructions for coding agents working in this repository. Read
[`HANDOFF.md`](HANDOFF.md) first if you are new to the project, and
[`ROADMAP.md`](ROADMAP.md) for what is being worked on.

## Project in one paragraph

A weather station for the Pimoroni Inky Impression 7.3" (Spectra 6,
800×480) on a Raspberry Pi Zero 2 W. Python package `station/` fetches
forecasts from Yr/MET Norway or SMHI, renders them with Pillow, draws them on
the e-ink panel, reads the four rear buttons with gpiozero and serves a
Flask + htmx dashboard on port 8080. `deploy/` holds the installer, systemd
units, Tailscale and WiFi helpers. `enclosure/` is a CadQuery model exported
to STEP/3MF. The unit runs unattended in a non-technical user's home, so
robustness and remote supportability beat features.

> As of 2026-12-01 the v2 code is on the PR #1 branch
> `claude/project-thread-h0varp`; `main` still holds the old fork.

## Repository boundary

This is a single-repo project. Everything outside it is an **external
contract** and goes through Ingvar, the integration member (see `team/members/ingvar.md`):

- MET Norway Locationforecast 2.0 (requires an identifying User-Agent with a
  real contact; caches by `Expires`).
- SMHI open data (snow1g, falling back to pmp3g).
- Nominatim place search (dashboard).
- The Pimoroni `inky` driver and the panel's ID EEPROM / SPI / GPIO pins.
- NetworkManager via `nmcli` and its polkit rule; Tailscale CLI.
- The `config.json` schema (read by the station, written by the dashboard,
  documented in README) and the on-disk state in `/opt/weather-station/state/`.
- The enclosure's fit to the physical board (`Board` class measurements).

## Verification matrix

Run what matches the files you changed. CI runs the first two rows on every
push.

| Changed | Command | Notes |
|---|---|---|
| Any Python | `python3 -m pytest -q` | Needs `pip install pillow requests flask pytest`. Runs without a panel. |
| `deploy/*.sh` | `for f in deploy/*.sh; do bash -n "$f"; done` | Syntax only. Behaviour needs a Pi. |
| `station/render.py`, layouts, i18n | `python3 tools/preview.py` and look at `docs/preview-*.png` | Regenerate previews if the look changed. |
| Providers | `python3 -m station --preview out.png -v` | Needs internet to api.met.no / opendata-download-metfcst.smhi.se. |
| Dashboard (`web.py`, templates, CSS) | pytest `tests/test_web.py`, plus a headless-browser screenshot at phone and desktop width, light and dark | |
| `enclosure/enclosure.py` | `pip install cadquery && python3 enclosure/enclosure.py` | Fails on any part collision; regenerates `enclosure/out/`. Commit the outputs. |
| Anything touching GPIO, SPI, WiFi, systemd | Test on the Pi | **Hardware action: needs the owner's approval.** Write the exact commands for the owner to run. |

Not verifiable in CI: the real panel, buttons, NetworkManager, the setup
hotspot, Tailscale, print fit. Say so in every summary that touches them.

## Working rules

- Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`,
  `test:`; `!` for breaking changes).
- One PR per roadmap item. User-visible changes add a plain-language entry
  to `CHANGELOG.md`.
- Every PR gets an independent, context-free review before it goes to the
  owner; author and reviewer iterate until both agree.
- Merge with **Rebase and merge**, never squash. Keep branches rebased on
  `main`; never merge `main` into a branch. After a rebase, check for
  leftover conflict markers before pushing.
- Tag releases with semver (feature → minor, fix → patch, breaking → major).
- Update `ROADMAP.md` status as items merge.
- The team commits, pushes and opens PRs without asking. Merging, tags and
  releases, and any hardware action (flashing an SD card, running commands
  on the Pi) need the owner's approval.
- The repository is **public**: no personal names of relatives, home
  network names, MAC addresses, e-mail addresses, auth keys or passwords in
  code, docs, commits or PR text.
- Keep it light for a Pi Zero 2 W (512 MB RAM): no front-end build step, no
  heavy dependencies, minimal SD card writes.

## Team

This project has an agent team led by Börje.

- Start with plain `claude`. Börje is the default agent here. With Copilot, start with `copilot --agent borje`.
- The team is defined in `team/`: `team/team.toml` has the roster, the checks and the finish mode, and `team/members/<id>.md` has each member's text.
- The files under `.claude/agents/` and `.github/agents/` are generated from `team/`. Do not edit them by hand.
- Plans are written to `docs/plans/<date>-<topic>.md`.
- Routines run as `general-purpose` on purpose.
- Finish mode is `pr`: the team commits, pushes and opens PRs; only the owner merges.
- Members: Börje (leader), Ulf (developer), Hjalmar (hardware and enclosure), Arne (architect, documents), Tore (tester), Gunvor (reviewer), Sigvard (security reviewer), Ingvar (integration), Ingrid (designer).
