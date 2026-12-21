# Inky Impression Weather Station

A configurable weather station for the Pimoroni Inky Impression 7.3" e-ink
display (800×480), driven by a Raspberry Pi Zero 2 W.

| Day | Night |
|---|---|
| ![Overview, day](docs/preview-overview-day.png) | ![Overview, night](docs/preview-overview-night.png) |
| ![Week, day](docs/preview-week-day.png) | ![Week, night](docs/preview-week-night.png) |
| ![Compare, day](docs/preview-compare-day.png) | ![Compare, night](docs/preview-compare-night.png) |

- Forecasts from **Yr / MET Norway** or **SMHI**, chosen per location. No API key needed.
- Any number of saved locations.
- Three layouts: `overview` (now, next 12 hours, 7 days), `week` (8 day tiles) and `compare` ("Jämför", two places at once, see below).
- Date, sunrise and sunset, with midnight sun and polar night handled.
- Night theme (light text on black) after sunset, or forced on/off. At set times, "auto" gives the light theme (see below).
- Keeps showing the last forecast when the network drops, with a notice.

By default the screen redraws every 15 minutes. A redraw of the 7.3" panel
flashes the whole screen for about two minutes, so there is a calmer mode
too: see [Redraws and flashing](#redraws-and-flashing).

## Dashboard

Open `http://vaderstation.local:8080` (or the station's Tailscale name) from
any phone or computer on the same network. From there you can:

- see what the screen shows and refresh it;
- search for places and add, reorder, show or remove them;
- change layout, night mode, language, quiet hours, and when the screen
  redraws (every few minutes, or at set times you choose);
- add WiFi networks (all are remembered, highest priority wins), change
  their priority or remove them.

<img src="docs/dashboard.png" width="320" alt="Dashboard on a phone">

There is no password by default, since it is only reachable on the home
network and your tailnet. Set `dashboard.password` in the config to require one.

## The Jämför layout (two places at once)

"Jämför" shows two places on one screen, one above the other: the place you
are looking at, and the next one in your list (after the last place it wraps
round to the first). Each place gets its own band with its name, the
temperature now, today's high and low with the wind and rain, and the next
five days. There is no hourly strip. The top line shows the date and when
the forecast was fetched. If the two were fetched at different times, it
shows the older.

- **A and B** move the pair along your list. With places Stockholm, Luleå and
  a third, A turns "Stockholm + Luleå" into "Luleå + the third".
- **C** goes overview, then week, then Jämför, then back to overview. With
  only one place saved, C skips Jämför (it would only show the overview).
- **One place only:** Jämför shows the overview instead. While Jämför is
  chosen, the dashboard says so and asks you to add a second place.
- **Old data:** if a forecast that is shown is old, the top line says so, and
  that place's name is drawn in the warning colour. If one place has no
  forecast at all, its band says "Ingen prognos" and the other band still
  draws; the top line keeps its normal wording.
- **Extra traffic:** each check asks Yr or SMHI for two forecasts instead of
  one. That is still very little.
- It always redraws the whole screen (no partial refresh).

## Buttons

| Button | Press | Hold 3 s |
|---|---|---|
| A | next location | |
| B | previous location | |
| C | next layout | |
| D | refresh now | info screen: WiFi, IP, Tailscale name, dashboard address, and the setup hotspot's name, password and address while it is up |

Presses within about 1.5 seconds are combined into one redraw, so pressing A
three times skips straight to the third location. A press always redraws at
once, in a single flash, because the person pressing is not watching the
screen. This holds during a WiFi outage too, even while the setup hotspot is
up. The info screen is temporary: the next check puts the forecast back.

## Redraws and flashing

Every full redraw flashes the panel through its colours for about two
minutes. No driver setting turns that off. To keep it rare, the station can
redraw only at set times, and only when something has really changed.

**Set times.** Put `"refresh_times": ["04:00", "09:00", "12:00", "14:00", "22:00"]`
in the config, or choose "At set times" under the redraw setting in the
dashboard. The station then looks at the screen only at those times and
ignores `refresh_minutes`. Leave the list empty (the default) for the plain
"every N minutes" mode. Old configs keep working.

**What counts as a change.** At a check, the station redraws only if:

- the date is new;
- a forecast day you can see has changed: its weather symbol (a sun by day
  and a moon by night count as the same), rain starting or stopping, or a
  shown temperature moving by 2 degrees or more;
- a new day has come into view;
- you changed location, layout or language.

These do not count: the "now" box and today's own cell (they swing during
the day anyway), old data on its own, and the data becoming fresh again
after an outage. No change means no redraw, and the screen stays still.
Restarts, reboots and power cuts do not redraw a screen that is known and
unchanged.

**Interval mode.** At each interval the station builds the new picture and
compares it with the one on the panel. If there is no visible change,
nothing is drawn and the screen does not flash. A button press, "refresh
now", a change of rotation or saturation, and the first check after a
restart always draw. Nothing is written to the SD card for this.

**The header.** There is no clock, in either mode: a clock on a screen that
is not redrawn every minute is wrong most of the time. The left side of the
second line says "Uppdaterad 09:00", the time the data was really fetched,
or "Ingen anslutning · uppdaterad 09:00" when the network is down. Data from
an earlier day adds the weekday: "Ingen anslutning · uppdaterad sön 12:07".
In set-times mode the right side says "Kan ändras kl 04 · 09 · 12 · 14 ·
22": the times the screen may change. It lists the times from the next one
on, leaves out times inside quiet hours, and ends with "…" if the list is
too long for the line. The left note is never shortened: if the list does
not fit, it is trimmed to the next times, and if even that does not fit,
only the next time is shown.

**Buttons.** A button press redraws at once, one flash per press burst,
because the person pressing asked for it and can look away. Saving in the
dashboard redraws only if the screen would look different: a new location,
layout, language, check times or rotation. Saving something the screen
does not show, such as the contact, leaves it alone. In set-times mode a
change saved during quiet hours shows at the first check after them. A
save, or the next interval or check, also ends the info screen. "Refresh
the screen now" always redraws.

**Without WiFi.** The forecast stays, marked offline. The setup hotspot's
screen appears only on a unit that has no forecast at all. A panel with no
forecast looks for one every 5 minutes outside quiet hours.

**Partial refresh.** If a same-day check changes only a small area, the
station can redraw just that area (at most two rectangles and a quarter of
the panel). It is used only when nothing else on the screen moved. Because
the "now" box and the hourly strip (overview) or today's tile (week) change
between checks, in practice nearly every redraw is full. Everything else is
full too: the first redraw of each day, every button press, the first after
a restart, a change of rotation, saturation, place, layout, language or
theme, the info and setup screens, and every 7th redraw after 6 partial
ones. The header box is just the changed "Uppdaterad" time. Partial
refresh needs the `inky` driver 2.7.1 or newer (`requirements.txt` pins
`inky>=2.7.1,<3`); with an older driver every redraw is full.

**Light theme.** In set-times mode `night_mode` "auto" always gives the
light theme, since a screen drawn at 22:00 stays up for hours. "on" is
always dark.

**After boot.** The Pi has no battery clock, so the station waits for the
time to be set from the network, at most 10 minutes, before its first check.

**State file.** `state/screen.json` records what the panel shows, so a
restart does not redraw it. It is safe to delete: the station redraws once
when it next starts.

**Accessibility.** Flashing light can be uncomfortable, or a risk, for people
who are sensitive to it. A redraw flashes for about two minutes. Set times
and the change rule keep redraws rare: about one a day, plus one per real
forecast change. WCAG 2.3.1 asks for no more than 3 flashes per second. At the
driver's normal speed (the one used) we measured about 1.5 per second from a
video; the faster speeds go to about 3.2. This is a guide from a 30 fps
phone video, not a clearance. The measurements and method are in
[`docs/plans/2026-12-20-low-flash.md`](docs/plans/2026-12-20-low-flash.md).

## Install

Flash **Raspberry Pi OS Lite** (Bookworm or later) with Raspberry Pi Imager.
In its settings, set the hostname (e.g. `vaderstation`), a user, your WiFi and
enable SSH. Then, on the Pi:

```
sudo apt-get install -y git
sudo git clone https://github.com/Iceberg-Engineering/Inky-Impression-Weather-Station.git /opt/weather-station
sudo /opt/weather-station/deploy/install.sh
sudo reboot
```

The installer enables SPI/I2C, creates a `weather` service user and a Python
environment, and installs two services: `weather-station` (the display) and
`weather-netwatch` (the WiFi fallback below). It also turns on automatic
security updates and caps the logs at 50 MB to spare the SD card. Settings live
in `/opt/weather-station/state/config.json`.

## Setting it up for someone else

Do all of this at home, before handing the station over:

1. **Remote access.** Create an auth key at
   [Tailscale → Keys](https://login.tailscale.com/admin/settings/keys) and run
   `sudo /opt/weather-station/deploy/tailscale.sh tskey-auth-… vaderstation`.
   In the Tailscale admin console, open the machine and choose
   **Disable key expiry**. You can then reach it from anywhere with
   `ssh <user>@vaderstation` (Tailscale SSH, no keys to manage).
2. **Their WiFi.** Add it in advance in the dashboard, or with
   `sudo /opt/weather-station/deploy/add-wifi.sh "Their network" "password"`.
   Saved networks are all remembered, and the station joins whichever is in range.
3. **Updates.** Later, from anywhere: `ssh <user>@vaderstation sudo /opt/weather-station/deploy/update.sh`.
4. **A cable as a last resort (optional).**
   `sudo /opt/weather-station/deploy/usb-gadget.sh && sudo reboot` turns the
   Pi Zero's data port (marked USB, not PWR) into a network link. With a data
   cable to a laptop you can then reach it at `ssh <user>@10.55.0.1` and
   http://10.55.0.1:8080, with no WiFi at all.

If no saved network can be reached for two minutes (new router, changed
password), the station opens its own WiFi network, **Vaderstation-setup**, and
the screen shows what to do:

![Setup screen](docs/preview-setup.png)

With nobody connected, it drops the hotspot every 10 minutes to retry the
saved networks, so a router that was only restarting is picked up by itself.
The SSID and password are under `setup_hotspot` in the config.

Holding **D** shows the info screen, which is handy when helping over the phone:

![Info screen](docs/preview-info.png)

### Running without installing

For development, or on a Pi set up by hand:

```
pip3 install -r requirements.txt
cp config.example.json config.json
python3 -m station --once
```

## Enclosure

A printable bezel, back shell and desk stand are in [`enclosure/`](enclosure),
with print settings, hardware list and assembly steps. They're parametric, so
measure your board first.

<img src="docs/enclosure-front.png" width="420" alt="Enclosure on its stand">

## Configuration

`config.json` (any key you leave out takes its default):

| Key | Meaning |
|---|---|
| `locations` | List of `{"name", "lat", "lon", "provider"}`; provider is `yr` or `smhi` (SMHI covers the Nordic area only). A location can also set its own `timezone`. |
| `active_location` | Index into `locations` of the one shown. |
| `timezone` | IANA zone, e.g. `Europe/Stockholm`. |
| `language` | `sv` or `en`. Anything else falls back to `sv`. |
| `layout` | `overview`, `week` or `compare`. Anything else falls back to `overview`. |
| `refresh_minutes` | Minutes between redraws, at least 5. Used only when `refresh_times` is empty. |
| `refresh_times` | List of local `"HH:MM"` times to check for a redraw, e.g. `["04:00", "12:00", "22:00"]`. At most 12, at least 5 minutes apart, and at least one outside `quiet_hours`. Empty (default) means every `refresh_minutes`. See [Redraws and flashing](#redraws-and-flashing). |
| `night_mode` | `auto` (dark between sunset and sunrise; the light theme when `refresh_times` is set), `on` or `off`. Anything else falls back to `auto`. |
| `quiet_hours` | `{"start": "23:00", "end": "06:00"}` pauses redraws overnight; empty strings disable it. |
| `display` | `rotate` (0/90/180/270) and `saturation` (0–1). |
| `buttons` | `pins`: BCM pins for A–D, default `[5, 6, 16, 24]`; `enabled`. |
| `dashboard` | `enabled`, `port` (8080) and an optional `password`. |
| `setup_hotspot` | `ssid` and `password` (8+ characters) of the fallback WiFi. |
| `contact` | Your e-mail or URL. MET Norway asks every client to identify itself. |

## Development

Everything except the panel driver runs on any machine:

```
pip3 install pillow requests flask pytest
python3 -m pytest
python3 tools/preview.py                     # renders docs/preview-*.png from sample data
python3 -m station --preview out.png         # live data, written to a PNG
```

## Credit

- Original code by [Rainer Bunger](https://github.com/rbunger/Inky-wHAT-Weather-Station).
- Weather icons by [Erik Flowers](https://github.com/erikflowers/weather-icons), SIL OFL 1.1.
- Atkinson Hyperlegible font by the Braille Institute, SIL OFL 1.1.
- Weather data from [MET Norway](https://api.met.no) (CC BY 4.0) and [SMHI](https://opendata.smhi.se) (CC BY 4.0).
