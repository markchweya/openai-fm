#!/usr/bin/env python3
"""Procedural CCTV scene renderer.

Draws the episode's shots as geometry-built stills — hospital corridors in
one-point perspective, the eleven-button elevator panel, stairwell landings,
the monitor bank — so the pipeline produces real frames without an image API.
Output is deliberately plain and dim: assemble.py applies the CCTV grade
(desaturation, green cast, grain, vignette, timestamp) on top.

Every scene is deterministic for a given seed, so re-renders are stable and
the four button-panel shots are pixel-identical.
"""

import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1536, 1024


# ------------------------------------------------------------------ helpers

def lerp(a, b, t):
    return a + (b - a) * t


def lerp_pt(p, q, t):
    return (lerp(p[0], q[0], t), lerp(p[1], q[1], t))


def depths(n, k=0.55):
    """Perspective-spaced depth fractions in (0,1): dense toward the vanishing point."""
    return [1.0 - 1.0 / (1.0 + k * (i + 1)) for i in range(n)]


def shade(base, f):
    return tuple(max(0, min(255, int(c * f))) for c in base)


_FONTS = {}


def font(size, bold=True):
    """Cached DejaVu face; falls back to the bitmap default if unavailable."""
    key = (size, bold)
    if key not in _FONTS:
        from PIL import ImageFont
        path = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
                else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        try:
            _FONTS[key] = ImageFont.truetype(path, size)
        except Exception:
            _FONTS[key] = ImageFont.load_default()
    return _FONTS[key]


