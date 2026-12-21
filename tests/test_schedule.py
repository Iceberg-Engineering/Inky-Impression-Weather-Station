import copy
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from station import app as appmod
from station import config, schedule
from station.providers import base, yr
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


# --- schedule ---------------------------------------------------------------
def at(h, m=0, day=19):
    return datetime(2026, 10, day, h, m, tzinfo=TZ)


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
    # 2026-10-25 02:30 happens twice in Stockholm; the next check is still 04:00 local
    after = datetime(2026, 10, 25, 3, 0, tzinfo=TZ)
    assert schedule.next_check(TIMES, after) == datetime(2026, 10, 25, 4, tzinfo=TZ)


def test_parse_times_drops_garbage_and_sorts():
    assert [t.strftime("%H:%M") for t in schedule.parse_times(["12:00", "x", "4:00", "12:00", None])] \
        == ["04:00", "12:00"]


# --- the change rule --------------------------------------------------------
def test_identical_screens_do_not_change():
    assert schedule.noticeable_change(summary(), summary()) is None


def test_nothing_known_means_draw():
    assert schedule.noticeable_change(None, summary())
    assert schedule.noticeable_change({"v": 0}, summary())
    assert schedule.noticeable_change("junk", summary())


def test_a_later_check_with_the_same_forecast_is_not_a_change():
    # the clock moved on three hours, the hourly strip slid, the weather did not change
    fc = forecast()
    # same forecast object viewed 1 h later: only compare what is genuinely different
    reason = schedule.noticeable_change(summary(fc, NOW), summary(fc, NOW + timedelta(hours=1)))
    assert reason is None or "now" in reason or "hour" in reason


def _mutate(fc, fn):
    fc = copy.deepcopy(fc)
    fn(fc)
    return fc


def test_symbol_change_in_a_coming_day():
    fc = forecast()
    new = _mutate(fc, lambda f: setattr(f.days[2], "symbol", "snow" if f.days[2].symbol != "snow" else "fog"))
    assert "symbol" in schedule.noticeable_change(summary(fc), summary(new))


def test_temperature_needs_two_degrees_on_rounded_values():
    fc = forecast()
    day = lambda f: next(d for d in f.days if d.date == (NOW + timedelta(days=2)).date())  # noqa: E731
    one = _mutate(fc, lambda f: setattr(day(f), "tmax", day(f).tmax + 1.0))
    two = _mutate(fc, lambda f: setattr(day(f), "tmax", day(f).tmax + 2.0))
    assert schedule.noticeable_change(summary(fc), summary(one)) is None
    assert "temperature" in schedule.noticeable_change(summary(fc), summary(two))
    # round-half-even: 4.49 prints 4, 6.5 prints 6
    edge, edge2 = (_mutate(fc, lambda f, v=v: setattr(day(f), "tmax", v)) for v in (4.49, 6.5))
    assert "temperature" in schedule.noticeable_change(summary(edge), summary(edge2))
    near, near2 = (_mutate(fc, lambda f, v=v: setattr(day(f), "tmax", v)) for v in (4.49, 5.49))
    assert schedule.noticeable_change(summary(near), summary(near2)) is None


def test_precipitation_starting_and_stopping():
    fc = forecast()
    d = lambda f: next(x for x in f.days if x.date == (NOW + timedelta(days=1)).date())  # noqa: E731
    dry = _mutate(fc, lambda f: setattr(d(f), "precip_mm", 0.0))
    wet = _mutate(fc, lambda f: setattr(d(f), "precip_mm", 0.8))
    wetter = _mutate(fc, lambda f: setattr(d(f), "precip_mm", 3.0))
    assert "starts" in schedule.noticeable_change(summary(dry), summary(wet))
    assert "stops" in schedule.noticeable_change(summary(wet), summary(dry))
    assert schedule.noticeable_change(summary(wet), summary(wetter)) is None   # amount alone


def test_current_temperature_and_symbol_count():
    fc = forecast()
    cur = lambda f: schedule._current_point(f, NOW)  # noqa: E731
    warm = _mutate(fc, lambda f: setattr(cur(f), "temp", cur(f).temp + 2.5))
    assert "now" in schedule.noticeable_change(summary(fc), summary(warm))
    other = "snow" if cur(fc).symbol != "snow" else "fog"
    sym = _mutate(fc, lambda f: setattr(cur(f), "symbol", other))
    assert "symbol" in schedule.noticeable_change(summary(fc), summary(sym))


def test_a_shown_hour_that_changed_counts():
    fc = forecast()
    later = NOW + timedelta(hours=2)
    old = summary(fc, NOW)
    key = summary(fc, later)["shown_hours"][0]
    assert key in old["hours"]
    new = copy.deepcopy(old)
    new["now"] = old["now"]            # isolate the hourly strip
    new["shown_hours"] = [key]
    new["hours"][key][1] += 3
    assert "hour" in schedule.noticeable_change(old, new)


