import copy
from datetime import datetime, timedelta

import pytest
from PIL import Image, ImageDraw

from station import app as appmod
from station import config, display
from station.display import InkyDisplay, changed_regions, map_rect
from tests.test_schedule import day_of, forecast, now_at, setup, step  # noqa: F401  (fixtures)

W, H = 800, 480


def frame(*boxes, fill="black"):
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    for b in boxes:
        d.rectangle(b, fill=fill)
    return img


# --- which rectangles ---------------------------------------------------------
def test_identical_frames_need_nothing():
    assert changed_regions(frame(), frame()) == []
    assert changed_regions(frame((10, 100, 50, 150)), frame((10, 100, 50, 150))) == []


def test_one_cell_is_padded_and_snapped_to_four():
    regs = changed_regions(frame(), frame((303, 405, 357, 437)))
    assert len(regs) == 1
    x, y, w, h = regs[0]
    assert x % 4 == 0 and (x + w) % 4 == 0
    assert x <= 303 - display.PAD and x + w >= 358 + display.PAD
    assert y <= 405 - display.PAD and y + h >= 438 + display.PAD
    assert (w, h) == (68, 41) and y == 401


def test_a_changed_colour_counts_even_when_it_is_dark_on_dark():
    old = Image.new("RGB", (W, H), "black")
    new = old.copy()
    ImageDraw.Draw(new).rectangle((100, 200, 130, 230), fill=(0, 0, 255))
    assert changed_regions(old, new)


def test_header_change_is_only_the_changed_text_not_the_whole_strip():
    regs = changed_regions(frame(), frame((600, 50, 780, 62)))
    assert regs == [(596, 46, 192, 21)]
    x, y, w, h = regs[0]
    assert x % 4 == 0 and (x + w) % 4 == 0 and y + h <= display.HEADER_MAX


def test_header_and_one_cell_are_two_rectangles():
    regs = changed_regions(frame(), frame((600, 50, 780, 62), (300, 400, 340, 430)))
    assert len(regs) == 2 and regs[0][1] + regs[0][3] <= display.HEADER_MAX
    assert regs[1][1] >= 380


def test_two_cell_areas_far_apart_side_by_side_are_two_rectangles():
    regs = changed_regions(frame(), frame((20, 400, 60, 430), (700, 400, 740, 430)))
    assert len(regs) == 2


def test_two_cell_areas_stacked_are_two_rectangles():
    regs = changed_regions(frame(), frame((20, 100, 60, 130), (30, 400, 70, 430)))
    assert len(regs) == 2


def test_three_areas_are_too_many():
    new = frame((600, 50, 780, 62), (20, 400, 60, 430), (700, 400, 740, 430))
    assert changed_regions(frame(), new) is None


def test_too_big_an_area_means_a_full_redraw():
    assert changed_regions(frame(), frame((100, 100, 520, 200))) is None     # wider than 400
    assert changed_regions(frame(), frame((100, 100, 200, 360))) is None     # taller than 240
    assert changed_regions(frame(), frame((0, 0, W - 1, H - 1))) is None


def test_the_total_area_is_capped_at_a_quarter_of_the_panel():
    # a wide header change (~770x58) plus a 400x138 cell is over 96000
    new = frame((20, 10, 780, 60), (100, 200, 490, 330))
    assert changed_regions(frame(), new) is None
    assert changed_regions(frame(), frame((100, 200, 300, 300)))      # the cell alone is fine


def test_a_different_size_or_no_old_frame_is_full():
    assert changed_regions(None, frame()) is None
    assert changed_regions(Image.new("RGB", (400, 240)), frame()) is None


# --- the coordinates the driver gets ----------------------------------------------
@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_rectangles_land_on_the_same_pixels_in_the_rotated_frame(rotate):
    rect = (100, 40, 60, 24)                      # a marker in the image
    img = Image.new("RGB", (W, H), "white")
    ImageDraw.Draw(img).rectangle((rect[0], rect[1], rect[0] + rect[2] - 1, rect[1] + rect[3] - 1),
                                  fill="black")
    sent = img.rotate(rotate, expand=True)        # what display.py hands to the driver
    x, y, w, h = map_rect(rect, img.size, rotate)
    assert sent.getbbox() is not None
    black = sent.convert("L").point(lambda v: 255 if v < 128 else 0)
    assert black.getbbox() == (x, y, x + w, y + h)