def engraved(d, xy, text, size, fill, shadow, bold=True, anchor="mm"):
    """Text with the shadow drawn UNDER the glyph, not over it."""
    f = font(size, bold)
    x, y = xy
    off = max(1, size // 22)
    d.text((x + off, y + off), text, fill=shadow, anchor=anchor, font=f)
    d.text((x, y), text, fill=fill, anchor=anchor, font=f)


def vgrad(size, top, bottom):
    """Vertical gradient image."""
    w, h = size
    img = Image.new("RGB", (1, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        d.point((0, y), fill=tuple(int(lerp(top[i], bottom[i], t)) for i in range(3)))
    return img.resize((w, h), Image.BILINEAR)


def add_glow(img, glow, radius=45, strength=1.0):
    """Screen-blend a blurred glow layer over img."""
    g = glow.filter(ImageFilter.GaussianBlur(radius))
    base = img.load()
    gl = g.load()
    w, h = img.size
    for y in range(h):
        for x in range(w):
            b = base[x, y]
            o = gl[x, y]
            base[x, y] = tuple(
                min(255, int(255 - (255 - b[i]) * (255 - o[i] * strength) / 255))
                for i in range(3))
    return img


def add_glow_fast(img, glow, radius=45, strength=1.0):
    """Screen blend via PIL ops (much faster than per-pixel)."""
    from PIL import ImageChops
    g = glow.filter(ImageFilter.GaussianBlur(radius))
    if strength != 1.0:
        g = ImageChops.multiply(g, Image.new("RGB", g.size,
                                             (int(255 * strength),) * 3))
    return ImageChops.screen(img, g)


def grain(img, amount=6, seed=0):
    rng = random.Random(seed)
    n = Image.new("L", (img.size[0] // 2, img.size[1] // 2))
    n.putdata([rng.randint(0, 255) for _ in range(n.size[0] * n.size[1])])
    n = n.resize(img.size, Image.BILINEAR)
    from PIL import ImageChops
    noise = Image.merge("RGB", (n, n, n)).point(lambda v: int((v - 128) * amount / 100 + 128))
    return ImageChops.add(ImageChops.subtract(img, Image.new("RGB", img.size, (amount,) * 3)),
                          noise.point(lambda v: int(v * amount / 128)))


# ------------------------------------------------------------------ scenes

def corridor(w=W, h=H, lights_on=True, far_glow=False, seed=1, doors=6):
    """Hospital corridor in one-point perspective."""
    ceil_c = (46, 48, 45) if lights_on else (15, 16, 15)
    wall_c = (74, 76, 70) if lights_on else (20, 21, 20)
    floor_c = (58, 60, 56) if lights_on else (17, 18, 17)

    img = Image.new("RGB", (w, h), (8, 9, 8))
    d = ImageDraw.Draw(img)

    vx, vy = w * 0.5, h * 0.47
    ceil_y, floor_y = h * 0.06, h * 1.02          # near-plane ceiling / floor
    lx, rx = -w * 0.18, w * 1.18                   # near-plane wall edges

    # floor and ceiling planes
    d.polygon([(lx, floor_y), (rx, floor_y), (vx + w * 0.055, vy + h * 0.055),
               (vx - w * 0.055, vy + h * 0.055)], fill=floor_c)
    d.polygon([(lx, ceil_y), (rx, ceil_y), (vx + w * 0.055, vy - h * 0.05),
               (vx - w * 0.055, vy - h * 0.05)], fill=ceil_c)
    # side walls
    d.polygon([(lx, ceil_y), (lx, floor_y), (vx - w * 0.055, vy + h * 0.055),
               (vx - w * 0.055, vy - h * 0.05)], fill=wall_c)
    d.polygon([(rx, ceil_y), (rx, floor_y), (vx + w * 0.055, vy + h * 0.055),
               (vx + w * 0.055, vy - h * 0.05)], fill=shade(wall_c, 0.86))

    # far wall / end of hall
    fw = [(vx - w * 0.055, vy - h * 0.05), (vx + w * 0.055, vy - h * 0.05),
          (vx + w * 0.055, vy + h * 0.055), (vx - w * 0.055, vy + h * 0.055)]
    d.polygon(fw, fill=shade(wall_c, 1.05 if lights_on else 0.9))

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)

    ts = depths(doors, 0.62)
    for side in (-1, 1):
        near_floor = (lx if side < 0 else rx, floor_y)
        near_ceil = (lx if side < 0 else rx, ceil_y)
        far_floor = (vx + side * w * 0.055, vy + h * 0.055)
        far_ceil = (vx + side * w * 0.055, vy - h * 0.05)
        for i in range(len(ts) - 1):
            t1, t2 = ts[i], ts[i] + (ts[i + 1] - ts[i]) * 0.52
            f1 = lerp_pt(near_floor, far_floor, t1)
            f2 = lerp_pt(near_floor, far_floor, t2)
            c1 = lerp_pt(near_ceil, far_ceil, t1)
            c2 = lerp_pt(near_ceil, far_ceil, t2)
            # door: from floor up to 78% of wall height
            dh1 = (f1[0], lerp(f1[1], c1[1], 0.78))
            dh2 = (f2[0], lerp(f2[1], c2[1], 0.78))
            fac = 0.80 if side < 0 else 0.70
            d.polygon([f1, f2, dh2, dh1], fill=shade(wall_c, fac))
            d.line([dh1, dh2], fill=shade(wall_c, fac * 0.6), width=2)
            d.line([f1, dh1], fill=shade(wall_c, fac * 0.55), width=2)
            d.line([f2, dh2], fill=shade(wall_c, fac * 0.55), width=2)
            # wired-glass window panel in the upper half of each door
            wy1 = lerp(f1[1], dh1[1], 0.30)
            wy2 = lerp(f2[1], dh2[1], 0.30)
            wy1b = lerp(f1[1], dh1[1], 0.12)
            wy2b = lerp(f2[1], dh2[1], 0.12)
            inset = (f2[0] - f1[0]) * 0.22
            d.polygon([(f1[0] + inset, wy1), (f2[0] - inset, wy2),
                       (f2[0] - inset, wy2b), (f1[0] + inset, wy1b)],
                      fill=shade(wall_c, 0.42 if lights_on else 0.3))
        # handrail along the wall
        r1 = lerp_pt(near_floor, far_floor, ts[0])
        r2 = lerp_pt(near_floor, far_floor, ts[-1])
        rc1 = lerp_pt(near_ceil, far_ceil, ts[0])
        rc2 = lerp_pt(near_ceil, far_ceil, ts[-1])
        d.line([(r1[0], lerp(r1[1], rc1[1], 0.30)),
                (r2[0], lerp(r2[1], rc2[1], 0.30))],
               fill=shade(wall_c, 1.25), width=max(2, int(h * 0.006)))

    # ceiling light panels down the centreline
    if lights_on:
        for t in depths(7, 0.7):
            cy = lerp(ceil_y, vy - h * 0.05, t)
            half = lerp(w * 0.10, w * 0.012, t)
            th = lerp(h * 0.022, h * 0.004, t)
            box = [vx - half, cy, vx + half, cy + th]
            d.rectangle(box, fill=(228, 232, 220))
            gd.rectangle(box, fill=(150, 158, 140))
            # reflection smeared on the floor
            fy = lerp(floor_y, vy + h * 0.055, t)
            fh = th * 3.2
            d.rectangle([vx - half * 0.72, fy - fh, vx + half * 0.72, fy],
                        fill=shade(floor_c, 1.5))

    if far_glow:
        # the only light source: something around the corner at the far end
        gd.polygon(fw, fill=(58, 66, 58))
        d.polygon([(vx + w * 0.02, vy - h * 0.05), (vx + w * 0.055, vy - h * 0.05),
                   (vx + w * 0.055, vy + h * 0.055), (vx + w * 0.02, vy + h * 0.055)],
                  fill=(70, 76, 68))
        gd.rectangle([vx + w * 0.02, vy - h * 0.05, vx + w * 0.055, vy + h * 0.055],
                     fill=(96, 104, 92))

    img = add_glow_fast(img, glow, radius=int(h * 0.05), strength=0.9)
    return grain(img, 5, seed)


def button_panel(w=W, h=H, seed=2):
    """The hero shot: eleven buttons, one through eleven, on a worn plate."""
    img = Image.new("RGB", (w, h), (16, 17, 16))
    d = ImageDraw.Draw(img)

    # elevator car wall behind the plate
    img.paste(vgrad((w, h), (40, 42, 39), (22, 23, 21)), (0, 0))
    d = ImageDraw.Draw(img)

    # brushed metal plate
    px0, py0, px1, py1 = w * 0.28, h * 0.06, w * 0.72, h * 0.94
    plate = vgrad((int(px1 - px0), int(py1 - py0)), (96, 98, 94), (62, 64, 60))
    img.paste(plate, (int(px0), int(py0)))
    d = ImageDraw.Draw(img)
    d.rectangle([px0, py0, px1, py1], outline=(120, 122, 116), width=3)
    # vertical brush streaks
    rng = random.Random(seed)
    for _ in range(340):
        x = rng.uniform(px0 + 3, px1 - 3)
        y0 = rng.uniform(py0 + 3, py1 - 40)
        y1 = min(py1 - 3, y0 + rng.uniform(20, 130))
        d.line([(x, y0), (x, y1)], fill=(rng.randint(70, 112),) * 3, width=1)

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)

    # eleven buttons: two columns, 1-6 left / 7-11 right, numbered
    r = w * 0.038
    cx_l, cx_r = w * 0.395, w * 0.605
    top, bot = h * 0.20, h * 0.84
    rows = 6
    for n in range(1, 12):
        col = 0 if n <= 6 else 1
        row = (n - 1) % 6
        cx = cx_l if col == 0 else cx_r
        cy = lerp(top, bot, row / (rows - 1))
        # bezel
        d.ellipse([cx - r * 1.28, cy - r * 1.28, cx + r * 1.28, cy + r * 1.28],
                  fill=(52, 54, 50), outline=(112, 114, 108), width=2)
        # button face, faintly backlit
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(84, 88, 80),
                  outline=(126, 130, 120), width=2)
        d.ellipse([cx - r * 0.72, cy - r * 0.72, cx + r * 0.72, cy + r * 0.72],
                  fill=(104, 110, 98))
        gd.ellipse([cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8],
                   fill=(40, 44, 36))
        # engraved numeral beside the button — legible, this shot is the point
        lx = cx - r * 2.45 if col == 0 else cx + r * 2.45
        engraved(d, (lx, cy), str(n), int(h * 0.055),
                 fill=(214, 218, 206), shadow=(44, 46, 42))

    img = add_glow_fast(img, glow, radius=int(h * 0.035), strength=0.75)
    return grain(img, 5, seed)


def elevator_interior(w=W, h=H, seed=3):
    """High corner camera looking down into an empty car."""
    img = Image.new("RGB", (w, h), (10, 11, 10))
    d = ImageDraw.Draw(img)

    # floor quad (seen from a high corner, so it sits low and skewed)
    floor = [(w * 0.02, h * 1.02), (w * 0.98, h * 1.02),
             (w * 0.80, h * 0.50), (w * 0.20, h * 0.50)]
    d.polygon(floor, fill=(48, 50, 46))
    # scuffs
    rng = random.Random(seed)
    for _ in range(90):
        x = rng.uniform(w * 0.22, w * 0.78)
        y = rng.uniform(h * 0.55, h * 0.98)
        d.line([(x, y), (x + rng.uniform(-30, 30), y + rng.uniform(-4, 4))],
               fill=(rng.randint(38, 62),) * 3, width=2)

    # back wall + side walls
    d.polygon([(w * 0.20, h * 0.50), (w * 0.80, h * 0.50),
               (w * 0.80, h * 0.02), (w * 0.20, h * 0.02)], fill=(70, 72, 67))
    d.polygon([(w * 0.02, h * 1.02), (w * 0.20, h * 0.50),
               (w * 0.20, h * 0.02), (0, h * 0.02)], fill=(58, 60, 55))
    d.polygon([(w * 0.98, h * 1.02), (w * 0.80, h * 0.50),
               (w * 0.80, h * 0.02), (w, h * 0.02)], fill=(52, 54, 49))

    # door seam on the back wall
    d.line([(w * 0.50, h * 0.50), (w * 0.50, h * 0.02)], fill=(38, 40, 36), width=4)
    d.rectangle([w * 0.20, h * 0.46, w * 0.80, h * 0.50], fill=(40, 42, 38))

    # handrail across the back and sides
    rail_y = h * 0.34
    d.line([(w * 0.21, rail_y), (w * 0.79, rail_y)], fill=(140, 143, 134),
           width=max(3, int(h * 0.009)))
    d.line([(w * 0.03, h * 0.62), (w * 0.21, rail_y)], fill=(128, 131, 122),
           width=max(3, int(h * 0.009)))
    d.line([(w * 0.97, h * 0.62), (w * 0.79, rail_y)], fill=(120, 123, 114),
           width=max(3, int(h * 0.009)))

    # the button panel on the right-hand wall, small and not legible
    d.polygon([(w * 0.815, h * 0.30), (w * 0.90, h * 0.36),
               (w * 0.90, h * 0.72), (w * 0.815, h * 0.60)], fill=(96, 98, 92))
    for i in range(6):
        yy = lerp(h * 0.37, h * 0.62, i / 5)
        d.ellipse([w * 0.836, yy - h * 0.011, w * 0.856, yy + h * 0.011],
                  fill=(120, 124, 114))
        d.ellipse([w * 0.866, yy - h * 0.011 + h * 0.012,
                   w * 0.886, yy + h * 0.011 + h * 0.012], fill=(120, 124, 114))

    # ceiling light pool on the floor
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.24, h * 0.56, w * 0.76, h * 0.98], fill=(58, 60, 54))
    gd.rectangle([w * 0.34, 0, w * 0.66, h * 0.045], fill=(120, 124, 112))
    d.rectangle([w * 0.34, 0, w * 0.66, h * 0.045], fill=(206, 210, 198))
    img = add_glow_fast(img, glow, radius=int(h * 0.07), strength=0.85)
    return grain(img, 5, seed)


