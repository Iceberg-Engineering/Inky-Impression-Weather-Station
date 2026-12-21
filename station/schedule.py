"""When to check for a redraw, and whether the screen has changed enough to draw it.

Every redraw of the panel flashes the whole screen for about a minute, so in
set-times mode (`refresh_times` in the config) the station only looks at those
times, and only redraws if what the screen shows has noticeably changed. All of
it is plain functions over small dictionaries, so it can be tested without a
panel, a network or a clock:

* `next_check`      the next check time after `now`
* `summarize`       a small, JSON-friendly description of what a forecast screen shows
* `noticeable_change`  compares the summary on the panel with the one about to be drawn
* `theme_is_night`  the theme for the hours until the next check
* `load_state` / `save_state`  the summary of what is on the panel, kept across restarts
"""
import json
import logging
import os
import tempfile
from datetime import datetime, time as dtime, timedelta

from . import config as cfgmod
from .render import _current_point, _days_from, hour_rain, overview_hours
from .sun import is_daylight
from .symbols import icon_for

log = logging.getLogger("station")

TEMP_STEP = 2          # a shown temperature must move this many whole degrees to count
RAIN_SHOWN_HOUR = 0.1  # mm: what the hourly strip prints (render.layout_overview)
RAIN_SHOWN_DAY = 0.05  # mm: what a day cell prints (render._mm)
STATE_FILE = "screen.json"
STATE_VERSION = 1


