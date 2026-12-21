#!/usr/bin/env python3
"""Parametric enclosure for the Inky Impression 7.3" + Raspberry Pi Zero 2 W.

Printed parts:
  bezel  front frame; the panel drops in from the back, glass against the bezel
  back   rear shell: presses the board into the bezel, has flexure buttons
         over the board's rear buttons, keyholes and vents; an opening in the
         back plate lets the Pi Zero (35 mm above the board) through
  pocket_cap  box on the back plate over that opening; has the straight
         micro-USB plug opening; M3 screws from behind into two inserts
  stand  desk stand that hooks into the lower keyholes, 15° lean

Hardware: 6× M3 heat-set inserts (M3 × 5.7, 4.0 mm hole): 4 in the bezel and 2 in the
back plate for the cap; 4× M3×25 socket-head screws from the back (bezel) and
2× M3×8 (cap).

Assembly of the Pi side: plug the USB cable into the Pi first, hold the cable out, fit the
back over the Pi (the plate's slot lets the plug and its cable through), screw the back to the
bezel, then slide the cap on from behind over the plug (its notch is open to the rim) and
fasten it with the two M3×8 screws.

Coordinates: X across, Y up, Z from the front face (0) towards the back.
Everything that depends on the board is in BOARD below; measure your board
with calipers and adjust before printing (see enclosure/README.md).

    pip install cadquery
    python3 enclosure/enclosure.py          # checks fit, writes enclosure/out/*.step and *.3mf
"""
import math
import os
from dataclasses import dataclass, field

import cadquery as cq

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")


@dataclass
class Board:
    # Pimoroni spec sheet: board 174.2 × 123.2 mm, active area 160 × 96 mm.
    pcb_w: float = 174.2
    pcb_h: float = 123.3      # measured 123.29
    pcb_t: float = 1.62       # measured
    # 7.3" panel module (glass) outline and thickness incl. adhesive. Measured 2026-11-02:
    # 168.4 x 105.8 (width = 174.2 - 2.7 left gap - 3.1 right gap), front of glass 3.04 above
    # the back of the board.
    glass_w: float = 168.4
    glass_h: float = 105.8
    glass_t: float = 1.42
    # offset of the glass centre from the board centre (+x right, +y up, seen from the front).
    # Measured: glass 2.7 from the left edge and 12.6 from the bottom edge.
    glass_dx: float = 2.7 + 168.4 / 2 - 174.2 / 2
    glass_dy: float = 12.6 + 105.8 / 2 - 123.3 / 2
    # active (image) area and its offset from the board centre.
    # Measured: 160 x 97, 6.75 from the left edge and 16.1 from the bottom edge.
    active_w: float = 160.0
    active_h: float = 97.0
    active_dx: float = 6.75 + 160.0 / 2 - 174.2 / 2
    active_dy: float = 16.1 + 97.0 / 2 - 123.3 / 2
    # M2 corner holes: distance of hole centre from each board edge.
    hole_inset: float = 2.5     # measured; holes are 2.0 mm
    hole_d: float = 2.0
    # rear push buttons A-D, centre positions from the board centre seen from the BACK
    # (+x right when looking at the back), and switch height above the PCB.
    # Measured: centres 3.5 in from the side edge, D 28.65 above the bottom edge, 24.4 apart.
    # On the right seen from the back (the left edge seen from the front) - to confirm.
    buttons: tuple = tuple((174.2 / 2 - 3.5, 28.65 + 24.4 * k - 123.3 / 2) for k in (3, 2, 1, 0))  # A..D
    button_h: float = 5.4      # measured, board surface to button top
    # Pi Zero 2 W on its header, mounted flat side out, ports pointing down. Everything here
    # was measured on the owner's unit 2026-12-21 (after rework on the header), seen from the
    # BACK, from the edges of the Inky board (PCBA), with the USB cable plugged in. The SD end
    # is on the RIGHT seen from the back. The Pi Zero 2 W drawing (RP-008358: 65 × 30 mm,
    # ports at 12.4, 41.4 and 54 mm from the mini-HDMI end) is only a cross-check. Read
    # strictly, flat side out puts the SD end on the left seen from the back and the data
    # port at 49.6 mm; the owner's observation (SD on the right) would give 46.6 mm. The
    # owner's observation and direct measurement win: SD on the right, plug at 47.5. The
    # opening and the check's envelope dummy are still widened to cover both readings
    # (pi_plug_alt_x).
    pi_h: float = 35.0          # board surface to the top of the pin header (highest point)
    pi_left: float = 23.0       # envelope left edge, from the board's left edge
    pi_right: float = 91.0      # envelope right edge (the 65 mm board ends ~3 mm before it,
                                # at 88; the extra is the SD card sticking out on the right)
    pi_top: float = 20.0        # Pi top edge, from the board's top edge
    pi_bottom: float = 50.0     # Pi bottom edge (the ports), from the board's top edge; 20-50 is
                                # the 30 mm board, the 50-62 mm beyond it is only the USB cable
    # the plug in the middle port: body edges from the board's left edge, outer face above the
    # back of the PCB, and its thickness. Heights are about +-1.5 mm, positions +-1 mm.
    pi_plug_x0: float = 43.0
    pi_plug_x1: float = 52.0
    pi_plug_top: float = 30.0
    pi_plug_t: float = 5.0
    pi_plug_ztol: float = 1.5
    pi_plug_xtol: float = 1.0
    pi_plug_alt_x: tuple = (46.6, 49.6)   # centres the drawing could mean (see above)