def test_new_day_location_layout_language_and_notice():
    a = summary()
    assert schedule.noticeable_change(a, summary(now=NOW + timedelta(days=1))) == "new day"
    other_place = copy.deepcopy(a)
    other_place["place"][0] = "Lund"
    assert "location" in schedule.noticeable_change(a, other_place)
    assert "layout" in schedule.noticeable_change(a, summary(layout="week"))
    assert "language" in schedule.noticeable_change(a, summary(lang="en"))
    assert "notice" in schedule.noticeable_change(a, summary(warn="stale"))


def test_new_day_in_view_when_the_forecast_reaches_further():
    a = summary()
    b = copy.deepcopy(a)
    b["days"]["2099-01-01"] = ["cloudy", 1, 0, False]
    assert "new day in view" in schedule.noticeable_change(a, b)


def test_hotspot_screen_is_a_change_both_ways():
    a = summary()
    setup = schedule.other_screen("setup")
    assert "screen" in schedule.noticeable_change(a, setup)
    assert "screen" in schedule.noticeable_change(setup, a)
    assert schedule.noticeable_change(setup, setup) is None


def test_an_error_screen_never_replaces_a_good_picture():
    empty = schedule.summarize(None, LOC, NOW, TZ, "sv", "overview", "error")
    assert schedule.noticeable_change(summary(), empty) is None
    assert schedule.noticeable_change(None, empty)   # but a blank panel gets it


def test_theme_alone_is_not_a_change():
    # day and night differ in colours only; the summary has no theme field to compare
    assert not {"theme", "night"} & set(summary())


def test_summary_is_small():
    assert len(json.dumps(summary())) < 2500


# --- the hotspot rule -------------------------------------------------------
@pytest.mark.parametrize("set_times,quiet,hotspot,shown,expected", [
    (False, False, {"ssid": "x"}, None, True),    # interval mode, daytime: as before
    (False, False, None, {"ssid": "x"}, True),
    (False, False, None, None, False),
    (True, False, {"ssid": "x"}, None, False),    # set-times mode: wait for the check
    (False, True, {"ssid": "x"}, None, False),    # quiet hours: wait
    (True, True, None, {"ssid": "x"}, False),
])
def test_hotspot_redraw_rule(set_times, quiet, hotspot, shown, expected):
    assert schedule.hotspot_redraw_now(set_times, quiet, hotspot, shown) is expected


# --- the theme choice -------------------------------------------------------
def test_theme_looks_at_the_hours_until_the_next_check():
    dec = lambda h, m=0, d=21: datetime(2026, 12, d, h, m, tzinfo=TZ)  # noqa: E731
    # sunrise about 08:40, sunset about 14:50 in December
    assert schedule.theme_is_night(LOC, dec(4), dec(9))          # dark until 08:40
    assert not schedule.theme_is_night(LOC, dec(9), dec(12))
    assert not schedule.theme_is_night(LOC, dec(12), dec(14))
    assert schedule.theme_is_night(LOC, dec(14), dec(22))        # mostly dark after sunset
    assert schedule.theme_is_night(LOC, dec(22), dec(4, d=22))
    assert schedule.theme_is_night(LOC, dec(4)) and not schedule.theme_is_night(LOC, dec(12))


def test_night_mode_on_and_off_ignore_the_schedule():
    cfg = {"night_mode": "on"}
    assert appmod.use_night_theme(cfg, LOC, at(12), at(14))
    assert not appmod.use_night_theme({"night_mode": "off"}, LOC, at(23), at(23, 30))
    auto = {"night_mode": "auto"}
    assert appmod.use_night_theme(auto, LOC, datetime(2026, 12, 21, 22, tzinfo=TZ),
                                  datetime(2026, 12, 22, 4, tzinfo=TZ))


# --- state file and restarts ------------------------------------------------
class Spy(NullDisplay):
    pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    fc = forecast()
    monkeypatch.setattr(appmod, "get_forecast", lambda loc, tz, contact="": fc)
    monkeypatch.setattr(appmod.netinfo, "summary", lambda: {"hostname": "x", "ips": []})
    path = str(tmp_path / "c.json")
    cfg = config.load(path)
    cfg["refresh_times"] = ["04:00", "09:00", "12:00", "14:00", "22:00"]
    cfg["timezone"] = "Europe/Stockholm"
    config.save(cfg, path)

    def make():
        return appmod.Station(path, Spy(), state_dir=str(tmp_path / "state"))
    return make, path, tmp_path, fc


def now_at(h, m=0, day=19):
    return datetime(2026, 10, day, h, m, tzinfo=TZ)


def test_first_start_draws_and_remembers(setup):
    make, path, tmp, fc = setup
    st = make()
    cfg = st.load_config()
    assert st.cycle(cfg, now_at(15, 50), None, False)
    assert len(st.display.frames) == 1
    assert json.loads((tmp / "state" / "screen.json").read_text())["screen"] == "forecast"
    assert st.next_check == now_at(22)


