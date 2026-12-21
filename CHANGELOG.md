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

- A third layout, **Jämför** (compare): two places at once, the current one
  and the next in the list, each with now, today (high, low, wind and
  rain) and five days. Button C cycles all three layouts. Versions before
  the low-flash release (PR #7) stop if Jämför is saved, so switch to
  Översikt or Vecka before rolling back to one of them. From that release
  on, an unknown layout shows the overview.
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
- A 3D-printable **enclosure** with a desk stand and a cable hook. The
  Raspberry Pi sits in a pocket on the back under a screw-on cap, and the USB
  cable plugs in straight through it. Wall hanging is not possible, and print
  fit is unchecked until the first print. The stand's front lip is 4 mm and
  its peg heads are smaller, so the station can be lifted 6 mm, pushed onto
  the pegs and lowered into the slots.
- **Assembly instructions** now say which way the Raspberry Pi goes on the
  display: flat side out, USB ports pointing down.

### Calmer screen: fewer flashes

- **Redraw at set times.** New setting `refresh_times` (for example
  `["04:00", "09:00", "12:00", "14:00", "22:00"]`), also in the dashboard.
  The screen is only looked at then. The old every-N-minutes mode is still
  the default.
- **No pointless flash in the every-N-minutes mode.** If the new picture is
  exactly the same as the one on the screen, the station leaves the screen
  alone. A button press or a changed rotation or colour setting still
  redraws, and so does the first check after a restart.
- **Only on a real change.** A new date, a changed forecast day in view, or
  a new place, layout or language redraws. The "now" box, today's cell and
  old data do not.
- **A clearer header.** "Uppdaterad 09:00" and "Kan ändras kl 04 · 09 ·
  12". Old data says "Ingen anslutning · uppdaterad sön 12:07". The
  ticking clock is gone, in both modes: the screen shows when the forecast
  was fetched, never the current time. The info screen says when it was
  drawn ("Ritad 16:50").
- **Buttons redraw at once**, in one flash, also without WiFi. The info
  screen shows the setup hotspot's name, password and address. Its remote
  help row shows the short Tailscale name and IP, and a long WiFi name or
  address is made smaller so nothing runs off the screen.
- **Saving in the dashboard redraws only if the screen would change**, in
  both modes: a new place, layout, language, check times or rotation.
  Saving something the screen doesn't show, such as the contact, leaves it
  alone. In set-times mode a change saved during quiet hours shows at the
  first check after them. A save ends the info screen, and so does the
  next interval or check. "Refresh the screen now" always redraws.
- **Partial refresh where possible** (rarely, in practice: most redraws are
  still full). Needs `inky>=2.7.1`.
- **Light theme** for "auto" night mode in set-times mode.
- **Safer restarts.** A restart or power cut no longer redraws an unchanged
  screen (`state/screen.json`, safe to delete). After boot the station waits
  up to 10 minutes for the time to be set.
- **Note for units still on the old branch** (from before 2.0.0):
  `deploy/update.sh` cannot switch them. They need a one-time manual switch;
  the commands are in the pull request for this change.

### Fixed

- The screen no longer flashes when nothing on it has changed. The panel
  always flashes through its colours for about 30 seconds while it updates;
  the station now skips the update when the new picture is the same as the
  one already shown, such as the WiFi setup screen every 15 minutes.
- While the setup hotspot pauses to retry the saved WiFi networks, the setup
  screen stays up instead of switching to an offline weather screen and
  back.
- **Easier-to-read wind and rain.** The overview's wind speed is now bold
  and the same size as the high and low beside it. The rain amounts
  ("5.4 mm") on the overview and the week view are bold and larger, and so
  is the "Midnattssol" or "Polarnatt" text shown in the far north.
- **The dashboard stays where it was** after you save anything on it
  (locations, display, search and WiFi all used to jump, often to the
  bottom). Without JavaScript the buttons return you to the card you used,
  or to the error message.
- **"Saved." is now a small message that floats** at the bottom, above the
  tab bar on a phone, and fades after a few seconds. It no longer pushes the
  page down. Errors stay until you close them or do something else, and
  screen readers announce both. Without JavaScript the message is a plain
  box at the top of the page and does not fade. Changing or removing a WiFi
  network now says "Saved." too.
- **An unknown layout, night mode or language in the settings no longer
  stops the station.** It uses the default instead (overview, auto, Swedish),
  which makes going back to this version safe after trying a newer one.
  Saving anything in the dashboard on the older version writes that default
  back, so the newer choice is lost.
- Keyboard focus follows the item you used, so pressing Enter on "Up" again
  keeps moving the same place, and after a removal it stays in the list.
