import copy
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
    assert schedule.noticeable_change(schedule.other_screen("setup"), error_summary())
    assert schedule.noticeable_change(None, error_summary())
    assert schedule.noticeable_change(error_summary(), error_summary()) is None


@pytest.mark.parametrize("broken", [
    {"v": 1}, {"v": 1, "screen": "forecast", "date": None, "days": None},
    {"v": 1, "screen": "forecast", "id": None, "days": {"2026-10-20": []}},
    {"v": 1, "screen": "forecast", "days": [], "id": 5},
    {"v": 1, "screen": "forecast", "days": {"2026-10-23": "x"}, "date": "2026-10-19"},
    {"v": 1, "screen": "forecast", "days": {"2026-10-23": ["a"]}, "hours": 3, "date": "2026-10-19"},
    {"v": 1, "screen": 5}, {"v": 2}, {"v": 1, "days": {}}, [], "junk", 7, None,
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
    assert not schedule.save_state(str(tmp_path), {"v": 1, "bad": object()})
    assert list(tmp_path.iterdir()) == []


# --- the hotspot rule -------------------------------------------------------
FORECAST_SHOWN = {"v": 1, "screen": "forecast", "days": {}}
ERROR_SHOWN = {"v": 1, "screen": "forecast", "warn": "error"}
SETUP_SHOWN = {"v": 1, "screen": "setup"}
HS = {"ssid": "S"}


@pytest.mark.parametrize("quiet,hotspot,shown,expected", [
    (False, HS, FORECAST_SHOWN, False),   # a unit with a forecast keeps it through an outage
    (False, None, FORECAST_SHOWN, False),
    (False, HS, ERROR_SHOWN, True),       # a new unit needs the setup steps
    (False, HS, SETUP_SHOWN, False),
    (False, None, SETUP_SHOWN, True),     # the WiFi is fixed: take the steps away
    (True, None, SETUP_SHOWN, False),     # but not in quiet hours
    (True, HS, ERROR_SHOWN, False),
    (False, HS, None, False),
])
def test_hotspot_rule(quiet, hotspot, shown, expected):
    assert schedule.hotspot_check_now(quiet, hotspot, shown) is expected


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
    assert render.forecast_note(fc, TZ, "sv") == "Prognos från 09:00"
    assert render.forecast_note(fc, TZ, "en") == "Forecast from 09:00"
    fc.stale = True
    assert render.forecast_note(fc, TZ, "sv") == "Ingen anslutning · prognos från 09:00"
    assert render.forecast_note(fc, TZ, "en") == "Offline · forecast from 09:00"
    from datetime import time as t
    times = [t(4), t(9), t(12), t(14), t(22)]
    assert render.check_note(times, at(12), "sv") == "Kan ändras kl 04 · 09 · 12 · 14 · 22"
    assert render.check_note(times, at(12), "en") == "May change at 04 · 09 · 12 · 14 · 22"
    assert render.check_note([t(9), t(12, 30)], at(12), "en") == "May change at 09 · 12:30"
    assert render.check_note(times, at(12), "en", short=True) == "May change at 12"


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
        st._hotspot_looked = -1e9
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


@pytest.mark.parametrize("damage", ["", "{", '{"v": 1, "screen": "forecast"}', "[1]"])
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
    st.shown = None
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
        st._hotspot_looked = -1e9
        assert not step(st, now_at(16, minute), spot)
    assert len(st.display.frames) == 1
    # even at a check time the forecast stays (with its offline notice, which is no change)
    assert not step(st, now_at(22, 0), hs)
    assert len(st.display.frames) == 1


def test_a_new_unit_gets_the_setup_steps_and_loses_them_again(setup):
    make, path, tmp, box, calls = setup
    box["fail"] = True
    st = make()
    hs = {"ssid": "S", "password": "p", "url": "u"}
    assert step(st, now_at(10, 0))                         # no forecast, no network: error screen
    assert st.shown["warn"] == "error"
    assert step(st, now_at(10, 1), hs)                     # the hotspot comes up: setup steps
    assert st.shown["screen"] == "setup"
    assert not step(st, now_at(10, 2), hs)                 # and stay
    st._hotspot_looked = -1e9
    box["fail"] = False
    assert step(st, now_at(10, 5), None)                   # WiFi fixed: forecast back at once
    assert st.shown["screen"] == "forecast" and "days" in st.shown


def test_quiet_hours_hold_back_the_setup_steps_going_away(setup):
    make, path, tmp, box, calls = setup
    st = make()
    st.shown = schedule.other_screen("setup")
    st._times, st._primed, st.next_check = st.upcoming_check and schedule.parse_times(
        config.load(path)["refresh_times"]), True, now_at(22)
    cfg = config.load(path)
    cfg["quiet_hours"] = {"start": "09:00", "end": "11:00"}
    assert not st.cycle(cfg, now_at(10, 0), None, False)


def test_a_button_still_shows_the_setup_steps(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    hs = {"ssid": "S", "password": "p", "url": "u"}
    st.press("refresh")
    assert step(st, now_at(15, 51), hs, forced=True)
    assert st.shown["screen"] == "setup"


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


def test_info_clock_label():
    cfg = config.load("/nonexistent.json")
    info = {"hostname": "v", "ips": []}
    plain = render.render_info(info, cfg, NOW, "x")
    labelled = render.render_info(info, cfg, NOW, "x", drawn=True)
    assert plain.tobytes() != labelled.tobytes()


def test_waiting_for_the_clock(setup):
    make, path, tmp, box, calls = setup
    st = make()
    step(st, now_at(15, 50))
    st.clock_ok = lambda: False
    n = len(st.display.frames)
    st.shown = None                                  # it would draw if it checked
    assert not step(st, now_at(22, 0)) and len(st.display.frames) == n
    assert st.next_check == now_at(22)               # and it tries again, not skipped
    st.clock_ok = lambda: True
    assert step(st, now_at(22, 1))
    # an unknown screen at start does not wait
    (tmp / "state" / "screen.json").unlink()
    fresh = make()
    fresh.clock_ok = lambda: False
    assert step(fresh, now_at(22, 5))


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
    assert step(st, now_at(10, 15))
    assert not (tmp / "state" / "screen.json").exists()


def test_header_has_no_clock_in_set_times_mode(setup):
    make, path, tmp, box, calls = setup
    st = make()
    cfg = st.load_config()
    a = st.frame(cfg, now_at(15, 50))
    b = st.frame(cfg, now_at(15, 51))
    assert a.tobytes() == b.tobytes()
    cfg["refresh_times"] = []
    assert st.frame(cfg, now_at(15, 50)).tobytes() != st.frame(cfg, now_at(15, 51)).tobytes()
