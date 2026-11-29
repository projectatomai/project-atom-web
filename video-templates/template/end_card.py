#!/usr/bin/env python3
"""Animated Project ATOM end card.

Takes the official lockup, lifts its three stationary dots off the artwork, repairs the
orbit strokes underneath, and moves the dots along the logo's own three orbits. The
wordmark and orbit strokes are the original pixels. Deterministic; Pillow only.

Standalone test (writes frames, QC images and an mp4; touches nothing else):

  python3 template/end_card.py --lockup assets/atom-lockup.webp --out template/build/outro

render.py calls render_frames() for the "end" scene when the plan sets "orbit_animation".
"""
import argparse
import json
import math
import os
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

REF_W = 1800.0  # the measurements below are in a 1800px-wide lockup
ORBITS = [
    {"name": "flat", "cx": 803, "cy": 391, "a": 427, "b": 142, "deg": 0, "revs": 0.42},
    {"name": "rising", "cx": 800, "cy": 390, "a": 430, "b": 142, "deg": -60, "revs": 0.50},
    {"name": "falling", "cx": 800, "cy": 390, "a": 430, "b": 142, "deg": 60, "revs": 0.36},
]
DOT_GUESS = [(1213, 425), (561, 716), (882, 715)]
SAMPLES = 1440


# ------------------------------------------------------------------ pixel tests

def is_orange(p):
    r, g, b, a = p
    return a > 100 and r > 190 and 80 < g < 175 and b < 110


def is_dark(p):
    r, g, b, a = p
    return a > 100 and r < 70 and g < 70 and b < 70


def is_light(p):
    r, g, b, a = p
    return a > 0 and min(r, g, b) > 150 and max(r, g, b) - min(r, g, b) < 45


class Pix(object):
    def __init__(self, img):
        self.px = img.load()
        self.w, self.h = img.size

    def get(self, x, y):
        x, y = int(round(x)), int(round(y))
        if 0 <= x < self.w and 0 <= y < self.h:
            return self.px[x, y]
        return (0, 0, 0, 0)


# ------------------------------------------------------------------ circular list helpers