@dataclass
class Params:
    board: Board = field(default_factory=Board)
    fit: float = 0.4            # clearance per side around board and glass
    face_t: float = 2.0         # bezel thickness in front of the glass
    side_wall: float = 9.0      # left/right walls; carry the screw bosses
    end_wall: float = 3.0       # top/bottom walls
    corner_r: float = 4.0
    bezel_depth: float = 10.0   # bezel ends here; back shell starts
    back_depth: float = 22.0    # shell depth behind the bezel; the Pi's pocket goes further
    back_t: float = 2.4         # back plate thickness
    insert_d: float = 4.0       # heat-set insert hole
    insert_depth: float = 6.5
    screw_d: float = 3.4
    head_d: float = 6.2
    head_depth: float = 3.2
    lean_deg: float = 15.0      # stand lean
    # flexure button tab
    tab_w: float = 14.0
    tab_h: float = 10.0
    tab_slot: float = 1.0
    tab_t: float = 1.2
    plunger_d: float = 4.5
    plunger_gap: float = 0.6    # free travel before the plunger touches the switch
    # Pi pocket on the back plate (the Pi is 35 mm above the board, deeper than the shell).
    pocket_clear: float = 1.5   # clearance around the Pi, all sides and behind it
    pocket_wall: float = 3.0    # cap wall; the inner lip_t of it continues into the plate opening
    pocket_roof: float = 2.4    # cap ceiling
    lip_t: float = 1.2          # lip that keys the cap into the plate opening
    lip_fit: float = 0.3        # clearance per side between lip and opening
    ear_reach: float = 9.0      # screw ears beside the cap (left and right), 45° gusset below
    ear_w: float = 14.0
    ear_t: float = 2.4
    boss_d: float = 8.0         # insert boss on the inside of the back plate
    boss_len: float = 7.0
    # straight micro-USB plug opening in the cap's bottom wall, open to the cap's rim (so it
    # needs no bridge). Sized for a plug up to plug_w x plug_h plus play and the measuring
    # uncertainty; the same envelope is the plug dummy in the collision check.
    plug_w: float = 11.0
    plug_h: float = 7.0
    plug_play: float = 1.0
    # rigid plug body from the port mouth, plugged in, incl. the taper: measured 21 mm on the
    # owner's unit, + 2 mm margin (the cable bends away after it)
    plug_len: float = 21.0 + 2.0
    plug_gap: float = 0.6       # the stand keeps this far from the plug envelope
    # wall keyhole outline (see back())
    key_r: float = 4.1          # round entry hole
    key_slot_w: float = 4.2
    key_slot_h: float = 9.0     # slot above the entry hole's centre line, 4.5 mm of it above
    key_skip_margin: float = 0.5
    # lower keyholes (the stand's pegs), centre of the entry hole, y from the plate centre.
    # 25 mm below the centre keeps >= min_web of plate between them and the plug slot.
    stand_key_y: float = -25.0
    min_web: float = 4.0

    # derived ---------------------------------------------------------------
    @property
    def pocket_w(self):
        return self.board.pcb_w + 2 * self.fit

    @property
    def pocket_h(self):
        return self.board.pcb_h + 2 * self.fit

    @property
    def outer_w(self):
        return self.pocket_w + 2 * self.side_wall

    @property
    def outer_h(self):
        return self.pocket_h + 2 * self.end_wall

    @property
    def pcb_front_z(self):
        return self.face_t + self.board.glass_t

    @property
    def pcb_back_z(self):
        return self.pcb_front_z + self.board.pcb_t

    @property
    def total_depth(self):
        return self.bezel_depth + self.back_depth

    # Pi pocket, in model coordinates (+x right seen from the back, y up) -------------
    @property
    def pi_x(self):
        b = self.board
        return (-b.pcb_w / 2 + b.pi_left, -b.pcb_w / 2 + b.pi_right)

    @property
    def pi_y(self):
        b = self.board
        return (b.pcb_h / 2 - b.pi_bottom, b.pcb_h / 2 - b.pi_top)

    @property
    def pocket_in(self):
        """Inner x0, x1, y0, y1 of the pocket."""
        c = self.pocket_clear
        return (self.pi_x[0] - c, self.pi_x[1] + c, self.pi_y[0] - c, self.pi_y[1] + c)

    @property
    def pocket_out(self):
        x0, x1, y0, y1 = self.pocket_in
        w = self.pocket_wall
        return (x0 - w, x1 + w, y0 - w, y1 + w)

    @property
    def pocket_in_z(self):
        """Inner ceiling of the pocket: the Pi's highest point plus clearance."""
        return self.pcb_back_z + self.board.pi_h + self.pocket_clear

    @property
    def pocket_top_z(self):
        return self.pocket_in_z + self.pocket_roof

    @property
    def opening(self):
        """The back plate's opening for the Pi and the cap's lip: x0, x1, y0, y1."""
        x0, x1, y0, y1 = self.pocket_in
        m = self.lip_t + self.lip_fit
        return (x0 - m, x1 + m, y0 - m, y1 + m)

    def ear_screws(self):
        """Screw positions of the cap's two ears (left, right)."""
        ox0, ox1, oy0, oy1 = self.pocket_out
        y = (oy0 + oy1) / 2
        return [(ox0 - self.ear_reach / 2, y), (ox1 + self.ear_reach / 2, y)]

    @property
    def usb_x(self):
        """Centre of the plug in the middle (micro-USB data) port, measured on the owner's unit."""
        b = self.board
        return -b.pcb_w / 2 + (b.pi_plug_x0 + b.pi_plug_x1) / 2

    @property
    def plug_nom_w(self):
        return self.board.pi_plug_x1 - self.board.pi_plug_x0

    @property
    def plug_centres(self):
        """Range of plug centres to cover, mm from the board's left edge: the measurement
        +-pi_plug_xtol and the drawing's two readings."""
        b = self.board
        c = (b.pi_plug_x0 + b.pi_plug_x1) / 2
        return (min(c - b.pi_plug_xtol, *b.pi_plug_alt_x), max(c + b.pi_plug_xtol, *b.pi_plug_alt_x))

    @property
    def env_x(self):
        """Model x of the plug envelope (largest plug at the extreme centres)."""
        lo, hi = self.plug_centres
        return (-self.board.pcb_w / 2 + lo - self.plug_w / 2, -self.board.pcb_w / 2 + hi + self.plug_w / 2)

    @property
    def usb_x0(self):
        return self.env_x[0] - self.plug_play

    @property
    def usb_x1(self):
        return self.env_x[1] + self.plug_play

    @property
    def usb_w(self):
        """Opening width: the envelope plus play both sides."""
        return self.usb_x1 - self.usb_x0

    @property
    def usb_cx(self):
        return (self.usb_x0 + self.usb_x1) / 2

    @property
    def usb_h(self):
        return self.plug_h + 2 * self.plug_play + 2 * self.board.pi_plug_ztol

    @property
    def usb_z(self):
        """Model z of the plug's centre (outer face pi_plug_top above the back of the PCB)."""
        b = self.board
        return self.pcb_back_z + b.pi_plug_top - b.pi_plug_t / 2

    @property
    def plug_y_end(self):
        """Lower end of the plug body, from the port mouth."""
        return self.pi_y[0] - self.plug_len

    @property
    def wall_key_y(self):
        """Centre height of the upper (wall) keyholes' entry holes."""
        return self.outer_h / 2 - 32

    def screw_points(self):
        x = self.pocket_w / 2 + self.side_wall / 2
        y = self.pocket_h / 2 - 12
        return [(sx * x, sy * y) for sx in (-1, 1) for sy in (-1, 1)]

    def hole_points(self):
        b = self.board
        x = b.pcb_w / 2 - b.hole_inset
        y = b.pcb_h / 2 - b.hole_inset
        return [(sx * x, sy * y) for sx in (-1, 1) for sy in (-1, 1)]


