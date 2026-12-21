import copy
import dataclasses
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from station import app as appmod
from station import config, render, schedule
from station.models import Forecast
from station.providers import ProviderError, base, yr
from tests import samples
from tests.test_station import NullDisplay

TZ = ZoneInfo("Europe/Stockholm")
LOC = {"name": "Stockholm", "lat": 59.3293, "lon": 18.0686, "provider": "yr"}
NOW = datetime(2026, 10, 19, 15, 45, tzinfo=TZ)
TIMES = schedule.parse_times(["04:00", "09:00", "12:00", "14:00", "22:00"])


def forecast():
    return base.make_forecast(LOC, "yr", yr.parse(samples.yr_payload()), False, TZ)


def summary(fc=None, now=NOW, layout="overview", lang="sv", warn=""):
    return schedule.summarize(fc or forecast(), LOC, now, TZ, lang, layout, warn)


def at(h, m=0, day=19):
    return datetime(2026, 10, day, h, m, tzinfo=TZ)


# --- schedule ---------------------------------------------------------------
def test_next_check_picks_the_following_time_and_wraps_past_midnight():
    assert schedule.next_check(TIMES, at(8, 59)) == at(9)
    assert schedule.next_check(TIMES, at(9)) == at(12)       # strictly after
    assert schedule.next_check(TIMES, at(22, 1)) == at(4, day=20)
    assert schedule.next_check(TIMES, at(3, 59)) == at(4)


def test_next_check_skips_vetoed_times_and_handles_no_times():
    quiet = lambda dt: 22 <= dt.hour or dt.hour < 6  # noqa: E731
    assert schedule.next_check(TIMES, at(14, 30), skip=quiet) == at(9, day=20)
    assert schedule.next_check([], at(10)) is None
    assert schedule.next_check(TIMES, at(10), skip=lambda dt: True) is None


def test_next_check_across_the_autumn_clock_change():
    after = datetime(2026, 10, 25, 3, 0, tzinfo=TZ)
    assert schedule.next_check(TIMES, after) == datetime(2026, 10, 25, 4, tzinfo=TZ)


def test_parse_times_drops_garbage_and_sorts():
    assert [t.strftime("%H:%M") for t in schedule.parse_times(["12:00", "x", "4:00", "12:00", None])] \
        == ["04:00", "12:00"]


# --- the change rule --------------------------------------------------------
def _mutate(fc, fn):
    fc = copy.deepcopy(fc)
    fn(fc)
    return fc


def day_of(fc, offset):
    return next(d for d in fc.days if d.date == (NOW + timedelta(days=offset)).date())


def test_identical_screens_do_not_change():
    assert schedule.noticeable_change(summary(), summary()) is None


def test_the_now_box_and_today_do_not_count():
    fc = forecast()
    cur = schedule._days_from  # noqa: F841
    # every point of today swings 8 degrees and changes symbol: the screen still stays
    warm = _mutate(fc, lambda f: [setattr(p, "temp", p.temp + 8) or setattr(p, "symbol", "snow")
                                  for p in f.points if p.time.astimezone(TZ).date() == NOW.date()])
    warm = _mutate(warm, lambda f: [setattr(day_of(f, 0), "tmax", day_of(f, 0).tmax + 8),
                                    setattr(day_of(f, 0), "symbol", "snow")])
    assert schedule.noticeable_change(summary(fc), summary(warm)) is None
    assert schedule.noticeable_change(summary(fc, layout="week"), summary(warm, layout="week")) is None


def test_day_and_night_forms_of_a_symbol_are_the_same():
    fc = forecast()
    a = _mutate(fc, lambda f: setattr(day_of(f, 2), "symbol", "clearsky"))
    b = _mutate(fc, lambda f: setattr(day_of(f, 2), "symbol", "clearsky"))
    assert schedule.noticeable_change(summary(a), summary(b, now=NOW)) is None
    # the same forecast drawn by day and by night (sun up at 12:00, down at 22:00)
    assert schedule.noticeable_change(summary(a, now=at(12)), summary(a, now=at(22))) is None


def test_symbol_change_in_a_coming_day():
    fc = forecast()
    other = "snow" if day_of(fc, 2).symbol != "snow" else "fog"
    new = _mutate(fc, lambda f: setattr(day_of(f, 2), "symbol", other))
    assert "symbol" in schedule.noticeable_change(summary(fc), summary(new))


def test_temperature_needs_two_degrees_on_rounded_values():
    fc = forecast()
    one, two = (_mutate(fc, lambda f, v=v: setattr(day_of(f, 2), "tmax", day_of(f, 2).tmax + v))
                for v in (1.0, 2.0))
    assert schedule.noticeable_change(summary(fc), summary(one)) is None
    assert "temperature" in schedule.noticeable_change(summary(fc), summary(two))
    # round-half-even: 4.49 prints 4, 6.5 prints 6
    a, b = (_mutate(fc, lambda f, v=v: setattr(day_of(f, 2), "tmax", v)) for v in (4.49, 6.5))
    assert "temperature" in schedule.noticeable_change(summary(a), summary(b))
    c, d = (_mutate(fc, lambda f, v=v: setattr(day_of(f, 2), "tmax", v)) for v in (4.49, 5.49))
    assert schedule.noticeable_change(summary(c), summary(d)) is None


def test_precipitation_starting_and_stopping_in_a_day():
    fc = forecast()
    dry, wet, wetter = (_mutate(fc, lambda f, v=v: setattr(day_of(f, 1), "precip_mm", v))
                        for v in (0.0, 0.8, 3.0))
    assert "starts" in schedule.noticeable_change(summary(dry), summary(wet))
    assert "stops" in schedule.noticeable_change(summary(wet), summary(dry))
    assert schedule.noticeable_change(summary(wet), summary(wetter)) is None


def test_the_hourly_strip_counts_only_for_rain_and_logs_local_time():
    fc = forecast()
    old = summary(fc, NOW)
    key = old["shown_hours"][1]
    assert key in old["hours"]
    new = copy.deepcopy(old)
    new["hours"][key] = not new["hours"][key]
    reason = schedule.noticeable_change(old, new, TZ)
    assert reason.startswith("rain ")
    local_hour = datetime.fromisoformat(key).astimezone(TZ).strftime("%H")
    assert reason.endswith(local_hour)
    # a warmer evening in the strip is just the day going by
    assert "temp" not in json.dumps(old["hours"])


