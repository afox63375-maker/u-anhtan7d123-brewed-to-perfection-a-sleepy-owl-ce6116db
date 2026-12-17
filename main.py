#!/usr/bin/env python3
"""Brewed to Perfection: a sleepy owl barista's first latte art.

Procedurally renders one 1024x1024 PNG using only the Python standard
library.  The scene is drawn at twice the final resolution with simple
scanline shape fills, then box-downsampled, which gives smooth
anti-aliased edges without any imaging library.  Output goes to
$MAKEFUN_OUTPUT_DIR/entry.png when that variable is set, otherwise to
/output/entry.png.  The render is fully deterministic.
"""

import math
import os
import struct
import zlib

SIZE = 1024          # final image is SIZE x SIZE
SS = 2               # supersampling factor while drawing
W = SIZE * SS        # drawing canvas width/height


def rgb(hex_color):
    """'#rrggbb' -> (r, g, b) tuple of ints."""
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    """Blend colour a toward colour b by t in [0, 1]."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    """A tiny RGB raster canvas with scanline shape primitives.

    All public coordinates are in final-image (1024) space; they are
    scaled by SS internally.
    """

    def __init__(self):
        self.rows = [bytearray(W * 3) for _ in range(W)]

    # -- low level -----------------------------------------------------
    def _span(self, y, x0, x1, color):
        """Fill horizontal span [x0, x1) on canvas row y."""
        if y < 0 or y >= W:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        row = self.rows[y]
        row[x0 * 3:x1 * 3] = bytes(color) * (x1 - x0)

    def _blend_span(self, y, x0, x1, color, alpha):
        """Alpha-blend a span (alpha in [0, 1]) over existing pixels."""
        if y < 0 or y >= W:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        row = self.rows[y]
        inv = 1.0 - alpha
        cr, cg, cb = color
        for x in range(x0, x1):
            i = x * 3
            row[i] = int(row[i] * inv + cr * alpha)
            row[i + 1] = int(row[i + 1] * inv + cg * alpha)
            row[i + 2] = int(row[i + 2] * inv + cb * alpha)

    # -- basic shapes --------------------------------------------------
    def fill_all(self, color):
        pat = bytes(color) * W
        for y in range(W):
            self.rows[y][:] = pat

    def vgradient(self, y0, y1, top, bottom):
        """Vertical gradient band from y0 to y1 (image coords)."""
        ya, yb = int(y0 * SS), int(y1 * SS)
        span = max(1, yb - ya)
        for y in range(ya, yb):
            t = (y - ya) / span
            self._span(y, 0, W, mix(top, bottom, t))

    def rect(self, x, y, w, h, color):
        x0, x1 = int(x * SS), int((x + w) * SS)
        for yy in range(int(y * SS), int((y + h) * SS)):
            self._span(yy, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color, alpha=None):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry) + 1
        for y in range(y0, y1):
            dy = (y + 0.5 - cy) / ry
            if abs(dy) >= 1.0:
                continue
            half = rx * math.sqrt(1.0 - dy * dy)
            if alpha is None:
                self._span(y, int(cx - half), int(cx + half), color)
            else:
                self._blend_span(y, int(cx - half), int(cx + half),
                                 color, alpha)

    def circle(self, cx, cy, r, color, alpha=None):
        self.ellipse(cx, cy, r, r, color, alpha)

    def polygon(self, points, color):
        """Scanline even-odd polygon fill; points in image coords."""
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys)) + 1
        n = len(pts)
        for y in range(y0, y1):
            yc = y + 0.5
            nodes = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= yc < y_b) or (y_b <= yc < y_a):
                    t = (yc - y_a) / (y_b - y_a)
                    nodes.append(x_a + t * (x_b - x_a))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(y, int(nodes[i]), int(nodes[i + 1]), color)

    def rounded_rect(self, x, y, w, h, r, color):
        self.rect(x + r, y, w - 2 * r, h, color)
        self.rect(x, y + r, w, h - 2 * r, color)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, color)

    # -- strokes -------------------------------------------------------
    def thick_line(self, points, width, color, alpha=None):
        """Stroke a polyline with round caps/joins (stamped discs)."""
        r = width / 2.0
        step = max(1.5, r * 0.55)
        for i in range(len(points) - 1):
            x_a, y_a = points[i]
            x_b, y_b = points[i + 1]
            dist = math.hypot(x_b - x_a, y_b - y_a)
            steps = max(1, int(dist / step))
            for s in range(steps + 1):
                t = s / steps
                self.circle(x_a + (x_b - x_a) * t,
                            y_a + (y_b - y_a) * t, r, color, alpha)

    @staticmethod
    def bezier(p0, p1, p2, p3=None, samples=48):
        """Sample a quadratic (p3 None) or cubic Bezier curve."""
        pts = []
        for i in range(samples + 1):
            t = i / samples
            u = 1.0 - t
            if p3 is None:
                x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
                y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
            else:
                x = (u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                     + 3 * u * t * t * p2[0] + t ** 3 * p3[0])
                y = (u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                     + 3 * u * t * t * p2[1] + t ** 3 * p3[1])
            pts.append((x, y))
        return pts

    def arc_points(self, cx, cy, rx, ry, a0, a1, samples=48):
        return [(cx + rx * math.cos(a0 + (a1 - a0) * i / samples),
                 cy + ry * math.sin(a0 + (a1 - a0) * i / samples))
                for i in range(samples + 1)]

    # -- output --------------------------------------------------------
    def downsample(self):
        """Box-downsample SSxSS blocks; returns list of RGB byte rows."""
        out = []
        for oy in range(SIZE):
            top = self.rows[oy * SS]
            bot = self.rows[oy * SS + 1]
            row = bytearray(SIZE * 3)
            j = 0
            for ox in range(SIZE):
                i = ox * SS * 3
                row[j] = (top[i] + top[i + 3] + bot[i] + bot[i + 3]) >> 2
                row[j + 1] = (top[i + 1] + top[i + 4]
                              + bot[i + 1] + bot[i + 4]) >> 2
                row[j + 2] = (top[i + 2] + top[i + 5]
                              + bot[i + 2] + bot[i + 5]) >> 2
                j += 3
            out.append(bytes(row))
        return out


def write_png(path, rows):
    """Encode RGB rows as a PNG file (stdlib zlib/struct only)."""
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2,
                                        0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


# ----------------------------------------------------------------------
# Scene helpers
# ----------------------------------------------------------------------

def heart_points(cx, cy, scale, squash=1.0, tilt=0.0,
                 left_boost=1.0, right_boost=1.0, samples=90):
    """Parametric heart outline.  left/right_boost scale each lobe
    independently, which is how the latte-art heart ends up hilariously
    lopsided; squash flattens it onto the coffee surface and tilt
    rotates it (radians)."""
    pts = []
    cos_t, sin_t = math.cos(tilt), math.sin(tilt)
    for i in range(samples):
        t = 2.0 * math.pi * i / samples
        x = 16.0 * math.sin(t) ** 3
        y = (13.0 * math.cos(t) - 5.0 * math.cos(2 * t)
             - 2.0 * math.cos(3 * t) - math.cos(4 * t))
        if x < 0:
            x *= left_boost
            y = y * (0.75 + 0.25 * left_boost) if y > 0 else y
        else:
            x *= right_boost
            y = y * (0.75 + 0.25 * right_boost) if y > 0 else y
        x *= scale
        y *= -scale * squash          # flip: parametric y points up
        pts.append((cx + x * cos_t - y * sin_t,
                    cy + x * sin_t + y * cos_t))
    return pts


def rotated(points, cx, cy, angle):
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    return [(cx + (x - cx) * cos_a - (y - cy) * sin_a,
             cy + (x - cx) * sin_a + (y - cy) * cos_a)
            for x, y in points]


def dashed(c, points, width, color, dash=13.0, gap=9.0):
    """Stroke a polyline as dashes (apron stitching)."""
    carry = 0.0
    drawing = True
    for i in range(len(points) - 1):
        x_a, y_a = points[i]
        x_b, y_b = points[i + 1]
        dist = math.hypot(x_b - x_a, y_b - y_a)
        pos = 0.0
        while pos < dist:
            seg = dash if drawing else gap
            take = min(seg - carry, dist - pos)
            if drawing and take > 0:
                t0, t1 = pos / dist, (pos + take) / dist
                c.thick_line([(x_a + (x_b - x_a) * t0,
                               y_a + (y_b - y_a) * t0),
                              (x_a + (x_b - x_a) * t1,
                               y_a + (y_b - y_a) * t1)], width, color)
            pos += take
            carry += take
            if carry >= seg - 1e-9:
                carry = 0.0
                drawing = not drawing


def bean(c, cx, cy, angle, color):
    """A little coffee bean: ellipse plus its centre crease."""
    pts = [(cx + 17 * math.cos(a), cy + 11 * math.sin(a))
           for a in [2 * math.pi * i / 28 for i in range(28)]]
    c.polygon(rotated(pts, cx, cy, angle), color)
    crease = [(cx - 13 + 26 * i / 12,
               cy + 4.5 * math.sin(math.pi * i / 12)) for i in range(13)]
    c.thick_line(rotated(crease, cx, cy, angle), 3.5,
                 mix(color, rgb("#2e1a0e"), 0.55))


# ----------------------------------------------------------------------
# Background: dawn window, menu board, shelf, lights, counter
# ----------------------------------------------------------------------

def draw_background(c):
    c.vgradient(0, 1024, rgb("#f9e8c9"), rgb("#eebd8d"))

    # --- arched dawn window, left ---
    frame = rgb("#8a5a3b")
    arch = ([(62, 512), (62, 205)]
            + c.arc_points(198, 205, 136, 136, math.pi, 2 * math.pi)
            + [(334, 512)])
    c.polygon(arch, frame)
    inner = ([(80, 496), (80, 205)]
             + c.arc_points(198, 205, 118, 118, math.pi, 2 * math.pi)
             + [(316, 496)])
    c.polygon(inner, rgb("#ffc98f"))
    # sky bands inside the arch (widths follow the arch curve)
    for y_top, col in ((150, "#ffd9a3"), (230, "#ffcf97"),
                       (310, "#ffc184")):
        half = 118 if y_top >= 205 else math.sqrt(
            max(0.0, 118 ** 2 - (205 - y_top) ** 2))
        c.rect(198 - half, y_top, 2 * half, 82, rgb(col))
    c.circle(258, 300, 44, rgb("#fff0ae"))          # rising sun
    c.circle(258, 300, 58, rgb("#ffe9a8"), alpha=0.45)
    # rolling hills clipped to the window box
    for cy, ry, col in ((520, 120, "#d98a63"), (545, 105, "#b96a4b")):
        pts = []
        for x in range(80, 317, 8):
            t = (x - 198) / 150.0
            y = cy - ry * math.sqrt(max(0.0, 1 - t * t))
            pts.append((x, min(y, 496)))
        c.polygon(pts + [(316, 496), (80, 496)], rgb(col))
    # tiny distant rooftops on the hill
    for hx, hy, hw in ((118, 438, 34), (168, 452, 26), (238, 446, 30)):
        c.rect(hx, hy, hw, 24, rgb("#8a4f38"))
        c.polygon([(hx - 4, hy), (hx + hw / 2, hy - 15),
                   (hx + hw + 4, hy)], rgb("#6e3d2b"))
        c.rect(hx + hw / 2 - 4, hy + 8, 8, 9, rgb("#ffe9a8"))
    # window panes + sill
    c.rect(192, 92, 12, 404, frame)
    c.rect(80, 330, 236, 12, frame)
    c.rounded_rect(48, 500, 300, 26, 10, rgb("#9c6642"))
    c.rounded_rect(48, 500, 300, 10, 5, rgb("#b57e52"))
    # scalloped curtain valance
    for i in range(6):
        c.circle(92 + i * 43, 118 - 14 * math.sin(i * 1.1), 27,
                 rgb("#c65b39"))
    c.rect(62, 78, 272, 34, rgb("#c65b39"))
    for i in range(6):
        c.circle(92 + i * 43, 112, 8, rgb("#e8a37c"))

    # --- chalk menu board, top centre (doodles only, no words) ---
    c.rounded_rect(428, 58, 252, 158, 14, rgb("#7c4a2d"))
    c.rounded_rect(442, 72, 224, 130, 10, rgb("#3f5a4c"))
    chalk = rgb("#e9f2e4")
    # chalk cup doodle
    c.thick_line([(486, 112), (486, 146), (496, 156), (530, 156),
                  (540, 146), (540, 112)], 5, chalk)
    c.thick_line(c.arc_points(552, 130, 15, 17, -1.2, 1.2), 5, chalk)
    c.thick_line(c.bezier((500, 100), (492, 88), (508, 80), (500, 70)),
                 4, chalk)
    c.thick_line(c.bezier((524, 100), (516, 88), (532, 80), (524, 70)),
                 4, chalk)
    # chalk squiggle "menu lines" and a croissant doodle
    for i, w in enumerate((86, 64, 96, 52)):
        y = 96 + i * 26
        squig = [(584 + 6 * math.sin(j * 1.7), y + j * 0) for j in range(2)]
        pts = [(584 + w * j / 16, y + 3 * math.sin(j * 1.9))
               for j in range(17)]
        c.thick_line(pts, 4.5, chalk)
        del squig
    c.thick_line(c.arc_points(512, 182, 30, 13, math.pi, 2 * math.pi),
                 5, chalk)
    c.thick_line([(482, 182), (542, 182)], 5, chalk)

    # --- shelves with jars and cups, right ---
    for shelf_y in (196, 322):
        c.rounded_rect(700, shelf_y, 292, 16, 6, rgb("#9c6642"))
        c.rounded_rect(700, shelf_y, 292, 6, 3, rgb("#b57e52"))
        c.polygon([(724, shelf_y + 16), (744, shelf_y + 16),
                   (724, shelf_y + 44)], rgb("#7c4a2d"))
        c.polygon([(948, shelf_y + 16), (968, shelf_y + 16),
                   (968, shelf_y + 44)], rgb("#7c4a2d"))
    jar_cols = ("#d98a63", "#7d9b76", "#e0aa5e", "#b5502f", "#8fb6b2",
                "#c97b5a")
    for i, col in enumerate(jar_cols[:3]):
        x = 722 + i * 88
        c.rounded_rect(x, 128, 58, 68, 12, rgb(col))
        c.rounded_rect(x + 6, 116, 46, 16, 7, rgb("#7c4a2d"))
        c.rounded_rect(x + 10, 140, 14, 40, 7,
                       mix(rgb(col), rgb("#ffffff"), 0.35))
        bean(c, x + 36, 168, 0.5, rgb("#5b3421"))
    for i, col in enumerate(jar_cols[3:]):
        x = 722 + i * 88
        c.rounded_rect(x, 258, 58, 64, 12, rgb(col))
        c.rounded_rect(x + 6, 246, 46, 16, 7, rgb("#7c4a2d"))
        c.rounded_rect(x + 10, 270, 14, 38, 7,
                       mix(rgb(col), rgb("#ffffff"), 0.35))
    # little potted plant on the top shelf end
    c.polygon([(936, 196), (944, 162), (978, 162), (986, 196)],
              rgb("#b5502f"))
    for ang in (-0.9, -0.45, 0.0, 0.45, 0.9):
        tip = (961 + 44 * math.sin(ang), 162 - 52 * math.cos(ang))
        leaf = c.bezier((961, 164), (961 + 20 * math.sin(ang), 140),
                        tip)
        c.thick_line(leaf, 11, rgb("#64805e"))
        c.circle(tip[0], tip[1], 9, rgb("#7d9b76"))

    # --- string lights across the top ---
    bulb_cols = ("#ffd166", "#ff9e7a", "#fff3b0", "#ffb4a2")
    for swag, (x0, x1, sag) in enumerate(((0, 512, 74), (512, 1024, 74))):
        wire = c.bezier((x0, 6), ((x0 + x1) / 2, sag * 2), (x1, 6),
                        samples=64)
        c.thick_line(wire, 3.5, rgb("#6e4a2f"))
        for i in range(1, 8):
            bx, by = wire[i * 8]
            col = rgb(bulb_cols[(i + swag * 3) % len(bulb_cols)])
            c.circle(bx, by + 17, 21, col, alpha=0.30)
            c.rect(bx - 4, by, 8, 10, rgb("#6e4a2f"))
            c.circle(bx, by + 19, 10, col)
            c.circle(bx - 3, by + 15, 3.5, rgb("#ffffff"))

    # --- counter ---
    c.rect(0, 884, 1024, 140, rgb("#7c4a2d"))            # counter front
    for x in range(64, 1024, 128):                       # panel grooves
        c.rect(x, 896, 6, 128, rgb("#653a22"))
    c.rect(0, 884, 1024, 8, rgb("#653a22"))
    c.polygon([(0, 884), (1024, 884), (1024, 850), (0, 850)],
              rgb("#a9713f"))                            # counter top
    c.rect(0, 850, 1024, 9, rgb("#c08a52"))
    for x in range(30, 1024, 150):                       # wood grain
        c.thick_line(c.bezier((x, 872), (x + 40, 866), (x + 90, 874)),
                     3, rgb("#8f5c33"))


# ----------------------------------------------------------------------
# The owl barista
# ----------------------------------------------------------------------

def draw_owl(c):
    body = rgb("#8a5a36")
    body_dark = rgb("#74482a")
    body_light = rgb("#a06a3e")
    cream = rgb("#f6e3c2")
    cx = 405

    # stool the tiny owl stands on (seat + splayed legs + rung)
    c.polygon([(300, 838), (332, 838), (306, 1006), (272, 1006)],
              rgb("#8f5c33"))
    c.polygon([(478, 838), (510, 838), (538, 1006), (504, 1006)],
              rgb("#8f5c33"))
    c.rounded_rect(292, 934, 226, 16, 8, rgb("#74482a"))
    c.ellipse(cx, 1008, 190, 16, rgb("#5f3a20"), alpha=0.35)
    c.ellipse(cx, 836, 196, 30, rgb("#9c6642"))
    c.ellipse(cx, 828, 196, 28, rgb("#b57e52"))

    # tail feathers peeking out behind
    for dx, ang in ((-196, 0.5), (196, -0.5)):
        pts = [(cx + dx * 0.55, 700), (cx + dx, 812),
               (cx + dx * 0.72, 838), (cx + dx * 0.38, 760)]
        c.polygon(rotated(pts, cx + dx * 0.55, 700, ang * 0.25),
                  body_dark)

    # ear tufts: left one ruffled upright, right one drooping sleepily
    c.polygon([(268, 330), (238, 238), (292, 292), (282, 212),
               (330, 284), (344, 226), (362, 306), (330, 348)],
              body_dark)
    c.polygon([(540, 318), (596, 252), (592, 330), (646, 300),
               (606, 372), (560, 380)], body_dark)
    c.polygon([(282, 316), (262, 256), (300, 298), (300, 244),
               (332, 300)], body_light)

    # round fluffy body
    c.ellipse(cx, 548, 238, 278, body)
    c.ellipse(cx - 60, 430, 180, 190, body_light, alpha=0.55)
    # scalloped feather edge along the lower body
    for i in range(9):
        a = math.radians(28 + i * 15.5)
        fx = cx + 222 * math.cos(a)
        fy = 548 + 262 * math.sin(a)
        c.circle(fx, fy, 26, body)
    # belly
    c.ellipse(cx, 648, 158, 188, cream)
    for i in range(14):                       # belly speckles
        a = i * 2.39996                        # golden-angle scatter
        rr = 26 + 9.5 * i
        sx = cx + rr * math.cos(a) * 0.82
        sy = 600 + rr * math.sin(a) * 0.95
        if 300 < sx < 512 and 540 < sy < 700:
            c.ellipse(sx, sy, 9, 6, rgb("#dcbc8d"))

    # face disc
    c.ellipse(cx, 452, 172, 128, cream)
    c.ellipse(cx - 78, 470, 92, 96, cream)
    c.ellipse(cx + 78, 470, 92, 96, cream)
    # forehead ruffle arcs
    for dx in (-46, 0, 46):
        c.thick_line(c.arc_points(cx + dx, 372, 26, 17,
                                  math.radians(200), math.radians(340)),
                     6, rgb("#dcbc8d"))

    # rosy cheeks
    c.ellipse(282, 528, 34, 21, rgb("#f2a18c"), alpha=0.75)
    c.ellipse(532, 522, 34, 21, rgb("#f2a18c"), alpha=0.75)

    # --- left eye: half-shut under a heavy sleepy lid ---
    c.ellipse(330, 452, 54, 48, rgb("#ffffff"))
    c.circle(330, 468, 27, rgb("#4a2c17"))       # iris peeking low
    c.circle(330, 472, 14, rgb("#1d1007"))
    c.circle(320, 458, 6, rgb("#ffffff"))
    c.ellipse(330, 424, 60, 44, rgb("#9c6b42"))  # the heavy lid
    c.ellipse(330, 414, 48, 32, rgb("#a9784c"))
    lid_edge = c.arc_points(330, 452, 56, 40,
                            math.radians(18), math.radians(162))
    c.thick_line(lid_edge, 7, rgb("#5f3a20"))
    for dx, dy in ((-48, 6), (-30, 14), (34, 13), (50, 4)):  # lashes
        x0 = 330 + dx
        y0 = 452 + 34 * math.sqrt(max(0.0, 1 - (dx / 56) ** 2)) + dy - 8
        c.thick_line([(x0, y0), (x0 + dx * 0.28, y0 + 17)], 6,
                     rgb("#3a2412"))
    # sleepy brow sloping down
    c.thick_line(c.bezier((272, 392), (310, 376), (352, 380), (382, 396)),
                 9, body_dark)

    # --- right eye: round, focused on the mug ---
    c.ellipse(484, 446, 56, 60, rgb("#ffffff"))
    c.circle(498, 462, 32, rgb("#4a2c17"))
    c.circle(500, 464, 17, rgb("#1d1007"))
    c.circle(488, 450, 9, rgb("#ffffff"))
    c.circle(512, 478, 4.5, rgb("#ffffff"))
    c.thick_line(c.arc_points(484, 446, 58, 62,
                              math.radians(195), math.radians(345)),
                 8, rgb("#5f3a20"))
    for dx, dy in ((46, -34), (56, -14)):
        c.thick_line([(484 + dx, 446 + dy),
                      (484 + dx + 15, 446 + dy - 9)], 6, rgb("#3a2412"))
    # raised, concentrating brow
    c.thick_line(c.bezier((438, 372), (478, 354), (522, 358), (548, 376)),
                 9, body_dark)

    # tiny beak, slightly open with effort
    c.polygon([(376, 508), (436, 508), (406, 546)], rgb("#e8933a"))
    c.polygon([(388, 528), (424, 528), (406, 552)], rgb("#c96f24"))
    c.ellipse(406, 512, 30, 9, rgb("#f4a950"))

    # --- apron ---
    sage = rgb("#7d9b76")
    sage_dark = rgb("#64805e")
    # shoulder straps running up and out over the shoulders
    c.thick_line([(320, 612), (276, 548)], 21, sage_dark)
    c.thick_line([(490, 612), (534, 548)], 21, sage_dark)
    bib = (c.bezier((306, 598), (288, 700), (282, 770), (292, 822))
           + c.bezier((292, 822), (405, 844), (518, 822), (518, 822))
           + c.bezier((518, 822), (528, 770), (522, 700), (504, 598))
           + c.bezier((504, 598), (405, 626), (306, 626), (306, 598)))
    c.polygon(bib, sage)
    c.ellipse(405, 706, 104, 116, mix(sage, rgb("#ffffff"), 0.10),
              alpha=0.6)
    # waistband across the apron, with a small bow at the left edge
    c.thick_line(c.bezier((292, 692), (405, 706), (518, 692)),
                 14, sage_dark)
    c.polygon([(296, 694), (254, 672), (252, 712)], sage)
    c.polygon([(296, 694), (262, 728), (296, 732)], sage_dark)
    c.circle(296, 694, 12, sage_dark)
    # pocket with a stitched heart
    c.rounded_rect(348, 706, 116, 92, 16, sage_dark)
    c.rounded_rect(356, 714, 100, 76, 12, mix(sage, rgb("#000000"), 0.06))
    c.polygon(heart_points(406, 748, 1.55), rgb("#e2725b"))
    stitch = (c.bezier((322, 612), (306, 700), (300, 762), (308, 806))
              + c.bezier((308, 806), (405, 826), (502, 806), (502, 806))
              + c.bezier((502, 806), (510, 762), (504, 700), (488, 612)))
    dashed(c, stitch, 4.5, rgb("#f6e3c2"))
    dashed(c, [(356, 714), (456, 714), (456, 790), (356, 790),
               (356, 714)], 4, rgb("#f6e3c2"), dash=10, gap=8)

    # left wing hanging down, feather tips
    wing = (c.bezier((218, 560), (150, 640), (158, 760), (226, 812))
            + c.bezier((226, 812), (196, 740), (238, 700), (262, 742))
            + c.bezier((262, 742), (252, 660), (268, 600), (218, 560)))
    c.polygon(wing, body_dark)
    for i in range(3):
        c.thick_line(c.bezier((212 - i * 6, 620 + i * 44),
                              (196 - i * 4, 690 + i * 40),
                              (222 - i * 2, 748 + i * 22)),
                     6, rgb("#5f3a20"))
    # right wing reaching out to support the pitcher
    arm = (c.bezier((556, 612), (626, 596), (678, 606), (706, 640))
           + c.bezier((706, 640), (664, 676), (596, 686), (548, 668))
           + c.bezier((548, 668), (534, 640), (540, 622), (556, 612)))
    c.polygon(arm, body_dark)
    for i in range(3):
        c.thick_line(c.bezier((584, 632 + i * 14), (632, 626 + i * 14),
                              (678, 640 + i * 8)),
                     5.5, rgb("#5f3a20"))

    # orange feet gripping the stool seat
    for fx in (332, 478):
        c.ellipse(fx, 824, 40, 17, rgb("#e8933a"))
        for dx in (-20, 0, 20):
            c.thick_line([(fx + dx, 814), (fx + dx * 1.25, 834)], 5,
                         rgb("#c96f24"))

    # sleep bubbles drifting from the half-shut eye side
    for bx, by, br in ((196, 356, 15), (152, 296, 22), (104, 222, 31)):
        c.circle(bx, by, br, rgb("#dceef7"), alpha=0.55)
        c.circle(bx - br * 0.35, by - br * 0.35, br * 0.28,
                 rgb("#ffffff"), alpha=0.8)
    # tiny crescent moon inside the biggest bubble
    outer = c.arc_points(104, 222, 17, 17,
                         math.radians(55), math.radians(305))
    inner = c.arc_points(114, 222, 14, 14,
                         math.radians(305), math.radians(55))
    c.polygon(outer + inner, rgb("#f4c95d"))


# ----------------------------------------------------------------------
# Pitcher, milk stream, and the big mug with the crooked heart
# ----------------------------------------------------------------------

def draw_pitcher_and_mug(c):
    steel = rgb("#c9d1d6")
    steel_dark = rgb("#93a7b1")
    milk = rgb("#fffaf0")

    # --- steam curl (right of the mug only; a left curl would read as
    # a second milk stream) ---
    steam = rgb("#ffffff")
    c.thick_line(c.bezier((892, 700), (922, 648), (878, 608), (904, 552)),
                 13, steam, alpha=0.50)
    # one small heart-shaped steam curl, top right of the mug
    heart_steam = heart_points(906, 516, 1.15, tilt=0.25)
    c.thick_line(heart_steam + [heart_steam[0]], 7, steam, alpha=0.55)

    # --- mug handle (behind body) ---
    handle = c.arc_points(902, 852, 74, 104,
                          math.radians(-72), math.radians(72), samples=40)
    c.thick_line(handle, 40, rgb("#a94a2c"))
    c.thick_line(handle, 26, rgb("#c65b39"))

    # --- mug body: big foreground ceramic mug ---
    mug = rgb("#c65b39")
    body_pts = (c.bezier((584, 738), (588, 850), (612, 936), (656, 966))
                + c.bezier((656, 966), (760, 986), (864, 966), (864, 966))
                + c.bezier((864, 966), (908, 936), (932, 850), (936, 738))
                + [(584, 738)])
    c.ellipse(760, 982, 210, 26, rgb("#4a2c17"), alpha=0.35)
    c.polygon(body_pts, mug)
    # shading: dark right edge, warm highlight left
    shade = (c.bezier((856, 748), (884, 850), (888, 920), (864, 960))
             + c.bezier((864, 960), (908, 936), (932, 850), (936, 738))
             + [(856, 748)])
    c.polygon(shade, rgb("#a94a2c"))
    glow = (c.bezier((612, 752), (618, 850), (636, 922), (668, 954))
            + c.bezier((668, 954), (640, 920), (626, 850), (626, 752))
            + [(612, 752)])
    c.polygon(glow, rgb("#dd7f57"))
    # cream band + tiny heart motif on the mug front
    band = (c.bezier((596, 884), (700, 902), (820, 902), (924, 884))
            + c.bezier((924, 884), (918, 922), (900, 950), (864, 966))
            + c.bezier((864, 966), (760, 986), (656, 966), (656, 966))
            + c.bezier((656, 966), (620, 950), (602, 922), (596, 884)))
    c.polygon(band, rgb("#f6e3c2"))
    c.polygon(heart_points(760, 928, 1.5, tilt=-0.12), rgb("#c65b39"))

    # rim + coffee surface
    c.ellipse(760, 738, 180, 52, rgb("#f6e3c2"))
    c.ellipse(760, 740, 180, 52, rgb("#e8cfa5"))
    c.ellipse(760, 736, 180, 50, rgb("#fdf3df"))
    c.ellipse(760, 738, 160, 42, rgb("#5b3421"))
    c.ellipse(716, 730, 104, 27, rgb("#6e422a"), alpha=0.8)

    # THE crooked heart, built as a union of same-colour shapes so the
    # silhouette stays unmistakably heart-shaped on the flat coffee:
    # one huge left lobe, one tiny right lobe sitting higher, a deep
    # notch between them, and the tip dragged off to the left.
    foam = rgb("#fdf3df")
    heart_body = (c.bezier((652, 726), (668, 756), (706, 772), (738, 776))
                  + c.bezier((738, 776), (776, 762), (812, 746), (822, 728))
                  + c.bezier((822, 728), (790, 738), (764, 734), (752, 722))
                  + c.bezier((752, 722), (712, 712), (676, 714), (652, 726)))
    c.polygon(heart_body, foam)
    c.ellipse(700, 720, 54, 21, foam)      # the huge lobe
    c.ellipse(790, 724, 30, 16, foam)      # the tiny lobe, too high
    # drip tail sliding off the heart's tip
    drip = c.bezier((738, 776), (726, 786), (742, 788), (760, 784))
    c.thick_line(drip, 9, foam)
    c.circle(768, 782, 6, foam)
    # stray foam dots that escaped
    for dx, dy, r in ((636, 724, 8), (660, 752, 6), (862, 726, 9),
                      (884, 748, 6), (828, 760, 5)):
        c.ellipse(dx, dy, r, r * 0.55, rgb("#fdf3df"))

    # --- milk stream arcing from pitcher spout to the coffee ---
    stream = c.bezier((638, 600), (648, 678), (676, 720), (694, 738),
                      samples=40)
    for i in range(len(stream) - 1):
        wdt = 16 - 7 * i / (len(stream) - 1)
        c.thick_line([stream[i], stream[i + 1]], wdt, milk)
    # splash droplets + ripple where it lands, at the heart's edge
    c.ellipse(694, 740, 22, 7, milk, alpha=0.85)
    for dx, dy, r in ((-24, -14, 5.5), (20, -18, 4.5), (2, -28, 4),
                      (-14, -30, 3.5)):
        c.circle(694 + dx, 738 + dy, r, milk)

    # --- steel milk pitcher, tilted mid-pour ---
    pcx, pcy, tilt = 724, 562, -0.30
    jug = [(pcx - 62, pcy - 62), (pcx + 62, pcy - 62),
           (pcx + 76, pcy + 52), (pcx + 44, pcy + 84),
           (pcx - 44, pcy + 84), (pcx - 76, pcy + 52)]
    c.polygon(rotated(jug, pcx, pcy, tilt), steel)
    jug_shade = [(pcx + 18, pcy - 62), (pcx + 62, pcy - 62),
                 (pcx + 76, pcy + 52), (pcx + 44, pcy + 84),
                 (pcx + 8, pcy + 84)]
    c.polygon(rotated(jug_shade, pcx, pcy, tilt), steel_dark)
    jug_glow = [(pcx - 52, pcy - 56), (pcx - 28, pcy - 56),
                (pcx - 38, pcy + 70), (pcx - 58, pcy + 44)]
    c.polygon(rotated(jug_glow, pcx, pcy, tilt), rgb("#eef3f5"))
    # spout wedge pointing down-left toward the stream
    spout = [(pcx - 66, pcy - 40), (pcx - 104, pcy + 6),
             (pcx - 70, pcy + 30), (pcx - 58, pcy - 6)]
    c.polygon(rotated(spout, pcx, pcy, tilt), steel)
    c.polygon(rotated([(pcx - 104, pcy + 6), (pcx - 70, pcy + 30),
                       (pcx - 76, pcy + 2)], pcx, pcy, tilt), steel_dark)
    # handle loop on the right
    grip = c.arc_points(pcx + 74, pcy + 2, 34, 52,
                        math.radians(-80), math.radians(80), samples=32)
    c.thick_line(rotated(grip, pcx, pcy, tilt), 15, steel_dark)
    c.thick_line(rotated(grip, pcx, pcy, tilt), 8, steel)
    # rim + milk surface inside
    rim = [(pcx + 64 * math.cos(a), pcy - 62 + 15 * math.sin(a))
           for a in [2 * math.pi * i / 40 for i in range(40)]]
    c.polygon(rotated(rim, pcx, pcy, tilt), steel_dark)
    inner_milk = [(pcx + 54 * math.cos(a), pcy - 62 + 11 * math.sin(a))
                  for a in [2 * math.pi * i / 40 for i in range(40)]]
    c.polygon(rotated(inner_milk, pcx, pcy, tilt), milk)
    # a drip escaping down the pitcher's side
    c.thick_line(rotated([(pcx - 84, pcy + 18), (pcx - 80, pcy + 52)],
                         pcx, pcy, tilt), 7, milk)
    # wing tip gripping the pitcher's lower edge, so the pour reads as
    # held rather than floating
    grip_wing = (c.bezier((650, 620), (682, 602), (718, 608), (730, 634))
                 + c.bezier((730, 634), (706, 658), (668, 658), (654, 642))
                 + c.bezier((654, 642), (644, 632), (644, 626), (650, 620)))
    c.polygon(grip_wing, rgb("#74482a"))
    for i in range(3):
        c.thick_line(c.bezier((668 + i * 18, 624), (678 + i * 18, 636),
                              (672 + i * 18, 648)),
                     5, rgb("#5f3a20"))


# ----------------------------------------------------------------------
# Foreground treats
# ----------------------------------------------------------------------

def draw_foreground(c):
    # croissant on a plate, bottom left
    c.ellipse(196, 962, 152, 34, rgb("#4a2c17"), alpha=0.30)
    c.ellipse(196, 950, 152, 36, rgb("#fdf3df"))
    c.ellipse(196, 946, 126, 28, rgb("#e8cfa5"))
    croissant = rgb("#d98a3d")
    for dx, dy, rx, ry in ((-84, 18, 40, 26), (-44, -2, 48, 36),
                           (0, -12, 54, 42), (46, -2, 48, 36),
                           (86, 18, 40, 26)):
        c.ellipse(196 + dx, 918 + dy, rx, ry, croissant)
    for dx, dy, rx, ry in ((-44, -12, 34, 24), (0, -24, 38, 28),
                           (46, -12, 34, 24)):
        c.ellipse(196 + dx, 918 + dy, rx, ry, rgb("#eda855"))
    for dx in (-66, -22, 24, 68):
        c.thick_line(c.bezier((196 + dx, 884), (196 + dx - 8, 916),
                              (196 + dx, 944)), 6, rgb("#b96a24"))
    # scattered coffee beans on the counter top (the band at y 850-884)
    for bx, by, ang in ((452, 866, 0.4), (508, 872, -0.7),
                        (368, 870, 1.1)):
        bean(c, bx, by, ang, rgb("#5b3421"))
    # sugar cubes on the counter top beside the mug
    for sx, sy in ((512, 838), (548, 846)):
        c.rounded_rect(sx, sy, 34, 30, 7, rgb("#ffffff"))
        c.rounded_rect(sx, sy, 34, 10, 5, rgb("#f0e6d4"))
    # gentle vignette
    for vx, vy in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        c.circle(vx, vy, 340, rgb("#5f3a20"), alpha=0.10)


def render():
    c = Canvas()
    draw_background(c)
    draw_owl(c)
    draw_pitcher_and_mug(c)
    draw_foreground(c)
    return c.downsample()


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), render())


if __name__ == "__main__":
    main()
