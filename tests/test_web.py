from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from station import app as appmod
from station import config, web
from station.providers import base, yr
from tests import samples
from tests.test_station import NullDisplay


class FakeNM:
    """Just enough nmcli for the dashboard: two saved networks, three visible."""

    def __init__(self):
        self.cons = {"Hemma": ("Hemma", 5, True), "Mobil": ("Mobil", 0, False)}
        self.calls = []

    def __call__(self, *args, timeout=30):
        self.calls.append(args)
        if args[:5] == ("-t", "-f", "NAME,TYPE,ACTIVE", "connection", "show"):
            rows = ["%s:802-11-wireless:%s" % (n, "yes" if a else "no") for n, (_, _, a) in self.cons.items()]
            return "\n".join(rows + ["lo:loopback:yes"]) + "\n"
        if args[:2] == ("-t", "-g"):
            ssid, prio, _ = self.cons[args[-1]]
            return "%s\n%d\n" % (ssid, prio)
        if "wifi" in args and "list" in args:
            return "Hemma:80:WPA2\nGranne\\:5G:60:WPA2\nCafe:40:--\n"
        if args[:2] == ("connection", "add"):
            name = args[args.index("con-name") + 1]
            prio = int(args[args.index("connection.autoconnect-priority") + 1])
            self.cons[name] = (name, prio, False)
        if args[:2] == ("connection", "delete"):
            self.cons.pop(args[2], None)
        return ""


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = str(tmp_path / "c.json")
    config.save(config.load(path), path)
    st = appmod.Station(path, NullDisplay(), state_dir=str(tmp_path / "state"))
    tz_fc = lambda loc, tz, contact="": base.make_forecast(  # noqa: E731
        loc, "yr", yr.parse(samples.yr_payload()), False, tz)
    monkeypatch.setattr(appmod, "get_forecast", tz_fc)
    nm = FakeNM()
    geo = lambda q, lang: [{"name": "Sundsvall", "label": "Sundsvall, Sverige",  # noqa: E731
                            "lat": 62.3908, "lon": 17.3069}]
    client = web.create_app(st, wifi_run=nm, geocoder=geo).test_client()
    return st, nm, client


H = {"Origin": "http://localhost"}


def test_index_and_preview(env):
    st, nm, client = env
    page = client.get("/?q=sundsvall").get_data(as_text=True)
    assert "Stockholm" in page and "Sundsvall, Sverige" in page
    assert "Granne:5G" in page and "Hemma" in page
    png = client.get("/preview.png")
    assert png.status_code == 200 and png.data[:4] == b"\x89PNG"


def test_dashboard_assets_and_events(env):
    st, nm, client = env
    assert client.get("/static/dashboard.css").status_code == 200
    assert client.get("/static/htmx-2.0.4.min.js").status_code == 200
    web.capture_events()
    import logging
    logging.getLogger("station").warning("hello from the test")
    page = client.get("/").get_data(as_text=True)
    assert "data-theme-toggle" in page and "hello from the test" in page


