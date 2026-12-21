"""The station's main loop: fetch, render, push to the panel, sleep."""
import argparse
import hashlib
import logging
import threading
import time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from . import __version__, buttons, netinfo, schedule
from . import config as cfgmod
from .display import open_display
from .providers import ProviderError, get_forecast
from .render import LAYOUTS, render, render_info, render_setup

log = logging.getLogger("station")


def _parse_hhmm(s):
    try:
        h, m = s.split(":")
        return dtime(int(h), int(m))
    except (AttributeError, ValueError):
        return None


def in_quiet_hours(cfg, now):
    start = _parse_hhmm(cfg["quiet_hours"].get("start"))
    end = _parse_hhmm(cfg["quiet_hours"].get("end"))
    if not start or not end or start == end:
        return False
    t = now.time()
    return start <= t < end if start < end else (t >= start or t < end)


def use_night_theme(cfg, location, now, until=None):
    """`until` is the next check time in set-times mode: the screen then keeps its theme
    for the whole stretch up to it, so "auto" looks at that stretch and not at this moment."""
    mode = cfg["night_mode"]
    if mode == "on":
        return True
    if mode == "off":
        return False
    return schedule.theme_is_night(location, now, until)


SETTLE = 1.5     # wait for more presses before a redraw, so A-A-A skips two places
CHECK_EVERY = 60  # how often to look for hotspot changes between redraws