def stairwell_shaft(w=W, h=H, seed=4):
    """Looking straight down the central shaft; rails spiral away."""
    img = Image.new("RGB", (w, h), (12, 13, 12))
    d = ImageDraw.Draw(img)
    cx, cy = w * 0.5, h * 0.54

    levels = 9
    for i in range(levels):
        t = i / (levels - 1)
        s = lerp(1.0, 0.07, t)                    # shrink toward the bottom
        fac = lerp(1.0, 0.22, t)                  # darken with depth
        hw, hh = w * 0.46 * s, h * 0.40 * s
        rot = t * 0.55                            # slight spiral
        pts = []
        for ang in (0.25, 0.75, 1.25, 1.75):
            a = math.pi * (ang + rot)
            pts.append((cx + math.cos(a) * hw * 1.41, cy + math.sin(a) * hh * 1.41))
        d.polygon(pts, outline=shade((150, 155, 142), fac),
                  width=max(1, int(h * 0.008 * (1 - t * 0.7))))
        # landing slab between this ring and the next
        if i < levels - 1:
            t2 = (i + 1) / (levels - 1)
            s2 = lerp(1.0, 0.07, t2)
            hw2, hh2 = w * 0.46 * s2, h * 0.40 * s2
            rot2 = t2 * 0.55
            pts2 = []
            for ang in (0.25, 0.75, 1.25, 1.75):
                a = math.pi * (ang + rot2)
                pts2.append((cx + math.cos(a) * hw2 * 1.41, cy + math.sin(a) * hh2 * 1.41))
            for k in range(4):
                d.polygon([pts[k], pts[(k + 1) % 4], pts2[(k + 1) % 4], pts2[k]],
                          fill=shade((58, 66, 55), fac * 0.92))
                d.line([pts[k], pts2[k]], fill=shade((92, 100, 86), fac), width=2)

    # a dim landing light on a couple of levels
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.06, h * 0.10, w * 0.30, h * 0.34], fill=(64, 70, 58))
    gd.ellipse([w * 0.70, h * 0.60, w * 0.86, h * 0.76], fill=(40, 45, 36))
    img = add_glow_fast(img, glow, radius=int(h * 0.09), strength=0.9)
    return grain(img, 5, seed)


