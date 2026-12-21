"""The station's main loop: fetch, render, push to the panel, sleep."""
import argparse
import dataclasses
import logging
import os
import socket
import threading
import time
import zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import __version__, buttons, netinfo, schedule
from . import config as cfgmod
from . import display
from .display import open_display
from .providers import ProviderError, get_forecast
from .render import LAYOUTS, render, render_info, render_setup
from .sun import is_daylight

log = logging.getLogger("station")


def in_quiet_hours(cfg, now):
    """The same reading of quiet_hours as the config check, so the two always agree."""
    return cfgmod.in_quiet_window(cfg["quiet_hours"], now.hour * 60 + now.minute)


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


def second_location(cfg):
    """The place drawn below the active one in the compare layout: the next in the list,
    wrapping round. None with only one place saved."""
    locs = cfg["locations"]
    if len(locs) < 2:
        return None
    return locs[(cfg["active_location"] + 1) % len(locs)]


def effective_layout(cfg):
    """The layout actually drawn: "compare" needs two places and is the overview without."""
    if cfg["layout"] == "compare" and second_location(cfg) is None:
        return "overview"
    return cfg["layout"]


SETTLE = 1.5     # wait for more presses before a redraw, so A-A-A skips two places
CHECK_EVERY = 60  # how often to look for hotspot changes between redraws
LOOK_EVERY = 300  # a panel without a forecast looks for one this often (seconds)
CLOCK_JUMP = 120  # wall clock vs monotonic clock drifting this far means the clock was set
MAX_PARTIALS = 6  # partial refreshes in a row before the next redraw is a full one
SYNC_DIR = "/run/systemd/timesync"
SYNC_FILE = SYNC_DIR + "/synchronized"   # appears once NTP has set the clock
CLOCK_WAIT = 600  # give up waiting for it after this long (NTP may not be systemd's)


def unit_seed():
    """Something fixed and different for every unit: the machine id, else the host name."""
    try:
        with open("/etc/machine-id", encoding="ascii") as fh:
            seed = fh.read().strip()
    except OSError:
        seed = ""
    return seed or socket.gethostname()


