#!/usr/bin/env python3
"""Render every layout/theme from sample data into docs/, no network or panel needed."""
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
# Set-times header: the forecast's age and the times the screen may change, no clock.
# A frame drawn at 14:00 (day) and one at 22:00, like a household with checks at 04, 09, 12,
# 14 and 22. The night frames are what night_mode "on" draws: at set times "auto" always gives
# the light theme, so the dark preview is passed night=True explicitly.
CHECKS = [dtime(4), dtime(9), dtime(12), dtime(14), dtime(22)]
for layout in render.LAYOUTS:
    for night, hour, nxt in ((False, 14, 22), (True, 22, 4)):
        now = datetime(2026, 10, 19, hour, 0, tzinfo=tz)
        fc.fetched = now
        nxt = datetime(2026, 10, 19 if nxt > hour else 20, nxt, 0, tzinfo=tz)
        img = render.render(fc, loc, now, tz, layout=layout, night=night, next_check=nxt,
                            check_times=CHECKS, clock_tz=tz)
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