def stairwell_landing(number="4", w=W, h=H, dark_window=False, seed=5):
    """A landing: painted number on institutional green, grey door, steps."""
    img = Image.new("RGB", (w, h), (14, 15, 13))
    img.paste(vgrad((w, h), (62, 72, 58), (38, 45, 36)), (0, 0))
    d = ImageDraw.Draw(img)

    # concrete floor
    d.polygon([(0, h * 1.02), (w, h * 1.02), (w, h * 0.74), (0, h * 0.80)],
              fill=(70, 72, 66))
    d.line([(0, h * 0.80), (w, h * 0.74)], fill=(94, 96, 88), width=3)

    # steps rising away on the far left, clear of the painted number
    for i in range(6):
        y = h * 0.80 - i * h * 0.043
        x0 = w * 0.01 + i * w * 0.020
        d.polygon([(x0, y), (w * 0.20, y - h * 0.016), (w * 0.20, y - h * 0.045),
                   (x0, y - h * 0.029)], fill=shade((78, 80, 72), 1 - i * 0.06))

    # the door
    dx0, dx1 = w * 0.56, w * 0.86
    dy0, dy1 = h * 0.20, h * 0.79
    d.rectangle([dx0 - 8, dy0 - 8, dx1 + 8, dy1], fill=(58, 60, 55))
    d.rectangle([dx0, dy0, dx1, dy1], fill=(92, 95, 88))
    d.rectangle([dx0, dy0, dx1, dy1], outline=(112, 115, 106), width=3)
    # wired-glass window at eye level
    wx0, wy0, wx1, wy1 = dx0 + w * 0.045, dy0 + h * 0.06, dx1 - w * 0.045, dy0 + h * 0.24
    d.rectangle([wx0, wy0, wx1, wy1],
                fill=(4, 4, 4) if dark_window else (52, 58, 50),
                outline=(120, 123, 114), width=3)
    if not dark_window:
        for gx in range(int(wx0) + 10, int(wx1), 14):
            d.line([(gx, wy0), (gx, wy1)], fill=(64, 70, 60), width=1)
        for gy in range(int(wy0) + 10, int(wy1), 14):
            d.line([(wx0, gy), (wx1, gy)], fill=(64, 70, 60), width=1)
    # bar handle
    d.rectangle([dx0 + w * 0.02, dy0 + h * 0.34, dx1 - w * 0.02, dy0 + h * 0.365],
                fill=(150, 152, 142))

    # the painted number, large, stencilled on the wall left of the door
    engraved(d, (w * 0.30, h * 0.38), number, int(h * 0.34),
             fill=(198, 204, 188), shadow=(44, 52, 42))

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([w * 0.30, 0, w * 0.62, h * 0.035], fill=(110, 116, 100))
    d.rectangle([w * 0.30, 0, w * 0.62, h * 0.035], fill=(198, 204, 186))
    img = add_glow_fast(img, glow, radius=int(h * 0.06), strength=0.85)
    return grain(img, 5, seed)


