"""The two-place "Jämför" layout: drawing, the change rule, the buttons and partial refresh."""
import copy
import dataclasses
from datetime import datetime, timedelta

import pytest

from station import app as appmod
from station import config, render, schedule
from station.providers import ProviderError, base, yr
from tests import samples
from tests.test_partial import Panel
from tests.test_schedule import LOC, NOW, TZ, at, day_of, forecast, now_at, step
from tests.test_schedule import setup  # noqa: F401  (fixture)

LULEA = {"name": "Luleå", "lat": 65.5848, "lon": 22.1547, "provider": "yr"}
KIRUNA = {"name": "Kiruna", "lat": 67.85, "lon": 20.22, "provider": "smhi"}


def forecast2():
    fc = base.make_forecast(LULEA, "yr", yr.parse(samples.yr_payload()), False, TZ)
    for p in fc.points:
        p.temp = None if p.temp is None else p.temp - 11
    return fc


def two_summary(a=None, b=None, layout="compare", second_loc=LULEA, loc=LOC, **kw):
    return schedule.summarize(a or forecast(), loc, NOW, TZ, "sv", layout, second=(b or forecast2(), second_loc),
                              **kw)


def spoken(monkeypatch):
    said = []
    real = render.Canvas.text
    monkeypatch.setattr(render.Canvas, "text",
                        lambda self, xy, text, *a, **k: said.append((text, k.get("role"))) or real(self, xy, text, *a, **k))
    return said


# --- drawing ------------------------------------------------------------------
@pytest.mark.parametrize("night", [False, True])
@pytest.mark.parametrize("lang", ["sv", "en"])
def test_render_smoke_with_two_places(night, lang):
    img = render.render(forecast(), LOC, NOW, TZ, lang=lang, layout="compare", night=night,
                        next_check=at(22), check_times=[at(14).time(), at(22).time()], clock_tz=TZ,
                        second=(forecast2(), LULEA))
    assert img.size == (800, 480)


def test_one_place_draws_the_overview():
    fc = forecast()
    one = render.render(fc, LOC, NOW, TZ, layout="compare")
    assert one.tobytes() == render.render(fc, LOC, NOW, TZ, layout="overview").tobytes()


def test_the_compare_header_has_no_place_name(monkeypatch):
    said = spoken(monkeypatch)
    render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(forecast2(), LULEA))
    texts = [t for t, _ in said]
    assert texts.count("Stockholm") == 1 and texts.count("Luleå") == 1   # once each, in the bands
    assert "mån 19 okt" in texts
    assert [t for t in texts if t.startswith("Uppdaterad")]


def test_header_shows_the_older_fetch_time():
    a, b = forecast(), forecast2()
    a.fetched = NOW.replace(hour=14)
    b.fetched = NOW.replace(hour=9)
    shared = render.compare_header_forecast([(a, LOC), (b, LULEA)])
    assert shared.fetched == b.fetched and not shared.stale


def test_either_stale_gives_the_offline_wording_and_a_warning_name(monkeypatch):
    said = spoken(monkeypatch)
    b = dataclasses.replace(forecast2(), stale=True)
    render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(b, LULEA))
    texts = dict(said)
    assert any(t.startswith("Ingen anslutning") for t in texts)
    assert texts["Luleå"] == "warn" and texts["Stockholm"] == "fg"
    # and the other way round
    said.clear()
    render.render(dataclasses.replace(forecast(), stale=True), LOC, NOW, TZ, layout="compare",
                  second=(forecast2(), LULEA), lang="en")
    texts = dict(said)
    assert any(t.startswith("Offline") for t in texts)
    assert texts["Stockholm"] == "warn" and texts["Luleå"] == "fg"


def test_a_fresh_pair_has_no_warning_colour(monkeypatch):
    said = spoken(monkeypatch)
    render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(forecast2(), LULEA))
    assert "warn" not in [r for _, r in said]


