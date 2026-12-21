"""Thin wrapper around Pimoroni's inky library, with a PNG fallback."""
import logging
import os

from PIL import ImageChops

log = logging.getLogger(__name__)


# --- finding what changed, for a partial refresh --------------------------------
# A partial refresh flashes only its rectangle (the whole panel flashes for a full one), but
# it can leave faint ghosts and colour drift, so it is only used for small changes.
HEADER_H = 72         # rows above the header rule (y 70-71)
HEADER_MAX = 80       # the header strip is full width and at most this high
PAD = 4               # extra pixels around a changed area
SNAP = 4              # the driver snaps columns to multiples of 4
GAP = 24              # unchanged pixels that separate two changed areas
MAX_RECTS = 2
MAX_BODY = (400, 240)  # one cell area at most this big
MAX_AREA = 0.25       # all rectangles together, as a share of the panel
CHANGED = 32          # a colour channel must differ by this much to count (inks differ by 255)


def _change_mask(old, new):
    """White where the two frames differ in any colour channel."""
    r, g, b = ImageChops.difference(old.convert("RGB"), new.convert("RGB")).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v >= CHANGED else 0)


def _runs(mask, axis):
    """Spans (start, end) along `axis` ("x" or "y") that hold changes, merged when the
    unchanged stretch between them is shorter than GAP."""
    w, h = mask.size
    n = w if axis == "x" else h
    spans, start, last = [], None, None
    for i in range(0, n, 4):
        box = (i, 0, min(i + 4, n), h) if axis == "x" else (0, i, w, min(i + 4, n))
        if mask.crop(box).getbbox() is None:
            continue
        if start is not None and i - last >= GAP:
            spans.append((start, last + 4))
            start = None
        if start is None:
            start = i
        last = i
    if start is not None:
        spans.append((start, min(last + 4, n)))
    return spans


