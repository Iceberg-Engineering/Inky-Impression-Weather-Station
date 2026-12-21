"""When to check for a redraw, and whether the screen has changed enough to draw it.

Every redraw of the panel flashes the whole screen for about a minute, so in
set-times mode (`refresh_times` in the config) the station only looks at those
times, and only redraws if what the screen shows has noticeably changed. All of
it is plain functions over small dictionaries, so it can be tested without a
panel, a network or a clock:

* `next_check`      the next check time after `now`
* `summarize`       a small, JSON-friendly description of what a forecast screen shows
* `noticeable_change`  compares the summary on the panel with the one about to be drawn
* `load_state` / `save_state`  the summary of what is on the panel, kept across restarts
"""
import json
import logging
import os
import tempfile
from datetime import datetime, time as dtime, timedelta

from . import config as cfgmod
from .render import _days_from, compare_days, hour_rain, overview_hours
from .symbols import icon_for

log = logging.getLogger("station")

TEMP_STEP = 2          # a shown temperature must move this many whole degrees to count
RAIN_SHOWN_HOUR = 0.1  # mm: what the hourly strip prints (render.layout_overview)
RAIN_SHOWN_DAY = 0.05  # mm: what a day cell prints (render._mm)
STATE_FILE = "screen.json"
STATE_VERSION = 2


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
            if candidate.timestamp() > now.timestamp() and not (skip and skip(candidate)):
                return candidate
    return None


def panel_rank(shown):
    """How far along a panel is: 0 nothing known, 1 the error screen, 2 the setup steps,
    3 a forecast (or the info screen, which a button asked for)."""
    if not isinstance(shown, dict) or shown.get("v") != STATE_VERSION:
        return 0
    if shown.get("screen") == "setup":
        return 2
    if shown.get("screen") == "forecast" and "days" not in shown:
        return 1
    return 3


# --- what is shown ----------------------------------------------------------
def _deg(v):
    return None if v is None else int(round(v))


def identity(location, layout, lang, times=(), second=None):
    """What makes a screen "this place, layout and language, listing these check times"
    (the header names the times, so a changed list is a visible change). `second` is the
    other place of the compare layout: the pair, in order, is part of the identity. It is
    added only then, so the identity of every other screen is what it always was."""
    out = [location["name"], location["lat"], location["lon"], location.get("provider"),
           layout, lang, list(times)]
    if second is not None:
        out.append([second["name"], second["lat"], second["lon"], second.get("provider")])
    return out


def matches_identity(summary, location, layout, lang, times=(), second=None):
    return (isinstance(summary, dict) and summary.get("v") == STATE_VERSION
            and summary.get("screen") == "forecast" and "days" in summary
            and summary.get("id") == identity(location, layout, lang, times, second))


def _cells(days):
    return {d.date.isoformat(): [icon_for(d.symbol, False)[0], _deg(d.tmax), _deg(d.tmin),
                                 (d.precip_mm or 0) >= RAIN_SHOWN_DAY] for d in days}


def summarize(forecast, location, now, tz, lang, layout, warn=None, times=(), second=None):
    """Describe a forecast screen by the things a person would notice changing.

    Day cells: the drawn symbol (day form), the rounded temperatures, and whether a rain
    amount is printed. The hourly strip only counts for rain starting or stopping. The
    "now" box is left out on purpose: it follows the time of day, and a redraw for it every
    time the sun sets would flash the screen for nothing. `warn` is "" for a plain screen,
    "stale" when the offline notice shows and "error" for the error screen. For the compare layout `second` is the other place's
    (forecast, location); its day cells go in "days2" (empty if it has no forecast)."""
    out = {"v": STATE_VERSION, "screen": "forecast", "date": now.date().isoformat(),
           "id": identity(location, layout, lang, times, second[1] if second else None),
           "warn": warn or ""}
    today = now.date()
    if layout == "compare" and second is not None:
        pair = [(forecast, "days"), (second[0], "days2")]
        if not any(f and f.points for f, _ in pair):
            return out
        for f, key in pair:
            out[key] = _cells(compare_days(f, today)) if f and f.points else {}
        return out
    if not forecast or not forecast.points:
        return out
    if layout == "week":
        shown = _days_from(forecast, today, 8)
    else:
        shown = _days_from(forecast, today + timedelta(days=1), 7)
        upcoming, window = overview_hours(forecast, now)
        out["hours"] = {p.time.isoformat(): hour_rain(upcoming, p) >= RAIN_SHOWN_HOUR
                        for p in window}
        out["shown_hours"] = [p.time.isoformat() for p in window[::2]]
    out["days"] = _cells(shown)
    return out