def rounded_box(w, h, d, r, z0=0.0):
    return (cq.Workplane("XY").workplane(offset=z0)
            .rect(w, h).extrude(d).edges("|Z").fillet(r))


def bezel(p: Params):
    b = p.board
    body = rounded_box(p.outer_w, p.outer_h, p.bezel_depth, p.corner_r)
    # board pocket from the back
    body = body.cut(cq.Workplane("XY").workplane(offset=p.pcb_front_z)
                    .rect(p.pocket_w, p.pocket_h).extrude(p.bezel_depth))
    # glass recess
    body = body.cut(cq.Workplane("XY").workplane(offset=p.face_t)
                    .center(_front_x(b.glass_dx), b.glass_dy)
                    .rect(b.glass_w + 2 * p.fit, b.glass_h + 2 * p.fit).extrude(b.glass_t + 0.01))
    # window over the active area, chamfered 45° outwards so the bezel never shades the image
    m = 0.6
    win = (cq.Workplane("XY").center(_front_x(b.active_dx), b.active_dy)
           .rect(b.active_w + 2 * m + 2 * p.face_t, b.active_h + 2 * m + 2 * p.face_t)
           .workplane(offset=p.face_t).rect(b.active_w + 2 * m, b.active_h + 2 * m)
           .loft())
    body = body.cut(win)
    # heat-set insert holes, from the back face forwards
    body = body.cut(cq.Workplane("XY").workplane(offset=p.bezel_depth - p.insert_depth)
                    .pushPoints(p.screw_points()).circle(p.insert_d / 2).extrude(p.insert_depth))
    # small chamfer on the front edge
    body = body.faces("<Z").edges().chamfer(0.6)
    return body


def _front_x(x):
    """Front-view x -> model x. The model looks out of the screen along -Z, so its +X
    points right when the station is seen from the BACK and left seen from the front."""
    return -x