def test_cross_site_post_is_rejected(env):
    st, nm, client = env
    assert client.post("/refresh", headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/refresh").status_code == 403


def test_add_show_reorder_delete_location(env):
    st, nm, client = env
    client.post("/locations/add", data={"name": "Sundsvall", "lat": "62.39", "lon": "17.31",
                                        "provider": "smhi"}, headers=H)
    client.post("/locations/1/show", headers=H)
    assert config.active_location(st.load_config())["name"] == "Sundsvall"
    client.post("/locations/1/up", headers=H)
    cfg = st.load_config()
    assert [l["name"] for l in cfg["locations"]] == ["Sundsvall", "Stockholm"]
    assert cfg["active_location"] == 0  # still showing Sundsvall
    client.post("/locations/1/delete", headers=H)
    assert [l["name"] for l in st.load_config()["locations"]] == ["Sundsvall"]
    client.post("/locations/0/delete", headers=H)  # the last one stays
    assert len(st.load_config()["locations"]) == 1
    assert st.wake.is_set()


def test_location_forms_send_you_back_to_where_they_were(env):
    import re
    st, nm, client = env
    client.post("/locations/add", data={"name": "Sundsvall", "lat": "62.39", "lon": "17.31",
                                        "provider": "smhi"}, headers=H)
    html = client.get("/").get_data(as_text=True)
    section = html[html.index('<section id="locations"'):html.index('<section id="display"')]
    forms = re.findall(r'<form[^>]*action="/locations/\d+/(?:show|up|down|delete)".*?</form>',
                       section, re.S)
    assert len(forms) >= 4                    # show, up, down, delete
    for f in forms:
        assert 'name="anchor" value="#locations"' in f, f
    assert 'value="#screen"' not in html      # the switcher lands at the top
    for action in ("show", "up", "delete"):   # the redirect lands on the card, also without JS
        r = client.post("/locations/1/%s" % action, data={"anchor": "#locations"}, headers=H)
        assert r.headers["Location"].endswith("/#locations")
        client.post("/locations/add", data={"name": "Sundsvall", "lat": "62.39", "lon": "17.31",
                                            "provider": "smhi"}, headers=H)


@pytest.mark.parametrize("anchor", ["/evil.example", "//evil.example", "#a/b", "#", "http://x", "#Locations", ""])
def test_redirect_anchor_must_be_a_plain_section(env, anchor):
    st, nm, client = env
    r = client.post("/locations/0/show", data={"anchor": anchor}, headers=H)
    assert r.headers["Location"] in ("/", "http://localhost/")


@pytest.mark.parametrize("field,value", [("layout", "compare"), ("night_mode", "dusk"), ("language", "fi")])
def test_settings_form_still_refuses_unknown_choices(env, field, value):
    st, nm, client = env
    data = {"layout": "overview", "night_mode": "auto", "language": "sv", "refresh_minutes": "15",
            "rotate": "0", field: value}
    r = client.post("/settings", data=data, headers=H)
    assert r.headers["Location"].endswith("/#display-error")
    assert st.load_config()[field] != value


def test_wifi_changes_say_saved(env):
    st, nm, client = env
    client.post("/wifi/priority", data={"name": "Hemma", "priority": "3"}, headers=H)
    assert "Saved." in client.get("/").get_data(as_text=True)


def test_item_ids_follow_the_item_not_the_row(env):
    import re
    st, nm, client = env
    client.post("/locations/add", data={"name": "Sundsvall", "lat": "62.39", "lon": "17.31",
                                        "provider": "smhi"}, headers=H)
    def rows():
        # (place name, its provider select's id) per row of the location list, in order
        page = client.get("/").get_data(as_text=True)
        return re.findall(r'<div class="name">([^<]+)</div>.*?id="(loc-provider-[^"]+)"', page, re.S)
    before = rows()
    assert before[1][0] == "Sundsvall"
    client.post("/locations/1/up", headers=H)
    after = rows()
    assert after[0][0] == "Sundsvall"
    assert dict(after)["Sundsvall"] == dict(before)["Sundsvall"]   # the id moved with the place
    assert after[1][1] != before[1][1]                             # the row it left has another id


def test_refused_display_save_lands_on_the_error(env):
    st, nm, client = env
    r = client.post("/settings", data={"refresh_mode": "times"}, headers=H)
    assert r.headers["Location"].endswith("/#display-error")
    assert 'id="display-error"' in client.get("/").get_data(as_text=True)


def test_change_location_provider(env):
    st, nm, client = env
    client.post("/locations/0/provider", data={"provider": "smhi"}, headers=H)
    assert st.load_config()["locations"][0]["provider"] == "smhi"
    r = client.post("/locations/0/provider", data={"provider": "bogus"}, headers=H,
                    follow_redirects=True)
    assert "unknown provider" in r.get_data(as_text=True)
    assert st.load_config()["locations"][0]["provider"] == "smhi"
    assert 'value="smhi" selected' in client.get("/").get_data(as_text=True)


def test_bad_location_is_reported(env):
    st, nm, client = env
    r = client.post("/locations/add", data={"name": "X", "lat": "abc", "lon": "1"}, headers=H,
                    follow_redirects=True)
    assert "numeric" in r.get_data(as_text=True)
    assert len(st.load_config()["locations"]) == 1


def test_settings(env):
    st, nm, client = env
    client.post("/settings", data={"layout": "week", "night_mode": "off", "language": "en",
                                   "refresh_minutes": "30", "quiet_start": "23:00",
                                   "quiet_end": "06:00", "rotate": "180", "contact": "a@b.se"},
                headers=H)
    cfg = st.load_config()
    assert (cfg["layout"], cfg["night_mode"], cfg["language"], cfg["refresh_minutes"]) == \
        ("week", "off", "en", 30)
    assert cfg["display"]["rotate"] == 180 and cfg["quiet_hours"]["start"] == "23:00"


def test_saving_a_turned_screen_redraws_in_full_but_other_saves_only_check(env):
    st, nm, client = env
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["09:00"]), headers=H)
    assert st._actions == ["check"]
    st._actions.clear()
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["09:00"], rotate="180"),
                headers=H)
    assert st._actions == ["refresh"]
    st._actions.clear()
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["09:00"], rotate="180"),
                headers=H)
    assert st._actions == ["check"]       # unchanged this time