def test_a_rotation_we_cannot_map_is_refused():
    with pytest.raises(ValueError):
        map_rect((0, 0, 4, 4), (W, H), 45)


# --- the driver ---------------------------------------------------------------------
class FakeInky:
    resolution = (W, H)

    def __init__(self, fail_region=False):
        self.calls, self.fail_region = [], fail_region

    def set_image(self, img, saturation=0.5):
        self.calls.append(("set_image", img.size))

    def show(self):
        self.calls.append(("show",))

    def set_region(self, x, y, w, h):
        if self.fail_region:
            raise ValueError("bad region")
        self.calls.append(("set_region", x, y, w, h))

    def reset_region(self):
        self.calls.append(("reset_region",))


class OldInky(FakeInky):
    """inky < 2.7: no partial refresh."""
    set_region = reset_region = property(lambda self: (_ for _ in ()).throw(AttributeError()))


def inky_display(old=False, **kw):
    d = InkyDisplay.__new__(InkyDisplay)
    d.inky = (OldInky if old else FakeInky)(**kw)
    return d


def test_each_rectangle_is_set_shown_and_the_region_is_reset():
    d = inky_display()
    assert d.show(frame(), regions=[(0, 0, 800, 66), (20, 400, 68, 48)]) == "partial"
    assert d.inky.calls == [("set_image", (W, H)), ("set_region", 0, 0, 800, 66), ("show",),
                            ("set_region", 20, 400, 68, 48), ("show",), ("reset_region",)]


def test_the_region_is_in_the_rotated_frame():
    d = inky_display()
    d.show(frame(), rotate=180, regions=[(20, 400, 68, 48)])
    assert ("set_region", 800 - 20 - 68, 480 - 400 - 48, 68, 48) in d.inky.calls


def test_a_driver_without_regions_does_a_full_refresh():
    d = inky_display(old=True)
    assert d.show(frame(), regions=[(0, 0, 8, 8)]) == "full"
    assert d.inky.calls == [("set_image", (W, H)), ("show",)]


def test_a_failing_partial_falls_back_to_a_full_refresh_and_resets():
    d = inky_display(fail_region=True)
    assert d.show(frame(), regions=[(0, 0, 8, 8)]) == "full"
    assert d.inky.calls == [("set_image", (W, H)), ("reset_region",), ("show",)]


def test_a_resized_frame_is_always_full():
    d = inky_display()
    d.inky.resolution = (400, 240)
    assert d.show(frame(), regions=[(0, 0, 8, 8)]) == "full"


def test_no_regions_is_a_plain_full_refresh():
    d = inky_display()
    assert d.show(frame()) == "full"
    assert ("set_region", 0, 0, 8, 8) not in d.inky.calls


def test_png_display_just_saves_the_full_image(tmp_path):
    p = display.PngDisplay(str(tmp_path / "x.png"))
    assert p.show(frame(), regions=[(0, 0, 8, 8)]) == "full" and (tmp_path / "x.png").exists()


# --- when the station goes partial --------------------------------------------------
class Panel:
    """A display that records how it was asked to draw, and does partials like InkyDisplay."""

    def __init__(self):
        self.frames, self.modes, self.regions = [], [], []

    def show(self, img, rotate=0, saturation=0.5, regions=None):
        self.frames.append(img)
        self.regions.append(regions)
        self.modes.append("partial" if regions else "full")
        return self.modes[-1]


@pytest.fixture
def pst(setup):                                           # noqa: F811
    make, path, tmp, box, calls = setup

    def build():
        st = make()
        st.display = Panel()
        return st
    return build, path, box


def bump(box, offset=2, by=5.0):
    fc = copy.deepcopy(box["fc"])
    day = day_of(fc, offset)
    day.tmax += by
    box["fc"] = fc


def save_asked(st, now):
    st.press("check")
    return step(st, now, forced=True)