def office_monitors(w=W, h=H, static_screen=False, chair=False, seed=6):
    """Security office: a bank of CCTV monitors, desk, no people."""
    img = Image.new("RGB", (w, h), (10, 11, 10))
    img.paste(vgrad((w, h), (30, 32, 29), (14, 15, 14)), (0, 0))
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)

    # 3x2 monitor bank
    cols, rows = 3, 2
    mw, mh = w * 0.235, h * 0.245
    gx0, gy0 = w * 0.14, h * 0.14
    idx = 0
    for r in range(rows):
        for c in range(cols):
            x0 = gx0 + c * (mw + w * 0.025)
            y0 = gy0 + r * (mh + h * 0.045)
            x1, y1 = x0 + mw, y0 + mh
            d.rectangle([x0 - 8, y0 - 8, x1 + 8, y1 + 8], fill=(26, 27, 25),
                        outline=(48, 50, 46), width=2)
            if static_screen and idx == 4:
                for _ in range(2600):
                    sx = rng.uniform(x0, x1)
                    sy = rng.uniform(y0, y1)
                    v = rng.randint(60, 230)
                    d.point((sx, sy), fill=(v, v, v))
                gd.rectangle([x0, y0, x1, y1], fill=(74, 76, 70))
            else:
                d.rectangle([x0, y0, x1, y1], fill=(24, 28, 23))
                # a tiny corridor on each screen: vanishing lines + light row
                vx, vy = (x0 + x1) / 2, (y0 + y1) / 2
                d.polygon([(x0, y1), (x1, y1), (vx + mw * 0.10, vy),
                           (vx - mw * 0.10, vy)], fill=(40, 46, 38))
                for k in range(4):
                    t = k / 4
                    ly = lerp(y0 + mh * 0.06, vy - mh * 0.03, t)
                    lw = lerp(mw * 0.16, mw * 0.03, t)
                    d.rectangle([vx - lw, ly, vx + lw, ly + mh * 0.022],
                                fill=(150, 156, 142))
                d.line([(x0, y0), (vx - mw * 0.10, vy)], fill=(58, 64, 54), width=1)
                d.line([(x1, y0), (vx + mw * 0.10, vy)], fill=(58, 64, 54), width=1)
                gd.rectangle([x0, y0, x1, y1], fill=(30, 34, 28))
            idx += 1

    # desk across the lower third
    d.rectangle([0, h * 0.74, w, h * 0.80], fill=(58, 54, 48))
    d.rectangle([0, h * 0.80, w, h], fill=(26, 25, 23))
    # thermos and papers
    d.rectangle([w * 0.16, h * 0.66, w * 0.20, h * 0.745], fill=(74, 76, 70))
    d.ellipse([w * 0.16, h * 0.655, w * 0.20, h * 0.672], fill=(96, 98, 92))
    d.polygon([(w * 0.70, h * 0.755), (w * 0.86, h * 0.745),
               (w * 0.87, h * 0.775), (w * 0.71, h * 0.785)], fill=(120, 118, 108))

    if chair:
        # empty office chair silhouette in front of the desk
        d.rounded_rectangle([w * 0.40, h * 0.50, w * 0.60, h * 0.76], radius=18,
                            fill=(20, 21, 19), outline=(44, 46, 42), width=3)
        d.rectangle([w * 0.487, h * 0.76, w * 0.513, h * 0.90], fill=(24, 25, 23))
        d.ellipse([w * 0.42, h * 0.90, w * 0.58, h * 0.96], fill=(22, 23, 21))

    img = add_glow_fast(img, glow, radius=int(h * 0.05), strength=0.9)
    return grain(img, 5, seed)