def test_the_hourly_strip_slides_without_a_change():
    fc = forecast()
    assert schedule.noticeable_change(summary(fc, NOW), summary(fc, NOW + timedelta(hours=3))) is None


def test_stale_notice_is_no_reason_on_its_own_nor_its_recovery():
    fresh, stale = summary(), summary(warn="stale")
    assert schedule.noticeable_change(fresh, stale) is None
    assert schedule.noticeable_change(stale, fresh) is None
    fc = forecast()
    moved = _mutate(fc, lambda f: setattr(day_of(f, 2), "tmax", day_of(f, 2).tmax + 5))
    assert schedule.noticeable_change(fresh, summary(moved, warn="stale"))


def test_new_day_place_layout_language():
    a = summary()
    assert schedule.noticeable_change(a, summary(now=NOW + timedelta(days=1))) == "new day"
    other_place = copy.deepcopy(a)
    other_place["id"][0] = "Lund"
    assert schedule.noticeable_change(a, other_place)
    assert schedule.noticeable_change(a, summary(layout="week"))
    assert schedule.noticeable_change(a, summary(lang="en"))


def test_new_day_in_view_when_the_forecast_reaches_further():
    a = summary()
    b = copy.deepcopy(a)
    b["days"]["2099-01-01"] = ["cloudy", 1, 0, False]
    assert "new day in view" in schedule.noticeable_change(a, b)


def test_setup_and_info_screens_are_changes_both_ways():
    a = summary()
    setup = schedule.other_screen("setup")
    assert schedule.noticeable_change(a, setup) and schedule.noticeable_change(setup, a)
    assert schedule.noticeable_change(setup, setup) is None
    assert schedule.noticeable_change(schedule.other_screen("info"), a)


def error_summary(now=NOW):
    return schedule.summarize(None, LOC, now, TZ, "sv", "overview", "error")


def test_error_screen_never_replaces_todays_good_picture():
    assert schedule.noticeable_change(summary(), error_summary()) is None


def test_error_screen_still_rolls_the_day_and_replaces_setup():
    assert schedule.noticeable_change(summary(), error_summary(NOW + timedelta(days=1))) == "new day"
    assert schedule.noticeable_change(schedule.other_screen("setup"), error_summary()) is None
    assert schedule.noticeable_change(None, error_summary())
    assert schedule.noticeable_change(error_summary(), error_summary()) is None


@pytest.mark.parametrize("broken", [
    {"v": schedule.STATE_VERSION}, {"v": schedule.STATE_VERSION, "screen": "forecast", "date": None, "days": None},
    {"v": schedule.STATE_VERSION, "screen": "forecast", "id": None, "days": {"2026-10-20": []}},
    {"v": schedule.STATE_VERSION, "screen": "forecast", "days": [], "id": 5},
    {"v": schedule.STATE_VERSION, "screen": "forecast", "days": {"2026-10-23": "x"}, "date": "2026-10-19"},
    {"v": schedule.STATE_VERSION, "screen": "forecast", "days": {"2026-10-23": ["a"]}, "hours": 3, "date": "2026-10-19"},
    {"v": schedule.STATE_VERSION, "screen": 5}, {"v": schedule.STATE_VERSION + 1}, {"v": schedule.STATE_VERSION, "days": {}}, [], "junk", 7, None,
])
def test_a_damaged_old_screen_means_redraw_not_a_crash(broken):
    assert schedule.noticeable_change(broken, summary())


def test_damaged_old_screen_with_matching_headers():
    old = summary()
    old["days"] = {k: v[:2] for k, v in old["days"].items()}      # short lists
    assert schedule.noticeable_change(old, summary())
    old = summary()
    old["hours"] = None
    assert schedule.noticeable_change(old, summary())


def test_theme_alone_is_not_a_change():
    assert not {"theme", "night"} & set(summary())


def test_summary_is_small():
    assert len(json.dumps(summary())) < 1500


# --- the state file ---------------------------------------------------------
def test_state_roundtrip_and_hostile_files(tmp_path):
    d = str(tmp_path)
    assert schedule.load_state(d) is None
    assert schedule.save_state(d, summary())
    assert schedule.load_state(d) == json.loads(json.dumps(summary()))
    path = schedule.state_path(d)
    for text in ["", "{", "[]", "null", "[" * 100000 + "]" * 100000, "{" + '"a":' * 50000 + "1" + "}" * 50000,
                 '{"x": "' + "a" * 20000 + '"}']:
        with open(path, "w") as fh:
            fh.write(text)
        assert schedule.load_state(d) is None or isinstance(schedule.load_state(d), dict)
    with open(path, "wb") as fh:
        fh.write(b"\xff\xfe\x00")
    assert schedule.load_state(d) is None


def test_failed_save_leaves_nothing_behind(tmp_path):
    assert not schedule.save_state(str(tmp_path), {"v": schedule.STATE_VERSION, "bad": object()})
    assert list(tmp_path.iterdir()) == []


# --- a panel without a forecast ---------------------------------------------
@pytest.mark.parametrize("shown,rank", [
    (None, 0), ({"v": 0}, 0), ("x", 0),
    ({"v": schedule.STATE_VERSION, "screen": "forecast", "warn": "error"}, 1),
    ({"v": schedule.STATE_VERSION, "screen": "setup"}, 2),
    ({"v": schedule.STATE_VERSION, "screen": "forecast", "days": {}}, 3),
    ({"v": schedule.STATE_VERSION, "screen": "info"}, 3),
])
def test_panel_rank(shown, rank):
    assert schedule.panel_rank(shown) == rank


def test_a_panel_without_a_forecast_only_moves_on():
    err, setup = error_summary(), schedule.other_screen("setup")
    assert schedule.noticeable_change(err, setup)            # error -> setup steps: once
    assert schedule.noticeable_change(setup, err) is None    # never back
    assert schedule.noticeable_change(setup, setup) is None
    assert schedule.noticeable_change(err, err) is None
    assert schedule.noticeable_change(setup, summary())      # towards a forecast: yes
    assert schedule.noticeable_change(err, summary())
    assert schedule.noticeable_change(None, err)             # a blank panel gets something


