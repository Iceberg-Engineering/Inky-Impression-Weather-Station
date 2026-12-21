#!/usr/bin/env python3
"""Panel flash test: film the panel while each refresh mode runs.

Run this on the Pi with the station venv, with the service stopped, because
both would otherwise fight over the panel:

    sudo systemctl stop weather-station
    /opt/weather-station/.venv/bin/python tools/flash_test.py
    sudo systemctl start weather-station

Steps (each is announced with a big number on the panel and a printed line,
then waits for Enter so you can start filming):

  1  full redraw at speed NORMAL
  2  full redraw at speed MEDIUM
  3  full redraw at speed FAST
  4  partial refresh of a small area (200x190 px, about one weather cell), NORMAL
  5  partial refresh of a medium area (400x240 px), NORMAL

Every frame differs from the one before (blocks of black, white, red and
yellow swap places), so the panel really changes and the flash shows on video.
The start time, end time and duration of each step are printed.

Options:
  --steps 1,4          run only these steps
  --model spectra73    open the Spectra 6 7.3" directly (default: auto, which
                       falls back to spectra73 if the ID chip can't be read)
  --yes                do not wait for Enter between steps

Needs only Pillow and inky (2.7.1 or newer for the partial steps).
"""
import argparse
import sys
import time
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

W, H = 800, 480
COLOURS = [(0, 0, 0), (255, 255, 255), (255, 0, 0), (255, 255, 0)]
SMALL = (300, 145, 200, 190)    # x, y, w, h
MEDIUM = (200, 120, 400, 240)

STEPS = {
    1: ("NORMAL full redraw", "NORMAL", None),
    2: ("MEDIUM full redraw", "MEDIUM", None),
    3: ("FAST full redraw", "FAST", None),
    4: ("partial refresh, small area 200x190, NORMAL", "NORMAL", SMALL),
    5: ("partial refresh, medium area 400x240, NORMAL", "NORMAL", MEDIUM),
}


def font(size):
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:
        for name in ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                pass
        return ImageFont.load_default()


def pattern(size, phase):
    """Big blocks of the four colours; the colours rotate with `phase`."""
    w, h = size
    img = Image.new("RGB", size, COLOURS[1])
    d = ImageDraw.Draw(img)
    bw, bh = max(w // 4, 1), max(h // 2, 1)
    for row in range(2):
        for col in range(4):
            c = COLOURS[(col + row * 2 + phase) % 4]
            d.rectangle([col * bw, row * bh, (col + 1) * bw - 1, (row + 1) * bh - 1], fill=c)
    return img


def label(img, box, step, text):
    """Big step number on a white plate in the middle of `box` (x, y, w, h)."""
    x, y, w, h = box
    d = ImageDraw.Draw(img)
    size = max(min(h - 20, 160), 20)
    f = font(size)
    s = str(step)
    l, t, r, b = d.textbbox((0, 0), s, font=f)
    tw, th = r - l, b - t
    pw, ph = tw + 40, th + 30
    px, py = x + (w - pw) // 2, y + (h - ph) // 2
    d.rectangle([px, py, px + pw, py + ph], fill=COLOURS[1], outline=COLOURS[0], width=4)
    d.text((px + 20 - l, py + 15 - t), s, font=f, fill=COLOURS[0])


def open_panel(model):
    if model == "spectra73":
        from inky.inky_e673 import Inky
        return Inky(resolution=(W, H))
    from inky.auto import auto
    try:
        return auto(ask_user=False, verbose=True)
    except RuntimeError as exc:
        # blank or unreadable ID chip: this project is built for the Spectra 6
        print("WARNING: %s; assuming an Inky Impression 7.3\" Spectra 6" % exc)
        from inky.inky_e673 import Inky
        return Inky(resolution=(W, H))


def version_tuple(v):
    out = []
    for part in v.split(".")[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits or 0))
    return tuple(out + [0] * (3 - len(out)))


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def parse_steps(text):
    try:
        steps = [int(s) for s in text.split(",") if s.strip()]
    except ValueError:
        steps = []
    if not steps or any(s not in STEPS for s in steps):
        sys.exit("--steps takes numbers from 1 to 5, e.g. --steps 1,4")
    return steps


def main(argv=None):
    ap = argparse.ArgumentParser(description="Panel flash test; film each step. "
                                 "Stop the service first: sudo systemctl stop weather-station")
    ap.add_argument("--steps", default="1,2,3,4,5", help="comma-separated steps to run (default: all)")
    ap.add_argument("--model", choices=["auto", "spectra73"], default="auto")
    ap.add_argument("--yes", action="store_true", help="do not wait for Enter between steps")
    args = ap.parse_args(argv)
    steps = parse_steps(args.steps)

    try:
        from importlib.metadata import version
        ver = version("inky")
    except Exception:
        ver = None
    print("inky version: %s" % (ver or "not found"))
    if ver is None:
        sys.exit("The inky library is not installed in this Python; use the station venv.")
    if version_tuple(ver) < (2, 7, 1):
        print("WARNING: inky %s is older than 2.7.1; partial refresh may be missing or fail "
              "(2.7.1 fixes a cold-room timeout). Partial steps may be skipped." % ver)

    panel = open_panel(args.model)
    cls = type(panel)
    print("panel: %s %dx%d" % (cls.__name__, *panel.resolution))
    has_region = hasattr(panel, "set_region") and hasattr(panel, "reset_region")

    current = Image.new("RGB", (W, H), COLOURS[1])
    phase = 0
    results = []
    try:
        for n in steps:
            title, speed_name, region = STEPS[n]
            if speed_name and not hasattr(cls, speed_name):
                print("step %d skipped: this inky has no speed %s" % (n, speed_name))
                results.append((n, title, "skipped (no %s)" % speed_name))
                continue
            if region and not has_region:
                print("step %d skipped: this inky has no set_region()" % n)
                results.append((n, title, "skipped (no set_region)"))
                continue
            phase += 1
            if region:
                x, y, w, h = region
                img = current.copy()
                img.paste(pattern((w, h), phase), (x, y))
                label(img, region, n, title)
            else:
                img = pattern((W, H), phase)
                label(img, (0, 0, W, H), n, title)

            print("\n=== Step %d: %s ===" % (n, title))
            if not args.yes:
                input("Start filming, then press Enter to run step %d... " % n)
            else:
                time.sleep(2)

            # the driver reads self.speed on every refresh, so no need to reopen
            panel.speed = getattr(cls, speed_name)

            t0 = time.time()
            print("start: %s" % stamp(t0))
            try:
                if region:
                    x, y, w, h = region
                    panel.set_region(x, y, w, h)
                panel.set_image(img)
                panel.show()
            finally:
                if region:
                    try:
                        panel.reset_region()
                    except Exception:
                        pass
            t1 = time.time()
            current = img
            print("end:   %s   duration: %.1f s" % (stamp(t1), t1 - t0))
            results.append((n, title, "%s -> %s  %.1f s" % (stamp(t0), stamp(t1), t1 - t0)))
    except KeyboardInterrupt:
        print("\ninterrupted")

    print("\nSummary")
    for n, title, res in results:
        print("  %d  %-48s %s" % (n, title, res))
    print("\nNow start the station again: sudo systemctl start weather-station")
    return 0


if __name__ == "__main__":
    sys.exit(main())