def back(p: Params):
    b = p.board
    z0, z1 = p.bezel_depth, p.total_depth
    plate_in = z1 - p.back_t
    shell = rounded_box(p.outer_w, p.outer_h, p.back_depth, p.corner_r, z0)
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z0)
                      .rect(p.pocket_w, p.pocket_h).extrude(p.back_depth - p.back_t))
    # hollow the thick side walls between the screw bosses to save plastic
    span = 2 * (p.pocket_h / 2 - 12 - 6)
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z0)
                      .pushPoints([(sx * (p.pocket_w / 2 + 2.5), 0) for sx in (-1, 1)])
                      .rect(5.0, span).extrude(p.back_depth - p.back_t))

    # posts press the board's corners into the bezel and locate in its M2 holes
    post_len = plate_in - p.pcb_back_z
    post_r = min(3.0, b.hole_inset + p.fit - 0.2)  # must not reach into the bezel's wall
    posts = (cq.Workplane("XY").workplane(offset=p.pcb_back_z)
             .pushPoints(p.hole_points()).circle(post_r).extrude(post_len))
    pins = (cq.Workplane("XY").workplane(offset=p.pcb_back_z - 1.2)
            .pushPoints(p.hole_points()).circle(b.hole_d / 2 - 0.15).extrude(1.2))
    shell = shell.union(posts).union(pins)

    # screws: clearance through the side walls, counterbored from the back
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z0)
                      .pushPoints(p.screw_points()).circle(p.screw_d / 2).extrude(p.back_depth))
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z1 - p.head_depth)
                      .pushPoints(p.screw_points()).circle(p.head_d / 2).extrude(p.head_depth))

    # flexure buttons: a U-slot frees a tab hinged on its side towards the middle
    # (so neighbouring tabs can sit close together); the tab is thinned from the
    # inside and carries a plunger, at its free end, down to the switch
    pts = list(b.buttons)  # given seen from the back, like the model
    for (x, y) in pts:
        bx = x  # the plunger stays over the switch
        # buttons near the board edge: slide the tab inwards so its slot stays inside
        # the pocket, leaving the plunger towards the tab's free end
        x = x - math.copysign(max(0.0, abs(x) + p.tab_w / 2 + p.tab_slot - (p.pocket_w / 2 - 0.5)), x)
        u = (cq.Workplane("XY").workplane(offset=plate_in - 0.01)
             .center(x, y).rect(p.tab_w + 2 * p.tab_slot, p.tab_h + 2 * p.tab_slot)
             .rect(p.tab_w, p.tab_h).extrude(p.back_t + 0.02))
        inward = -math.copysign(1, x)
        hinge = (cq.Workplane("XY").workplane(offset=plate_in - 0.02)
                 .center(x + inward * (p.tab_w / 2 + p.tab_slot / 2), y)
                 .rect(p.tab_slot + 0.02, p.tab_h).extrude(p.back_t + 0.04))
        shell = shell.cut(u.cut(hinge))
        thin = (cq.Workplane("XY").workplane(offset=plate_in - 0.01).center(x, y)
                .rect(p.tab_w, p.tab_h).extrude(p.back_t - p.tab_t + 0.01))
        shell = shell.cut(thin)
        tip_z = p.pcb_back_z + b.button_h + p.plunger_gap
        plunger = (cq.Workplane("XY").workplane(offset=tip_z).center(bx, y)
                   .circle(p.plunger_d / 2).extrude(z1 - p.tab_t - tip_z + 0.01))
        shell = shell.union(plunger)

    # opening for the Pi and the cap's lip, and two insert bosses for the cap's screws
    ox0, ox1, oy0, oy1 = p.pocket_out
    ax0, ax1, ay0, ay1 = p.opening
    for (bx, by) in p.ear_screws():
        shell = shell.union(cq.Workplane("XY").workplane(offset=plate_in - p.boss_len)
                            .center(bx, by).circle(p.boss_d / 2).extrude(p.boss_len + 0.01))
    shell = shell.cut(cq.Workplane("XY").workplane(offset=plate_in - 0.5)
                      .center((ax0 + ax1) / 2, (ay0 + ay1) / 2)
                      .rect(ax1 - ax0, ay1 - ay0).extrude(p.back_t + 1.0))
    # the plug's outer face is only ~3 mm above the plate's face, so its lower half passes
    # through the plate's level: a slot continues the opening downwards, as long as the plug
    # body and as wide as the cap's plug opening, so the cap goes on and off over the plug
    sy0, sy1 = p.plug_y_end - 0.5, ay0 + 0.5
    shell = shell.cut(cq.Workplane("XY").workplane(offset=plate_in - 0.5)
                      .center(p.usb_cx, (sy0 + sy1) / 2).rect(p.usb_w, sy1 - sy0)
                      .extrude(p.back_t + 1.0))
    # heat-set M3 inserts go in from the outside, before the cap is screwed on
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z1 - p.insert_depth)
                      .pushPoints(p.ear_screws()).circle(p.insert_d / 2).extrude(p.insert_depth + 0.01))

    # keyholes: upper pair for the wall, lower pair for the stand. The slot runs
    # upwards from the entry hole, so the station drops down onto screw or peg. A keyhole
    # that would land under the Pi's cap is left out (the upper left one).
    for (kx, ky, span) in ((0, p.wall_key_y, 100.0), (0, p.stand_key_y, 60.0)):
        for sx in (-1, 1):
            cx = kx + sx * span / 2
            m = p.key_skip_margin
            under_cap = (ox0 - p.ear_reach - p.key_r < cx < ox1 + p.ear_reach + p.key_r
                         and oy0 - m < ky + p.key_slot_h and ky - p.key_r < oy1 + m)
            if under_cap:
                continue
            key = (cq.Workplane("XY").workplane(offset=plate_in - 0.01)
                   .center(cx, ky).circle(p.key_r).extrude(p.back_t + 0.02)
                   .union(cq.Workplane("XY").workplane(offset=plate_in - 0.01)
                          .center(cx, ky + p.key_slot_h / 2).rect(p.key_slot_w, p.key_slot_h)
                          .extrude(p.back_t + 0.02)))
            shell = shell.cut(key)

    # vents in the top and bottom walls, long axis along Z so they print without bridges
    for side in (1, -1):
        y = side * (p.pocket_h / 2 + p.end_wall / 2)
        for i in range(-4, 5):
            x = i * 9.0
            shell = shell.cut(cq.Workplane("XY").workplane(offset=z0 + 6)
                              .center(x, y).rect(2.2, p.end_wall + 0.2).extrude(p.back_depth - 10))
    # labels beside the buttons (towards the middle), debossed into the outside
    # face; text on an XY plane reads correctly when seen from +Z, i.e. from behind
    for label, (x, y) in zip("ABCD", pts):
        x = x - math.copysign(max(0.0, abs(x) + p.tab_w / 2 + p.tab_slot - (p.pocket_w / 2 - 0.5)), x)
        lx = x - math.copysign(p.tab_w / 2 + p.tab_slot + 4, x)
        shell = shell.cut(cq.Workplane("XY").workplane(offset=z1 - 0.4).center(lx, y)
                          .text(label, 6, 0.41, kind="bold", halign="center", valign="center"))
    return shell