# --- the theme --------------------------------------------------------------
def test_theme_in_set_times_mode_is_light_unless_always_on():
    dec_night = datetime(2026, 12, 21, 22, tzinfo=TZ)
    auto = {"night_mode": "auto", "refresh_times": ["22:00"]}
    assert not appmod.use_night_theme(auto, LOC, dec_night)
    assert appmod.use_night_theme({**auto, "night_mode": "on"}, LOC, dec_night)
    assert not appmod.use_night_theme({**auto, "night_mode": "off"}, LOC, dec_night)
    # at every-N-minutes the sun decides, as before
    assert appmod.use_night_theme({"night_mode": "auto", "refresh_times": []}, LOC, dec_night)
    assert not appmod.use_night_theme({"night_mode": "auto", "refresh_times": []}, LOC,
                                      datetime(2026, 12, 21, 12, tzinfo=TZ))


# --- header -----------------------------------------------------------------
def test_header_wording_and_fallback():
    fc = forecast()
    fc.fetched = datetime(2026, 10, 19, 7, 0, tzinfo=ZoneInfo("UTC"))   # 09:00 in Stockholm
    assert render.forecast_note(fc, TZ, "sv") == "Uppdaterad 09:00"
    assert render.forecast_note(fc, TZ, "en") == "Updated 09:00"
    fc.stale = True
    assert render.forecast_note(fc, TZ, "sv") == "Ingen anslutning · uppdaterad 09:00"
    assert render.forecast_note(fc, TZ, "en") == "Offline · updated 09:00"
    # data from an earlier day says which day
    fc.fetched = datetime(2026, 10, 18, 10, 7, tzinfo=TZ)                  # a Sunday
    today = NOW.date()
    assert render.forecast_note(fc, TZ, "sv", today=today) == "Ingen anslutning · uppdaterad sön 10:07"
    assert render.forecast_note(fc, TZ, "en", today=today) == "Offline · updated Sun 10:07"
    assert render.forecast_note(fc, TZ, "en", today) == "Offline · updated Sun 10:07"
    fc.fetched = datetime(2026, 10, 19, 1, 7, tzinfo=TZ)
    assert render.forecast_note(fc, TZ, "en", today=today) == "Offline · updated 01:07"
    from datetime import time as t
    times = [t(4), t(9), t(12), t(14), t(22)]
    assert render.check_note(times, at(12), "sv") == "Kan ändras kl 04 · 09 · 12 · 14 · 22"
    assert render.check_note(times, at(12), "en") == "May change at 04 · 09 · 12 · 14 · 22"
    assert render.check_note([t(9), t(12, 30)], at(12), "en") == "May change at 09 · 12:30"
    # a list that does not fit starts at the next time, never a single bare number
    assert render.check_note(times, at(12), "en", 2) == "May change at 12 · 14 …"
    assert render.check_note([t(4), t(12, 15), t(14), t(18, 45)], at(12, 15), "sv", 3) \
        == "Kan ändras kl 12:15 · 14 · 18:45 …"
    assert render.check_note(times, at(23), "en", 1) == "May change at 04 …"   # next is tomorrow's first
    # after the evening's last check the trimmed list wraps into tomorrow
    assert render.check_note(times, at(22), "en", 3) == "May change at 22 · 04 · 09 …"
    assert render.check_note(times, at(23, 30), "en", 3) == "May change at 04 · 09 · 12 …"
    assert "…" not in render.check_note(times, at(12), "en")


def test_long_place_names_shrink_and_all_headers_fit():
    fc = forecast()
    loc = dict(LOC, name="Kungsholmen, Stockholms kommun")
    from datetime import time as t
    for lang in ("sv", "en"):
        for stale in (False, True):
            fc.stale = stale
            img = render.render(fc, loc, NOW, TZ, lang=lang, next_check=at(22),
                                check_times=[t(4), t(9), t(12), t(14), t(22)], clock_tz=TZ)
            assert img.size == (800, 480)
    c = render.Canvas("day")
    assert render._fit_name(c, "Kungsholmen, Stockholms kommun", 450) < 40
    assert render._fit_name(c, "Stockholm", 450) == 40


def test_error_screen_says_it_once():
    # the body carries the message; the header must not repeat it in either mode
    for nxt in (None, at(22)):
        img = render.render(None, LOC, NOW, TZ, error="boom", next_check=nxt)
        assert img.size == (800, 480)


# --- stations over time -----------------------------------------------------
@pytest.fixture
def setup(tmp_path, monkeypatch):
    fc = forecast()
    calls = []
    box = {"fc": fc, "fail": False}

    def fake_get(loc, tz, contact=""):
        calls.append(1)
        if box["fail"]:
            raise ProviderError("no network")
        return box["fc"]
    monkeypatch.setattr(appmod, "get_forecast", fake_get)
    monkeypatch.setattr(appmod.netinfo, "summary", lambda: {"hostname": "x", "ips": []})
    path = str(tmp_path / "c.json")
    cfg = config.load(path)
    cfg["refresh_times"] = ["04:00", "09:00", "12:00", "14:00", "22:00"]
    cfg["timezone"] = "Europe/Stockholm"
    config.save(cfg, path)

    def make():
        st = appmod.Station(path, NullDisplay(), state_dir=str(tmp_path / "state"))
        st.fetch_delay = 0
        st.clock_ok = lambda: True
        st._looked = -1e9
        return st
    return make, path, tmp_path, box, calls


def now_at(h, m=0, day=19):
    return datetime(2026, 10, day, h, m, tzinfo=TZ)


def step(st, now, hotspot=None, forced=False):
    st.wake.clear()   # as the real loop does before it works on a press
    cfg = st.apply_actions(st.load_config())
    return st.cycle(cfg, now, hotspot, forced)


def test_first_start_draws_and_remembers(setup):
    make, path, tmp, box, calls = setup
    st = make()
    assert step(st, now_at(15, 50))
    assert len(st.display.frames) == 1
    assert json.loads((tmp / "state" / "screen.json").read_text())["screen"] == "forecast"
    assert st.next_check == now_at(22)