def test_a_save_in_interval_mode_only_asks_for_a_look(env):
    st, nm, client = env
    client.post("/settings", data=_settings(refresh_mode="interval", refresh_minutes="30"), headers=H)
    assert st._actions == ["check"]
    st._actions.clear()
    client.post("/settings", data=_settings(refresh_mode="interval", refresh_minutes="30",
                                            rotate="180"), headers=H)
    assert st._actions == ["refresh"]     # a turned screen still redraws in full


def test_wifi_add_and_delete(env):
    st, nm, client = env
    client.post("/wifi/add", data={"ssid": "Cafe", "password": "", "priority": "2"}, headers=H)
    assert "Cafe" in nm.cons
    r = client.post("/wifi/add", data={"ssid": "Kort", "password": "short"}, headers=H,
                    follow_redirects=True)
    assert "8 to 63" in r.get_data(as_text=True) and "Kort" not in nm.cons
    client.post("/wifi/delete", data={"name": "Mobil"}, headers=H)
    assert "Mobil" not in nm.cons


def test_password(env):
    st, nm, client = env
    st.update_config(lambda c: c["dashboard"].update(password="hemligt"))
    assert client.get("/").status_code == 401
    import base64
    ok = {"Authorization": "Basic " + base64.b64encode(b"x:hemligt").decode()}
    assert client.get("/", headers=ok).status_code == 200


def _settings(**over):
    data = {"layout": "overview", "night_mode": "auto", "language": "sv", "refresh_minutes": "15",
            "quiet_start": "", "quiet_end": "", "rotate": "0", "contact": ""}
    data.update(over)
    return data


def test_settings_at_these_times(env):
    st, nm, client = env
    data = _settings(refresh_mode="times")
    data["refresh_time"] = ["12:00", "", "4:00", "09:00"]
    client.post("/settings", data=data, headers=H)
    assert st.load_config()["refresh_times"] == ["04:00", "09:00", "12:00"]
    page = client.get("/").get_data(as_text=True)
    assert page.count('name="refresh_time"') == 3 and 'value="09:00"' in page
    assert 'value="times" checked' in page
    # back to "every N minutes" clears the list
    client.post("/settings", data=_settings(refresh_mode="interval", refresh_minutes="30"), headers=H)
    cfg = st.load_config()
    assert cfg["refresh_times"] == [] and cfg["refresh_minutes"] == 30


@pytest.mark.parametrize("times", [[], [""], ["25:00"], ["12:00", "12:02"], ["<b>x</b>"],
                                   ["%02d:00" % h for h in range(13)]])
def test_bad_times_are_refused_and_nothing_is_saved(env, times):
    st, nm, client = env
    data = _settings(refresh_mode="times", refresh_time=times)
    r = client.post("/settings", data=data, headers=H, follow_redirects=True)
    assert st.load_config()["refresh_times"] == []
    assert "<b>x</b>" not in r.get_data(as_text=True)