def pocket_cap(p: Params):
    """The Pi's cap: a box on the back plate's outside face, over the opening. A lip keys
    into the opening (0.3 mm clearance per side), two ears take M3 × 8 screws from behind
    into inserts in the back plate. The bottom wall has the straight micro-USB plug
    opening, a notch open to the cap's rim (the lip is cut there too), so it needs no
    bridge. Printed ceiling down, no supports: the walls and the lip are vertical, each
    ear is a flange on a 45° gusset. The gusset is bored out from below to a flat ring
    for the screw head; that 7 mm bore has a 0.3 mm sacrificial skin as its roof (bridged,
    then pierced by the 3.4 mm drill or the screw), so the 3.4 mm hole above it needs no
    bridge of its own."""
    z1 = p.total_depth
    ox0, ox1, oy0, oy1 = p.pocket_out
    ix0, ix1, iy0, iy1 = p.pocket_in
    ymid = (oy0 + oy1) / 2
    body = (cq.Workplane("XY").workplane(offset=z1).center((ox0 + ox1) / 2, ymid)
            .rect(ox1 - ox0, oy1 - oy0).extrude(p.pocket_top_z - z1)
            .faces(">Z").edges().chamfer(0.8))
    lip_z = z1 - p.back_t + 0.2
    lx0, lx1, ly0, ly1 = ix0 - p.lip_t, ix1 + p.lip_t, iy0 - p.lip_t, iy1 + p.lip_t
    lip = (cq.Workplane("XY").workplane(offset=lip_z).center((lx0 + lx1) / 2, (ly0 + ly1) / 2)
           .rect(lx1 - lx0, ly1 - ly0).extrude(z1 - lip_z + 0.01))
    body = body.union(lip)
    # ears: flange on the plate, 45° gusset up the wall, spot-face for the screw head
    r, t = p.ear_reach, p.ear_t
    for sx, wx in ((-1, ox0), (1, ox1)):
        wedge = (cq.Workplane("XZ").workplane(offset=-(ymid + p.ear_w / 2))
                 .polyline([(wx, z1), (wx + sx * r, z1), (wx + sx * r, z1 + t), (wx, z1 + t + r)])
                 .close().extrude(p.ear_w))
        body = body.union(wedge)
    for (bx, by) in p.ear_screws():
        skin = 0.3
        body = body.cut(cq.Workplane("XY").workplane(offset=z1 - 0.1).center(bx, by)
                        .circle(1.7).extrude(t - skin + 0.1))
        body = body.cut(cq.Workplane("XY").workplane(offset=z1 + t).center(bx, by)
                        .circle(3.5).extrude(r + 1))
    # cavity (through the lip)
    body = body.cut(cq.Workplane("XY").workplane(offset=lip_z - 0.1).center((ix0 + ix1) / 2, (iy0 + iy1) / 2)
                    .rect(ix1 - ix0, iy1 - iy0).extrude(p.pocket_in_z - lip_z + 0.1))
    # straight micro-USB plug opening in the bottom wall (and lip), centred on the plug, from
    # below the lip up to plug_h + play + tolerance above the plug's lower edge
    z_lo = lip_z - 1.0
    z_hi = p.usb_z + p.usb_h / 2
    usb = (cq.Workplane("XY").workplane(offset=z_lo).center(p.usb_cx, (oy0 + iy0) / 2)
           .rect(p.usb_w, iy0 - oy0 + 0.02).extrude(z_hi - z_lo))
    return body.cut(usb)