def exterior(w=W, h=H, seed=7):
    """The hospital from the parking lot: night, rain, most windows dark."""
    img = Image.new("RGB", (w, h), (10, 12, 16))
    img.paste(vgrad((w, h), (16, 19, 26), (7, 8, 10)), (0, 0))
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)

    # building mass
    bx0, bx1 = w * 0.12, w * 0.88
    by0, by1 = h * 0.16, h * 0.70
    d.rectangle([bx0, by0, bx1, by1], fill=(30, 32, 34))
    d.rectangle([bx0 - w * 0.06, h * 0.52, bx0, by1], fill=(26, 28, 30))
    d.rectangle([bx1, h * 0.48, bx1 + w * 0.06, by1], fill=(26, 28, 30))
    d.rectangle([bx0, by0, bx1, by0 + h * 0.012], fill=(44, 46, 48))

    # window grid, 11 floors, a few lit
    floors, bays = 11, 14
    lit = set()
    for _ in range(26):
        lit.add((rng.randrange(floors), rng.randrange(bays)))
    for r in range(floors):
        for c in range(bays):
            wx = lerp(bx0 + w * 0.012, bx1 - w * 0.028, c / (bays - 1))
            wy = lerp(by0 + h * 0.025, by1 - h * 0.045, r / (floors - 1))
            ww, wh_ = w * 0.016, h * 0.026
            if (r, c) in lit:
                col = (176, 172, 140) if rng.random() > 0.35 else (140, 148, 138)
                d.rectangle([wx, wy, wx + ww, wy + wh_], fill=col)
                gd.rectangle([wx, wy, wx + ww, wy + wh_], fill=shade(col, 0.55))
            else:
                d.rectangle([wx, wy, wx + ww, wy + wh_], fill=(18, 20, 23))

    # lit entrance canopy
    d.rectangle([w * 0.40, by1 - h * 0.07, w * 0.60, by1], fill=(58, 58, 52))
    gd.rectangle([w * 0.40, by1 - h * 0.07, w * 0.60, by1], fill=(96, 94, 76))

    # wet asphalt
    d.rectangle([0, by1, w, h], fill=(20, 21, 23))
    # sodium lamps + their reflections
    for lx in (w * 0.20, w * 0.52, w * 0.84):
        d.line([(lx, by1 - h * 0.02), (lx, h * 0.86)], fill=(38, 38, 36), width=4)
        d.ellipse([lx - w * 0.018, by1 - h * 0.05, lx + w * 0.018, by1 - h * 0.014],
                  fill=(220, 190, 130))
        gd.ellipse([lx - w * 0.05, by1 - h * 0.08, lx + w * 0.05, by1 + h * 0.01],
                   fill=(150, 120, 60))
        for k in range(26):
            yy = h * 0.74 + k * h * 0.009
            sw = w * (0.010 + k * 0.0016)
            d.line([(lx - sw, yy), (lx + sw, yy)],
                   fill=(int(90 - k * 2), int(76 - k * 2), int(44 - k)), width=2)

    # rain
    for _ in range(1400):
        rx = rng.uniform(0, w)
        ry = rng.uniform(0, h)
        ln = rng.uniform(10, 26)
        d.line([(rx, ry), (rx - 3, ry + ln)], fill=(88, 94, 104), width=1)

    img = add_glow_fast(img, glow, radius=int(h * 0.05), strength=1.0)
    return grain(img, 6, seed)


