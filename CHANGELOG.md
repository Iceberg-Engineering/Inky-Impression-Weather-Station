# Changelog

What changed for the people using the weather station. Versions follow
semantic versioning.

## Unreleased: 2.0.0

A new weather station, rebuilt almost from scratch for the 7.3" Inky
Impression.

### Changed (breaking)

- Forecasts come from **Yr (MET Norway)** or **SMHI** instead of
  OpenWeather, chosen per location. No API key is needed any more.
- The old `weather.py` and `once.py` scripts are gone. Install with
  `deploy/install.sh` (see the README).

### Added

- Two layouts: **overview** (now, the next 12 hours and 7 days) and **week**
  (8 days).
- A **night mode**: automatically from sunset to sunrise, or always on or off.
- The **buttons on the back** switch location (A next, B previous) and
  layout (C), and refresh (D). Hold D for 3 seconds to see WiFi, address and
  the dashboard link.
- A **dashboard** in the browser, on port 8080: add, remove and reorder
  locations, change display settings and saved WiFi networks, and see the
  station's health. Light and dark.
- If no saved WiFi can be reached, the station opens a **setup hotspot**
  ("Vaderstation-setup") so it can be set up again from a phone.
- **Remote support** over Tailscale, and an optional USB network link as a
  last resort.
- A 3D-printable **enclosure** with a desk stand and wall hooks.
- The assembly instructions now say which way the Raspberry Pi goes on the
  display: flat side out, USB ports pointing down. The blank-panel problem
  seen during testing was the Pi mounted the wrong way, not a fault in the
  hardware or software.