def stand(p: Params):
    """Desk stand: a base plate with a ledge the station sits on, a lip in front
    of its bottom edge and a back plate whose two pegs hook into the lower
    keyholes. Modelled in a side profile (x towards the back, y up), extruded
    across the width; the base reaches well in front of the station so it
    can't tip forward when the buttons on the back are pressed."""
    th = math.radians(p.lean_deg)
    u = (math.sin(th), math.cos(th))     # up along the station's back face
    n = (math.cos(th), -math.sin(th))    # out of the back face
    D = p.total_depth
    base_t, width, plate_t = 5.0, 70.0, 4.0
    # the back plate stops 2 mm short of the cap's bottom wall (u = distance up the back from
    # the bottom edge); the plug's channel is cut in build()
    L = p.outer_h / 2 + p.pocket_out[2] - 2.0
    c = (0.0, base_t)                                     # station's back-bottom corner
    front = (c[0] - D * n[0], c[1] - D * n[1])           # front-bottom corner
    # the lip guides the pegs: resting on it is a 5.7 mm lift, 0.3 mm below the entry holes'
    # centre. The pegs clear the holes for lifts of about 5.1 to 6.7 mm printed (4.9 to 6.9
    # nominal), so a higher lip eats into the ~1 mm left for a hand lifting a little more
    lip_h, lip_t = 5.7, 3.0
    lip_out = (front[0] - lip_t * n[0], front[1] - lip_t * n[1])
    top_in = (c[0] + L * u[0], c[1] + L * u[1])
    top_out = (top_in[0] + plate_t * n[0], top_in[1] + plate_t * n[1])
    foot = 62.0

    def prism(points, z0, w):
        return cq.Workplane("XY").workplane(offset=z0).polyline(points).close().extrude(w)

    half = width / 2
    base = prism([(front[0] - 15, 0), (foot, 0), (foot, base_t), (front[0] - 15, base_t)], -half, width)
    ledge = prism([c, front, (front[0], base_t)], -half, width)
    lip = prism([front, lip_out, (lip_out[0] + lip_h * u[0], lip_out[1] + lip_h * u[1]),
                 (front[0] + lip_h * u[0], front[1] + lip_h * u[1])], -half, width)
    lip_foot = prism([(lip_out[0], base_t), lip_out, front, (front[0], base_t)], -half, width)
    plate = prism([c, top_in, top_out, (c[0] + plate_t * n[0], c[1])], -half, width)
    part = base.union(ledge).union(lip).union(lip_foot).union(plate)
    for z in (-half, -3.0, half - 6):
        part = part.union(prism([(c[0] + plate_t * n[0], base_t), top_out, (foot, base_t)], z, 6))
    # pegs: slot 6 mm up from the keyhole's entry hole
    peg_s = p.outer_h / 2 + p.stand_key_y + 6.0
    for zx in (-30.0, 30.0):
        o = cq.Vector(c[0] + peg_s * u[0], c[1] + peg_s * u[1], zx)
        plane = cq.Plane(origin=o, xDir=(0, 0, 1), normal=(-n[0], -n[1], 0))
        neck = cq.Workplane(plane).circle(1.85).extrude(p.back_t + 0.4)
        head = (cq.Workplane(plane).workplane(offset=p.back_t + 0.4).circle(3.2).extrude(2.0)
                .faces(cq.selectors.DirectionMinMaxSelector(cq.Vector(-n[0], -n[1], 0), True))
                .chamfer(0.6))
        part = part.union(neck).union(head)
    return part


def cable_hook(p: Params):
    """Clip-in hook for winding spare cable (print one: only the upper right keyhole, seen from
    the back, is free; the upper left one is under the Pi's cap).

    Modelled in the station's back-plate frame for one keyhole at x = 0: the clip's
    plate lies on the back (z = 0 there, +z outwards) with its peg locked at the top
    of the keyhole slot. Fitting: push the peg into the round entry hole and slide the
    clip up 6 mm; a bump on a springy tongue then drops into the entry hole so it
    can't slide back down. To remove, lift the tongue's lower end and slide down.
    The hook is a side profile extruded across, so printed on its side it needs no
    supports."""
    t, w = 3.0, 20.0                     # plate thickness and width
    y_lo, y_hi = -32.0, 12.0             # plate extent around the peg (peg at y = 0)
    plate = cq.Workplane("XY").center(0, (y_lo + y_hi) / 2).rect(w, y_hi - y_lo).extrude(t)
    plate = plate.edges("|Z").fillet(3.0)
    # springy tongue below the peg, free at its upper end, bump over the entry hole
    tw, slot, top = 8.0, 1.0, -2.0
    u = (cq.Workplane("XY").center(0, (y_lo + 5 + top + slot) / 2)
         .rect(tw + 2 * slot, top + slot - (y_lo + 5)).extrude(t)
         .cut(cq.Workplane("XY").center(0, (y_lo + 5 + top) / 2 - 0.01)
              .rect(tw, top - (y_lo + 5) + 0.02).extrude(t)))
    hinge = cq.Workplane("XY").center(0, y_lo + 5 + 0.5).rect(tw, 1.02).extrude(t)
    plate = plate.cut(u.cut(hinge))
    bump = (cq.Workplane("XY").workplane(offset=0.0).center(0, -6.0).circle(3.0).extrude(-1.2)
            .faces("<Z").chamfer(0.8))
    # peg: neck through the back plate, head behind it. Like the stand's pegs but with head r 3.7
    # (the stand's are 3.2): only 0.4 mm play in the 4.1 mm entry hole. Left as it is because the
    # hook from the 2026-11-04 print has not been reported as a problem; if it won't go in, use 3.2
    neck = cq.Workplane("XY").circle(1.85).extrude(-(p.back_t + 0.4))
    head = (cq.Workplane("XY").workplane(offset=-(p.back_t + 0.4)).circle(3.7).extrude(-2.0)
            .faces("<Z").chamfer(0.6))
    # J-hook above the peg: an arm straight out, then a lip turned up
    arm_y0, arm_y1, reach, lip_t, lip_h = 4.0, 10.0, 16.0, 3.0, 9.0
    prof = (cq.Workplane("YZ")
            .polyline([(arm_y0, t), (arm_y0, t + reach), (arm_y1 + lip_h, t + reach),
                       (arm_y1 + lip_h, t + reach - lip_t), (arm_y1, t + reach - lip_t),
                       (arm_y1, t)]).close().extrude(w / 2, both=True))
    return plate.union(bump).union(neck).union(head).union(prof)


def usb_plug(p: Params, envelope=False):
    """Dummy micro-USB plug body, from the Pi's port mouth through the cap's wall and straight
    down (check only). Nominal: the owner's measured plug (9 × 5 mm at the measured place).
    Envelope: the largest plug the opening is meant for (plug_w × plug_h) at the extreme
    centres (the measurement +-pi_plug_xtol and the drawing's readings) and +-pi_plug_ztol in z."""
    b = p.board
    w = p.env_x[1] - p.env_x[0] if envelope else p.plug_nom_w
    cx = (p.env_x[0] + p.env_x[1]) / 2 if envelope else p.usb_x
    h = p.plug_h + 2 * b.pi_plug_ztol if envelope else b.pi_plug_t
    y0 = p.pi_y[0]
    return (cq.Workplane("XY").workplane(offset=p.usb_z - h / 2)
            .center(cx, (y0 + p.plug_y_end) / 2)
            .rect(w, y0 - p.plug_y_end).extrude(h)).val()