@pytest.mark.parametrize("missing", [0, 1])
def test_a_band_without_a_forecast_says_so_and_the_other_still_draws(monkeypatch, missing):
    said = spoken(monkeypatch)
    pair = [(forecast(), LOC), (forecast2(), LULEA)]
    pair[missing] = (None, pair[missing][1])
    img = render.render(pair[0][0], pair[0][1], NOW, TZ, layout="compare", second=pair[1])
    texts = [t for t, _ in said]
    assert texts.count("Ingen prognos") == 1
    assert "tis" in texts                      # the other band's day columns
    # an empty band is not a stale forecast: the header keeps the plain wording
    assert [t for t in texts if t.startswith("Uppdaterad")]
    assert not [t for t in texts if t.startswith("Ingen anslutning")]
    assert img.size == (800, 480)


def test_both_forecasts_missing_is_the_error_screen(monkeypatch):
    said = spoken(monkeypatch)
    render.render(None, LOC, NOW, TZ, layout="compare", second=(None, LULEA))
    assert "Kunde inte hämta väder" in [t for t, _ in said]


def test_layouts_are_in_button_order():
    assert list(render.LAYOUTS) == list(config.LAYOUTS) == ["overview", "week", "compare"]


# --- the change rule ------------------------------------------------------------
def test_identical_compare_screens_do_not_change():
    assert schedule.noticeable_change(two_summary(), two_summary()) is None


def test_the_other_places_days_count():
    fc2 = forecast2()
    other = "snow" if day_of(fc2, 2).symbol != "snow" else "fog"
    new = copy.deepcopy(fc2)
    day_of(new, 2).symbol = other
    assert "symbol" in schedule.noticeable_change(two_summary(), two_summary(b=new))
    new = copy.deepcopy(fc2)
    day_of(new, 3).tmin -= 4
    assert "temperature" in schedule.noticeable_change(two_summary(), two_summary(b=new))


def test_the_first_places_days_count():
    new = copy.deepcopy(forecast())
    day_of(new, 3).tmax += 4
    assert "temperature" in schedule.noticeable_change(two_summary(), two_summary(a=new))


def test_a_small_move_in_either_place_does_not_count():
    new = copy.deepcopy(forecast2())
    day_of(new, 2).tmax += 1
    assert schedule.noticeable_change(two_summary(), two_summary(b=new)) is None


def test_the_pair_is_part_of_the_identity():
    base_summary = two_summary()
    assert "location" in schedule.noticeable_change(base_summary, two_summary(second_loc=KIRUNA))
    # reordered: the same two places, the other way round
    swapped = two_summary(a=forecast2(), b=forecast(), loc=LULEA, second_loc=LOC)
    assert "location" in schedule.noticeable_change(base_summary, swapped)
    assert schedule.identity(LOC, "compare", "sv") != schedule.identity(LOC, "compare", "sv", (), LULEA)
    # other layouts keep the identity they always had
    assert schedule.identity(LOC, "overview", "sv", ["04:00"]) == \
        [LOC["name"], LOC["lat"], LOC["lon"], "yr", "overview", "sv", ["04:00"]]


def test_a_forecast_arriving_for_a_missing_band_counts():
    old = schedule.summarize(forecast(), LOC, NOW, TZ, "sv", "compare", second=(None, LULEA))
    assert "days" in old and old["days2"] == {}
    assert schedule.noticeable_change(old, two_summary()) is not None
    assert schedule.noticeable_change(old, old) is None


def test_nothing_to_show_in_either_band_is_a_summary_without_days():
    s = schedule.summarize(None, LOC, NOW, TZ, "sv", "compare", "error", second=(None, LULEA))
    assert "days" not in s and s["warn"] == "error"


def test_matches_identity_needs_the_pair():
    s = two_summary()
    assert schedule.matches_identity(s, LOC, "compare", "sv", (), LULEA)
    assert not schedule.matches_identity(s, LOC, "compare", "sv", (), KIRUNA)
    assert not schedule.matches_identity(s, LOC, "compare", "sv")