def floorplan(w=W, h=H, seed=8):
    """A framed fire-evacuation diagram under glass, lights reflected across it."""
    img = Image.new("RGB", (w, h), (16, 17, 15))
    img.paste(vgrad((w, h), (46, 48, 44), (26, 27, 25)), (0, 0))
    d = ImageDraw.Draw(img)

    # frame
    fx0, fy0, fx1, fy1 = w * 0.08, h * 0.10, w * 0.92, h * 0.90
    d.rectangle([fx0 - 14, fy0 - 14, fx1 + 14, fy1 + 14], fill=(64, 62, 56),
                outline=(92, 90, 82), width=3)
    d.rectangle([fx0, fy0, fx1, fy1], fill=(196, 196, 186))

    # cross-section: twelve stacked floor boxes, labelled ground..11
    n = 12
    labels = ["11", "10", "9", "8", "7", "6", "5", "4", "3", "2", "1", "G"]
    bx0, bx1 = fx0 + w * 0.10, fx1 - w * 0.30
    for i in range(n):
        y0 = lerp(fy0 + h * 0.045, fy1 - h * 0.075, i / n)
        y1 = lerp(fy0 + h * 0.045, fy1 - h * 0.075, (i + 1) / n)
        d.rectangle([bx0, y0, bx1, y1 - 2], outline=(40, 42, 40), width=2)
        # rooms
        for k in range(1, 6):
            xx = lerp(bx0, bx1, k / 6)
            d.line([(xx, y0 + 3), (xx, y1 - 5)], fill=(96, 98, 94), width=1)
        d.text((bx0 - w * 0.035, (y0 + y1) / 2), labels[i], fill=(30, 32, 30),
               anchor="mm")
    # stair shaft running the full height, and the legend block
    d.rectangle([bx1 + w * 0.02, fy0 + h * 0.045, bx1 + w * 0.06, fy1 - h * 0.075],
                outline=(40, 42, 40), width=2)
    for i in range(n * 2):
        yy = lerp(fy0 + h * 0.045, fy1 - h * 0.075, i / (n * 2))
        d.line([(bx1 + w * 0.02, yy), (bx1 + w * 0.06, yy)], fill=(120, 122, 118), width=1)
    d.rectangle([bx1 + w * 0.10, fy0 + h * 0.06, fx1 - w * 0.03, fy0 + h * 0.34],
                outline=(40, 42, 40), width=2)
    for i in range(7):
        yy = fy0 + h * 0.085 + i * h * 0.035
        d.line([(bx1 + w * 0.12, yy), (fx1 - w * 0.06, yy)], fill=(120, 122, 118), width=3)
    d.text(((fx0 + fx1) / 2, fy1 - h * 0.04), "IN CASE OF FIRE", fill=(150, 40, 36),
           anchor="mm")

    # glass: reflected ceiling strips lying across the diagram
    glass = Image.new("RGB", (w, h), (0, 0, 0))
    ggd = ImageDraw.Draw(glass)
    for gx, gw2 in ((w * 0.18, w * 0.05), (w * 0.46, w * 0.07), (w * 0.74, w * 0.04)):
        ggd.polygon([(gx, fy0), (gx + gw2, fy0), (gx + gw2 * 2.2, fy1), (gx + gw2 * 1.2, fy1)],
                    fill=(70, 74, 66))
    img = add_glow_fast(img, glass, radius=int(h * 0.03), strength=0.55)
    return grain(img, 5, seed)


def logbook(w=W, h=H, close=False, seed=9):
    """A hardbound log book open on a desk under a lamp; handwriting as strokes."""
    img = Image.new("RGB", (w, h), (10, 10, 9))
    img.paste(vgrad((w, h), (34, 32, 28), (12, 12, 11)), (0, 0))
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)

    if close:
        # one page filling the frame
        d.polygon([(w * 0.04, h * 0.04), (w * 0.96, h * 0.02),
                   (w * 0.98, h * 0.98), (w * 0.02, h * 0.96)], fill=(186, 178, 156))
        lines_y = [h * 0.10 + i * h * 0.062 for i in range(14)]
        margin = w * 0.10
        for i, ly in enumerate(lines_y):
            d.line([(margin, ly), (w - margin * 0.6, ly - h * 0.004)],
                   fill=(150, 144, 126), width=1)
            # cramped ballpoint handwriting: short jittery strokes
            x = margin + w * 0.02
            while x < w * 0.86:
                seg = rng.uniform(w * 0.012, w * 0.05)
                pts = []
                steps = 9
                for s in range(steps):
                    px = x + seg * s / (steps - 1)
                    py = ly - h * 0.016 + math.sin(s * 1.7 + i) * h * 0.006 \
                        + rng.uniform(-2.5, 2.5)
                    pts.append((px, py))
                d.line(pts, fill=(46, 48, 62), width=2)
                x += seg + rng.uniform(w * 0.008, w * 0.02)
        d.line([(margin * 0.8, h * 0.06), (margin * 0.8, h * 0.94)],
               fill=(178, 96, 92), width=2)
        gd.ellipse([w * 0.10, h * 0.02, w * 0.90, h * 0.85], fill=(70, 64, 48))
    else:
        # the whole book on the desk
        d.rectangle([0, h * 0.72, w, h], fill=(44, 40, 34))
        d.polygon([(w * 0.08, h * 0.30), (w * 0.92, h * 0.26),
                   (w * 0.97, h * 0.80), (w * 0.03, h * 0.84)], fill=(38, 32, 28))
        d.polygon([(w * 0.10, h * 0.32), (w * 0.495, h * 0.30),
                   (w * 0.50, h * 0.78), (w * 0.06, h * 0.80)], fill=(184, 176, 152))
        d.polygon([(w * 0.505, h * 0.30), (w * 0.90, h * 0.28),
                   (w * 0.94, h * 0.78), (w * 0.51, h * 0.79)], fill=(178, 170, 146))
        d.line([(w * 0.50, h * 0.30), (w * 0.505, h * 0.785)], fill=(120, 112, 96), width=5)
        for side, (px0, px1) in enumerate(((w * 0.12, w * 0.47), (w * 0.53, w * 0.88))):
            for i in range(11):
                ly = h * 0.36 + i * h * 0.038
                d.line([(px0, ly), (px1, ly)], fill=(150, 144, 126), width=1)
                x = px0 + w * 0.01
                while x < px1 - w * 0.03:
                    seg = rng.uniform(w * 0.008, w * 0.035)
                    pts = [(x + seg * s / 6,
                            ly - h * 0.010 + math.sin(s * 1.9 + i + side) * h * 0.004
                            + rng.uniform(-1.5, 1.5)) for s in range(7)]
                    d.line(pts, fill=(52, 54, 68), width=2)
                    x += seg + rng.uniform(w * 0.006, w * 0.014)
        gd.ellipse([w * 0.02, h * 0.18, w * 0.98, h * 0.92], fill=(74, 66, 48))

    img = add_glow_fast(img, glow, radius=int(h * 0.09), strength=0.9)
    return grain(img, 5, seed)