def median_circular(vals, win):
    n, half, out = len(vals), win // 2, []
    for i in range(n):
        got = sorted(v for v in (vals[(i + d) % n] for d in range(-half, half + 1)) if v is not None)
        out.append(got[len(got) // 2] if len(got) >= max(3, win // 4) else None)
    return out


def fill_circular(vals):
    n = len(vals)
    valid = [i for i, v in enumerate(vals) if v is not None]
    if not valid:
        return [0.0] * n
    out = list(vals)
    for k, i0 in enumerate(valid):
        i1 = valid[(k + 1) % len(valid)]
        gap = (i1 - i0) % n or n
        for step in range(1, gap):
            out[(i0 + step) % n] = vals[i0] + (vals[i1] - vals[i0]) * step / float(gap)
    return out


def mean_circular(vals, win):
    n, half = len(vals), win // 2
    return [sum(vals[(i + d) % n] for d in range(-half, half + 1)) / float(2 * half + 1) for i in range(n)]


# ------------------------------------------------------------------ orbit paths

def ellipse_points(orbit, k):
    th = math.radians(orbit["deg"])
    ux, uy, vx, vy = math.cos(th), math.sin(th), -math.sin(th), math.cos(th)
    cx, cy, a, b = orbit["cx"] * k, orbit["cy"] * k, orbit["a"] * k, orbit["b"] * k
    pts = []
    for i in range(SAMPLES):
        t = 2 * math.pi * i / SAMPLES
        x = cx + a * math.cos(t) * ux + b * math.sin(t) * vx
        y = cy + a * math.cos(t) * uy + b * math.sin(t) * vy
        tx = -a * math.sin(t) * ux + b * math.cos(t) * vx
        ty = -a * math.sin(t) * uy + b * math.cos(t) * vy
        norm = math.hypot(tx, ty) or 1.0
        pts.append((x, y, ty / norm, -tx / norm))
    return pts


def scan(pix, pt, reach):
    """Classify pixels along the normal through pt. Returns list of (offset, orange, dark)."""
    x, y, nx, ny = pt
    row = []
    for d in range(-reach, reach + 1):
        p = pix.get(x + nx * d, y + ny * d)
        row.append((d, is_orange(p), is_dark(p)))
    return row


def stroke_offset(row, max_run):
    """Centre of the stroke-like orange run nearest the expected position, else None."""
    best, start = None, None
    for idx, (d, orange, _) in enumerate(row + [(0, False, False)]):
        if orange and start is None:
            start = idx
        elif not orange and start is not None:
            end = idx - 1
            length = end - start + 1
            touches_edge = start == 0 or end == len(row) - 1
            if 2 <= length <= max_run and not touches_edge:
                centre = (row[start][0] + row[end][0]) / 2.0
                if best is None or abs(centre) < abs(best):
                    best = centre
            start = None
    return best


def fit_path(pix, orbit, k):
    """Snap the measured ellipse onto the real stroke. Returns path dict."""
    base = ellipse_points(orbit, k)
    reach = int(round(24 * k))
    raw = [stroke_offset(scan(pix, pt, reach), int(round(16 * k))) for pt in base]
    found = sum(1 for v in raw if v is not None)
    offs = mean_circular(fill_circular(median_circular(raw, 21)), 15)
    pts = [(x + nx * o, y + ny * o, nx, ny) for (x, y, nx, ny), o in zip(base, offs)]

    near = int(round(13 * k))
    wide = int(round(16 * k))
    front_raw, body_raw = [], []
    for pt in pts:
        row = scan(pix, pt, wide)
        front_raw.append(1.0 if sum(1 for d, _, dark in row if dark and abs(d) <= near) >= 4 else 0.0)
        body_raw.append(1.0 if sum(1 for _, orange, _ in row if orange) >= len(row) - 2 else 0.0)
    front = mean_circular(fill_circular(median_circular(front_raw, 61)), 61)
    body = mean_circular(fill_circular(median_circular(body_raw, 15)), 31)
    visible = [1.0 - b * (1.0 - f) for b, f in zip(body, front)]

    cum = [0.0]
    for i in range(SAMPLES):
        x0, y0 = pts[i][0], pts[i][1]
        x1, y1 = pts[(i + 1) % SAMPLES][0], pts[(i + 1) % SAMPLES][1]
        cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
    return {"name": orbit["name"], "pts": pts, "front": front, "visible": visible, "cum": cum,
            "length": cum[-1], "snapped": found / float(SAMPLES),
            "max_offset": max(abs(o) for o in offs), "revs": orbit["revs"]}


def at_distance(path, dist):
    """Position, front weight and visibility at arc distance dist (wraps)."""
    dist %= path["length"]
    cum, lo, hi = path["cum"], 0, SAMPLES
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if cum[mid] <= dist:
            lo = mid
        else:
            hi = mid
    j = (lo + 1) % SAMPLES
    seg = cum[lo + 1] - cum[lo]
    u = (dist - cum[lo]) / seg if seg > 0 else 0.0

    def mix(a, b):
        return a + (b - a) * u
    p0, p1 = path["pts"][lo], path["pts"][j]
    return (mix(p0[0], p1[0]), mix(p0[1], p1[1]), mix(path["front"][lo], path["front"][j]),
            mix(path["visible"][lo], path["visible"][j]))


# ------------------------------------------------------------------ dots

def find_dot(pix, guess, k):
    cx, cy = guess[0] * k, guess[1] * k
    info = None
    for reach in (46 * k, 34 * k):
        sx = sy = count = 0
        col = [0, 0, 0]
        r2 = reach * reach
        for y in range(int(cy - reach), int(cy + reach) + 1):
            for x in range(int(cx - reach), int(cx + reach) + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 > r2:
                    continue
                p = pix.get(x, y)
                if p[3] > 200 and is_light(p):
                    sx, sy, count = sx + x, sy + y, count + 1
                    col = [col[0] + p[0], col[1] + p[1], col[2] + p[2]]
        if count < 150 * k * k:
            return {"x": guess[0] * k, "y": guess[1] * k, "r": 25 * k, "color": (236, 236, 234), "detected": False}
        cx, cy = sx / float(count), sy / float(count)
        info = {"x": cx, "y": cy, "r": math.sqrt(count / math.pi),
                "color": tuple(int(round(c / float(count))) for c in col), "detected": True}
    return info


def nearest_index(path, x, y):
    best, best_d = 0, 1e18
    for i, p in enumerate(path["pts"]):
        d = (p[0] - x) ** 2 + (p[1] - y) ** 2
        if d < best_d:
            best, best_d = i, d
    return best, math.sqrt(best_d)


def measure_side(pix, path, j, direction, first, k):
    """Median stroke widths just outside the dot on one side."""
    oranges, darks = [], []
    step = max(1, int(round(4 * k)))
    for n in range(3):
        row = scan(pix, path["pts"][(j + direction * (first + n * step)) % SAMPLES], int(round(20 * k)))
        run = stroke_offset(row, int(round(16 * k)))
        if run is None:
            continue
        near = [r for r in row if abs(r[0] - run) <= 13 * k]
        oranges.append(sum(1 for _, orange, _ in near if orange))
        darks.append(sum(1 for _, _, dark in near if dark))
    if not oranges:
        return None
    return {"orange": sorted(oranges)[len(oranges) // 2], "dark": sorted(darks)[len(darks) // 2]}


def mean_color(pix, path, j, test, fallback, k):
    acc, n = [0, 0, 0], 0
    for off in range(-60, 61, 6):
        for d, orange, dark in scan(pix, path["pts"][(j + off) % SAMPLES], int(round(12 * k))):
            x, y, nx, ny = path["pts"][(j + off) % SAMPLES]
            p = pix.get(x + nx * d, y + ny * d)
            if test(p):
                acc = [acc[0] + p[0], acc[1] + p[1], acc[2] + p[2]]
                n += 1
    return tuple(int(round(c / float(n))) for c in acc) + (255,) if n else fallback


def lift_dot(img, pix, path, dot, k):
    """Erase one stationary dot and redraw the orbit stroke it was covering."""
    j, miss = nearest_index(path, dot["x"], dot["y"])
    step_len = path["length"] / SAMPLES
    reach = int(math.ceil((dot["r"] + 10 * k) / step_len))
    first = reach + int(round(6 * k / step_len))
    ahead = measure_side(pix, path, j, +1, first, k)
    behind = measure_side(pix, path, j, -1, first, k)
    orange = mean_color(pix, path, j, is_orange, (245, 128, 37, 255), k)
    black = mean_color(pix, path, j, is_dark, (14, 14, 14, 255), k)

    def thick(m):
        return m is not None and m["dark"] >= 4
    sides = [m for m in (ahead, behind) if m is not None]
    thin_w = min([m["orange"] for m in sides if not thick(m)] or [int(round(6 * k))])
    thin_w = max(2, min(thin_w, int(round(10 * k))))
    direction = 1 if thick(ahead) and not thick(behind) else (-1 if thick(behind) and not thick(ahead) else 0)

    # erase: the solid dot, then its soft halo where it sits on empty background
    px, cx, cy = img.load(), dot["x"], dot["y"]
    hard, soft = dot["r"] + 3 * k, dot["r"] * 2.0
    for y in range(max(0, int(cy - soft)), min(img.size[1], int(cy + soft) + 1)):
        for x in range(max(0, int(cx - soft)), min(img.size[0], int(cx + soft) + 1)):
            d = math.hypot(x - cx, y - cy)
            if d <= hard or (d <= soft and is_light(px[x, y])):
                px[x, y] = (0, 0, 0, 0)

    # repair: thin back stroke through the gap, thick front stroke up to the old dot centre
    draw = ImageDraw.Draw(img)

    def run(i0, i1):
        lo, hi = min(i0, i1), max(i0, i1)
        return [(path["pts"][i % SAMPLES][0], path["pts"][i % SAMPLES][1]) for i in range(lo, hi + 1)]
    draw.line(run(j - reach, j + reach), fill=orange, width=thin_w)
    front = None
    if direction:
        front = ahead if direction > 0 else behind
        draw.line(run(j, j + direction * reach), fill=black, width=front["orange"] + front["dark"])
        draw.line(run(j, j + direction * reach), fill=orange, width=front["orange"])
    return {"path_index": j, "distance_to_path_px": round(miss, 2), "front_direction": direction,
            "thin_width": thin_w, "front_widths": front, "start_distance": path["cum"][j]}


# ------------------------------------------------------------------ frames

def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def travel(t, total, ramp=0.6):
    """0..1 progress that starts from rest and settles into a steady drift."""
    def g(v):
        return v - ramp * (1 - math.exp(-v / ramp))
    return g(t) / g(total)


def paint_dot(frame, front_layer, origin, sx, sy, radius, alpha, color, trail):
    tile, ss = 96, 4
    ox, oy = int(math.floor(sx)) - tile // 2, int(math.floor(sy)) - tile // 2
    big = tile * ss

    def disc(layer, x, y, r, value):
        bx, by = (x - ox) * ss, (y - oy) * ss
        ImageDraw.Draw(layer).ellipse((bx - r * ss, by - r * ss, bx + r * ss, by + r * ss), fill=value)
    glow = Image.new("L", (big, big), 0)
    disc(glow, sx, sy, radius * 2.1, 70)
    glow = glow.filter(ImageFilter.GaussianBlur(radius * ss * 0.8))
    core = Image.new("L", (big, big), 0)
    for (tx, ty, value) in trail:
        disc(core, tx, ty, radius * 0.9, value)
    disc(core, sx, sy, radius, 255)
    mask = ImageChops.lighter(glow, core).resize((tile, tile), Image.LANCZOS)
    if alpha < 1:
        mask = mask.point(lambda v: int(v * alpha))
    sprite = Image.new("RGBA", (tile, tile), tuple(color[:3]) + (255,))
    sprite.putalpha(mask)
    frame.alpha_composite(sprite, (ox, oy))
    if front_layer is not None:  # the dot is on the far side: nearer strokes pass over it
        lx, ly = origin
        box = (max(ox - lx, 0), max(oy - ly, 0),
               min(ox - lx + tile, front_layer.size[0]), min(oy - ly + tile, front_layer.size[1]))
        if box[2] > box[0] and box[3] > box[1]:
            frame.alpha_composite(front_layer.crop(box), (lx + box[0], ly + box[1]))


def render_frames(lockup, frames_dir, width, height, fps, n_frames, ink, paper, orange, text,
                  font_main, accent_suffix=".ai", logo_w=720, qc_dir=None):
    """Write n_frames PNGs (end_0000.png ...) and return a measurement report."""
    os.makedirs(frames_dir, exist_ok=True)
    qc_dir = qc_dir or frames_dir
    lockup = lockup.convert("RGBA")
    k = lockup.size[0] / REF_W
    clean = lockup.copy()
    pix = Pix(lockup)

    paths = [fit_path(pix, orbit, k) for orbit in ORBITS]
    dots = [find_dot(pix, guess, k) for guess in DOT_GUESS]
    movers = []
    for dot in dots:
        path = min(paths, key=lambda p: nearest_index(p, dot["x"], dot["y"])[1])
        fix = lift_dot(clean, pix, path, dot, k)
        movers.append({"dot": dot, "path": path, "fix": fix})

    r, g, b, a = clean.split()
    dark = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v < 70 else 0),
                                                   g.point(lambda v: 255 if v < 70 else 0)),
                               ImageChops.multiply(b.point(lambda v: 255 if v < 70 else 0),
                                                   a.point(lambda v: 255 if v > 100 else 0)))
    grow = 2 * int(round(6 * k)) + 1
    front_full = clean.copy()
    front_full.putalpha(ImageChops.darker(dark.filter(ImageFilter.MaxFilter(grow)), a))

    scale = logo_w / float(lockup.size[0])
    logo_h = int(round(lockup.size[1] * scale))
    logo = clean.resize((logo_w, logo_h), Image.LANCZOS)
    front = front_full.resize((logo_w, logo_h), Image.LANCZOS)
    lx = (width - logo_w) // 2
    asc, desc = font_main.getmetrics()
    gap = int(round(logo_h * 0.20))
    ly = (height - (logo_h + gap + asc + desc)) // 2
    origin = (lx, ly)

    bg = Image.new("RGBA", (width, height), tuple(ink[:3]) + (255,))
    with_logo = bg.copy()
    with_logo.alpha_composite(logo, origin)
    full = with_logo.copy()
    draw = ImageDraw.Draw(full)
    tw = font_main.getlength(text)
    tx, ty = (width - tw) / 2.0, ly + logo_h + gap
    draw.text((tx, ty), text, font=font_main, fill=tuple(paper[:3]) + (255,))
    if accent_suffix and text.endswith(accent_suffix):
        draw.text((tx + tw - font_main.getlength(accent_suffix), ty), accent_suffix, font=font_main,
                  fill=tuple(orange[:3]) + (255,))

    total = n_frames / float(fps)
    for n in range(n_frames):
        t = n / float(fps)
        a_logo, a_text, a_out = smooth((t - 0.10) / 0.60), smooth((t - 0.90) / 0.60), smooth((total - t) / 0.60)
        if a_text >= 1:
            frame = full.copy()
        elif a_text > 0:
            frame = Image.blend(with_logo, full, a_text)
        else:
            frame = Image.blend(bg, with_logo, a_logo)
        if a_logo > 0:
            for mover in movers:
                path, fix, dot = mover["path"], mover["fix"], mover["dot"]
                sign = fix["front_direction"] or 1
                dist = fix["start_distance"] + sign * path["revs"] * path["length"] * travel(t, total)
                x, y, depth, visible = at_distance(path, dist)
                alpha = a_logo * visible * (0.82 + 0.18 * depth)
                if alpha <= 0.01:
                    continue
                speed = 1.0 - math.exp(-t / 0.6)
                trail = []
                for step, value in ((4, 14), (3, 30), (2, 52), (1, 80)):
                    gx, gy, _, _ = at_distance(path, dist - sign * step * 9 * k * speed)
                    trail.append((lx + gx * scale, ly + gy * scale, value))
                paint_dot(frame, front if depth < 0.5 and a_logo >= 1 else None, origin, lx + x * scale, ly + y * scale,
                          dot["r"] * scale * (0.74 + 0.26 * depth), alpha, dot["color"], trail)
        if a_out < 1:
            frame = Image.blend(bg, frame, a_out)
        frame.convert("RGB").save(os.path.join(frames_dir, "end_%04d.png" % n), compress_level=1)

    # QC images: fitted paths over the repaired lockup, and a strip of consecutive frames
    debug = Image.new("RGBA", lockup.size, (30, 30, 30, 255))
    debug.alpha_composite(clean)
    dd = ImageDraw.Draw(debug)
    for path in paths:
        dd.line([(p[0], p[1]) for p in path["pts"]] + [path["pts"][0][:2]], fill=(0, 255, 255, 255), width=1)
    for dot in dots:
        dd.ellipse((dot["x"] - dot["r"], dot["y"] - dot["r"], dot["x"] + dot["r"], dot["y"] + dot["r"]),
                   outline=(255, 0, 255, 255), width=2)
    debug.convert("RGB").save(os.path.join(qc_dir, "end_qc_paths.png"))
    picks = [i for i in (90, 91, 92, 93, 150, 210, 270, n_frames - 30) if 0 <= i < n_frames]
    crop = (lx - 40, ly - 40, lx + logo_w + 40, min(height, int(ty + asc + desc + 40)))
    cw, ch = (crop[2] - crop[0]) // 2, (crop[3] - crop[1]) // 2
    strip = Image.new("RGB", (cw * 4, ch * ((len(picks) + 3) // 4)))
    for idx, i in enumerate(picks):
        tile = Image.open(os.path.join(frames_dir, "end_%04d.png" % i)).crop(crop).resize((cw, ch), Image.LANCZOS)
        strip.paste(tile, ((idx % 4) * cw, (idx // 4) * ch))
    strip.save(os.path.join(qc_dir, "end_qc_strip.png"))

    return {
        "lockup_px": list(lockup.size), "logo_box": [lx, ly, lx + logo_w, ly + logo_h],
        "text_box": [int(tx), int(ty), int(tx + tw), int(ty + asc + desc)],
        "paths": [{"name": p["name"], "snapped_fraction": round(p["snapped"], 3),
                   "max_offset_px": round(p["max_offset"], 2), "length_px": round(p["length"], 1)} for p in paths],
        "dots": [{"x": round(m["dot"]["x"], 1), "y": round(m["dot"]["y"], 1), "r": round(m["dot"]["r"], 1),
                  "detected": m["dot"]["detected"], "orbit": m["path"]["name"],
                  "distance_to_path_px": m["fix"]["distance_to_path_px"],
                  "front_direction": m["fix"]["front_direction"], "thin_width": m["fix"]["thin_width"],
                  "front_widths": m["fix"]["front_widths"]} for m in movers],
        "qc_images": [os.path.join(qc_dir, "end_qc_paths.png"), os.path.join(qc_dir, "end_qc_strip.png")],
    }


def load_font(size):
    for path, style in (("/System/Library/Fonts/HelveticaNeue.ttc", "Medium"),
                        ("/System/Library/Fonts/Supplemental/Arial.ttf", None),
                        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", None)):
        if not os.path.exists(path):
            continue
        if style:
            for index in range(24):
                try:
                    f = ImageFont.truetype(path, size, index=index)
                except (OSError, IOError):
                    break
                if f.getname()[1].lower() == style.lower():
                    return f
        return ImageFont.truetype(path, size)
    sys.exit("no font found")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lockup", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--text", default="projectatom.ai")
    ap.add_argument("--text-size", type=int, default=46)
    args = ap.parse_args()
    frames_dir = os.path.join(args.out, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    report = render_frames(Image.open(args.lockup), frames_dir, 1920, 1080, args.fps, args.frames,
                           (14, 14, 14), (236, 236, 234), (245, 128, 37), args.text,
                           load_font(args.text_size), qc_dir=args.out)
    with open(os.path.join(args.out, "end-card-report.json"), "w") as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps(report, indent=2))
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(args.fps),
                    "-i", os.path.join(frames_dir, "end_%04d.png"), "-c:v", "libx264", "-crf", "16",
                    "-pix_fmt", "yuv420p", os.path.join(args.out, "end-card.mp4")], check=True)


if __name__ == "__main__":
    main()