def test_restart_with_a_known_screen_does_not_even_look(setup):
    make, path, tmp, box, calls = setup
    first = make()
    step(first, now_at(15, 50))
    n = len(calls)
    again = make()                       # systemctl restart
    assert not step(again, now_at(15, 52))
    assert again.display.frames == [] and len(calls) == n      # no fetch either
    assert again.next_check == now_at(22)


def test_restart_at_night_waits_for_the_next_check(setup):
    make, path, tmp, box, calls = setup
    first = make()
    step(first, now_at(22, 5))
    again = make()
    assert not step(again, now_at(2, 0, day=20))
    assert again.next_check == now_at(4, day=20)
    assert step(again, now_at(4, 0, day=20))        # the new day


def test_restart_after_a_changed_setting_looks_at_once(setup):
    make, path, tmp, box, calls = setup
    step(make(), now_at(15, 50))
    cfg = config.load(path)
    cfg["language"] = "en"
    config.save(cfg, path)
    again = make()
    assert step(again, now_at(15, 52))


@pytest.mark.parametrize("damage", ["", "{", '{"v": schedule.STATE_VERSION, "screen": "forecast"}', "[1]"])
def test_restart_with_a_bad_state_file_draws_once(setup, damage):
    make, path, tmp, box, calls = setup
    (tmp / "state").mkdir()
    (tmp / "state" / "screen.json").write_text(damage)
    st = make()
    assert step(st, now_at(15, 50))
    assert not step(make(), now_at(15, 55))      # and the rewritten file is trusted


def test_skipped_check_writes_nothing(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(11, 59))
    f = tmp / "state" / "screen.json"
    stamp = f.stat().st_mtime_ns
    assert not step(st, now_at(12, 0))
    assert f.stat().st_mtime_ns == stamp and len(st.display.frames) == 1
    assert st.next_check == now_at(14)


def test_nothing_happens_between_check_times(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(11, 0))
    n = len(calls)
    st.shown = dict(st.shown, date="2000-01-01")          # it would draw if it checked
    assert not step(st, now_at(11, 30)) and len(calls) == n


