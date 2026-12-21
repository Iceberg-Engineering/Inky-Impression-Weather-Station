"""Settings, stored as one JSON file that the web dashboard can rewrite.

Missing keys fall back to DEFAULTS, so an old config keeps working when new
settings are added.
"""
import copy
import json
import logging
import os
import tempfile

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.environ.get("WEATHER_CONFIG", os.path.join(ROOT, "config.json"))
STATE_DIR = os.environ.get("WEATHER_STATE", os.path.join(ROOT, "state"))

MAX_REFRESH_TIMES = 12
MIN_TIME_GAP = 5  # minutes between two refresh times

PROVIDERS = ("yr", "smhi")
LAYOUTS = ("overview", "week", "compare")
NIGHT_MODES = ("auto", "on", "off")
LANGUAGES = ("sv", "en")

# Inky 7.3" boards: 2025 Spectra 6 (E673) and the earlier 7-colour (AC073TC1A)
DISPLAY_MODELS = ("auto", "spectra73", "impressions73")

DEFAULTS = {
    "locations": [
        {"name": "Stockholm", "lat": 59.3293, "lon": 18.0686, "provider": "yr"},
    ],
    "active_location": 0,
    "timezone": "Europe/Stockholm",
    "language": "sv",
    "layout": "overview",
    "refresh_minutes": 15,
    # local times ("HH:MM") to check for a redraw; when set, refresh_minutes is not used and
    # the panel is only redrawn if the weather has noticeably changed. Empty = every N minutes.
    "refresh_times": [],
    # auto = dark theme between sunset and sunrise at the active location
    "night_mode": "auto",
    # no screen refresh in this window (local time, "HH:MM"); empty = never pause
    "quiet_hours": {"start": "", "end": ""},
    # model: "auto" reads the board's ID chip; name it if the chip can't be read
    "display": {"rotate": 0, "saturation": 0.5, "model": "auto"},
    # BCM pins of buttons A-D on the Inky Impression
    "buttons": {"pins": [5, 6, 16, 24], "enabled": True},
    # web dashboard; set a password to require one (user name is ignored)
    "dashboard": {"enabled": True, "port": 8080, "password": ""},
    # access point shown when no saved WiFi is reachable (WPA2 needs 8+ chars)
    "setup_hotspot": {"ssid": "Vaderstation-setup", "password": "vaderstation"},
    # MET Norway requires a contact in the User-Agent of every request
    "contact": "",
}


def _merge(base, override):
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class ConfigError(ValueError):
    pass


def parse_clock(value):
    """"H:MM" or "HH:MM" -> minutes after midnight, or None if it is not a time of day."""
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) != 2 or not all(p.isascii() and p.isdigit() and len(p) <= 2 for p in parts):
        return None
    h, m = int(parts[0]), int(parts[1])
    return h * 60 + m if h < 24 and m < 60 and len(parts[1]) == 2 else None


def clean_times(values):
    """Normalise a list of "HH:MM" strings: zero-padded, sorted, no duplicates."""
    if values is None:
        return []  # a hand-edited "refresh_times": null
    if not isinstance(values, list):
        raise ConfigError("refresh_times must be a list of HH:MM times")
    minutes = set()
    for v in values:
        m = parse_clock(v)
        if m is None:
            raise ConfigError("refresh_times: '%s' is not a time (use HH:MM)" % str(v)[:20])
        minutes.add(m)
    if len(minutes) > MAX_REFRESH_TIMES:
        raise ConfigError("refresh_times: at most %d times" % MAX_REFRESH_TIMES)
    ordered = sorted(minutes)
    gaps = [b - a for a, b in zip(ordered, ordered[1:])]
    if len(ordered) > 1:
        gaps.append(ordered[0] + 24 * 60 - ordered[-1])
    if gaps and min(gaps) < MIN_TIME_GAP:
        raise ConfigError("refresh_times: keep at least %d minutes between times" % MIN_TIME_GAP)
    return ["%02d:%02d" % divmod(m, 60) for m in ordered]


def in_quiet_window(quiet, minutes):
    """Is `minutes` after midnight inside quiet_hours {"start", "end"} ("HH:MM")?"""
    start, end = parse_clock((quiet or {}).get("start")), parse_clock((quiet or {}).get("end"))
    if start is None or end is None or start == end:
        return False
    return start <= minutes < end if start < end else (minutes >= start or minutes < end)


_warned = set()


def _warn_once(key, value, default):
    """validate() runs on every load (every request, every loop pass): say it once."""
    if (key, repr(value)) not in _warned:
        _warned.add((key, repr(value)))
        log.warning("unknown %s %r in the config, using %r", key, value, default)


def validate(cfg):
    locs = cfg.get("locations")
    if not isinstance(locs, list) or not locs:
        raise ConfigError("at least one location is required")
    for i, loc in enumerate(locs):
        if not str(loc.get("name", "")).strip():
            raise ConfigError("location %d has no name" % (i + 1))
        try:
            lat, lon = float(loc["lat"]), float(loc["lon"])
        except (KeyError, TypeError, ValueError):
            raise ConfigError("location '%s' needs numeric lat/lon" % loc.get("name"))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ConfigError("location '%s' has lat/lon out of range" % loc["name"])
        loc["lat"], loc["lon"] = lat, lon
        loc.setdefault("provider", "yr")
        if loc["provider"] not in PROVIDERS:
            raise ConfigError("unknown provider '%s'" % loc["provider"])
    if not isinstance(cfg.get("active_location"), int) or not 0 <= cfg["active_location"] < len(locs):
        cfg["active_location"] = 0
    # A value from a newer version (after a rollback) must not stop the station: the service
    # restarts on failure, so a raise here is a crash loop. Use the default instead.
    for key, allowed in (("layout", LAYOUTS), ("night_mode", NIGHT_MODES), ("language", LANGUAGES)):
        if cfg.get(key) not in allowed:
            _warn_once(key, cfg.get(key), DEFAULTS[key])
            cfg[key] = DEFAULTS[key]
    if not isinstance(cfg.get("refresh_minutes"), (int, float)) or cfg["refresh_minutes"] < 5:
        raise ConfigError("refresh_minutes must be at least 5")
    cfg["refresh_times"] = clean_times(cfg.get("refresh_times"))
    if cfg["refresh_times"] and all(in_quiet_window(cfg.get("quiet_hours"), parse_clock(t))
                                    for t in cfg["refresh_times"]):
        raise ConfigError("refresh_times: at least one time must fall outside the quiet hours")
    if cfg["display"].get("model", "auto") not in DISPLAY_MODELS:
        raise ConfigError("display.model must be one of %s" % ", ".join(DISPLAY_MODELS))
    if cfg["display"].get("rotate") not in (0, 90, 180, 270):
        raise ConfigError("display.rotate must be 0, 90, 180 or 270")
    if len(str(cfg["setup_hotspot"].get("password", ""))) < 8:
        raise ConfigError("setup_hotspot.password must be at least 8 characters")
    pins = cfg["buttons"].get("pins")
    if not (isinstance(pins, list) and len(pins) == 4 and all(isinstance(p, int) for p in pins)):
        raise ConfigError("buttons.pins must be four BCM pin numbers")
    return cfg


def load(path=DEFAULT_PATH):
    data = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    return validate(_merge(DEFAULTS, data))


def save(cfg, path=DEFAULT_PATH):
    """Validate and write atomically, so a power cut never leaves half a file."""
    cfg = validate(_merge(DEFAULTS, cfg))
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".config-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return cfg


def active_location(cfg):
    return cfg["locations"][cfg["active_location"]]
