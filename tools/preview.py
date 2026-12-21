#!/usr/bin/env python3
"""Render every layout/theme from sample data into docs/, no network or panel needed."""
import copy
import dataclasses
import os
import sys
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from station import render  # noqa: E402
from station.providers import base, yr  # noqa: E402
from tests import samples  # noqa: E402

tz = ZoneInfo("Europe/Stockholm")
loc = {"name": "Stockholm", "lat": 59.3293, "lon": 18.0686, "provider": "yr"}
fc = base.make_forecast(loc, "yr", yr.parse(samples.yr_payload()), False, tz)
# The second place of the compare layout: the same forecast, colder, with snow for rain and
# clear skies for part cloud, so the two bands look different.
SWAP = (("rainshowersandthunder", "snowshowers"), ("lightrain", "lightsnow"), ("rain", "snow"),
        ("partlycloudy", "clearsky"), ("fog", "cloudy"))


def swap(symbol):
    for a, b in SWAP:
        if symbol and a in symbol:
            return symbol.replace(a, b)
    return symbol


def colder(p):
    return dataclasses.replace(p, temp=None if p.temp is None else p.temp - 11,
                               symbol=swap(p.symbol), symbol_6h=swap(p.symbol_6h))


loc2 = {"name": "Luleå", "lat": 65.5848, "lon": 22.1547, "provider": "yr"}
fc2 = base.make_forecast(loc2, "yr", [colder(p) for p in yr.parse(samples.yr_payload())], False, tz)
# Set-times header: the forecast's age and the times the screen may change, no clock.
# A frame drawn at 14:00 (day) and one at 22:00, like a household with checks at 04, 09, 12,
# 14 and 22. The night frames are what night_mode "on" draws: at set times "auto" always gives
# the light theme, so the dark preview is passed night=True explicitly.
CHECKS = [dtime(4), dtime(9), dtime(12), dtime(14), dtime(22)]
# The compare frames show rain today in the first place, so the raindrop row is visible;
# the other layouts keep the plain sample.
fc_rain = copy.deepcopy(fc)
next(d for d in fc_rain.days if d.date == datetime(2026, 10, 19).date()).precip_mm = 5.4
for layout in render.LAYOUTS:
    for night, hour, nxt in ((False, 14, 22), (True, 22, 4)):
        now = datetime(2026, 10, 19, hour, 0, tzinfo=tz)
        fc.fetched = fc2.fetched = fc_rain.fetched = now
        nxt = datetime(2026, 10, 19 if nxt > hour else 20, nxt, 0, tzinfo=tz)
        shown = fc_rain if layout == "compare" else fc
        img = render.render(shown, loc, now, tz, layout=layout, night=night, next_check=nxt,
                            check_times=CHECKS, clock_tz=tz, second=(fc2, loc2))
        out = os.path.join(ROOT, "docs", "preview-%s-%s.png" % (layout, "night" if night else "day"))
        img.save(out)
        print(out)

cfg = {"language": "sv"}
info = {"hostname": "vaderstation", "ips": ["192.168.1.20"], "ssid": "Hemma",
        "tailscale": {"ip": "100.101.12.7", "name": "vaderstation.tail1234.ts.net"}}
render.render_info(info, cfg, datetime(2026, 10, 19, 16, 50), "2.0.0").save(
    os.path.join(ROOT, "docs", "preview-info.png"))
render.render_setup({"ssid": "Vaderstation-setup", "password": "vaderstation",
                     "url": "http://10.42.0.1:8080"}, cfg).save(os.path.join(ROOT, "docs", "preview-setup.png"))