# --- schedule ---------------------------------------------------------------
def parse_times(values):
    """["12:00", "04:00"] -> [time(4, 0), time(12, 0)]; bad entries are dropped."""
    out = set()
    for v in values or []:
        m = cfgmod.parse_clock(v)
        if m is not None:
            out.add(dtime(m // 60, m % 60))
    return sorted(out)


def next_check(times, now, skip=None):
    """The first check time strictly after `now` (an aware datetime), or None.

    `skip(dt)` can veto a time, e.g. one that falls in quiet hours, so the header never
    promises a time the station will not use. Looks three days ahead."""
    for day in range(4):
        date = now.date() + timedelta(days=day)
        for t in times:
            candidate = datetime.combine(date, t, tzinfo=now.tzinfo)
            if candidate > now and not (skip and skip(candidate)):
                return candidate
    return None


def hotspot_redraw_now(set_times, quiet, hotspot, shown):
    """Does a change of hotspot state redraw at once? Not in set-times mode (the next check
    time shows it) and not during quiet hours (it shows when they end)."""
    return not set_times and not quiet and hotspot != shown


# --- theme ------------------------------------------------------------------
def theme_is_night(location, now, until=None, step=timedelta(minutes=15)):
    """True if it is dark for most of the time from `now` until `until` (a day at most).

    With no `until` this is just "is it dark now"."""
    lat, lon = location["lat"], location["lon"]
    if until is None or until <= now:
        return not is_daylight(now, lat, lon)
    until = min(until, now + timedelta(days=1))
    dark = total = 0
    t = now
    while t < until:
        total += 1
        dark += not is_daylight(t, lat, lon)
        t += step
    return dark * 2 > total


# --- what is shown ----------------------------------------------------------
def _deg(v):
    return None if v is None else int(round(v))


def summarize(forecast, location, now, tz, lang, layout, warn=None):
    """Describe a forecast screen by the things a person would notice changing.

    Temperatures are the rounded values the screen prints, symbols are the icons it
    draws, and rain is a yes/no for "a rain amount is printed here". `warn` is "" for a
    plain screen, "stale" when the offline notice shows and "error" for the error screen."""
    dark = not is_daylight(now, location["lat"], location["lon"])
    out = {"v": STATE_VERSION, "screen": "forecast", "date": now.date().isoformat(),
           "place": [location["name"], location["lat"], location["lon"], location.get("provider")],
           "layout": layout, "lang": lang, "warn": warn or ""}
    if not forecast or not forecast.points:
        return out
    cur = _current_point(forecast, now)
    out["now"] = [icon_for(cur.symbol, dark)[0], _deg(cur.temp)]
    today = now.date()
    days = {}
    if layout == "week":
        shown = _days_from(forecast, today, 8)
    else:
        shown = _days_from(forecast, today + timedelta(days=1), 7)
        td = next((d for d in forecast.days if d.date == today), None)
        if td:
            out["today"] = [_deg(td.tmax), _deg(td.tmin)]
        upcoming, window = overview_hours(forecast, now)
        out["hours"] = {p.time.isoformat(): [icon_for(p.symbol, not is_daylight(
                            p.time, location["lat"], location["lon"]))[0], _deg(p.temp),
                        hour_rain(upcoming, p) >= RAIN_SHOWN_HOUR] for p in window}
        out["shown_hours"] = [p.time.isoformat() for p in window[::2]]
    for i, d in enumerate(shown):
        symbol_night = dark if (layout == "week" and i == 0) else False
        days[d.date.isoformat()] = [icon_for(d.symbol, symbol_night)[0], _deg(d.tmax),
                                    _deg(d.tmin), (d.precip_mm or 0) >= RAIN_SHOWN_DAY]
    out["days"] = days
    return out


def _moved(a, b):
    if a is None or b is None:
        return a is not b
    return abs(a - b) >= TEMP_STEP


def _cell_change(old, new, what):
    """Compare [symbol, temps..., rain]: symbol, rain flag, and every temperature in between."""
    if old[0] != new[0]:
        return "%s: symbol changed" % what
    if old[-1] != new[-1] and isinstance(new[-1], bool):
        return "%s: rain %s" % (what, "starts" if new[-1] else "stops")
    for a, b in zip(old[1:], new[1:]):
        if not isinstance(b, bool) and _moved(a, b):
            return "%s: temperature moved %s -> %s" % (what, a, b)
    return None


def noticeable_change(old, new):
    """Why the screen about to be drawn differs noticeably from the one on the panel.

    Returns a short reason, or None when the panel should stay as it is. `old` is the
    stored summary (None when nothing is known), `new` the summary of the fresh frame."""
    if not isinstance(old, dict) or old.get("v") != STATE_VERSION:
        return "nothing known about the screen"
    if new.get("warn") == "error":
        return None  # never replace a good picture with "could not fetch weather"
    for key, label in (("screen", "screen"), ("place", "location"), ("layout", "layout"),
                       ("lang", "language"), ("warn", "notice")):
        if old.get(key) != new.get(key):
            return "%s changed" % label
    if old.get("date") != new.get("date"):
        return "new day"
    if ("days" in new) != ("days" in old):
        return "forecast appeared or vanished"
    if "days" not in new:
        return None  # the same screen without a forecast (info, setup, nothing fetched yet)
    reason = _cell_change(old["now"], new["now"], "now")
    if reason:
        return reason
    if "today" in new and "today" in old:
        for a, b, name in zip(old["today"], new["today"], ("today max", "today min")):
            if _moved(a, b):
                return "%s moved %s -> %s" % (name, a, b)
    for date, cell in new["days"].items():
        if date not in old["days"]:
            return "new day in view (%s)" % date
        reason = _cell_change(old["days"][date], cell, date)
        if reason:
            return reason
    # the hourly strip slides on every check, so only hours that were on record are compared
    for key in new.get("shown_hours", []):
        if key in old.get("hours", {}):
            reason = _cell_change(old["hours"][key], new["hours"][key], "hour " + key[11:16])
            if reason:
                return reason
    return None


def other_screen(name):
    """Summary of a screen that is not a forecast (the info and setup screens)."""
    return {"v": STATE_VERSION, "screen": name}


# --- what is on the panel, kept across restarts -----------------------------
def state_path(state_dir):
    return os.path.join(state_dir, STATE_FILE)


def load_state(state_dir):
    try:
        with open(state_path(state_dir), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_state(state_dir, summary):
    """Atomic write of a few hundred bytes. Called only after a real redraw."""
    try:
        os.makedirs(state_dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".screen-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, separators=(",", ":"))
        os.replace(tmp, state_path(state_dir))
        return True
    except OSError as exc:  # the panel still drew; worst case is one extra redraw after a restart
        log.warning("could not save the screen state: %s", exc)
        return False