def test_a_small_change_on_the_same_day_is_a_partial_refresh(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    assert st.display.modes == ["full"]
    bump(box)
    assert st.check(st.load_config(), now_at(15, 56))
    assert st.display.modes[-1] == "partial" and len(st.display.regions[-1]) == 1
    assert st.partials == 1


def test_an_unchanged_frame_draws_nothing(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    st.shown["days"] = {k: [v[0], v[1] + 5] + v[2:] for k, v in st.shown["days"].items()}  # the rule says "moved" ...
    assert not st.check(st.load_config(), now_at(15, 55))  # ... but the picture is the same
    assert len(st.display.frames) == 1


def test_the_new_day_stays_full(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(22, 5))
    bump(box)
    assert step(st, now_at(4, 0, day=20))
    assert st.display.modes[-1] == "full"


def test_a_button_press_is_always_full(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    bump(box)
    st.press("refresh")
    assert step(st, now_at(15, 52), forced=True)
    assert st.display.modes[-1] == "full"


def test_a_place_layout_or_language_change_is_full(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    cfg = config.load(path)
    cfg["language"] = "en"
    config.save(cfg, path)
    assert save_asked(st, now_at(15, 52))
    assert st.display.modes[-1] == "full"


def test_a_theme_change_is_full(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    bump(box)
    cfg = config.load(path)
    cfg["night_mode"] = "on"
    config.save(cfg, path)
    assert save_asked(st, now_at(15, 52))
    assert st.display.modes[-1] == "full"


def test_after_a_restart_the_first_draw_is_full(pst):
    build, path, box = pst
    first = build()
    step(first, now_at(15, 50))
    bump(box)
    again = build()
    again.shown = None                                     # state lost, last frame unknown
    step(again, now_at(15, 52))
    assert again.display.modes == ["full"]


def test_six_partials_in_a_row_then_a_full_one(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    modes = []
    for i in range(8):
        bump(box, offset=2 + (i % 2), by=5.0 if i % 2 == 0 else -5.0)
        st.check(st.load_config(), now_at(15, 51 + i))
        modes.append(st.display.modes[-1])
    assert modes[:6] == ["partial"] * 6 and modes[6] == "full" and modes[7] == "partial"
    assert st.partials == 1


def test_a_partial_that_the_driver_gave_up_on_counts_as_full(pst):
    build, path, box = pst
    st = build()
    step(st, now_at(15, 50))
    st.partials = 3
    st.display.show = lambda img, rotate=0, saturation=0.5, regions=None: "full"
    bump(box)
    st.check(st.load_config(), now_at(15, 51))
    assert st.partials == 0


def test_a_changed_rotation_or_saturation_means_a_full_redraw(pst):
    build, path, box = pst
    for key, value in (("rotate", 180), ("saturation", 0.8)):
        st = build()
        step(st, now_at(15, 50))
        bump(box)
        cfg = config.load(path)
        cfg["display"][key] = value
        config.save(cfg, path)
        assert st.check(st.load_config(), now_at(15, 56))
        assert st.display.modes[-1] == "full", key
        cfg["display"][key] = config.DEFAULTS["display"][key]
        config.save(cfg, path)


# --- real frames: what the renderer and the rules really do ----------------------------
def real_station(pst, layout):
    build, path, box = pst
    cfg = config.load(path)
    cfg["layout"] = layout
    config.save(cfg, path)
    return build(), box


def later_fetch(box, hours):
    fc = copy.deepcopy(box["fc"])
    fc.fetched = fc.fetched + timedelta(hours=hours)
    box["fc"] = fc


@pytest.mark.parametrize("layout", ["overview", "week"])
def test_one_day_cell_over_a_two_hour_gap_is_a_small_header_box_plus_one_cell(pst, layout):
    st, box = real_station(pst, layout)
    step(st, now_at(12, 5))
    bump(box)
    later_fetch(box, 2)
    assert st.check(st.load_config(), now_at(14, 5))
    regs = st.display.regions[-1]
    assert st.display.modes[-1] == "partial" and len(regs) == 2
    head, cell = regs
    assert head[1] + head[3] <= display.HEADER_MAX and head[2] * head[3] < 8000   # the forecast time only
    assert cell[1] >= display.HEADER_H - display.PAD and cell[2] * cell[3] < 8000


@pytest.mark.parametrize("layout", ["overview", "week"])
def test_a_morning_to_afternoon_or_evening_jump_changes_too_much_for_a_partial(pst, layout):
    st, box = real_station(pst, layout)
    step(st, now_at(14, 5))
    bump(box)
    later_fetch(box, 8)
    assert st.check(st.load_config(), now_at(22, 5))
    assert st.display.modes[-1] == "full"