@pytest.mark.parametrize("minutes", ["4", "0", "-30", "1441", "abc", "9" * 5000])
def test_bad_minutes_are_refused(env, minutes):
    st, nm, client = env
    client.post("/settings", data=_settings(refresh_minutes=minutes), headers=H)
    assert st.load_config()["refresh_minutes"] == 15


def test_time_row_fragment(env):
    st, nm, client = env
    r = client.get("/settings/time-row")
    assert r.status_code == 200 and 'type="time"' in r.get_data(as_text=True)


def test_dashboard_save_at_set_times_only_asks_for_a_look(env):
    st, nm, client = env
    data = _settings(refresh_mode="times", refresh_time=["09:00"])
    client.post("/settings", data=data, headers=H)
    assert st._actions == ["check"]
    st.apply_actions(st.load_config())
    client.post("/settings", data=dict(data, quiet_start="23:00", quiet_end="03:00"), headers=H)
    assert st._actions == ["check"]
    st.apply_actions(st.load_config())
    assert st.check_only
    client.post("/refresh", headers=H)               # "refresh now" stays a forced draw
    assert st._actions == ["refresh"]
    st.apply_actions(st.load_config())
    assert not st.check_only


def test_saving_quiet_hours_at_set_times_does_not_redraw(env):
    st, nm, client = env
    st.fetch_delay = 0
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["09:00"]), headers=H)
    cfg = st.apply_actions(st.load_config())
    st.wake.clear()
    st.cycle(cfg, datetime.now(ZoneInfo(cfg["timezone"])), None, True)
    drawn = len(st.display.frames)
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["09:00"],
                                            quiet_start="23:00", quiet_end="03:00"), headers=H)
    cfg = st.apply_actions(st.load_config())
    st.wake.clear()
    assert not st.cycle(cfg, datetime.now(ZoneInfo(cfg["timezone"])), None, True)
    assert len(st.display.frames) == drawn


def test_display_errors_show_inside_the_display_card(env):
    st, nm, client = env
    r = client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["12:00", "12:02"]),
                    headers=H, follow_redirects=True)
    page = r.get_data(as_text=True)
    card = page[page.index('id="display"'):]
    assert "minutes between" in card[:card.index("</section>")]


def test_quiet_hours_that_swallow_every_time_are_refused(env):
    st, nm, client = env
    client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["23:00"],
                                            quiet_start="22:00", quiet_end="06:00"), headers=H)
    assert st.load_config()["refresh_times"] == []


def test_minutes_field_only_counts_when_sent_and_changed(env):
    st, nm, client = env
    data = _settings(refresh_mode="times", refresh_time=["09:00"])
    del data["refresh_minutes"]                       # disabled field: not sent
    client.post("/settings", data=data, headers=H)
    assert st.load_config()["refresh_times"] == ["09:00"] and st.load_config()["refresh_minutes"] == 15
    st.update_config(lambda c: c.update(refresh_minutes=5000, refresh_times=[]))   # hand-edited
    client.post("/settings", data=_settings(refresh_minutes="5000"), headers=H)
    assert st.load_config()["refresh_minutes"] == 5000
    r = client.post("/settings", data=_settings(refresh_minutes="1.5"), headers=H, follow_redirects=True)
    assert "5 to 1440" in r.get_data(as_text=True) or "5 till 1440" in r.get_data(as_text=True)


def test_time_row_fragment_is_numbered_and_labelled(env):
    st, nm, client = env
    html = client.get("/settings/time-row?n=3").get_data(as_text=True)
    assert 'aria-label="Tid 3"' in html and "Ta bort tom tid" in html and "required" not in html
    assert "Tid 99" in client.get("/settings/time-row?n=5000").get_data(as_text=True)
    assert "Tid 1" in client.get("/settings/time-row?n=abc").get_data(as_text=True)


def test_form_names_each_remove_button_and_marks_the_first_field(env):
    st, nm, client = env
    st.update_config(lambda c: c.update(refresh_times=["04:00", "12:00"]))
    page = client.get("/").get_data(as_text=True)
    assert 'aria-label="Ta bort 04:00"' in page and 'aria-label="Ta bort 12:00"' in page
    assert 'aria-label="Tid 1"' in page and 'aria-label="Tid 2"' in page
    assert page.count('name="refresh_time"') == 2 and page.count('aria-label="Tid 1" required>') == 1
    assert 'aria-label="Tid 2" required' not in page and "På bestämda tider" in page