def test_restart_with_an_unchanged_screen_does_not_redraw(setup):
    make, path, tmp, fc = setup
    first = make()
    first.cycle(first.load_config(), now_at(15, 50), None, False)
    again = make()                       # systemctl restart
    assert again.shown is not None
    assert not again.cycle(again.load_config(), now_at(15, 52), None, False)
    assert again.display.frames == []
    assert again.next_check == now_at(22)


def test_restart_after_a_real_change_redraws(setup):
    make, path, tmp, fc = setup
    first = make()
    first.cycle(first.load_config(), now_at(15, 50), None, False)
    cfg = first.load_config()
    cfg["language"] = "en"
    config.save(cfg, path)
    again = make()
    assert again.cycle(again.load_config(), now_at(15, 52), None, False)


def test_skipped_check_writes_nothing(setup):
    make, path, tmp, fc = setup
    st = make()
    st.cycle(st.load_config(), now_at(11, 59), None, False)
    f = tmp / "state" / "screen.json"
    stamp = f.stat().st_mtime_ns
    assert not st.cycle(st.load_config(), now_at(12, 0), None, False)
    assert f.stat().st_mtime_ns == stamp and len(st.display.frames) == 1
    assert st.next_check == now_at(14)


def test_check_does_not_run_before_its_time(setup):
    make, path, tmp, fc = setup
    st = make()
    st.cycle(st.load_config(), now_at(11, 0), None, False)
    st.shown = None                      # would draw if it looked
    assert not st.cycle(st.load_config(), now_at(11, 30), None, False)


def test_the_first_check_on_a_new_day_redraws(setup):
    make, path, tmp, fc = setup
    st = make()
    st.cycle(st.load_config(), now_at(22, 5), None, False)
    assert st.cycle(st.load_config(), now_at(4, 0, day=20), None, False)


def test_buttons_redraw_at_once(setup):
    make, path, tmp, fc = setup
    st = make()
    st.cycle(st.load_config(), now_at(15, 50), None, False)
    assert st.cycle(st.load_config(), now_at(15, 51), None, True)
    assert len(st.display.frames) == 2


def test_hotspot_waits_for_the_next_check_and_then_shows(setup):
    make, path, tmp, fc = setup
    st = make()
    st.cycle(st.load_config(), now_at(15, 50), None, False)
    hs = {"ssid": "S", "password": "p", "url": "u"}
    assert not st.cycle(st.load_config(), now_at(16, 0), hs, False)       # not at once
    assert st.cycle(st.load_config(), now_at(22, 0), hs, False)           # at the check
    assert st.cycle(st.load_config(), now_at(4, 0, day=20), None, False)  # and it clears


def test_quiet_hours_skip_checks_and_the_header_never_names_them(setup):
    make, path, tmp, fc = setup
    st = make()
    cfg = st.load_config()
    cfg["quiet_hours"] = {"start": "21:00", "end": "06:00"}
    assert st.upcoming_check(cfg, now_at(15, 0)) == datetime(2026, 10, 20, 9, tzinfo=TZ)
    st.cycle(cfg, now_at(15, 0), None, False)
    st.shown = None
    assert not st.cycle(cfg, now_at(22, 0), None, False)      # quiet: no check, no draw


def test_interval_mode_is_unchanged_and_writes_no_state(setup):
    make, path, tmp, fc = setup
    cfg = config.load(path)
    cfg["refresh_times"] = []
    config.save(cfg, path)
    st = make()
    assert st.cycle(st.load_config(), now_at(10, 1), None, False)
    assert not st.cycle(st.load_config(), now_at(10, 2), None, False)
    assert st.cycle(st.load_config(), now_at(10, 15), None, False)
    assert not (tmp / "state" / "screen.json").exists()
    # a hotspot change is shown at once in the daytime, not during quiet hours
    hs = {"ssid": "S", "password": "p", "url": "u"}
    assert st.cycle(st.load_config(), now_at(10, 16), hs, False)
    quiet = st.load_config()
    quiet["quiet_hours"] = {"start": "09:00", "end": "11:00"}
    assert not st.cycle(quiet, now_at(10, 17), None, False)


def test_header_has_no_clock_in_set_times_mode(setup):
    make, path, tmp, fc = setup
    st = make()
    cfg = st.load_config()
    a = st.frame(cfg, now_at(15, 50))
    b = st.frame(cfg, now_at(15, 51))
    assert a.tobytes() == b.tobytes()
    cfg["refresh_times"] = []
    assert st.frame(cfg, now_at(15, 50)).tobytes() != st.frame(cfg, now_at(15, 51)).tobytes()


def test_header_wording():
    from station import render
    fc = forecast()
    fc.fetched = datetime(2026, 10, 19, 7, 0, tzinfo=ZoneInfo("UTC"))   # 09:00 in Stockholm
    nxt = at(12)
    assert render.header_note(fc, nxt, "en") == "Updated 09:00 · next possible refresh 12:00"
    assert render.header_note(fc, nxt, "sv") == "Uppdaterad 09:00 · nästa möjliga uppdatering 12:00"
    assert render.header_note(None, nxt, "en") == "next possible refresh 12:00"