# --- stations -------------------------------------------------------------------
@pytest.fixture
def pair(setup, monkeypatch):                                # noqa: F811
    """A station with Stockholm and Luleå saved, the compare layout and per-place forecasts."""
    make, path, tmp, box, calls = setup
    cfg = config.load(path)
    cfg["locations"] = [dict(LOC), dict(LULEA)]
    cfg["layout"] = "compare"
    config.save(cfg, path)
    fcs = {"Stockholm": forecast(), "Luleå": forecast2()}
    fails = set()

    def get(loc, tz, contact=""):
        calls.append(loc["name"])
        if loc["name"] in fails:
            raise ProviderError("no network")
        return fcs[loc["name"]]
    monkeypatch.setattr(appmod, "get_forecast", get)

    def build():
        st = make()
        st.display = Panel()
        return st
    return build, path, fcs, fails, calls


def test_compose_fetches_both_places(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    img, summary = st.compose(st.load_config(), now_at(15, 50))
    assert calls == ["Stockholm", "Luleå"]
    assert "days2" in summary and summary["id"][4] == "compare" and summary["id"][-1][0] == "Luleå"
    assert img.size == (800, 480)


def test_compose_falls_back_to_the_overview_with_one_place(pair):
    build, path, fcs, fails, calls = pair
    cfg = config.load(path)
    cfg["locations"] = [dict(LOC)]
    cfg["active_location"] = 0
    config.save(cfg, path)
    st = build()
    img, summary = st.compose(st.load_config(), now_at(15, 50))
    assert calls == ["Stockholm"] and "days2" not in summary and summary["id"][4] == "overview"
    assert "hours" in summary
    assert st.screen_known(st.load_config(), now_at(15, 50)) is False   # nothing shown yet
    st.show(st.load_config(), img, summary)
    assert st.screen_known(st.load_config(), now_at(15, 50))


def test_the_second_place_wraps_round(pair):
    build, path, fcs, fails, calls = pair
    cfg = config.load(path)
    cfg["locations"].append(dict(KIRUNA))
    cfg["active_location"] = 2
    assert appmod.second_location(cfg)["name"] == "Stockholm"
    cfg["active_location"] = 0
    assert appmod.second_location(cfg)["name"] == "Luleå"


def test_a_failed_second_fetch_keeps_the_cache_and_marks_it_old(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    st.compose(st.load_config(), now_at(15, 50))
    fails.add("Luleå")
    _, summary = st.compose(st.load_config(), now_at(15, 55))
    assert summary["warn"] == "stale" and summary["days2"]


def test_a_second_place_never_fetched_has_an_empty_band(pair):
    build, path, fcs, fails, calls = pair
    fails.add("Luleå")
    st = build()
    _, summary = st.compose(st.load_config(), now_at(15, 50))
    assert summary["days2"] == {} and summary["days"] and summary["warn"] == ""
    assert schedule.panel_rank(summary) == 3


def test_both_places_failing_is_the_error_screen(pair):
    build, path, fcs, fails, calls = pair
    fails.update(["Stockholm", "Luleå"])
    st = build()
    _, summary = st.compose(st.load_config(), now_at(15, 50))
    assert summary["warn"] == "error" and "days" not in summary


def test_a_change_in_the_second_place_redraws_and_nothing_else_does(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    assert step(st, now_at(15, 50))
    n = len(st.display.frames)
    fcs["Stockholm"] = dataclasses.replace(fcs["Stockholm"], fetched=fcs["Stockholm"].fetched + timedelta(minutes=9))
    assert not st.check(st.load_config(), now_at(15, 56))
    new = copy.deepcopy(fcs["Luleå"])
    day_of(new, 2).tmax += 5
    fcs["Luleå"] = new
    assert st.check(st.load_config(), now_at(15, 57))
    assert len(st.display.frames) == n + 1


def test_a_compare_redraw_is_never_partial(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    step(st, now_at(15, 50))
    new = copy.deepcopy(fcs["Luleå"])
    day_of(new, 2).tmax += 5
    fcs["Luleå"] = new
    cfg = st.load_config()
    img, summary = st.compose(cfg, now_at(15, 56))
    assert schedule.noticeable_change(st.shown, summary)
    assert st.partial_regions(cfg, img, summary) is None
    assert st.check(cfg, now_at(15, 56))
    assert st.display.modes[-1] == "full"


def test_a_partial_is_still_allowed_for_the_overview(pair):
    build, path, fcs, fails, calls = pair
    cfg = config.load(path)
    cfg["layout"] = "overview"
    config.save(cfg, path)
    st = build()
    step(st, now_at(15, 50))
    new = copy.deepcopy(fcs["Stockholm"])
    day_of(new, 2).tmax += 5
    fcs["Stockholm"] = new
    assert st.check(st.load_config(), now_at(15, 56))
    assert st.display.modes[-1] == "partial"


def test_a_restart_trusts_a_stored_compare_screen_only_for_the_same_pair(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    step(st, now_at(15, 50))
    again = build()
    assert again.screen_known(again.load_config(), now_at(15, 55))
    cfg = config.load(path)
    cfg["locations"].append(dict(KIRUNA))
    cfg["active_location"] = 1          # Luleå on top, Kiruna below
    config.save(cfg, path)
    assert not again.screen_known(again.load_config(), now_at(15, 55))


def test_interval_mode_still_skips_an_unchanged_compare_frame(pair, monkeypatch):
    build, path, fcs, fails, calls = pair

    class Clock(datetime):          # interval redraws ask for "now": hold it at the sample's day
        @classmethod
        def now(cls, tz=None):
            return NOW
    monkeypatch.setattr(appmod, "datetime", Clock)
    cfg = config.load(path)
    cfg["refresh_times"] = []
    config.save(cfg, path)
    st = build()
    assert step(st, now_at(10, 1))
    n = len(st.display.frames)
    assert not step(st, now_at(10, 15))
    assert len(st.display.frames) == n
    new = copy.deepcopy(fcs["Luleå"])
    day_of(new, 2).tmax += 5
    fcs["Luleå"] = new
    assert step(st, now_at(10, 30))
    assert len(st.display.frames) == n + 1


# --- buttons --------------------------------------------------------------------
def press(st, *actions):
    for a in actions:
        st.press(a)
    return st.apply_actions(st.load_config())


def test_c_cycles_all_three_layouts(pair):
    build, path, fcs, fails, calls = pair
    st = build()
    cfg = config.load(path)
    cfg["layout"] = "overview"
    config.save(cfg, path)
    seen = [press(st, "next_layout")["layout"] for _ in range(4)]
    assert seen == ["week", "compare", "overview", "week"]


@pytest.mark.parametrize("n", [2, 3])
def test_a_and_b_move_the_pair_along_the_list(pair, n):
    build, path, fcs, fails, calls = pair
    cfg = config.load(path)
    cfg["locations"] = [dict(LOC), dict(LULEA), dict(KIRUNA)][:n]
    config.save(cfg, path)
    st = build()
    names = [l["name"] for l in config.load(path)["locations"]]

    def pair_now():
        c = st.load_config()
        return [config.active_location(c)["name"], appmod.second_location(c)["name"]]
    assert pair_now() == names[:2]
    press(st, "next_location")
    assert pair_now() == [names[1], names[2 % n]]            # A,B becomes B,C (with two: swapped)
    press(st, "previous_location")
    assert pair_now() == names[:2]
    press(st, "previous_location")
    assert pair_now() == [names[-1], names[0]]               # wraps round
    press(st, "next_location", "next_location")
    assert pair_now() == [names[1], names[2 % n]]


# --- review fixes ---------------------------------------------------------------
def test_a_long_name_is_cut_before_the_divider():
    c = render.Canvas("day")
    name = "Sommarstugan på Gotland, norra"          # 30 characters
    assert len(name) >= 25
    for long_name in (name, "Kristinehamns centrum"):
        text, size = render._fit_band_name(c, long_name, 250)
        assert size == 26 and text.endswith("…") and c.width(text, size, True) <= 250
    assert render._fit_band_name(c, "Stockholm", 250) == ("Stockholm", 32)
    # drawn: nothing between the name's room and the divider, in the name row
    loc = dict(LOC, name=name)
    img = render.render(forecast(), loc, NOW, TZ, layout="compare", second=(forecast2(), LULEA))
    bg = img.getpixel((0, 0))
    for y in range(80, 124):
        for x in range(266, 290):
            assert img.getpixel((x, y)) == bg, (x, y)


def test_c_with_one_place_never_stores_compare(pair):
    build, path, fcs, fails, calls = pair
    cfg = config.load(path)
    cfg["locations"] = [dict(LOC)]
    cfg["active_location"] = 0
    cfg["layout"] = "overview"
    config.save(cfg, path)
    st = build()
    seen = [press(st, "next_layout")["layout"] for _ in range(4)]
    assert seen == ["week", "overview", "week", "overview"]
    cfg = config.load(path)
    cfg["layout"] = "compare"              # chosen on the dashboard, drawn as the overview
    config.save(cfg, path)
    assert press(st, "next_layout")["layout"] == "week"


def test_a_crash_in_the_second_fetch_leaves_the_first_band(pair, monkeypatch):
    build, path, fcs, fails, calls = pair

    def get(loc, tz, contact=""):
        if loc["name"] == "Luleå":
            raise KeyError("properties")
        return fcs[loc["name"]]
    monkeypatch.setattr(appmod, "get_forecast", get)
    st = build()
    _, summary = st.compose(st.load_config(), now_at(15, 50))
    assert summary["days"] and summary["days2"] == {} and summary["warn"] == ""


def test_a_band_that_goes_empty_is_no_change():
    old, new = two_summary(), schedule.summarize(forecast(), LOC, NOW, TZ, "sv", "compare",
                                                 second=(None, LULEA))
    assert new["days2"] == {}
    assert schedule.noticeable_change(old, new) is None


def test_the_reason_names_the_second_place():
    new = copy.deepcopy(forecast2())
    day_of(new, 3).tmin -= 4
    reason = schedule.noticeable_change(two_summary(), two_summary(b=new))
    assert reason.startswith("Luleå: ") and "temperature" in reason
    new = copy.deepcopy(forecast())
    day_of(new, 3).tmax += 4
    assert not schedule.noticeable_change(two_summary(), two_summary(a=new)).startswith("Luleå")


def test_a_crash_in_the_second_fetch_uses_the_cached_forecast_as_stale(pair, monkeypatch):
    build, path, fcs, fails, calls = pair
    st = build()
    st.compose(st.load_config(), now_at(15, 50))            # caches both places

    def get(loc, tz, contact=""):
        if loc["name"] == "Luleå":
            raise KeyError("properties")
        return fcs[loc["name"]]
    monkeypatch.setattr(appmod, "get_forecast", get)
    _, summary = st.compose(st.load_config(), now_at(15, 55))
    assert summary["days2"] and summary["warn"] == "stale"


def test_a_cut_name_has_no_space_before_the_ellipsis():
    c = render.Canvas("day")
    for n in range(10, 40):
        text = render._cut_to_fit(c, "Sommarstugan Gotland norra delen"[:n], 26, 150)
        assert not text.endswith(" …")


# --- today's wind and rain ------------------------------------------------------
def _today(wind, rain, hi=13.0, lo=8.0, name="Luleå"):
    fc = forecast2()
    for p in fc.points:
        p.wind_speed = wind
    for d in fc.days:
        d.precip_mm, d.tmax, d.tmin = rain, hi, lo
    return fc


def _said_for_bands(monkeypatch, second):
    said = spoken(monkeypatch)
    first = forecast()
    for p in first.points:
        p.wind_speed = None
    for d in first.days:
        d.precip_mm = 0.0
    render.render(first, LOC, NOW, TZ, layout="compare", second=(second, LULEA))
    return said


def test_wind_and_rain_are_drawn_in_the_today_section(monkeypatch):
    said = _said_for_bands(monkeypatch, _today(7.4, 5.4))
    assert ("7 m/s", None) in said and ("5.4 mm", "rain") in said


def test_no_wind_or_rain_draws_nothing(monkeypatch):
    said = _said_for_bands(monkeypatch, _today(None, 0.0))
    assert not [t for t, _ in said if t.endswith("m/s") or t.endswith("mm")]


def _ink(img, x0, x1, y0, y1):
    bg = img.getpixel((0, 0))
    pts = [(x, y) for x in range(x0, x1) for y in range(y0, y1) if img.getpixel((x, y)) != bg]
    return (min(p[0] for p in pts), max(p[0] for p in pts),
            min(p[1] for p in pts), max(p[1] for p in pts)) if pts else None


def test_rain_starts_at_the_left_edge_without_wind():
    fc = _today(None, 5.4)
    img = render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(fc, LULEA))
    y0 = 72 + 204
    x0, x1, _, _ = _ink(img, 0, 289, y0 + 172, y0 + 198)
    assert 16 <= x0 <= 18          # the drop starts at the margin


def test_the_worst_case_stays_inside_the_today_section():
    fc = _today(25.0, 15.0, hi=-12.0, lo=-18.0)
    img = render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(fc, LULEA))
    y0 = 72 + 204
    x0, x1, top, bottom = _ink(img, 0, 289, y0 + 168, y0 + 204)
    assert x1 <= 285
    assert bottom < y0 + 204 - 2      # inside the band, clear of the next divider / panel edge


def test_a_storm_icon_clears_the_high_low_row():
    fc = _today(3.0, 0.0)
    for p in fc.points:
        p.symbol = "heavyrainandthunder"
    img = render.render(forecast(), LOC, NOW, TZ, layout="compare", second=(fc, LULEA))
    y0 = 72 + 204
    icon = _ink(img, 0, 100, y0 + 50, y0 + 139)
    hilo = _ink(img, 0, 289, y0 + 135, y0 + 165)
    assert hilo[2] - icon[3] >= 8


def _band_images(first=None, second=None):
    """Render a pair; the one not given is a plain forecast without wind or rain today."""
    def plain(fc):
        for p in fc.points:
            p.wind_speed = None
        for d in fc.days:
            d.precip_mm = 0.0
        return fc
    return (render.render(first or plain(forecast()), LOC, NOW, TZ, layout="compare",
                          second=(second or plain(forecast2()), LULEA)))


def _row_extent(img, y0, colour):
    """(min x, max x) of the pixels of `colour` on the bottom row of the band at `y0`."""
    xs = [x for x in range(0, 289) for y in range(y0 + 170, y0 + 198)
          if img.getpixel((x, y)) == colour]
    return (min(xs), max(xs)) if xs else None


BLACK, BLUE = (0, 0, 0), (0, 0, 255)


@pytest.mark.parametrize("band", [0, 1])
@pytest.mark.parametrize("wind", [3.0, 25.0])
def test_rain_follows_the_wind_text_with_a_gap_in_both_bands(band, wind):
    y0 = 72 + 204 * band
    fc = _today(wind, 5.4) if band else _today_first(wind, 5.4)
    img = _band_images(second=fc) if band else _band_images(first=fc)
    wind_ink, rain_ink = _row_extent(img, y0, BLACK), _row_extent(img, y0, BLUE)
    assert wind_ink and rain_ink
    gap = rain_ink[0] - wind_ink[1]
    # the gap is the same whatever the width of the wind text (a fixed x would not do that)
    assert 10 <= gap <= 22, gap
    assert rain_ink[1] <= 285


def _today_first(wind, rain):
    fc = forecast()
    for p in fc.points:
        p.wind_speed = wind
    for d in fc.days:
        d.precip_mm = rain
    return fc


@pytest.mark.parametrize("band", [0, 1])
def test_a_band_without_a_today_entry_draws_wind_only(band, monkeypatch):
    fc = _today_first(6.0, 5.4) if band == 0 else _today(6.0, 5.4)
    fc.days = [d for d in fc.days if d.date != NOW.date()]
    said = spoken(monkeypatch)
    img = _band_images(first=fc) if band == 0 else _band_images(second=fc)
    texts = [t for t, _ in said]
    assert "6 m/s" in texts and "5.4 mm" not in texts
    y0 = 72 + 204 * band
    assert _row_extent(img, y0, BLUE) is None
    # no high/low pair on its row either: no red or blue left of the divider on that row
    assert not [1 for x in range(0, 289) for y in range(y0 + 138, y0 + 164)
                if img.getpixel((x, y)) in ((255, 0, 0), BLUE)]