def filing_cabinet(w=W, h=H, seed=10):
    """A closed grey filing cabinet against a dark office wall."""
    img = Image.new("RGB", (w, h), (12, 13, 12))
    img.paste(vgrad((w, h), (40, 42, 38), (18, 19, 18)), (0, 0))
    d = ImageDraw.Draw(img)

    d.rectangle([0, h * 0.86, w, h], fill=(28, 28, 26))
    cx0, cx1 = w * 0.30, w * 0.70
    cy0, cy1 = h * 0.16, h * 0.88
    d.rectangle([cx0, cy0, cx1, cy1], fill=(74, 76, 72), outline=(96, 98, 92), width=3)
    d.polygon([(cx1, cy0), (cx1 + w * 0.045, cy0 + h * 0.03),
               (cx1 + w * 0.045, cy1 - h * 0.01), (cx1, cy1)], fill=(52, 54, 50))
    for i in range(4):
        dy0 = lerp(cy0 + h * 0.02, cy1 - h * 0.02, i / 4)
        dy1 = lerp(cy0 + h * 0.02, cy1 - h * 0.02, (i + 1) / 4) - h * 0.012
        d.rectangle([cx0 + w * 0.012, dy0, cx1 - w * 0.012, dy1],
                    fill=(84, 86, 80), outline=(60, 62, 58), width=2)
        hy = (dy0 + dy1) / 2
        d.rectangle([w * 0.44, hy - h * 0.011, w * 0.56, hy + h * 0.011],
                    fill=(126, 128, 120))
        d.rectangle([w * 0.465, hy - h * 0.004, w * 0.535, hy + h * 0.004],
                    fill=(52, 54, 50))
        # label slot
        d.rectangle([cx0 + w * 0.035, dy0 + h * 0.018, cx0 + w * 0.10, dy0 + h * 0.042],
                    fill=(150, 148, 138))

    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.polygon([(0, 0), (w * 0.28, 0), (w * 0.16, h), (0, h)], fill=(34, 36, 30))
    img = add_glow_fast(img, glow, radius=int(h * 0.08), strength=0.8)
    return grain(img, 5, seed)


# ------------------------------------------------------------------ registry

def split_thumb(w=W, h=H, seed=11):
    """Thumbnail: button panel left, stairwell shaft right."""
    left = button_panel(w, h, seed).crop((int(w * 0.22), 0, int(w * 0.78), h))
    right = stairwell_shaft(w, h, seed)
    out = Image.new("RGB", (w, h))
    lw = w // 2
    out.paste(left.resize((lw, h), Image.LANCZOS), (0, 0))
    out.paste(right.crop((int(w * 0.22), 0, int(w * 0.78), h)).resize((w - lw, h), Image.LANCZOS),
              (lw, 0))
    d = ImageDraw.Draw(out)
    d.line([(lw, 0), (lw, h)], fill=(8, 8, 8), width=6)
    return out


SCENES = {
    "corridor": lambda **k: corridor(**k),
    "corridor_dark": lambda **k: corridor(lights_on=False, far_glow=True, **k),
    "button_panel": lambda **k: button_panel(**k),
    "elevator_interior": lambda **k: elevator_interior(**k),
    "stairwell_shaft": lambda **k: stairwell_shaft(**k),
    "stairwell_landing": lambda number="4", dark_window=False, **k:
        stairwell_landing(number=number, dark_window=dark_window, **k),
    "office_monitors": lambda static_screen=False, chair=False, **k:
        office_monitors(static_screen=static_screen, chair=chair, **k),
    "exterior": lambda **k: exterior(**k),
    "floorplan": lambda **k: floorplan(**k),
    "logbook": lambda close=False, **k: logbook(close=close, **k),
    "filing_cabinet": lambda **k: filing_cabinet(**k),
    "split_thumb": lambda **k: split_thumb(**k),
}


def render(scene, out_path, size=(W, H), **kwargs):
    if scene not in SCENES:
        raise KeyError(f"unknown scene {scene!r}; have {sorted(SCENES)}")
    w, h = size
    img = SCENES[scene](w=w, h=h, **kwargs)
    img.save(out_path)
    return out_path


if __name__ == "__main__":
    import sys
    render(sys.argv[1], sys.argv[2])