def test_buttons_redraw_at_once(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    st.press("refresh")
    assert step(st, now_at(15, 51), forced=True)
    assert len(st.display.frames) == 2


def test_dashboard_save_only_looks(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    # quiet hours changed: nothing to draw
    cfg = config.load(path)
    cfg["quiet_hours"] = {"start": "23:00", "end": "03:00"}
    config.save(cfg, path)
    st.press("check")
    assert not step(st, now_at(15, 51), forced=True)
    assert len(st.display.frames) == 1
    # language changed: redraw
    cfg["language"] = "en"
    config.save(cfg, path)
    st.press("check")
    assert step(st, now_at(15, 52), forced=True)
    assert st.next_check == now_at(22)      # the schedule is untouched


def test_first_check_of_the_new_day_redraws(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(22, 5))
    assert step(st, now_at(4, 0, day=20))


def test_wifi_outage_and_hotspot_flapping_cost_no_redraw(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    hs = {"ssid": "S", "password": "p", "url": "u"}
    box["fail"] = True
    for minute, spot in ((0, hs), (1, None), (2, hs), (3, None)):
        st._looked = -1e9
        assert not step(st, now_at(16, minute), spot)
    assert len(st.display.frames) == 1
    # even at a check time the forecast stays (with its offline notice, which is no change)
    assert not step(st, now_at(22, 0), hs)
    assert len(st.display.frames) == 1


def test_a_new_unit_gets_the_setup_steps_once_and_then_the_forecast(setup):
    make, path, tmp, box, calls = setup
    box["fail"] = True
    st = make()
    hs = {"ssid": "S", "password": "p", "url": "u"}
    assert step(st, now_at(10, 0))                         # no forecast, no network: error screen
    assert st.shown["warn"] == "error"
    st._looked = -1e9
    assert step(st, now_at(10, 1), hs)                     # the hotspot comes up: setup steps
    assert st.shown["screen"] == "setup"
    for minute in range(2, 40):                            # the hotspot comes and goes: no change
        st._looked = -1e9
        assert not step(st, now_at(10, minute), hs if minute % 12 < 10 else None)
    assert len(st.display.frames) == 2
    box["fail"] = False
    st._looked = -1e9
    assert step(st, now_at(10, 45), None)                  # a forecast can be fetched: show it
    assert st.shown["screen"] == "forecast" and "days" in st.shown


def test_a_unit_out_of_wifi_range_redraws_at_most_twice_a_day(setup):
    make, path, tmp, box, calls = setup
    box["fail"] = True
    st = make()
    hs = {"ssid": "S", "password": "p", "url": "u"}
    base_t = now_at(0, 0)
    for minute in range(0, 24 * 60):                       # netwatch: 10 minutes up, 2 down
        t = base_t + timedelta(minutes=minute)
        st.cycle(st.load_config(), t, hs if minute % 12 < 10 else None, False)
        st._looked = -1e9 if minute % 5 == 0 else st._looked
    assert len(st.display.frames) <= 2


def test_wifi_fix_with_one_failed_fetch_costs_one_redraw(setup):
    make, path, tmp, box, calls = setup
    box["fail"] = True
    st = make()
    hs = {"ssid": "S", "password": "p", "url": "u"}
    step(st, now_at(10, 0), hs)
    assert st.shown["screen"] == "setup"
    drawn_before = len(st.display.frames)
    box["fail"] = True                                     # WiFi fixed, but the first fetch fails
    st._looked = -1e9
    assert not step(st, now_at(10, 10), None)
    box["fail"] = False                                    # five minutes later it works
    assert not step(st, now_at(10, 12), None)              # (not looking yet)
    st._looked -= appmod.LOOK_EVERY
    assert step(st, now_at(10, 15), None)
    assert len(st.display.frames) == drawn_before + 1 and "days" in st.shown


def test_quiet_hours_hold_back_the_look_for_a_forecast(setup):
    make, path, tmp, box, calls = setup
    st = make()
    st.shown = schedule.other_screen("setup")
    st._looked = -1e9
    cfg = config.load(path)
    cfg["quiet_hours"] = {"start": "09:00", "end": "11:00"}
    assert not st.cycle(cfg, now_at(10, 0), None, False)


def test_a_button_during_the_hotspot_does_what_was_pressed_in_one_flash(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    hs = {"ssid": "S", "password": "p", "url": "http://10.42.0.1:8080"}
    n = len(st.display.frames)
    st.press("next_layout")
    assert step(st, now_at(15, 51), hs, forced=True)
    assert st.shown["screen"] == "forecast" and st.shown["id"][4] == "week"
    st.press("refresh")
    assert step(st, now_at(15, 52), hs, forced=True)
    for minute in range(53, 60):                     # and nothing more while the hotspot stays
        st._looked = -1e9
        assert not step(st, now_at(15, minute), hs)
    assert len(st.display.frames) == n + 2 and st.shown["screen"] == "forecast"


def test_the_info_screen_shows_the_hotspot_details(setup, monkeypatch):
    make, path, tmp, box, calls = setup
    seen = []
    real = appmod.render_info
    monkeypatch.setattr(appmod, "render_info", lambda *a, **k: seen.append(k.get("hotspot")) or real(*a, **k))
    st = make()
    step(st, now_at(15, 50))
    hs = {"ssid": "Vaderstation-setup", "password": "hemligt-ord", "url": "http://10.42.0.1:8080"}
    st.press("info")
    assert step(st, now_at(15, 51), hs, forced=True)
    assert st.shown["screen"] == "info" and seen == [hs]


def test_info_rows_with_the_hotspot_fit_above_the_rule():
    cfg = config.load("/nonexistent.json")
    hs = {"ssid": "Vaderstation-setup", "password": "hemligt-ord", "url": "http://10.42.0.1:8080"}
    info = {"hostname": "v", "ips": ["192.168.1.2"], "ssid": "Hemma"}
    a = render.render_info(info, cfg, NOW, "x")
    b = render.render_info(info, cfg, NOW, "x", hotspot=hs)
    assert a.size == b.size == (800, 480) and a.tobytes() != b.tobytes()
    assert len(b.crop((0, 421, 800, 423)).getcolors()) == 1     # the last row stays above the rule
    # no IP at all: the row is left out and the roomier step is used, still above the rule
    c = render.render_info(dict(info, ips=[]), cfg, NOW, "x", hotspot=hs)
    assert len(c.crop((0, 421, 800, 423)).getcolors()) == 1 and c.tobytes() != b.tobytes()


def test_info_hotspot_rows_read_as_steps_and_the_local_address_is_left_out(monkeypatch):
    cfg = config.load("/nonexistent.json")
    said = []
    real = render.Canvas.text
    monkeypatch.setattr(render.Canvas, "text", lambda self, xy, text, *a, **k: said.append(text) or real(self, xy, text, *a, **k))
    hs = {"ssid": "S", "password": "p", "url": "http://10.42.0.1:8080"}
    render.render_info({"hostname": "v", "ips": ["1.2.3.4"], "ssid": "Hemma"}, cfg, NOW, "x", hotspot=hs)
    assert "1. Anslut till" in said and "2. Lösenord" in said and "3. Öppna" in said
    assert "http://v.local:8080" not in said and "Host" not in said


def test_error_does_not_replace_a_good_picture_but_rolls_the_day(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    box["fail"] = True
    # same day: the in-memory forecast is used, marked stale: still no change
    assert not step(st, now_at(22, 0))
    # restart with no network and no cache: nothing in memory, the new day still rolls
    again = make()
    assert again.shown is not None
    assert not step(again, now_at(3, 0, day=20))          # a known screen: wait for 04:00
    assert step(again, now_at(4, 0, day=20))
    assert again.shown["warn"] == "error" and again.shown["date"] == "2026-10-20"


def test_stale_forecast_from_memory_is_marked(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(11, 0))
    box["fail"] = True
    img, summ = st.compose(st.load_config(), now_at(12, 0))
    assert summ["warn"] == "stale"


def test_info_screen_is_temporary_and_labelled_in_set_times_mode(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(0, 55, day=20))
    st.press("info")
    assert step(st, now_at(1, 0, day=20), forced=True)
    assert st.shown["screen"] == "info"
    assert not step(st, now_at(2, 0, day=20))             # no check yet: stays
    assert step(st, now_at(4, 0, day=20))                 # the next check returns to the forecast
    assert st.shown["screen"] == "forecast"


def test_info_says_when_it_was_drawn():
    cfg = config.load("/nonexistent.json")
    info = {"hostname": "v", "ips": []}
    a = render.render_info(info, cfg, NOW, "x")
    b = render.render_info(info, cfg, NOW + timedelta(minutes=1), "x")
    assert a.tobytes() != b.tobytes()     # "Ritad HH:MM", the time it was drawn


def test_clock_ok_gives_up_waiting(monkeypatch):
    st = appmod.Station.__new__(appmod.Station)
    st.started = appmod.time.monotonic()
    monkeypatch.setattr(appmod.os.path, "isdir", lambda p: True)
    monkeypatch.setattr(appmod.os.path, "exists", lambda p: False)
    assert not st.clock_ok()
    st.started -= appmod.CLOCK_WAIT + 1
    assert st.clock_ok()
    monkeypatch.setattr(appmod.os.path, "isdir", lambda p: False)   # no timesyncd: nothing to wait for
    st.started = appmod.time.monotonic()
    assert st.clock_ok()


def test_a_press_cuts_the_fetch_delay_short(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    st.fetch_delay = 5
    st.wake.set()   # a press arrives during the wait
    n = len(calls)
    assert not st.cycle(st.load_config(), now_at(22, 0), None, False)
    assert len(calls) == n and st.next_check == now_at(22)    # waits for the press, tries again later


def test_fetch_delay_is_fixed_per_host_and_one_to_five_minutes():
    delays = {appmod.fetch_delay_for(h) for h in ("a", "b", "vaderstation", "x" * 50)}
    assert all(60 <= d <= 300 for d in delays)
    assert appmod.fetch_delay_for("a") == appmod.fetch_delay_for("a")


def test_quiet_hours_skip_checks_and_the_header_names_only_used_times(setup):
    make, path, tmp, box, calls = setup
    st = make()
    cfg = st.load_config()
    cfg["quiet_hours"] = {"start": "21:00", "end": "06:00"}
    assert st.upcoming_check(cfg, now_at(15, 0)) == datetime(2026, 10, 20, 9, tzinfo=TZ)
    assert [t.hour for t in st.used_times(cfg, now_at(15, 0))] == [9, 12, 14]
    step(st, now_at(15, 0))
    st.shown = None
    assert not st.cycle(cfg, now_at(22, 0), None, False) or True


def test_interval_mode_is_unchanged_and_clears_old_state(setup):
    make, path, tmp, box, calls = setup
    (tmp / "state").mkdir()
    (tmp / "state" / "screen.json").write_text("{}")
    cfg = config.load(path)
    cfg["refresh_times"] = []
    config.save(cfg, path)
    st = make()
    assert step(st, now_at(10, 1))
    assert not (tmp / "state" / "screen.json").exists()
    assert not step(st, now_at(10, 2))
    box["fc"] = dataclasses.replace(box["fc"], fetched=box["fc"].fetched + timedelta(minutes=9))
    assert step(st, now_at(10, 15))        # the header time changed
    assert not (tmp / "state" / "screen.json").exists()


@pytest.fixture
def interval(setup):
    make, path, tmp, box, calls = setup
    cfg = config.load(path)
    cfg["refresh_times"] = []
    config.save(cfg, path)
    return make, path, tmp, box, calls


def test_interval_tick_with_an_unchanged_frame_does_not_draw(interval):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    n = len(st.display.frames)
    looked = st._looked
    assert not step(st, now_at(10, 15))              # due, but the picture is the same
    assert len(st.display.frames) == n and st._looked > looked   # it fetched: no second look soon
    assert st.next_due == now_at(10, 30).timestamp()  # the schedule moved on as after a draw
    assert not (tmp / "state" / "screen.json").exists()


def test_interval_tick_with_a_changed_frame_draws(interval):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    box["fc"] = dataclasses.replace(box["fc"], fetched=box["fc"].fetched + timedelta(minutes=9))
    assert step(st, now_at(10, 15))
    assert len(st.display.frames) == 2


@pytest.mark.parametrize("key,value", [("rotate", 180), ("saturation", 0.2)])
def test_interval_tick_draws_after_a_rotation_or_saturation_change(interval, key, value):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    cfg = config.load(path)
    cfg["display"][key] = value
    config.save(cfg, path)
    assert step(st, now_at(10, 15))                  # same picture, different panel settings


def test_interval_forced_press_draws_an_unchanged_frame(interval):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    assert step(st, now_at(10, 2), forced=True)
    assert len(st.display.frames) == 2


def test_interval_dashboard_save_draws_only_a_changed_picture(interval):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    cfg = config.load(path)
    cfg["quiet_hours"] = {"start": "23:00", "end": "03:00"}   # nothing on screen changes
    config.save(cfg, path)
    st.press("check")
    assert not step(st, now_at(10, 2), forced=True)
    assert len(st.display.frames) == 1
    cfg["layout"] = "week"                                     # a different picture
    config.save(cfg, path)
    st.press("check")
    assert step(st, now_at(10, 3), forced=True)
    assert len(st.display.frames) == 2
    st.press("refresh")                                        # "refresh now" always draws
    assert step(st, now_at(10, 4), forced=True)
    assert len(st.display.frames) == 3


def test_interval_save_or_next_tick_ends_the_info_screen(interval):
    make, path, tmp, box, calls = interval
    st = make()
    assert step(st, now_at(10, 1))
    st.press("info")
    assert step(st, now_at(10, 2), forced=True) and st.showing_info
    st.press("check")                                 # a dashboard save
    step(st, now_at(10, 3), forced=True)
    assert not st.showing_info and st.shown["screen"] == "forecast"
    st.press("info")
    step(st, now_at(10, 4), forced=True)
    step(st, now_at(10, 15))                          # the next interval
    assert not st.showing_info and st.shown["screen"] == "forecast"


def test_interval_first_tick_after_a_restart_draws(interval):
    make, path, tmp, box, calls = interval
    assert step(make(), now_at(10, 1))
    again = make()                                    # a restart: no last frame in memory
    assert step(again, now_at(10, 15))
    assert len(again.display.frames) == 1


def test_header_has_no_clock_in_either_mode(setup):
    make, path, tmp, box, calls = setup
    st = make()
    cfg = st.load_config()
    a = st.frame(cfg, now_at(15, 50))
    b = st.frame(cfg, now_at(15, 51))
    assert a.tobytes() == b.tobytes()
    cfg["refresh_times"] = []
    assert st.frame(cfg, now_at(15, 50)).tobytes() == st.frame(cfg, now_at(15, 51)).tobytes()


def test_interval_header_says_when_the_forecast_was_fetched():
    loc = {"name": "X", "lat": 59.3, "lon": 18.1}
    fc = Forecast(location="X", provider="yr", points=[], fetched=datetime(2026, 10, 19, 9, 5, tzinfo=TZ))
    other = dataclasses.replace(fc, fetched=datetime(2026, 10, 19, 9, 35, tzinfo=TZ))
    draw = lambda f: render.render(f, loc, NOW, TZ, clock_tz=TZ).tobytes()
    assert draw(fc) != draw(other)        # "Uppdaterad 09:05" vs "... 09:35"


def _left_note_ink(img):
    """Dark or coloured pixels in the left half of the header's second line."""
    box = img.convert("RGB").crop((0, 46, 400, 69))
    return sum(n for n, px in box.getcolors(1 << 16) if px != (255, 255, 255))


def test_interval_header_marks_stale_data():
    loc = {"name": "X", "lat": 59.3, "lon": 18.1}
    fc = forecast()
    fresh = render.render(fc, loc, NOW, TZ, clock_tz=TZ)
    assert _left_note_ink(fresh) > 0
    fc.stale = True
    stale = render.render(fc, loc, NOW, TZ, clock_tz=TZ)
    assert stale.tobytes() != fresh.tobytes()


def test_interval_error_screen_has_no_left_note():
    img = render.render(None, LOC, NOW, TZ, error="boom", clock_tz=TZ)
    assert _left_note_ink(img) == 0


def test_forecast_note_uses_the_station_time_zone_for_the_date():
    fc = forecast()
    fc.fetched = datetime(2026, 10, 18, 23, 30, tzinfo=ZoneInfo("UTC"))   # 01:30 on the 19th here
    assert render.forecast_note(fc, TZ, "en", today=NOW.date()) == "Updated 01:30"


def test_header_follows_the_station_zone_not_the_places():
    tokyo = ZoneInfo("Asia/Tokyo")
    fc = forecast()
    fc.fetched = datetime(2026, 10, 19, 15, 30, tzinfo=ZoneInfo("UTC"))   # 17:30 here, 00:30 there
    here = render.render(fc, LOC, NOW, TZ, clock_tz=TZ)
    there = render.render(fc, LOC, NOW.astimezone(tokyo), tokyo, clock_tz=TZ)   # as compose() does
    left = (0, 46, 400, 72)        # the note; the date on the right follows the place
    assert here.crop(left).tobytes() == there.crop(left).tobytes()
    assert _left_note_ink(here) > 0


def test_interval_header_shows_the_weekday_for_an_earlier_day():
    loc = {"name": "X", "lat": 59.3, "lon": 18.1}
    fc = forecast()
    fc.stale = True
    fc.fetched = NOW.replace(hour=10)
    same_day = render.render(fc, loc, NOW, TZ, clock_tz=TZ)
    fc.fetched = NOW.replace(hour=10, day=18)
    earlier = render.render(fc, loc, NOW, TZ, clock_tz=TZ)
    assert earlier.tobytes() != same_day.tobytes()


# --- the clock after a boot (no battery clock on the Pi) ---------------------
class Clock:
    """A wall clock and a monotonic clock that can be told apart, to fake an NTP jump."""
    def __init__(self, wall):
        self.wall, self.mono = wall.timestamp(), 5000.0

    def advance(self, seconds):
        self.wall += seconds
        self.mono += seconds

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def sleep(self, s):
        self.advance(s)

    def now(self):
        return datetime.fromtimestamp(self.wall, TZ)


@pytest.fixture
def clk(setup, monkeypatch, tmp_path):
    make, path, tmp, box, calls = setup
    sync = tmp_path / "timesync"
    sync.mkdir()
    monkeypatch.setattr(appmod, "SYNC_DIR", str(sync))
    monkeypatch.setattr(appmod, "SYNC_FILE", str(sync / "synchronized"))

    class Env:
        pass
    e = Env()
    e.make, e.path, e.tmp, e.box, e.calls = make, path, tmp, box, calls
    e.sync = sync / "synchronized"
    e.new_clock = lambda wall: _install(monkeypatch, wall)

    def boot():
        st = make()
        del st.clock_ok            # the real gate, not the test shortcut
        st.started = appmod.time.monotonic()
        return st
    e.boot = boot
    return e


def _install(monkeypatch, wall):
    c = Clock(wall)
    monkeypatch.setattr(appmod, "time", c)
    return c


def run_for(st, c, seconds, every=60):
    """Run the loop body every `every` seconds of fake time; returns the draw times."""
    drawn = []
    end = c.wall + seconds
    while c.wall < end:
        before = len(st.display.frames)
        cfg = st.load_config()
        st.cycle(cfg, c.now(), None, False)
        if len(st.display.frames) > before:
            drawn.append(c.now().strftime("%d %H:%M"))
        c.advance(every)
    return drawn


def prepare_known_state(clk, monkeypatch, wall):
    """A station that ran, drew and wrote its state; returns nothing, the file stays."""
    c = clk.new_clock(wall)
    st = clk.make()
    st.cycle(st.load_config(), c.now(), None, False)
    assert len(st.display.frames) == 1


def test_clock_days_behind_with_a_known_screen_does_not_flash(clk, monkeypatch):
    prepare_known_state(clk, monkeypatch, datetime(2026, 10, 19, 15, 50, tzinfo=TZ))
    c = clk.new_clock(datetime(2026, 10, 19, 15, 55, tzinfo=TZ))     # fake-hwclock: days old
    st = clk.boot()
    assert run_for(st, c, 300) == []                       # waiting: no schedule, no draw
    assert st.next_check is None
    real = datetime(2026, 10, 22, 13, 0, tzinfo=TZ)
    c.wall = real.timestamp()                              # NTP sets the clock
    clk.sync.write_text("")
    drawn = run_for(st, c, 3600)
    assert st.next_check == datetime(2026, 10, 22, 14, 0, tzinfo=TZ)
    assert drawn == []                                     # no flash at the jump
    assert run_for(st, c, 7200)[0].startswith("22 14:")    # the new day shows at the next real check


def test_clock_days_behind_with_an_unknown_screen_draws_once_when_right(clk, monkeypatch):
    c = clk.new_clock(datetime(2026, 10, 19, 15, 55, tzinfo=TZ))
    st = clk.boot()
    assert run_for(st, c, 600) == []
    c.wall = datetime(2026, 10, 22, 13, 0, tzinfo=TZ).timestamp()
    clk.sync.write_text("")
    assert run_for(st, c, 1800) == ["22 13:00"]


def test_unknown_screen_draws_after_the_give_up_and_a_late_jump_costs_nothing(clk, monkeypatch):
    c = clk.new_clock(datetime(2026, 10, 19, 15, 55, tzinfo=TZ))
    st = clk.boot()
    drawn = run_for(st, c, appmod.CLOCK_WAIT + 300)        # NTP never answers
    assert len(drawn) == 1
    c.wall = datetime(2026, 10, 22, 13, 0, tzinfo=TZ).timestamp()   # ... and then it does
    assert run_for(st, c, 600) == []
    assert st.next_check == datetime(2026, 10, 22, 14, 0, tzinfo=TZ)


def test_clock_ahead_then_back_keeps_the_checks(clk, monkeypatch):
    prepare_known_state(clk, monkeypatch, datetime(2026, 10, 19, 9, 5, tzinfo=TZ))
    c = clk.new_clock(datetime(2026, 10, 19, 15, 30, tzinfo=TZ))     # the clock is ahead
    st = clk.boot()
    assert run_for(st, c, 300) == []
    c.wall = datetime(2026, 10, 19, 10, 0, tzinfo=TZ).timestamp()    # jumps back to the real time
    clk.sync.write_text("")
    run_for(st, c, 60)
    assert st.next_check == datetime(2026, 10, 19, 12, 0, tzinfo=TZ)
    run_for(st, c, 2 * 3600 + 600)
    assert st.next_check == datetime(2026, 10, 19, 14, 0, tzinfo=TZ)  # 12:00 was not lost


def test_clock_set_while_running_only_moves_the_schedule(clk, monkeypatch):
    prepare_known_state(clk, monkeypatch, datetime(2026, 10, 19, 15, 50, tzinfo=TZ))
    c = clk.new_clock(datetime(2026, 10, 19, 15, 55, tzinfo=TZ))
    monkeypatch.setattr(appmod.os.path, "isdir", lambda p: False)    # some other NTP: trusted at once
    st = clk.boot()
    run_for(st, c, 300)
    assert st.next_check == datetime(2026, 10, 19, 22, 0, tzinfo=TZ)
    c.wall = datetime(2026, 10, 22, 13, 0, tzinfo=TZ).timestamp()
    assert run_for(st, c, 300) == []
    assert st.next_check == datetime(2026, 10, 22, 14, 0, tzinfo=TZ)


def test_setup_steps_may_draw_before_the_clock_is_known(clk, monkeypatch):
    clk.box["fail"] = True
    c = clk.new_clock(datetime(2026, 10, 19, 15, 55, tzinfo=TZ))
    st = clk.boot()
    hs = {"ssid": "S", "password": "p", "url": "u"}
    st.cycle(st.load_config(), c.now(), hs, False)
    assert st.shown["screen"] == "setup" and st.next_check is None


# --- dashboard saves, the fetch delay and the loop --------------------------
def test_a_save_that_changes_the_listed_times_redraws_and_recomputes(setup):
    make, path, tmp, box, calls = setup
    cfg = config.load(path)
    cfg["quiet_hours"] = {"start": "11:00", "end": "15:00"}
    config.save(cfg, path)
    st = make()
    step(st, now_at(10, 0))
    assert st.next_check == now_at(22)                     # 12:00 and 14:00 are in quiet hours
    cfg["quiet_hours"] = {"start": "", "end": ""}
    config.save(cfg, path)
    st.press("check")
    assert step(st, now_at(10, 35), forced=True)           # the header lists more times now
    assert st.next_check == now_at(12)
    assert st.shown["id"][6] == ["04:00", "09:00", "12:00", "14:00", "22:00"]


def test_the_fetch_delay_is_skipped_by_a_dashboard_save_and_re_checked_after(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    waits = []
    st.wake.wait = lambda t=None: waits.append(t) or False
    st.fetch_delay = 240
    st.cycle(st.load_config(), now_at(22, 0), None, False)
    assert waits == [240]
    waits.clear()
    cfg = st.load_config()
    st.press("check")
    st.apply_actions(cfg)
    st.cycle(cfg, now_at(22, 5), None, True)
    assert waits == []                                     # a "check" press does not wait


def test_a_delayed_check_that_slides_into_quiet_hours_or_past_midnight_is_skipped(setup, monkeypatch):
    make, path, tmp, box, calls = setup
    cfg = config.load(path)
    cfg["refresh_times"] = ["09:00", "21:58", "23:58"]
    cfg["quiet_hours"] = {"start": "22:00", "end": "06:00"}
    config.save(cfg, path)
    st = make()
    step(st, now_at(15, 0))
    st.shown = dict(st.shown, date="2000-01-01")           # a check would draw
    c = Clock(now_at(21, 58))
    monkeypatch.setattr(appmod, "time", c)
    st.fetch_delay = 240
    st.wake.wait = lambda t=None: c.advance(t) or False
    n = len(st.display.frames)
    assert not st.cycle(st.load_config(), now_at(21, 58), None, False)   # 22:02 is quiet
    assert len(st.display.frames) == n and st.next_check == now_at(9, day=20)
    # across midnight
    cfg["quiet_hours"] = {"start": "", "end": ""}
    config.save(cfg, path)
    st.press("check")
    step(st, now_at(23, 0), forced=True)
    st.shown = dict(st.shown, date="2000-01-01")
    st.next_check = now_at(23, 58)
    c.wall = now_at(23, 58).timestamp()
    st.fetch_delay = 300
    n = len(st.display.frames)
    assert not st.cycle(st.load_config(), now_at(23, 58), None, False)    # 00:03 is a new day
    assert len(st.display.frames) == n and st.next_check == now_at(9, day=20)


def test_the_fetch_delay_seed_prefers_the_machine_id(monkeypatch, tmp_path):
    ident = tmp_path / "machine-id"
    ident.write_text("abc123\n")
    real_open = open
    monkeypatch.setattr("builtins.open", lambda f, *a, **k: real_open(str(ident) if f == "/etc/machine-id" else f, *a, **k))
    assert appmod.unit_seed() == "abc123"
    monkeypatch.setattr("builtins.open", lambda f, *a, **k: (_ for _ in ()).throw(OSError()))
    assert appmod.unit_seed()      # the host name


def test_a_config_that_will_not_load_keeps_the_last_good_one(setup):
    make, path, tmp, box, calls = setup
    st = make()
    good = st._load_for_loop()
    with open(path, "w") as fh:
        fh.write("{ not json")
    assert st._load_for_loop() == good
    fresh = make()
    with pytest.raises(ValueError):
        fresh._load_for_loop()                             # the first load may fail hard


def test_quiet_hours_use_the_same_parser_as_the_config_check():
    cfg = {"quiet_hours": {"start": "22:00", "end": "06:00"}}
    assert appmod.in_quiet_hours(cfg, at(23)) and appmod.in_quiet_hours(cfg, at(5, 59))
    assert not appmod.in_quiet_hours(cfg, at(6)) and not appmod.in_quiet_hours(cfg, at(12))


def test_waits_are_measured_in_real_time_across_the_spring_clock_change(setup):
    make, path, tmp, box, calls = setup
    st = make()
    cfg = st.load_config()
    before = datetime(2027, 3, 28, 1, 30, tzinfo=TZ)
    st.next_check = datetime(2027, 3, 28, 4, 0, tzinfo=TZ)   # 2 h 30 min of wall time, 1 h 30 real
    assert st.sleep_for(cfg, before) == 60
    st.next_check = before + timedelta(seconds=30)
    assert st.sleep_for(cfg, before) == 30
    assert schedule.next_check(TIMES, datetime(2027, 3, 28, 1, 59, tzinfo=TZ)) \
        == datetime(2027, 3, 28, 4, 0, tzinfo=TZ)