def test_preview_shows_the_last_drawn_frame_at_set_times(env):
    st, nm, client = env
    st.update_config(lambda c: c.update(refresh_times=["09:00"]))
    cfg = st.load_config()
    st.refresh(cfg)
    drawn = st.last_frame
    st.update_config(lambda c: c.update(language="en"))     # a fresh render would now differ
    png = client.get("/preview.png").data
    import io
    from PIL import Image
    assert Image.open(io.BytesIO(png)).tobytes() == drawn.tobytes()


def test_required_only_in_set_times_mode_and_labels_come_from_data(env):
    st, nm, client = env
    page = client.get("/").get_data(as_text=True)           # interval mode
    assert "required" not in page.split('id="time-list"')[1].split("</fieldset>")[0]
    assert 'data-label="Tid %d"' in page
    st.update_config(lambda c: c.update(refresh_times=["09:00"]))
    page = client.get("/").get_data(as_text=True)
    assert 'aria-label="Tid 1" required>' in page
    assert ":has(" not in client.get("/static/dashboard.css").get_data(as_text=True).split("/* redraw schedule")[1]


def test_wording_of_the_hints(env):
    st, nm, client = env
    page = client.get("/").get_data(as_text=True)
    assert "På bestämda tider ger Auto alltid ljus skärm. Välj Alltid för mörk skärm dygnet runt." in page
    assert "Tider inom ”Ingen uppdatering mellan” nedan hoppas över." in page
    assert "vid dessa tider och bara om" in page and "På bestämda tider</label>" in page


def test_the_display_error_sits_next_to_the_save_button(env):
    st, nm, client = env
    r = client.post("/settings", data=_settings(refresh_mode="times", refresh_time=["12:00", "12:02"]),
                    headers=H, follow_redirects=True)
    card = r.get_data(as_text=True).split('id="display"')[1].split("</section>")[0]
    assert card.index('role="alert"') < card.index('class="btn-primary"')
    assert card.index('class="btn-primary"') - card.index('role="alert"') < 400


def test_preview_never_serves_the_setup_screen_from_memory(env):
    st, nm, client = env
    st.update_config(lambda c: c.update(refresh_times=["09:00"]))
    cfg = st.load_config()
    st.refresh(cfg, hotspot={"ssid": "S", "password": "hemligt-ord", "url": "u"}, force_setup=True)
    assert st.shown["screen"] == "setup" and st.panel_frame(cfg) is None
    page = client.get("/").get_data(as_text=True)
    assert "Förhandsvisning" in page                        # the picture is a fresh render
    st.refresh(cfg, hotspot=None)
    assert st.panel_frame(cfg) is not None
    assert "Förhandsvisning" not in client.get("/").get_data(as_text=True)
    fresh_station = appmod.Station(st.config_path, NullDisplay(), state_dir=None)
    assert fresh_station.panel_frame(cfg) is None            # after a restart: render fresh


def test_dashboard_offers_compare_and_explains_one_place(env):
    st, nm, client = env
    hint = "Med en plats visas Översikt"
    page = client.get("/").get_data(as_text=True)
    assert 'value="compare"' in page and "Jämför" in page
    assert hint not in page                                    # only while Jämför is selected
    st.update_config(lambda c: c.update(layout="compare"))
    page = client.get("/").get_data(as_text=True)
    assert hint in page and 'class="chip">Översikt' in page    # one place: drawn as the overview
    st.update_config(lambda c: c["locations"].append(
        {"name": "Luleå", "lat": 65.58, "lon": 22.15, "provider": "yr"}))
    page = client.get("/").get_data(as_text=True)
    assert hint not in page and 'class="chip">Jämför' in page
    assert "Stockholm och Luleå" in page and ">YR<" in page
    st.update_config(lambda c: c["locations"][1].update(provider="smhi"))
    assert ">YR · SMHI<" in client.get("/").get_data(as_text=True)
    assert client.get("/preview.png").status_code == 200       # the two-place frame draws