def stand_channel(p: Params):
    """What the stand must leave free: the plug envelope plus plug_gap, from the back plate's
    face outwards (the stand's pegs are inside, so they are untouched)."""
    w = p.env_x[1] - p.env_x[0] + 2 * p.plug_gap
    y1, y0 = p.pocket_out[2], p.plug_y_end - p.plug_gap
    z1 = p.total_depth
    box = (cq.Workplane("XY").workplane(offset=z1).center(sum(p.env_x) / 2, (y0 + y1) / 2)
           .rect(w, y1 - y0).extrude(30.0)).val()
    return to_stand(box, p)


def hooks_on_station(p: Params):
    """The hook in the station's frame, locked in the upper right keyhole (seen from the back).
    The upper left keyhole lies under the Pi's cap, so only one hook fits."""
    z1 = p.total_depth
    return [cable_hook(p).val().translate((50.0, p.wall_key_y + 6.0, z1))]


def dummy_board(p: Params):
    """Board, glass, rear buttons and a Pi Zero, for clearance checks only."""
    b = p.board
    pcb = (cq.Workplane("XY").workplane(offset=p.pcb_front_z).rect(b.pcb_w, b.pcb_h)
           .extrude(b.pcb_t)
           .cut(cq.Workplane("XY").workplane(offset=p.pcb_front_z).pushPoints(p.hole_points())
                .circle(1.1).extrude(b.pcb_t)))
    glass = (cq.Workplane("XY").workplane(offset=p.face_t).center(_front_x(b.glass_dx), b.glass_dy)
             .rect(b.glass_w, b.glass_h).extrude(b.glass_t))
    keys = (cq.Workplane("XY").workplane(offset=p.pcb_back_z).pushPoints(list(b.buttons))
            .rect(6, 6).extrude(b.button_h))
    # Pi Zero 2 W on its header, its highest point pi_h above the board. Modelled as a slab
    # over the whole measured outline (incl. the SD card), a conservative envelope.
    px0, px1 = p.pi_x
    py0, py1 = p.pi_y
    pi = (cq.Workplane("XY").workplane(offset=p.pcb_back_z + b.pi_h - 4.4)
          .center((px0 + px1) / 2, (py0 + py1) / 2).rect(px1 - px0, py1 - py0).extrude(4.4))
    return pcb.union(glass).union(keys).union(pi)


def build(p=None):
    p = p or Params()
    return {"bezel": bezel(p), "back": back(p), "pocket_cap": pocket_cap(p),
            "stand": stand(p).cut(stand_channel(p)), "cable_hook": cable_hook(p)}, p


def export(parts, p):
    os.makedirs(OUT, exist_ok=True)
    for name, wp in parts.items():
        shape = wp.val()
        # print orientation: bezel face down as modelled; back flipped onto its back plate, cap onto its ceiling
        if name == "back":  # outer face on the bed
            shape = shape.rotate((0, 0, 0), (1, 0, 0), 180).translate((0, 0, p.total_depth))
        if name == "pocket_cap":  # ceiling on the bed, open side up
            shape = shape.rotate((0, 0, 0), (1, 0, 0), 180)
            shape = shape.translate((0, 0, -shape.BoundingBox().zmin))
        if name == "stand":  # base on the bed (the model has Y up and the width along Z)
            shape = shape.rotate((0, 0, 0), (1, 0, 0), 90)
            shape = shape.translate((0, 0, -shape.BoundingBox().zmin))
        if name == "cable_hook":  # on its side, so the hook profile is the layer shape
            shape = shape.rotate((0, 0, 0), (0, 1, 0), 90)
            shape = shape.translate((0, 0, -shape.BoundingBox().zmin))
        wp = cq.Workplane().add(shape)
        cq.exporters.export(wp, os.path.join(OUT, "%s.step" % name))
        cq.exporters.export(wp, os.path.join(OUT, "%s.3mf" % name), tolerance=0.05, angularTolerance=0.1)
        bb = shape.BoundingBox()
        print("%-6s %6.1f × %6.1f × %5.1f mm  %6.1f cm³" % (name, bb.xlen, bb.ylen, bb.zlen,
                                                           shape.Volume() / 1000))


def to_stand(sh, p):
    """A shape in the station's frame -> the stand's frame: back-bottom corner to the origin,
    Y up the face, Z (depth) along the back-face normal, X across becomes the extrude axis
    (the stand's z is the station's -x)."""
    D, H = p.total_depth, p.outer_h
    sh = sh.translate((0, H / 2, -D))
    sh = sh.rotate((0, 0, 0), (0, 1, 0), 90)  # (X, Y, Z) -> (Z, Y, -X)
    return sh.rotate((0, 0, 0), (0, 0, 1), -p.lean_deg).translate((0, 5.0, 0))


def station_on_stand(parts, p, extra=()):
    """Bezel, back and cap (and any `extra` shapes) placed on the stand, in its coordinates."""
    return [to_stand(sh, p) for sh in
            [parts["bezel"].val(), parts["back"].val(), parts["pocket_cap"].val()] + list(extra)]


def _gap(ax0, ax1, ay0, ay1, bx0, bx1, by0, by1):
    """Distance between two axis-aligned rectangles (0 if they touch or overlap)."""
    return math.hypot(max(0.0, bx0 - ax1, ax0 - bx1), max(0.0, by0 - ay1, ay0 - by1))