def _snap(x0, x1, width):
    x0 = max(0, x0 - PAD) // SNAP * SNAP
    x1 = min(width, -(-(x1 + PAD) // SNAP) * SNAP)
    return x0, x1


def _body_rects(mask, size, axis):
    """The changed area below the header as rectangles, or None if they are too big."""
    w, h = size
    body = mask.crop((0, HEADER_H, w, h))
    if body.getbbox() is None:
        return []
    out = []
    for a, b in _runs(body, axis):
        part = body.crop((a, 0, b, body.size[1])) if axis == "x" else body.crop((0, a, w, b))
        x0, y0, x1, y1 = part.getbbox()
        if axis == "x":
            x0, x1 = x0 + a, x1 + a
        else:
            y0, y1 = y0 + a, y1 + a
        x0, x1 = _snap(x0, x1, w)
        y0, y1 = max(0, y0 + HEADER_H - PAD), min(h, y1 + HEADER_H + PAD)
        if x1 - x0 > MAX_BODY[0] or y1 - y0 > MAX_BODY[1]:
            return None
        out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def changed_regions(old, new):
    """Rectangles (x, y, w, h) that need redrawing to turn frame `old` into `new`, in the
    frames' own pixels; [] if they are identical; None if a full redraw is the better choice.

    At most two rectangles: one around the changed header pixels (within the top 80 px) and/or
    one or two cell areas of at most 400x240 px, all together at most a quarter of the panel."""
    if old is None or new is None or old.size != new.size:
        return None
    w, h = new.size
    mask = _change_mask(old, new)
    if mask.getbbox() is None:
        return []
    rects = []
    head = mask.crop((0, 0, w, HEADER_H)).getbbox()
    if head:
        x0, x1 = _snap(head[0], head[2], w)    # only the changed text, not the whole strip
        y0, y1 = max(0, head[1] - PAD), min(HEADER_MAX, head[3] + PAD)
        rects.append((x0, y0, x1 - x0, y1 - y0))
    body = None
    for axis in ("x", "y"):                 # side by side, else stacked
        body = _body_rects(mask, new.size, axis)
        if body is not None and len(rects) + len(body) <= MAX_RECTS:
            break
        body = None
    if body is None:
        return None
    rects += body
    if sum(rw * rh for _, _, rw, rh in rects) > MAX_AREA * w * h:
        return None
    return rects


def map_rect(rect, size, rotate):
    """Move a rectangle from the image to the frame the driver gets, which is the image
    rotated counter-clockwise by `rotate` degrees (PIL's rotate with expand). The driver's
    set_region takes coordinates in that frame and applies its own flips and rotation itself.
    (The frame is resized for 90/270, so those currently always go full; see InkyDisplay.)"""
    x, y, w, h = rect
    iw, ih = size
    if rotate == 0:
        return x, y, w, h
    if rotate == 180:
        return iw - x - w, ih - y - h, w, h
    if rotate == 90:
        return y, iw - x - w, h, w
    if rotate == 270:
        return ih - y - h, x, h, w
    raise ValueError("rotation %r" % rotate)


class PngDisplay:
    """Writes the frame to a file; used off the Pi and for previews."""

    def __init__(self, path):
        self.path = path

    def show(self, img, rotate=0, saturation=0.5, regions=None):
        img.rotate(rotate, expand=True).save(self.path)
        log.info("wrote %s", self.path)
        return "full"


def _inky(model):
    # imported lazily: only present on the Pi
    if model == "spectra73":
        from inky.inky_e673 import Inky
        return Inky(resolution=(800, 480))
    if model == "impressions73":
        from inky.inky_ac073tc1a import Inky
        return Inky(resolution=(800, 480))
    from inky.auto import auto
    try:
        return auto(ask_user=False, verbose=True)
    except RuntimeError as exc:
        # some boards come with a blank or unreadable ID chip; this project is
        # built for the 2025 Impression 7.3" (Spectra 6), so try that
        log.warning("%s; assuming an Inky Impression 7.3\" Spectra 6", exc)
        return _inky("spectra73")


class InkyDisplay:
    def __init__(self, model="auto"):
        self.inky = _inky(model)
        log.info("using %s %dx%d", type(self.inky).__name__, *self.inky.resolution)

    def show(self, img, rotate=0, saturation=0.5, regions=None):
        """Send the frame. With `regions` (image coordinates) only those rectangles are
        refreshed; a driver without set_region, or any error, falls back to a full refresh.
        Returns "partial" or "full"."""
        frame = img.rotate(rotate, expand=True)
        resized = frame.size != tuple(self.inky.resolution)
        if resized:
            frame = frame.resize(self.inky.resolution)
        try:
            self.inky.set_image(frame, saturation=saturation)
        except TypeError:  # drivers without a saturation argument
            self.inky.set_image(frame)
        if regions and not resized:
            if self._show_partial(img.size, rotate, regions):
                return "partial"
        elif regions:
            log.info("full refresh: the frame is resized")
        self.inky.show()
        log.info("full refresh")
        return "full"

    def _show_partial(self, size, rotate, regions):
        if not hasattr(self.inky, "set_region"):
            log.info("full refresh: this driver has no partial refresh")
            return False
        try:
            mapped = [map_rect(r, size, rotate) for r in regions]
            for x, y, w, h in mapped:
                self.inky.set_region(x, y, w, h)
                self.inky.show()
            log.info("partial refresh: %s", mapped)
            return True
        except Exception as exc:   # the panel is then redrawn in full
            log.warning("partial refresh failed (%s), doing a full one", exc)
            return False
        finally:
            if hasattr(self.inky, "reset_region"):
                self.inky.reset_region()


def open_display(preview_path=None, model="auto"):
    if preview_path:
        return PngDisplay(preview_path)
    try:
        return InkyDisplay(model)
    except Exception as exc:  # no panel, no library, or not a Pi
        # systemd's RuntimeDirectory is writable; the install folder belongs to root
        path = os.path.join(os.environ.get("RUNTIME_DIRECTORY", "."), "preview.png")
        log.warning("no Inky display (%s); writing %s instead", exc, path)
        return PngDisplay(path)