class Station:
    def __init__(self, config_path=cfgmod.DEFAULT_PATH, display=None, state_dir=cfgmod.STATE_DIR):
        self.config_path = config_path
        self.state_dir = state_dir      # where the summary of the screen is kept; None = nowhere
        # what is on the panel, for the "has it changed" rule; survives a restart
        self.shown = schedule.load_state(state_dir) if state_dir else None
        self.next_check = None          # set-times mode: when to look next
        self._primed = False            # False until the first check after start
        self._times = None
        self.next_due = 0.0             # interval mode: epoch seconds of the next redraw
        self.last_hotspot = None        # hotspot state on the panel
        self.display = display or open_display()
        self.wake = threading.Event()   # set by buttons or the dashboard to redraw now
        self.forecasts = {}             # last good forecast per location
        self.showing_info = False
        self.last_refresh = None        # epoch seconds of the last frame sent to the panel
        self.last_frame = None          # fingerprint of that frame, to skip identical redraws
        self._actions = []
        self._lock = threading.Lock()
        self.config_lock = threading.RLock()  # buttons and dashboard both rewrite the config

    def load_config(self):
        return cfgmod.load(self.config_path)

    def update_config(self, change):
        """Load, apply `change(cfg)`, validate and save, all under one lock."""
        with self.config_lock:
            cfg = self.load_config()
            change(cfg)
            return cfgmod.save(cfg, self.config_path)

    # --- input --------------------------------------------------------------
    def press(self, action):
        with self._lock:
            self._actions.append(action)
        self.wake.set()

    def apply_actions(self, cfg):
        with self._lock:
            actions, self._actions = self._actions, []
        if not actions:
            return cfg
        moves = [a for a in actions if a in ("next_location", "previous_location", "next_layout")]
        self.showing_info = actions[-1] == "info"
        if not moves:
            return cfg

        def change(c):
            for action in moves:
                if action == "next_layout":
                    names = list(LAYOUTS)
                    c["layout"] = names[(names.index(c["layout"]) + 1) % len(names)]
                else:
                    step = 1 if action == "next_location" else -1
                    c["active_location"] = (c["active_location"] + step) % len(c["locations"])

        cfg = self.update_config(change)
        log.info("now showing %s (%s)", cfgmod.active_location(cfg)["name"], cfg["layout"])
        return cfg

    # --- drawing ------------------------------------------------------------
    def upcoming_check(self, cfg, now):
        """The next check time in set-times mode (skipping quiet hours), else None."""
        times = schedule.parse_times(cfg["refresh_times"])
        if not times:
            return None
        local = now.astimezone(ZoneInfo(cfg["timezone"]))
        return schedule.next_check(times, local, skip=lambda dt: in_quiet_hours(cfg, dt))

    def compose(self, cfg, now=None, hotspot=None):
        """Build the next frame. Returns (image, summary of what it shows)."""
        loc = cfgmod.active_location(cfg)
        tz = ZoneInfo(loc.get("timezone") or cfg["timezone"])
        now = (now or datetime.now(tz)).astimezone(tz)
        if hotspot:
            return render_setup(hotspot, cfg), schedule.other_screen("setup")
        if self.showing_info:
            return (render_info(netinfo.summary(), cfg, now, __version__),
                    schedule.other_screen("info"))
        key = (loc["name"], loc["lat"], loc["lon"], loc["provider"])
        error = None
        try:
            self.forecasts[key] = get_forecast(loc, tz, cfg.get("contact", ""))
        except ProviderError as exc:
            log.error("forecast failed for %s: %s", loc["name"], exc)
            error = str(exc)
        forecast = self.forecasts.get(key)
        nxt = self.upcoming_check(cfg, now)
        img = render(forecast, loc, now, tz, lang=cfg["language"], layout=cfg["layout"],
                     night=use_night_theme(cfg, loc, now, nxt),
                     error=error if forecast is None else None, next_check=nxt)
        warn = "error" if (error and forecast is None) else ("stale" if forecast and forecast.stale else "")
        return img, schedule.summarize(forecast, loc, now, tz, cfg["language"], cfg["layout"], warn)

    def frame(self, cfg, now=None, hotspot=None):
        return self.compose(cfg, now, hotspot)[0]

    def show(self, cfg, img, summary):
        self.display.show(img, rotate=cfg["display"]["rotate"],
                          saturation=cfg["display"]["saturation"])
        self.last_refresh = time.time()
        self.shown = summary
        # Remember what the panel shows, so a restart does not redraw an unchanged screen.
        # Only in set-times mode: interval mode redraws every time anyway.
        if cfg["refresh_times"] and self.state_dir:
            schedule.save_state(self.state_dir, summary)

    def refresh(self, cfg=None, hotspot=None):
        """Draw now, whatever the screen looked like before."""
        cfg = cfg or self.load_config()
        img, summary = self.compose(cfg, hotspot=hotspot)
        self.show(cfg, img, summary)
        return img

    def check(self, cfg, now, hotspot=None):
        """Set-times mode: draw only if the screen would look noticeably different."""
        img, summary = self.compose(cfg, now, hotspot)
        reason = schedule.noticeable_change(self.shown, summary)
        if reason is None:
            log.info("no noticeable change, the panel stays as it is")
            return False
        log.info("redrawing: %s", reason)
        self.show(cfg, img, summary)
        return True

    # --- the loop -----------------------------------------------------------
    @staticmethod
    def _attempt(draw, *args):
        """Run one draw; a bad frame must not stop the schedule or kill the service."""
        try:
            return bool(draw(*args))
        except Exception:
            log.exception("refresh failed")
            return False

    def cycle(self, cfg, now, hotspot, forced):
        """One pass of the loop: decide whether to draw, and when to look next."""
        quiet = in_quiet_hours(cfg, now)
        times = schedule.parse_times(cfg["refresh_times"])
        if times != self._times:           # mode or times edited: look again at once
            self._times, self._primed = times, False
        drawn = False
        if times:
            due = not self._primed or (self.next_check is not None and now >= self.next_check)
            if forced:
                drawn = self._attempt(lambda: self.refresh(cfg, hotspot) is not None)
            elif due and not quiet:
                drawn = self._attempt(self.check, cfg, now, hotspot)
            if due or forced:
                self._primed = True
                self.next_check = self.upcoming_check(cfg, now)
        else:
            due = now.timestamp() >= self.next_due
            if forced or schedule.hotspot_redraw_now(False, quiet, hotspot, self.last_hotspot) \
                    or (due and not quiet):
                drawn = self._attempt(lambda: self.refresh(cfg, hotspot) is not None)
            if due or forced:
                # next redraw on the next whole interval (…:00, :15, :30, :45)
                step = int(cfg["refresh_minutes"]) * 60
                self.next_due = now.timestamp() + step - (now.minute * 60 + now.second) % step
        if drawn:
            self.last_hotspot = hotspot
        return drawn

    def sleep_for(self, cfg, now):
        if cfg["refresh_times"] and self.next_check is not None:
            return max(1, min(CHECK_EVERY, (self.next_check - now).total_seconds()))
        if cfg["refresh_times"]:
            return CHECK_EVERY
        return max(1, min(CHECK_EVERY, self.next_due - now.timestamp()))

    def run(self):
        while True:
            forced = self.wake.is_set()
            if forced:
                time.sleep(SETTLE)
                self.wake.clear()
            cfg = self.apply_actions(self.load_config())
            now = datetime.now(ZoneInfo(cfg["timezone"]))
            self.cycle(cfg, now, netinfo.hotspot(), forced)
            self.wake.wait(timeout=self.sleep_for(cfg, datetime.now(ZoneInfo(cfg["timezone"]))))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Inky Impression weather station")
    ap.add_argument("--config", default=cfgmod.DEFAULT_PATH)
    ap.add_argument("--once", action="store_true", help="draw one frame and exit")
    ap.add_argument("--preview", metavar="PNG", help="write to a PNG instead of the panel")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    model = cfgmod.load(args.config)["display"].get("model", "auto")
    station = Station(args.config, open_display(args.preview, model),
                      state_dir=None if args.preview else cfgmod.STATE_DIR)
    if args.once or args.preview:
        station.refresh(hotspot=netinfo.hotspot())
        return
    cfg = station.load_config()
    held = buttons.attach(station, cfg["buttons"]["pins"]) if cfg["buttons"]["enabled"] else []
    if cfg["dashboard"]["enabled"]:
        from . import web
        web.serve_in_background(station, cfg["dashboard"]["port"])
    try:
        station.run()
    finally:
        for b in held:
            b.close()


if __name__ == "__main__":
    main()
