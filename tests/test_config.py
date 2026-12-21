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