def check(parts, p):
    """Fail loudly if printed parts collide with each other or with the board,
    or if neighbouring button tabs leave too little plate between them."""
    board = dummy_board(p).val()
    pairs = [("bezel", "back"), ("bezel", "board"), ("back", "board"), ("cap", "back"),
             ("cap", "bezel"), ("cap", "board")]
    solids = {"bezel": parts["bezel"].val(), "back": parts["back"].val(),
              "cap": parts["pocket_cap"].val(), "board": board}
    bad = []
    for a, b in pairs:
        v = solids[a].intersect(solids[b]).Volume()
        print("overlap %-5s / %-5s %8.3f mm³" % (a, b, v))
        if v > 0.01:
            bad.append((a, b, v))
    hooks = hooks_on_station(p)
    plugs = {"plug": usb_plug(p), "plug+": usb_plug(p, envelope=True)}
    for pn, plug in plugs.items():
        for name in ("back", "cap", "bezel", "board"):
            v = plug.intersect(solids[name]).Volume()
            print("overlap %-5s / %-5s %8.3f mm³" % (pn, name, v))
            if v > 0.01:
                bad.append((pn, name, v))
    for i, h in enumerate(hooks):
        for name in ("back", "board", "cap"):
            v = h.intersect(solids[name]).Volume()
            print("overlap hook%d / %-5s %8.3f mm³" % (i + 1, name, v))
            if v > 0.01:
                bad.append(("hook%d" % (i + 1), name, v))
    st = parts["stand"].val()
    on_stand = station_on_stand(parts, p, extra=hooks + list(plugs.values()))
    for pn, sh in zip(plugs, on_stand[-len(plugs):]):
        v = st.intersect(sh).Volume()
        print("overlap stand / %-5s %8.3f mm³" % (pn, v))
        if v > 0.01:
            bad.append(("stand", pn, v))
    for i, h in enumerate(on_stand[3:3 + len(hooks)]):
        v = st.intersect(h).Volume()
        print("overlap stand / hook%d %8.3f mm³" % (i + 1, v))
        if v > 0.01:
            bad.append(("stand", "hook%d" % (i + 1), v))
    for sh, name in zip(station_on_stand(parts, p), ("bezel", "back", "cap")):
        v = st.intersect(sh).Volume()
        print("overlap stand / %-5s %8.3f mm³" % (name, v))
        if v > 0.01:
            bad.append(("stand", name, v))
    ys = sorted(y for _, y in p.board.buttons)
    web = min(b - a for a, b in zip(ys, ys[1:])) - p.tab_h - 2 * p.tab_slot
    print("plate between button tabs: %.1f mm" % web)
    bx = max(abs(x) for x, _ in p.board.buttons)
    shift = max(0.0, bx + p.tab_w / 2 + p.tab_slot - (p.pocket_w / 2 - 0.5))
    print("plunger from tab centre: %.1f mm (tab half-width %.1f)" % (shift, p.tab_w / 2))
    if shift > p.tab_w / 2 - p.plunger_d / 2:
        bad.append(("plunger", "off its tab", shift))
    if web < 2:
        bad.append(("buttons", "too close for tab_h", web))
    head_room = p.pocket_in_z - (p.pcb_back_z + p.board.pi_h)
    print("room behind the Pi: %.1f mm" % head_room)
    b = p.board
    print("cap %.1f × %.1f mm, %.1f mm proud of the back" % (
        p.pocket_out[1] - p.pocket_out[0], p.pocket_out[3] - p.pocket_out[2],
        p.pocket_top_z - p.total_depth))
    lo, hi = p.usb_x0 + b.pcb_w / 2, p.usb_x1 + b.pcb_w / 2
    z_lo_cut = p.total_depth - p.back_t + 0.2 - 1.0
    print("USB opening %.1f × %.1f mm in the cap wall: x %.1f-%.1f from the board's left edge, "
          "notch open to the rim (cut from %.1f) up to %.1f above the PCB back (plug envelope "
          "with play from %.1f); wall's lower outer edge %.1f mm from the board's top" % (
              p.usb_w, p.usb_h, lo, hi, z_lo_cut - p.pcb_back_z,
              p.usb_z + p.usb_h / 2 - p.pcb_back_z, p.usb_z - p.usb_h / 2 - p.pcb_back_z,
              b.pcb_h / 2 - p.pocket_out[2]))
    # plate between the plug slot and every keyhole (the lower, stand ones and the upper right)
    sx0, sx1 = p.usb_x0, p.usb_x1
    sy0, sy1 = p.plug_y_end - 0.5, p.opening[2] + 0.5
    webs = []
    for ky in (p.stand_key_y, p.wall_key_y):
        for kx in (-30.0, 30.0) if ky == p.stand_key_y else (-50.0, 50.0):
            if ky == p.wall_key_y and kx < 0:
                continue
            webs.append(min(_gap(sx0, sx1, sy0, sy1, kx - p.key_slot_w / 2, kx + p.key_slot_w / 2,
                                 ky, ky + p.key_slot_h),
                            _gap(sx0, sx1, sy0, sy1, kx, kx, ky, ky) - p.key_r))
    web_key = min(webs)
    print("plate between the plug slot and the keyholes: %.1f mm" % web_key)
    if web_key < p.min_web:
        bad.append(("slot", "too close to a keyhole", web_key))
    if bad or head_room < 1:
        raise SystemExit("interference: %s" % bad)


if __name__ == "__main__":
    parts, params = build()
    check(parts, params)
    export(parts, params)
