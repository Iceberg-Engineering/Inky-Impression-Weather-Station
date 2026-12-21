"""Draw the forecast as an 800x480 image for the Inky Impression 7.3".

Everything is drawn in the panel's pure inks with antialiasing off, so the
driver never has to dither text edges into coloured noise.
"""
import dataclasses
import json
import os
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageFont

from .i18n import t as strings
from .sun import is_daylight, sun_times_local
from .symbols import icon_for

WIDTH, HEIGHT = 800, 480
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
FONTS = os.path.join(ASSETS, "fonts")

INK = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "green": (0, 255, 0), "blue": (0, 0, 255), "yellow": (255, 255, 0),
}

THEMES = {
    "day": {"bg": "white", "fg": "black", "rule": "black", "tmax": "red", "tmin": "blue",
            "weekend": "red", "warn": "red",
            "sun": "red", "rain": "blue", "snow": "blue", "thunder": "red", "cloud": "black"},
    "night": {"bg": "black", "fg": "white", "rule": "white", "tmax": "yellow", "tmin": "white",
              "weekend": "yellow", "warn": "yellow",
              "sun": "yellow", "rain": "white", "snow": "white", "thunder": "yellow", "cloud": "white"},
}

with open(os.path.join(ASSETS, "weathericons.json"), encoding="utf-8") as _fh:
    GLYPHS = json.load(_fh)

_font_cache = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _font_cache:
        name = "AtkinsonHyperlegible-Bold.ttf" if bold else "AtkinsonHyperlegible-Regular.ttf"
        _font_cache[key] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _font_cache[key]


