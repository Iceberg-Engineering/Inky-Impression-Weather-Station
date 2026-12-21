#!/usr/bin/env python3
"""Panel flash test: film the panel while each refresh mode runs.

Run this on the Pi with the station venv, with the service stopped, because
both would otherwise fight over the panel:

    curl -fsSL -o /tmp/flash_test.py https://raw.githubusercontent.com/Iceberg-Engineering/Inky-Impression-Weather-Station/feat/flash-test/tools/flash_test.py
    sudo systemctl stop weather-station
    sudo -u weather /opt/weather-station/.venv/bin/python /tmp/flash_test.py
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

RESTART = "Now start the station again: sudo systemctl start weather-station"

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


def pattern(size, phase=0):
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


def shifted(img):
    """Every pure colour moved one place along COLOURS, so every pixel changes."""
    lut = {COLOURS[i]: COLOURS[(i + 1) % 4] for i in range(4)}
    out = Image.new("RGB", img.size)
    out.putdata([lut.get(px, COLOURS[1]) for px in img.getdata()])
    return out


def label(img, box, step, prev, corner=False):
    """Big step number on a plate; centred in `box` (x, y, w, h), or in its
    top-left corner when `corner` is set. The plate colour is one that was not
    under it in `prev` (the frame on the panel now), so the plate changes too."""
    x, y, w, h = box
    d = ImageDraw.Draw(img)
    size = max(min(h // 4 if corner else h - 20, 160), 20)
    f = font(size)
    s = str(step)
    l, t, r, b = d.textbbox((0, 0), s, font=f)
    tw, th = r - l, b - t
    if tw < size // 3:  # tiny bitmap fallback font: draw small, scale up
        tile = Image.new("RGB", (tw + 2, th + 2), COLOURS[1])
        ImageDraw.Draw(tile).text((1 - l, 1 - t), s, font=f, fill=COLOURS[0])
        scale = max(size // max(th, 1), 1)
        tile = tile.resize((tile.width * scale, tile.height * scale), Image.NEAREST)
        tw, th, l, t = tile.width, tile.height, 0, 0
    else:
        tile = None
    pad = 8 if corner else 20
    pw, ph = tw + 2 * pad, th + 2 * pad
    px, py = (x, y) if corner else (x + (w - pw) // 2, y + (h - ph) // 2)
    old = set(prev.crop((px, py, px + pw + 1, py + ph + 1)).getdata())
    plate = next((c for c in COLOURS if c not in old), COLOURS[0])
    ink = COLOURS[1] if plate in (COLOURS[0], COLOURS[2]) else COLOURS[0]
    d.rectangle([px, py, px + pw, py + ph], fill=plate, outline=ink, width=4)
    if tile is not None:
        if ink == COLOURS[1]:
            tile = tile.point(lambda v: 255 - v)
        img.paste(tile, (px + pad, py + pad))
    else:
        d.text((px + pad - l, py + pad - t), s, font=f, fill=ink)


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
        sys.exit("--steps takes numbers from 1 to 5, e.g. --steps 1,4\n" + RESTART)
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
        sys.exit("The inky library is not installed in this Python; use the station venv.\n" + RESTART)
    if version_tuple(ver) < (2, 7, 1):
        print("WARNING: inky %s is older than 2.7.1; partial refresh may be missing "
              "(set_region arrived in 2.7.0), and a refresh in a cold room may time out and "
              "cut the step short (fixed in 2.7.1)." % ver)

    results = []
    code = 0
    try:
        panel = open_panel(args.model)
        cls = type(panel)
        print("panel: %s %dx%d" % (cls.__name__, *panel.resolution))
        has_region = hasattr(panel, "set_region") and hasattr(panel, "reset_region")

        current = pattern((W, H), 0)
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
            if region:
                x, y, w, h = region
                img = current.copy()
                img.paste(shifted(current.crop((x, y, x + w, y + h))), (x, y))
                label(img, region, n, current, corner=True)
            else:
                img = shifted(current)
                label(img, (0, 0, W, H), n, current)

            print("\n=== Step %d: %s ===" % (n, title))
            if not args.yes:
                input("Start filming, then press Enter to run step %d... " % n)
            else:
                time.sleep(2)

            t0 = time.time()
            print("start: %s" % stamp(t0))
            try:
                # the driver reads self.speed on every refresh, so no need to reopen
                panel.speed = getattr(cls, speed_name)
                if region:
                    x, y, w, h = region
                    panel.set_region(x, y, w, h)
                panel.set_image(img)
                panel.show()
            except Exception as exc:
                print("step %d FAILED: %s: %s" % (n, type(exc).__name__, exc))
                results.append((n, title, "FAILED (%s)" % type(exc).__name__))
                code = 1
                continue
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
        code = 130
    except (Exception, SystemExit) as exc:  # e.g. PermissionError, or gpiodevice exiting on busy pins
        print("\nERROR: %s: %s" % (type(exc).__name__, exc))
        code = 1
    finally:
        print("\nSummary")
        for n, title, res in results:
            print("  %d  %-48s %s" % (n, title, res))
        print("\n" + RESTART)
    return code


if __name__ == "__main__":
    sys.exit(main())
