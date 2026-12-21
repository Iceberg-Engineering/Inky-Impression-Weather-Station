import json
import pytest

from station import config


def test_display_model_is_checked(tmp_path):
    path = str(tmp_path / "c.json")
    cfg = config.load(path)
    assert cfg["display"]["model"] == "auto"
    cfg["display"]["model"] = "spectra73"
    config.save(cfg, path)
    cfg["display"]["model"] = "bogus"
    with pytest.raises(config.ConfigError):
        config.save(cfg, path)


def test_refresh_times_default_and_old_configs(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"refresh_minutes": 30}')          # an old file without the key
    cfg = config.load(str(path))
    assert cfg["refresh_times"] == [] and cfg["refresh_minutes"] == 30


def test_refresh_times_are_cleaned():
    cfg = config.validate(config._merge(config.DEFAULTS, {"refresh_times": ["9:00", "04:00", "09:00"]}))
    assert cfg["refresh_times"] == ["04:00", "09:00"]


@pytest.mark.parametrize("bad", [
    "09:00", ["25:00"], ["09:60"], ["9am"], ["09:5"], [None], [900], ["09:00:00"],
    ["09:00", "09:03"], ["%02d:00" % h for h in range(13)],
])
def test_bad_refresh_times_are_refused(bad):
    with pytest.raises(config.ConfigError):
        config.validate(config._merge(config.DEFAULTS, {"refresh_times": bad}))


@pytest.mark.parametrize("bad", ["²:00", "١٢:٠٠", "１２:００", "12:0٠"])
def test_non_ascii_digits_are_not_times(bad):
    assert config.parse_clock(bad) is None
    with pytest.raises(config.ConfigError):
        config.validate(config._merge(config.DEFAULTS, {"refresh_times": [bad]}))


def test_null_refresh_times_load_as_empty(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"refresh_times": null}')
    assert config.load(str(path))["refresh_times"] == []


def test_a_time_outside_the_quiet_hours_is_required():
    def cfg(times, start="22:00", end="06:00"):
        return config._merge(config.DEFAULTS, {"refresh_times": times,
                                               "quiet_hours": {"start": start, "end": end}})
    assert config.validate(cfg(["04:00", "09:00"]))["refresh_times"] == ["04:00", "09:00"]
    with pytest.raises(config.ConfigError):
        config.validate(cfg(["04:00", "23:00"]))
    assert config.validate(cfg(["04:00", "23:00"], "", ""))       # no quiet hours: fine
    with pytest.raises(config.ConfigError):
        config.validate(cfg(["12:00"], "09:00", "15:00"))          # a window inside the day


def test_unknown_choices_fall_back_to_the_defaults_and_warn_once(tmp_path, caplog):
    config._warned.clear()
    path = str(tmp_path / "c.json")
    with open(path, "w") as fh:
        json.dump({"layout": "compare", "night_mode": "dusk", "language": "fi"}, fh)
    with caplog.at_level("WARNING"):
        for _ in range(3):                             # every request loads the file again
            cfg = config.load(path)
    assert (cfg["layout"], cfg["night_mode"], cfg["language"]) == ("overview", "auto", "sv")
    assert caplog.text.count("unknown") == 3           # one line per setting, not per load
    with pytest.raises(config.ConfigError):            # locations stay strict
        config.validate(config._merge(config.DEFAULTS, {"locations": []}))
