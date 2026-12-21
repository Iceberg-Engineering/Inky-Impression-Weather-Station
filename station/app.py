"""The station's main loop: fetch, render, push to the panel, sleep."""
import argparse
import dataclasses
import logging
import os
import socket
import threading
import time
import zlib
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from . import __version__, buttons, netinfo, schedule
from . import config as cfgmod
from .display import open_display
from .providers import ProviderError, get_forecast
from .render import LAYOUTS, render, render_info, render_setup
from .sun import is_daylight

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


def use_night_theme(cfg, location, now):
    """"on" is always dark, "off" always light. "auto" follows the sun, except at set times:
    a screen drawn at 04:00 or 22:00 stays up for hours, and the light theme is the safe
    choice for a frame that cannot change when the sun does."""
    mode = cfg["night_mode"]
    if mode == "on":
        return True
    if mode == "off" or cfg.get("refresh_times"):
        return False
    return not is_daylight(now, location["lat"], location["lon"])


SETTLE = 1.5     # wait for more presses before a redraw, so A-A-A skips two places
CHECK_EVERY = 60  # how often to look for hotspot changes between redraws
HOTSPOT_LOOK_EVERY = 300  # a hotspot that doesn't change the panel is looked at this seldom
SYNC_DIR = "/run/systemd/timesync"
SYNC_FILE = SYNC_DIR + "/synchronized"   # appears once NTP has set the clock
CLOCK_WAIT = 600  # give up waiting for it after this long (NTP may not be systemd's)