def fetch_delay_for(seed):
    """A fixed 1-5 minute delay per unit, so many stations don't hit the forecast API on the dot."""
    return 60 + zlib.crc32(seed.encode()) % 241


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
        self.fetch_delay = fetch_delay_for(unit_seed())
        self.check_only = False         # the pending wake-up is a "look", not a forced draw
        self.last_frame = None          # the last image sent to the panel
        self.last_mode = None           # (rotate, saturation) it was sent with
        self.partials = 0               # partial refreshes since the last full one
        self._looked = -LOOK_EVERY      # when the panel last looked for a forecast to show
        self._offset = None             # wall clock minus monotonic clock, to spot a clock being set
        self._jump_pending = False
        self._last_cfg = None
        self._last_hotspot = None       # the hotspot the setup screen was last shown for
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
        # a press of "info" shows it, any other press or a dashboard save ends it
        self.showing_info = bool(real) and real[-1] == "info"
        moves = [a for a in real if a in ("next_location", "previous_location", "next_layout")]
        if not moves:
            return cfg

        def change(c):
            for action in moves:
                if action == "next_layout":
                    # with one place "compare" is skipped (it would draw the overview), and a
                    # stored "compare" counts as the overview it is drawn as
                    names = [n for n in LAYOUTS if n != "compare" or second_location(c)]
                    c["layout"] = names[(names.index(effective_layout(c)) + 1) % len(names)]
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

        While the setup hotspot is up, the setup steps are drawn only when there is no
        forecast at all (or `force_setup`, used for the first screen of a unit with no clock
        and by --once). A button press never forces them: a WiFi outage keeps the last
        forecast, marked as old, and the info screen carries the hotspot details."""
        loc = cfgmod.active_location(cfg)
        tz = ZoneInfo(loc.get("timezone") or cfg["timezone"])
        now = (now or datetime.now(tz)).astimezone(tz)
        set_times = bool(cfg["refresh_times"])
        if hotspot and force_setup:
            return render_setup(hotspot, cfg), schedule.other_screen("setup")
        if self.showing_info:   # shows the hotspot's name, password and address when it is up
            return (render_info(netinfo.summary(), cfg, now, __version__, hotspot=hotspot),
                    schedule.other_screen("info"))
        layout = effective_layout(cfg)
        other = second_location(cfg) if layout == "compare" else None
        forecast, error = self._forecast_for(loc, tz, cfg)
        second = None
        if other is not None:
            second = (self._second_forecast(other, cfg), other)
        if hotspot and forecast is None and (second is None or second[0] is None):
            return render_setup(hotspot, cfg), schedule.other_screen("setup")
        nxt = self.upcoming_check(cfg, now)
        station_tz = ZoneInfo(cfg["timezone"])
        used = self.used_times(cfg, now) if nxt else []
        img = render(forecast, loc, now, tz, lang=cfg["language"], layout=layout,
                     night=use_night_theme(cfg, loc, now),
                     error=error if forecast is None else None, next_check=nxt,
                     check_times=used or None, clock_tz=station_tz, second=second)
        shown = [f for f in (forecast, second[0] if second else None) if f is not None]
        if not shown and error:
            warn = "error"
        else:
            warn = "stale" if any(f.stale for f in shown) else ""
        return img, schedule.summarize(forecast, loc, now, tz, cfg["language"], layout, warn,
                                       [t.strftime("%H:%M") for t in used], second)

    def _second_forecast(self, other, cfg):
        """The second place's forecast, or None. Whatever goes wrong with it (a parse error,
        an unreadable cache) leaves its band empty and never stops the first band."""
        try:
            other_tz = ZoneInfo(other.get("timezone") or cfg["timezone"])
            return self._forecast_for(other, other_tz, cfg)[0]
        except Exception:
            log.exception("forecast failed for %s", other.get("name"))
            cached = self.forecasts.get((other["name"], other["lat"], other["lon"],
                                         other["provider"]))
            return dataclasses.replace(cached, stale=True) if cached is not None else None

    def _forecast_for(self, loc, tz, cfg):
        """(forecast or None, error text or None) for one place: a fresh one, else the last
        good one marked stale, else None."""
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
        return forecast, error

    def frame(self, cfg, now=None, hotspot=None, force_setup=False):
        return self.compose(cfg, now, hotspot, force_setup)[0]

    def show(self, cfg, img, summary, regions=None):
        """Send a frame. `regions` asks for a partial refresh of those rectangles."""
        extra = {"regions": regions} if regions else {}
        mode = self.display.show(img, rotate=cfg["display"]["rotate"],
                                 saturation=cfg["display"]["saturation"], **extra)
        self.partials = self.partials + 1 if mode == "partial" else 0
        self.last_refresh = time.time()
        self.last_frame = img
        self.last_mode = (cfg["display"]["rotate"], cfg["display"]["saturation"])
        self.shown = summary
        self._looked = time.monotonic()   # a fresh picture (e.g. setup steps asked for by a button) stays a while
        # Remember what the panel shows, so a restart does not redraw an unchanged screen.
        # Only in set-times mode: interval mode saves no state, because after a restart
        # `last_frame` is None and the first tick always draws.
        if cfg["refresh_times"] and self.state_dir:
            schedule.save_state(self.state_dir, summary)

    def refresh(self, cfg=None, hotspot=None, force_setup=True, force=True):
        """Draw now, whatever the screen looked like before. With `force` False a frame with
        no visible change from the one on the panel (same size, rotation and saturation) is
        not sent: a full refresh flashes, so one that changes nothing is skipped."""
        return self._draw(cfg, hotspot, force_setup, force)[0]

    def _draw(self, cfg, hotspot, force_setup, force):
        cfg = cfg or self.load_config()
        img, summary = self.compose(cfg, hotspot=hotspot, force_setup=force_setup)
        shown = self.last_frame
        if (not force and shown is not None and shown.size == img.size
                and self.last_mode == (cfg["display"]["rotate"], cfg["display"]["saturation"])
                and display.changed_regions(shown, img) == []):
            # compose() just fetched, so restart the look-for-a-forecast timer: else a
            # panel without a forecast would fetch again a minute later
            self._looked = time.monotonic()
            log.info("redraw not needed, the frame is unchanged")
            return img, False
        self.show(cfg, img, summary)
        return img, True

    def refresh_if_changed(self, cfg, hotspot=None):
        """A scheduled redraw in interval mode; nothing is written to the SD card."""
        return self._draw(cfg, hotspot, False, False)[1]

    def check(self, cfg, now, hotspot=None):
        """Draw only if the screen would look noticeably different from what is on the panel."""
        img, summary = self.compose(cfg, now, hotspot)
        tz = ZoneInfo(cfg["timezone"])
        reason = schedule.noticeable_change(self.shown, summary, tz)
        if reason is None:
            log.info("no noticeable change, the panel stays as it is")
            return False
        regions = self.partial_regions(cfg, img, summary)
        if regions == []:   # the pictures are identical: remember the summary, draw nothing
            log.info("redraw not needed, the frame is unchanged (%s)", reason)
            self.shown = summary
            if cfg["refresh_times"] and self.state_dir:
                schedule.save_state(self.state_dir, summary)
            return False
        log.info("redrawing: %s%s", reason, " (partial: %s)" % regions if regions else "")
        self.show(cfg, img, summary, regions)
        return True

    def partial_regions(self, cfg, img, summary):
        """Rectangles to refresh instead of the whole panel, or None for a full redraw.

        Only at set times, only a forecast replacing a forecast of the same day, place,
        layout, language and check times (so never the first draw of a new day, which clears
        colour drift), only in the same theme, only on a panel whose last frame we hold, and
        never more than MAX_PARTIALS in a row, and never in the compare layout (two forecasts
        change at different times: a full redraw is simpler and safer)."""
        old, shown = self.shown, self.last_frame
        if (not cfg["refresh_times"] or shown is None or effective_layout(cfg) == "compare"
                or self.partials >= MAX_PARTIALS
                or schedule.panel_rank(old) != 3 or old.get("screen") != "forecast"
                or summary.get("screen") != "forecast" or "days" not in summary
                or old.get("date") != summary.get("date") or old.get("id") != summary.get("id")
                or shown.size != img.size
                or self.last_mode != (cfg["display"]["rotate"], cfg["display"]["saturation"])
                or shown.getpixel((img.width - 1, img.height - 1))
                != img.getpixel((img.width - 1, img.height - 1))):   # the corner is background: the theme
            return None
        return display.changed_regions(shown, img)

    # --- the loop -----------------------------------------------------------
    def clock_ok(self):
        """Has the clock been set from the network? A Pi has no battery clock, so after a
        boot the date can be wrong until NTP answers. Waits at most CLOCK_WAIT."""
        if time.monotonic() - self.started > CLOCK_WAIT:
            return True
        return os.path.exists(SYNC_FILE) or not os.path.isdir(SYNC_DIR)

    def screen_known(self, cfg, now):
        """Does the stored screen show the place, layout, language and check times that are
        configured?"""
        shown = self.shown
        used = [t.strftime("%H:%M") for t in self.used_times(cfg, now)]
        layout = effective_layout(cfg)
        return (schedule.matches_identity(shown, cfgmod.active_location(cfg), layout,
                                          cfg["language"], used,
                                          second_location(cfg) if layout == "compare" else None)
                and shown.get("warn") != "error")

    def panel_frame(self, cfg):
        """The last frame drawn, if the panel shows a forecast; else None (render fresh).
        The setup steps carry the hotspot password and are never kept for the dashboard."""
        if self.last_frame is not None and schedule.panel_rank(self.shown) == 3 \
                and self.shown.get("screen") == "forecast":
            return self.last_frame
        return None

    @staticmethod
    def _attempt(draw, *args):
        """Run one draw; a bad frame must not stop the schedule or kill the service."""
        try:
            return bool(draw(*args))
        except Exception:
            log.exception("refresh failed")
            return False

    def _look_for_forecast(self, cfg, now, hotspot):
        """A panel with no forecast (blank, error or the setup steps) looks for one every few
        minutes, and changes only towards a forecast: it never flips between the error and
        the setup screen as the hotspot comes and goes."""
        if schedule.panel_rank(self.shown) >= 3:
            return False
        if time.monotonic() - self._looked < LOOK_EVERY:
            return False
        self._looked = time.monotonic()
        return self._attempt(self.check, cfg, now, hotspot)

    def _clock_jumped(self):
        """Has the wall clock been set since we last looked? (A Pi has no battery clock: it
        starts with the time it was shut down at, and NTP corrects it a little later.)"""
        offset = time.time() - time.monotonic()
        if self._offset is None:
            self._offset = offset
        elif abs(offset - self._offset) > CLOCK_JUMP:
            self._offset = offset
            self._jump_pending = True
        return self._jump_pending

    def cycle(self, cfg, now, hotspot, forced):
        """One pass of the loop: decide whether to draw, and when to look next.

        `forced` means something woke the loop (a button, the dashboard). A button or
        "refresh now" draws at once; a dashboard save only looks at the screen, and draws
        if the picture would change (in set-times mode: if the place, layout, language or
        the listed times changed)."""
        quiet = in_quiet_hours(cfg, now)
        times = schedule.parse_times(cfg["refresh_times"])
        hard = forced and not self.check_only
        ask = forced and self.check_only
        jumped = self._clock_jumped()
        if times != self._times:           # mode or times edited: start over
            self._times, self._primed = times, False
        drawn = False
        if times:
            if not self.clock_ok() and not hard:
                # The date is not known yet, so no forecast screen and no schedule. The setup
                # steps carry no date, so a unit without a forecast may still show them.
                if hotspot and not quiet and schedule.panel_rank(self.shown) < 2:
                    drawn = self._attempt(self.refresh, cfg, hotspot, True)
                return drawn
            first = not self._primed
            if first:
                # after a start, trust a stored screen that matches the configuration
                due = not self.screen_known(cfg, now)
            elif jumped:
                due = False               # the clock was set: find the next time, don't check
            else:
                due = self.next_check is not None and now.timestamp() >= self.next_check.timestamp()
            self._jump_pending = False
            if hard:   # a press does what was pressed, hotspot or not: one flash
                drawn = self._attempt(self.refresh, cfg, hotspot, False)
            elif not quiet and (due or ask):
                skip = False
                if due and not first and not ask:
                    self.showing_info = False   # the info screen is temporary
                    started, today = time.monotonic(), now.date()
                    if self.wake.wait(self.fetch_delay):   # spread the load on the forecast API;
                        return False                        # a button press cuts the wait short
                    now = now + timedelta(seconds=time.monotonic() - started)
                    # after the wait the check may have slid into quiet hours or past midnight
                    skip = in_quiet_hours(cfg, now) or now.date() != today
                if not skip:
                    drawn = self._attempt(self.check, cfg, now, hotspot)
            elif not quiet and not due and self._look_for_forecast(cfg, now, hotspot):
                drawn = True
            if hard or first or due or ask or jumped:
                self._primed = True
                self.next_check = self.upcoming_check(cfg, now)
        else:
            if self.state_dir and not self._state_cleared:
                schedule.forget_state(self.state_dir)   # left over from set-times mode
                self._state_cleared = True
            due = now.timestamp() >= self.next_due
            if hard:
                drawn = self._attempt(self.refresh, cfg, hotspot, False)
            elif ask or (due and not quiet):
                if due:
                    self.showing_info = False   # the info screen is temporary
                # a dashboard save or a scheduled redraw: skipped if nothing visible changed
                # (a save in quiet hours still shows a new place or layout, as it always has)
                drawn = self._attempt(self.refresh_if_changed, cfg, hotspot)
            elif not quiet and self._look_for_forecast(cfg, now, hotspot):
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
            wait = self.next_check.timestamp() - now.timestamp()    # absolute: DST-safe
            return CHECK_EVERY if wait <= 0 else max(1, min(CHECK_EVERY, wait))
        return max(1, min(CHECK_EVERY, self.next_due - now.timestamp()))

    def _load_for_loop(self):
        """Load the config and apply button presses. A config that will not load keeps the
        last good one (and says so) instead of crash-looping the service."""
        try:
            cfg = self.apply_actions(self.load_config())
        except (cfgmod.ConfigError, ValueError, OSError) as exc:
            if self._last_cfg is None:
                raise
            log.error("config not usable, keeping the last good one: %s", exc)
            return self._last_cfg
        self._last_cfg = cfg
        return cfg

    @staticmethod
    def setup_hotspot(last_hotspot):
        """The hotspot to show the setup screen for, or None for the weather.

        With nobody connected, netwatch drops the hotspot every few minutes so
        NetworkManager can retry the saved networks. Keep the setup screen up
        through that retry until WiFi is actually connected, instead of
        flashing the panel to an offline weather screen and back.
        """
        hotspot = netinfo.hotspot()
        if hotspot is None and last_hotspot and not netinfo.wifi_connected():
            return last_hotspot
        return hotspot

    def run(self):
        while True:
            forced = self.wake.is_set()
            if forced:
                time.sleep(SETTLE)
                self.wake.clear()
            cfg = self._load_for_loop()
            now = datetime.now(ZoneInfo(cfg["timezone"]))
            hotspot = self.setup_hotspot(self._last_hotspot)
            self._last_hotspot = hotspot
            self.cycle(cfg, now, hotspot, forced)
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