def _moved(a, b):
    if a is None or b is None:
        return a is not b
    return abs(a - b) >= TEMP_STEP


def _day_change(old, new, what):
    if old[0] != new[0]:
        return "%s: symbol changed" % what
    if old[3] != new[3]:
        return "%s: rain %s" % (what, "starts" if new[3] else "stops")
    for a, b in ((old[1], new[1]), (old[2], new[2])):
        if _moved(a, b):
            return "%s: temperature moved %s -> %s" % (what, a, b)
    return None


def noticeable_change(old, new, tz=None):
    """Why the screen about to be drawn differs noticeably from the one on the panel.

    Returns a short reason, or None when the panel should stay as it is. `old` is the
    stored summary (None when nothing is known), `new` the summary of the fresh frame. A
    stored summary that cannot be read in any way counts as "screen unknown": draw."""
    try:
        return _noticeable_change(old, new, tz)
    except Exception:
        return "the stored screen could not be read"


def _noticeable_change(old, new, tz):
    if not isinstance(old, dict) or old.get("v") != STATE_VERSION:
        return "nothing known about the screen"
    rank_old, rank_new = panel_rank(old), panel_rank(new)
    if rank_old in (1, 2) and rank_new in (1, 2):
        # a panel without a forecast only moves on: error -> setup steps, never back
        return "setup steps needed" if rank_new > rank_old else None
    if new.get("warn") == "error" and old.get("screen") == "forecast" \
            and old.get("date") == new.get("date") and "days" in old:
        return None  # never replace today's good picture with "could not fetch weather"
    if old.get("screen") != new.get("screen"):
        return "screen changed"
    if old.get("id") != new.get("id"):
        return "location, layout, language or check times changed"
    if old.get("date") != new.get("date"):
        return "new day"
    # a stale (offline) notice, or its going away, is no reason on its own
    if ("days" in new) != ("days" in old):
        return "forecast appeared or vanished"
    if "days" not in new:
        return None  # the same screen without a forecast (info, setup, nothing fetched yet)
    today = new["date"]
    # days2 is the second place of the compare layout. A band that goes from cells to {}
    # (its forecast is missing) shows nothing new: it is no change, so a good picture
    # stays up, also after a restart.
    for key in ("days", "days2"):
        if (key in new) != (key in old):
            return "forecast appeared or vanished"
        for date, cell in new.get(key, {}).items():
            if date not in old[key]:
                return "new day in view (%s)" % date
            if date <= today:
                continue  # today is cut short as the day goes on; it is not a forecast change
            reason = _day_change(old[key][date], cell, date)
            if reason:
                return "%s: %s" % (new["id"][-1][0], reason) if key == "days2" else reason
    # the hourly strip slides on every check, so only hours that were on record are compared
    for key in new.get("shown_hours", []):
        if key in old.get("hours", {}) and old["hours"][key] != new["hours"][key]:
            local = datetime.fromisoformat(key)
            if tz:
                local = local.astimezone(tz)
            return "rain %s around %s" % ("starts" if new["hours"][key] else "stops",
                                          local.strftime("%H"))
    return None


def other_screen(name):
    """Summary of a screen that is not a forecast (the info and setup screens)."""
    return {"v": STATE_VERSION, "screen": name}


# --- what is on the panel, kept across restarts -----------------------------
def state_path(state_dir):
    return os.path.join(state_dir, STATE_FILE)


MAX_STATE_BYTES = 8192


def load_state(state_dir):
    """The stored summary, or None if there is none or it is not something we wrote."""
    try:
        path = state_path(state_dir)
        if os.path.getsize(path) > MAX_STATE_BYTES:
            return None
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # missing, unreadable, not JSON, or nested so deep it overflows the parser
        return None
    return data if isinstance(data, dict) else None


def forget_state(state_dir):
    try:
        os.remove(state_path(state_dir))
    except OSError:
        pass


def save_state(state_dir, summary):
    """Atomic write of a few hundred bytes. Called only after a real redraw."""
    tmp = None
    try:
        os.makedirs(state_dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".screen-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, state_path(state_dir))
        return True
    except (OSError, TypeError, ValueError) as exc:
        # the panel still drew; the worst case is one extra redraw after a restart
        log.warning("could not save the screen state: %s", exc)
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False