def fetch_delay_for(host):
    """A fixed 1-5 minute delay per unit, so many stations don't hit the forecast API on the dot."""
    return 60 + zlib.crc32(host.encode()) % 241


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
        self.started = time.monotonic()
        self.fetch_delay = fetch_delay_for(socket.gethostname())
        self.check_only = False         # the pending wake-up is a "look", not a forced draw
        self.last_frame = None          # the last image sent to the panel
        self._hotspot_looked = -HOTSPOT_LOOK_EVERY
        self._state_cleared = False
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
        self.check_only = False
        if not actions:
            return cfg
        # "check" (a dashboard save) only asks the station to look at the screen
        real = [a for a in actions if a != "check"]
        self.check_only = not real
        if real:
            self.showing_info = real[-1] == "info"
        moves = [a for a in real if a in ("next_location", "previous_location", "next_layout")]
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
    def used_times(self, cfg, now):
        """The check times that count: those outside quiet hours, as local times."""
        local = now.astimezone(ZoneInfo(cfg["timezone"]))
        return [t for t in schedule.parse_times(cfg["refresh_times"])
                if not in_quiet_hours(cfg, datetime.combine(local.date(), t, tzinfo=local.tzinfo))]

    def upcoming_check(self, cfg, now):
        """The next check time in set-times mode (skipping quiet hours), else None."""
        times = schedule.parse_times(cfg["refresh_times"])
        if not times:
            return None
        local = now.astimezone(ZoneInfo(cfg["timezone"]))
        return schedule.next_check(times, local, skip=lambda dt: in_quiet_hours(cfg, dt))

    def compose(self, cfg, now=None, hotspot=None, force_setup=False):
        """Build the next frame. Returns (image, summary of what it shows).

        While the setup hotspot is up, the setup steps replace the forecast only when a
        button was pressed (`force_setup`) or there is no forecast at all. Otherwise a WiFi
        outage keeps the last forecast, marked as old."""
        loc = cfgmod.active_location(cfg)
        tz = ZoneInfo(loc.get("timezone") or cfg["timezone"])
        now = (now or datetime.now(tz)).astimezone(tz)
        set_times = bool(cfg["refresh_times"])
        if hotspot and force_setup:
            return render_setup(hotspot, cfg), schedule.other_screen("setup")
        if self.showing_info:
            return (render_info(netinfo.summary(), cfg, now, __version__, drawn=set_times),
                    schedule.other_screen("info"))
        key = (loc["name"], loc["lat"], loc["lon"], loc["provider"])
        error = None
        try:
            self.forecasts[key] = get_forecast(loc, tz, cfg.get("contact", ""))
        except ProviderError as exc:
            log.error("forecast failed for %s: %s", loc["name"], exc)
            error = str(exc)
        forecast = self.forecasts.get(key)
        if forecast is not None and error:
            forecast = dataclasses.replace(forecast, stale=True)   # kept from an earlier fetch
        if hotspot and forecast is None:
            return render_setup(hotspot, cfg), schedule.other_screen("setup")
        nxt = self.upcoming_check(cfg, now)
        station_tz = ZoneInfo(cfg["timezone"])
        img = render(forecast, loc, now, tz, lang=cfg["language"], layout=cfg["layout"],
                     night=use_night_theme(cfg, loc, now),
                     error=error if forecast is None else None, next_check=nxt,
                     check_times=self.used_times(cfg, now) if nxt else None, clock_tz=station_tz)
        warn = "error" if forecast is None and error else ("stale" if forecast and forecast.stale else "")
        return img, schedule.summarize(forecast, loc, now, tz, cfg["language"], cfg["layout"], warn)

    def frame(self, cfg, now=None, hotspot=None, force_setup=False):
        return self.compose(cfg, now, hotspot, force_setup)[0]

    def show(self, cfg, img, summary):
        self.display.show(img, rotate=cfg["display"]["rotate"],
                          saturation=cfg["display"]["saturation"])
        self.last_refresh = time.time()
        self.last_frame = img
        self.shown = summary
        # Remember what the panel shows, so a restart does not redraw an unchanged screen.
        # Only in set-times mode: interval mode redraws every time anyway.
        if cfg["refresh_times"] and self.state_dir:
            schedule.save_state(self.state_dir, summary)

    def refresh(self, cfg=None, hotspot=None, force_setup=True):
        """Draw now, whatever the screen looked like before."""
        cfg = cfg or self.load_config()
        img, summary = self.compose(cfg, hotspot=hotspot, force_setup=force_setup)
        self.show(cfg, img, summary)
        return img

    def check(self, cfg, now, hotspot=None):
        """Draw only if the screen would look noticeably different from what is on the panel."""
        img, summary = self.compose(cfg, now, hotspot)
        tz = ZoneInfo(cfg["timezone"])
        reason = schedule.noticeable_change(self.shown, summary, tz)
        if reason is None:
            log.info("no noticeable change, the panel stays as it is")
            return False
        log.info("redrawing: %s", reason)
        self.show(cfg, img, summary)
        return True

    # --- the loop -----------------------------------------------------------
    def clock_ok(self):
        """Has the clock been set from the network? A Pi has no battery clock, so after a
        boot the date can be wrong until NTP answers. Waits at most CLOCK_WAIT."""
        if time.monotonic() - self.started > CLOCK_WAIT:
            return True
        return os.path.exists(SYNC_FILE) or not os.path.isdir(SYNC_DIR)

    def screen_known(self, cfg):
        """Does the stored screen show the place, layout and language that are configured?"""
        shown = self.shown
        return (schedule.matches_identity(shown, cfgmod.active_location(cfg), cfg["layout"],
                                          cfg["language"]) and shown.get("warn") != "error")

    @staticmethod
    def _attempt(draw, *args):
        """Run one draw; a bad frame must not stop the schedule or kill the service."""
        try:
            return bool(draw(*args))
        except Exception:
            log.exception("refresh failed")
            return False

    def _look_at_hotspot(self, cfg, now, hotspot, quiet):
        if not schedule.hotspot_check_now(quiet, hotspot, self.shown):
            return False
        if time.monotonic() - self._hotspot_looked < HOTSPOT_LOOK_EVERY:
            return False
        self._hotspot_looked = time.monotonic()
        return self._attempt(self.check, cfg, now, hotspot)

    def cycle(self, cfg, now, hotspot, forced):
        """One pass of the loop: decide whether to draw, and when to look next.

        `forced` means something woke the loop (a button, the dashboard). A button or
        "refresh now" draws at once; a dashboard save in set-times mode only looks at
        the screen, and draws if the place, layout or language changed."""
        quiet = in_quiet_hours(cfg, now)
        times = schedule.parse_times(cfg["refresh_times"])
        hard = forced and not self.check_only
        ask = forced and self.check_only
        if times != self._times:           # mode or times edited: start over
            self._times, self._primed = times, False
        drawn = False
        if times:
            first = not self._primed
            if first:
                # after a start, trust a stored screen that matches the configuration
                due = not self.screen_known(cfg)
                ready = True
            else:
                due = self.next_check is not None and now >= self.next_check
                ready = self.clock_ok()
            run = due and ready
            if hard:
                drawn = self._attempt(self.refresh, cfg, hotspot, True)
            elif not quiet and (run or ask):
                if run and not first:
                    self.showing_info = False   # the info screen is temporary
                    if self.wake.wait(self.fetch_delay):   # spread the load on the forecast API;
                        return False                        # a button press cuts the wait short
                drawn = self._attempt(self.check, cfg, now, hotspot)
            elif not quiet and not due and self._look_at_hotspot(cfg, now, hotspot, quiet):
                drawn = True
            if hard or first or run:
                self._primed = True
                self.next_check = self.upcoming_check(cfg, now)
        else:
            if self.state_dir and not self._state_cleared:
                schedule.forget_state(self.state_dir)   # left over from set-times mode
                self._state_cleared = True
            due = now.timestamp() >= self.next_due
            if forced or (due and not quiet):
                drawn = self._attempt(self.refresh, cfg, hotspot, forced)
            elif self._look_at_hotspot(cfg, now, hotspot, quiet):
                drawn = True
            if due or forced:
                # next redraw on the next whole interval (…:00, :15, :30, :45)
                step = int(cfg["refresh_minutes"]) * 60
                self.next_due = now.timestamp() + step - (now.minute * 60 + now.second) % step
        return drawn

    def sleep_for(self, cfg, now):
        if cfg["refresh_times"]:
            if self.next_check is None:
                return CHECK_EVERY
            wait = (self.next_check - now).total_seconds()
            return CHECK_EVERY if wait <= 0 else max(1, min(CHECK_EVERY, wait))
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