def icon_font(size):
    key = ("icon", size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(os.path.join(FONTS, "weathericons-regular-webfont.ttf"), size)
    return _font_cache[key]


class Canvas:
    def __init__(self, theme):
        self.theme = THEMES[theme]
        self.img = Image.new("RGB", (WIDTH, HEIGHT), INK[self.theme["bg"]])
        self.draw = ImageDraw.Draw(self.img)
        self.draw.fontmode = "1"

    def ink(self, role):
        return INK[self.theme.get(role, role)]

    def text(self, xy, s, size, role="fg", bold=False, anchor="la"):
        self.draw.text(xy, s, fill=self.ink(role), font=font(size, bold), anchor=anchor)

    def width(self, s, size, bold=False):
        return self.draw.textlength(s, font=font(size, bold))

    def icon(self, center, name, size, role="fg"):
        glyph = chr(int(GLYPHS.get(name, GLYPHS["na"]), 16))
        f = icon_font(size)
        x0, y0, x1, y1 = self.draw.textbbox((0, 0), glyph, font=f)
        cx, cy = center
        self.draw.text((cx - (x0 + x1) / 2, cy - (y0 + y1) / 2), glyph, fill=self.ink(role), font=f)

    def weather_icon(self, center, symbol, size, night=None):
        name, role = icon_for(symbol, night)
        self.icon(center, name, size, role)

    def hline(self, y, x0=0, x1=WIDTH, width=2):
        self.draw.line((x0, y, x1, y), fill=self.ink("rule"), width=width)

    def vline(self, x, y0, y1, width=1):
        self.draw.line((x, y0, x, y1), fill=self.ink("rule"), width=width)


def _deg(v):
    return "–" if v is None else "%d°" % round(v)


def _mm(v):
    if not v or v < 0.05:
        return ""
    return ("%.1f mm" % v) if v < 10 else ("%d mm" % round(v))


def _day_name(d, lang, today):
    s = strings(lang)
    if d == today:
        return s["today"]
    return s["days"][d.weekday()]


def _hour_label(t):
    """"04" for a time on the hour, "04:30" for one with minutes."""
    return t.strftime("%H") if t.minute == 0 else t.strftime("%H:%M")


def check_note(check_times, next_check, lang, count=None):
    """"May change at 04 · 09 · 12": when the screen can change (honest: it often won't).

    With `count` only that many times are named, starting at the next one (so a long list
    that does not fit still starts with what matters)."""
    s = strings(lang)
    names = [_hour_label(t) for t in (check_times or [])]
    if not names:
        names = [_hour_label(next_check)]
    elif count is not None and count < len(names):
        # start at the next check and wrap into tomorrow, so only past times never show
        first = next((i for i, t in enumerate(check_times)
                      if (t.hour, t.minute) >= (next_check.hour, next_check.minute)), 0)
        names = (names[first:] + names[:first])[:count]
        return "%s %s …" % (s["may_change"], " · ".join(names))
    return "%s %s" % (s["may_change"], " · ".join(names))


def forecast_note(forecast, tz, lang, today=None):
    """"Updated 09:00", or "Offline · updated 09:00" for old data. Data fetched on an
    earlier day than `today` gets the weekday too: "Offline · updated Sun 12:07"."""
    s = strings(lang)
    fetched = forecast.fetched.astimezone(tz)
    when = fetched.strftime("%H:%M")
    if today is not None and fetched.date() != today:
        when = "%s %s" % (s["days"][fetched.weekday()], when)
    key = "forecast_offline" if forecast.stale else "forecast_from"
    return s[key] % when


def _fit_note(c, check_times, next_check, lang, room):
    """The longest wording of the check times that fits in `room` px, or None."""
    n = len(check_times or []) or 1
    for count in (None, *range(n - 1, 0, -1)):
        text = check_note(check_times, next_check, lang, count)
        if c.width(text, 20, True) <= room:
            return text
    return None


NAME_WITH_NOTE = 36     # largest place-name size above a second line


def _fit_name(c, name, room, biggest=40):
    """The place name, at the largest size from `biggest` down to 26 px that fits in
    `room` px."""
    for size in range(biggest, 25, -2):
        if c.width(name, size, True) <= room:
            return size
    return 26


def _header(c, location, now, lang, forecast, error, next_check=None, check_times=None,
            clock_tz=None, show_name=True):
    """Date and place, never a clock: a clock on a screen that is not redrawn every minute
    is wrong most of the time. A second line says when the forecast was fetched, on the
    left, and in set-times mode (`next_check`) when the screen may next change, on the
    right. `show_name=False` leaves the place name out (the compare layout names its places
    in the bands) and draws the date on the left instead."""
    s = strings(lang)
    date_text = "%s %d %s" % (s["days"][now.weekday()], now.day, s["months"][now.month - 1])
    ctz = clock_tz or now.tzinfo
    today = now.astimezone(ctz).date()
    left, note = None, None
    if next_check is None:
        if forecast is not None:   # without one, the error screen says so itself
            left = forecast_note(forecast, ctz, lang, today=today)
    elif forecast is None:
        note = _fit_note(c, check_times, next_check, lang, WIDTH - 32)
    else:
        # the whole list; else the times from the next one on, as many as fit; else one
        left = forecast_note(forecast, ctz, lang, today)
        room = WIDTH - 32 - c.width(left, 20, True) - 24
        note = (_fit_note(c, check_times, next_check, lang, room)
                or check_note(check_times, next_check, lang, 1))
    if show_name:
        date_w = c.width(date_text, 34, True)
        # with a second line the name must clear it (descenders), so it is a little smaller
        size = _fit_name(c, location["name"], WIDTH - 32 - date_w - 24,
                         NAME_WITH_NOTE if (left or note) else 40)
        c.text((16, 28), location["name"], size, bold=True, anchor="lm")
        c.text((WIDTH - 16, 28), date_text, 34, bold=True, anchor="rm")
    else:
        c.text((16, 28), date_text, 34, bold=True, anchor="lm")
    if left:
        c.text((16, 63), left, 20, role="warn" if forecast.stale else "fg", bold=True, anchor="ls")
    if note:
        c.text((WIDTH - 16, 63), note, 20, bold=True, anchor="rs")
    c.hline(70)


def _sun_row(c, xy, location, now, tz, lang):
    rise, sset, state = sun_times_local(now.date(), location["lat"], location["lon"], tz)
    x, y = xy
    if state != "normal":
        c.icon((x + 18, y), "day-sunny" if state == "midnight_sun" else "night-clear", 30, "sun")
        c.text((x + 44, y), strings(lang)[state], 26, bold=True, anchor="lm")
        return
    c.icon((x + 20, y - 2), "sunrise", 34, "sun")
    c.text((x + 50, y), rise.strftime("%H:%M"), 26, bold=True, anchor="lm")
    c.icon((x + 170, y - 2), "sunset", 34, "sun")
    c.text((x + 200, y), sset.strftime("%H:%M"), 26, bold=True, anchor="lm")


def _current_point(forecast, now):
    best = None
    for p in forecast.points:
        if p.time <= now.astimezone(timezone.utc) + timedelta(minutes=30):
            best = p
        else:
            break
    return best or forecast.points[0]


def _days_from(forecast, today, n):
    return [d for d in forecast.days if d.date >= today][:n]


def overview_hours(forecast, now):
    """The points the overview's hourly strip draws from: (all upcoming, first 12 hourly ones)."""
    utc_now = now.astimezone(timezone.utc)
    upcoming = [p for p in forecast.points if p.time > utc_now - timedelta(minutes=30)]
    window = [p for p in upcoming if (p.precip_to - p.precip_from) <= timedelta(hours=1)][:12]
    return upcoming, window


def hour_rain(upcoming, p):
    """Millimetres shown under an hourly column: the two hours from `p`."""
    return sum(q.precip_mm for q in upcoming if p.time <= q.time < p.time + timedelta(hours=2))


def layout_overview(c, forecast, location, now, tz, lang, night):
    cur = _current_point(forecast, now)
    # Now panel
    dark = lambda when: not is_daylight(when, location["lat"], location["lon"])  # noqa: E731
    c.weather_icon((80, 155), cur.symbol, 96, dark(now))
    c.text((250, 160), _deg(cur.temp), 96, bold=True, anchor="mm")
    today = now.date()
    td = next((d for d in forecast.days if d.date == today), None)
    y = 255
    if td:
        c.text((24, y), _deg(td.tmax), 30, role="tmax", bold=True, anchor="lm")
        c.text((24 + c.width(_deg(td.tmax), 30, True) + 10, y), _deg(td.tmin), 30,
               role="tmin", bold=True, anchor="lm")
    if cur.wind_speed is not None:
        c.icon((192, y), "strong-wind", 32, "fg")
        c.text((222, y), "%d m/s" % round(cur.wind_speed), 30, bold=True, anchor="lm")
    _sun_row(c, (12, 298), location, now, tz, lang)
    c.vline(345, 80, 320)

    # Next hours, every second hour
    upcoming, window = overview_hours(forecast, now)
    hourly = window[::2]
    col = (WIDTH - 355) / 6
    for i, p in enumerate(hourly):
        cx = 355 + col * i + col / 2
        local = p.time.astimezone(tz)
        c.text((cx, 98), local.strftime("%H"), 24, bold=True, anchor="mm")
        c.weather_icon((cx, 160), p.symbol, 46, dark(p.time))
        c.text((cx, 222), _deg(p.temp), 28, bold=True, anchor="mm")
        rain = hour_rain(upcoming, p)
        if rain >= 0.1:
            c.text((cx, 258), "%.1f" % rain, 24, role="rain", bold=True, anchor="mm")
            c.text((cx, 284), "mm", 20, role="rain", bold=True, anchor="mm")

    # Coming days
    c.hline(330)
    days = _days_from(forecast, today + timedelta(days=1), 7)
    col = WIDTH / 7
    for i, d in enumerate(days):
        cx = col * i + col / 2
        if i:
            c.vline(int(col * i), 345, 465)
        weekend = d.date.weekday() >= 5
        c.text((cx, 352), _day_name(d.date, lang, today), 26, role="weekend" if weekend else "fg",
               bold=True, anchor="mm")
        c.weather_icon((cx, 396), d.symbol, 48, False)
        c.text((cx - 4, 442), _deg(d.tmax), 24, role="tmax", bold=True, anchor="rm")
        c.text((cx + 4, 442), _deg(d.tmin), 24, role="tmin", bold=True, anchor="lm")
        if _mm(d.precip_mm):
            c.text((cx, 467), _mm(d.precip_mm), 20, role="rain", bold=True, anchor="mm")


def layout_week(c, forecast, location, now, tz, lang, night):
    today = now.date()
    days = _days_from(forecast, today, 8)
    tw, th = WIDTH / 4, (HEIGHT - 120) / 2
    for i, d in enumerate(days):
        x0 = (i % 4) * tw
        y0 = 74 + (i // 4) * th
        cx = x0 + tw / 2
        if i % 4:
            c.vline(int(x0), int(y0 + 8), int(y0 + th - 8))
        weekend = d.date.weekday() >= 5
        c.text((cx, y0 + 20), _day_name(d.date, lang, today), 28,
               role="weekend" if weekend else "fg", bold=True, anchor="mm")
        today_dark = not is_daylight(now, location["lat"], location["lon"])
        c.weather_icon((cx, y0 + 76), d.symbol, 60, today_dark if i == 0 else False)
        c.text((cx - 5, y0 + 134), _deg(d.tmax), 30, role="tmax", bold=True, anchor="rm")
        c.text((cx + 5, y0 + 134), _deg(d.tmin), 30, role="tmin", bold=True, anchor="lm")
        if _mm(d.precip_mm):
            c.text((cx, y0 + 164), _mm(d.precip_mm), 22, role="rain", bold=True, anchor="mm")
    c.hline(434, width=1)
    _sun_row(c, (16, 457), location, now, tz, lang)
    cur = _current_point(forecast, now)
    c.text((WIDTH - 16, 457), "%s %s" % (strings(lang)["now"], _deg(cur.temp)), 28,
           bold=True, anchor="rm")


COMPARE_DAYS = 5
BAND_TOP = 72


def _usable(forecast):
    return bool(forecast and forecast.points)


def compare_days(forecast, today):
    """The day columns of a compare band: the five days after today."""
    return _days_from(forecast, today + timedelta(days=1), COMPARE_DAYS)


def _max_min(c, x, y, day, size):
    """Today's max and min (theme roles tmax and tmin) side by side from `x`.
    Returns the x where the text ends."""
    a, b = _deg(day.tmax), _deg(day.tmin)
    c.text((x, y), a, size, role="tmax", bold=True, anchor="lm")
    end = x + c.width(a, size, True) + 10
    c.text((end, y), b, size, role="tmin", bold=True, anchor="lm")
    return end + c.width(b, size, True)


def _cut_to_fit(c, value, size, room, bold=True):
    """`value` cut with "…" so that it is at most `room` px wide at `size`."""
    if c.width(value, size, bold) <= room:
        return value
    while value and c.width(value + "…", size, bold) > room:
        value = value[:-1]
    return value.rstrip() + "…"


def _fit_band_name(c, name, room):
    """(text, size) for a compare band's place name: the largest size from 32 px down to
    26 px that fits, and at 26 px cut with "…" (a long name must not run into the day
    columns)."""
    size = _fit_name(c, name, room, 32)
    return _cut_to_fit(c, name, size, room), size


def layout_compare(c, bands, now, tz, lang, night):
    """Two places, one band each, top and bottom. `bands` is [(forecast, location), ...];
    a forecast that is None (or empty) draws "No forecast" in its band. Both bands take
    "today" from `now`, which is the first place's clock."""
    today = now.date()
    band_h = (HEIGHT - BAND_TOP) / 2
    col = (WIDTH - 16 - 300) / 5
    for k, (forecast, location) in enumerate(bands):
        y0 = BAND_TOP + k * band_h
        if k:
            c.hline(int(y0), 16, WIDTH - 16, width=2)
        usable = _usable(forecast)
        # an old forecast, or none, is marked by the colour of the name
        name, size = _fit_band_name(c, location["name"], 250)
        c.text((16, y0 + 30), name, size, role="fg" if usable and not forecast.stale
               else "warn", bold=True, anchor="lm")
        if not usable:
            c.icon((62, y0 + 112), "cloud-refresh", 70, "fg")
            c.text((124, y0 + 112), strings(lang)["no_forecast"], 34, bold=True, anchor="lm")
            continue
        cur = _current_point(forecast, now)
        dark = not is_daylight(now, location["lat"], location["lon"])
        c.weather_icon((62, y0 + 112), cur.symbol, 70, dark)
        c.text((124, y0 + 112), _deg(cur.temp), 64, bold=True, anchor="lm")
        td = next((d for d in forecast.days if d.date == today), None)
        if td:
            end = _max_min(c, 16, y0 + 178, td, 28)
            if td.precip_mm and _mm(td.precip_mm):
                # right under the big temperature, left-aligned with it: the only free
                # strip between it (ink ends y0+145) and the high/low row (ink starts
                # y0+168): 5 px each side
                c.text((124, y0 + 156), _mm(td.precip_mm), 24, role="rain", bold=True,
                       anchor="lm")
        else:
            end = 16
        if cur.wind_speed is not None:
            # after the high and low, measured from them, on the same row
            c.icon((end + 28, y0 + 178), "strong-wind", 28, "fg")
            c.text((end + 48, y0 + 178), "%d m/s" % round(cur.wind_speed), 28, bold=True,
                   anchor="lm")
        c.vline(290, int(y0 + 14), int(y0 + band_h - 12))
        for i, d in enumerate(compare_days(forecast, today)):
            cx = 300 + col * i + col / 2
            weekend = d.date.weekday() >= 5
            c.text((cx, y0 + 30), _day_name(d.date, lang, today), 26,
                   role="weekend" if weekend else "fg", bold=True, anchor="mm")
            c.weather_icon((cx, y0 + 90), d.symbol, 52, False)
            c.text((cx, y0 + 150), _deg(d.tmax), 28, role="tmax", bold=True, anchor="mm")
            c.text((cx, y0 + 184), _deg(d.tmin), 28, role="tmin", bold=True, anchor="mm")


def compare_header_forecast(bands):
    """What the shared header line says: the older of the two fetch times, and "offline" if
    a forecast that is shown is old. None when neither band has a forecast."""
    live = [f for f, _ in bands if _usable(f)]
    if not live:
        return None
    oldest = min(live, key=lambda f: f.fetched)
    stale = any(f.stale for f in live)   # an empty band says so itself, in its own band
    return dataclasses.replace(oldest, stale=stale)


LAYOUTS = {"overview": layout_overview, "week": layout_week, "compare": layout_compare}


def render(forecast, location, now, tz, lang="sv", layout="overview", night=False, error=None,
           next_check=None, check_times=None, clock_tz=None, second=None):
    """Return a PIL image. `forecast` may be None when nothing has ever been fetched.

    The header never shows a clock, only when the forecast was fetched. `next_check` (an
    aware datetime) only adds the "May change at ..." note with the times the screen may
    change (`check_times`, in `clock_tz`, the station's own time zone). `second` is the
    (forecast, location) of the place drawn below in the "compare" layout; without it
    that layout falls back to the overview."""
    c = Canvas("night" if night else "day")
    if layout == "compare" and second is not None:
        bands = [(forecast, location), second]
        shared = compare_header_forecast(bands)
        if shared is not None:
            _header(c, location, now, lang, shared, error, next_check, check_times, clock_tz,
                    show_name=False)
            layout_compare(c, bands, now, tz, lang, night)
            return c.img
    _header(c, location, now, lang, forecast, error, next_check, check_times, clock_tz)
    if forecast and forecast.points:
        draw = layout_overview if layout == "compare" else LAYOUTS.get(layout, layout_overview)
        draw(c, forecast, location, now, tz, lang, night)
    else:
        c.icon((WIDTH // 2, 250), "cloud-refresh", 140, "fg")
        c.text((WIDTH // 2, 380), strings(lang)["error"], 30, anchor="mm")
    return c.img


def _fit_value(c, value, room):
    """(text, size) for an info row: 28 px, smaller down to 20 px if needed, and cut with
    "…" if even that does not fit (a very long WiFi name)."""
    for size in range(28, 19, -2):
        if c.width(value, size, True) <= room:
            return value, size
    while value and c.width(value + "…", 20, True) > room:
        value = value[:-1]
    return value + "…", 20


def render_info(info, cfg, now, version, hotspot=None):
    """Addresses and status, for helping someone over the phone."""
    s = strings(cfg["language"])
    c = Canvas("day")
    c.text((16, 34), s["info"], 40, bold=True, anchor="lm")
    # not a clock: say when the screen was drawn, since it is not redrawn every minute
    c.text((WIDTH - 16, 34), "%s %s" % (s["drawn"], now.strftime("%H:%M")), 34, bold=True,
           anchor="rm")
    c.hline(70)
    ts = info.get("tailscale")
    ips = ", ".join(info.get("ips") or [])
    rows = [(s["network"], info.get("ssid") or s["no_wifi"])]
    if ips or not hotspot:
        rows.append(("IP", ips or "–"))
    # the short name: MagicDNS finds it, and the full name (name.tailXXXX.ts.net) does not fit
    rows.append((s["remote"], ("%s  %s" % ((ts.get("name") or "").split(".")[0], ts.get("ip") or "")).strip()
                 if ts else s["not_connected"]))
    if hotspot:
        # the setup network's details as steps; the .local address does not work from it
        rows += [
            (s["hotspot"], hotspot.get("ssid", "")),
            (s["password"], hotspot.get("password", "")),
            (s["address"], hotspot.get("url") or "http://10.42.0.1:8080"),
            ("Version", version),
        ]
    else:
        rows += [
            (s["dashboard"], "http://%s.local:8080" % info.get("hostname", "")),
            ("Host", info.get("hostname", "")),
            ("Version", version),
        ]
    step, y = (52, 110) if len(rows) <= 6 else (46, 100)   # seven rows need a tighter step
    room = WIDTH - 230 - 16
    for label, value in rows:
        c.text((24, y), label, 26, anchor="lm")
        c.text((230, y), *_fit_value(c, value, room), bold=True, anchor="lm")
        y += step
    c.hline(424, width=1)
    c.text((WIDTH // 2, 452), s["buttons_help"], 22, anchor="mm")
    return c.img


def render_setup(hotspot, cfg):
    """Shown while the setup hotspot is up: three steps to get back online."""
    s = strings(cfg["language"])
    c = Canvas("day")
    c.icon((70, 52), "cloud-refresh", 60, "rain")
    c.text((130, 52), s["setup_title"], 34, bold=True, anchor="lm")
    c.hline(100)
    values = [hotspot.get("ssid", ""), hotspot.get("password", ""), hotspot.get("url", "")]
    y = 160
    for step, value in zip(s["setup_steps"], values):
        c.text((40, y), step, 28, anchor="lm")
        c.text((80, y + 50), value, 44, role="red", bold=True, anchor="lm")
        y += 110
    return c.img
