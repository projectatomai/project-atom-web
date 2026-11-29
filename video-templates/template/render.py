#!/usr/bin/env python3
"""Local Project ATOM film template. Uses a JSON edit plan and local assets."""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(HERE, "build")
SCENES = os.path.join(BUILD, "scenes")
GFX = os.path.join(BUILD, "gfx")

try:
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance
except ImportError:
    sys.exit("Pillow is required: python3 -m pip install pillow")

ARGS = None
PLAN = None
W = H = FPS = 0
SAFE_X = SAFE_Y = 0
COL = {}
PROBLEMS = []


def rp(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


def hexrgb(value, alpha=255):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4)) + (alpha,)


def run(cmd):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    if ARGS.dry_run or ARGS.check:
        return
    subprocess.run([str(c) for c in cmd], check=True)


# ---------------------------------------------------------------- fonts / text

_FONT_CACHE = {}


def font(role, size):
    key = (role, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    found = None
    for cand in PLAN["fonts"][role]:
        path = rp(cand["path"])
        if not os.path.exists(path):
            continue
        style = cand.get("style")
        try:
            if style and path.lower().endswith(".ttc"):
                for index in range(24):
                    try:
                        f = ImageFont.truetype(path, size, index=index)
                    except (OSError, IOError):
                        break
                    if f.getname()[1].lower() == style.lower():
                        found = f
                        break
                if found is None:
                    found = ImageFont.truetype(path, size, index=0)
            else:
                found = ImageFont.truetype(path, size)
        except (OSError, IOError):
            found = None
        if found is not None:
            break
    if found is None:
        PROBLEMS.append("no usable %s font found; using Pillow default" % role)
        found = ImageFont.load_default()
    _FONT_CACHE[key] = found
    return found


def text_width(text, fnt, tracking=0):
    return sum(fnt.getlength(ch) for ch in text) + tracking * max(len(text) - 1, 0) if tracking else fnt.getlength(text)


def check_safe(name, box):
    x0, y0, x1, y1 = box
    if x0 < SAFE_X or y0 < SAFE_Y or x1 > W - SAFE_X or y1 > H - SAFE_Y:
        PROBLEMS.append("%s outside safe margins: %s" % (name, [int(v) for v in box]))


def draw_text(draw, xy, text, fnt, fill, tracking=0, name="text"):
    """Draw text at top-left xy. Returns the bounding box and checks safe margins."""
    x, y = xy
    width = text_width(text, fnt, tracking)
    ascent, descent = fnt.getmetrics() if hasattr(fnt, "getmetrics") else (fnt.size, 0)
    if tracking:
        cx = x
        for ch in text:
            draw.text((cx, y), ch, font=fnt, fill=fill)
            cx += fnt.getlength(ch) + tracking
    else:
        draw.text((x, y), text, font=fnt, fill=fill)
    box = (x, y, x + width, y + ascent + descent)
    check_safe(name, box)
    return box


def blank(color=None):
    return Image.new("RGBA", (W, H), color if color else (0, 0, 0, 0))


def rounded_mask(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def save(img, name):
    path = os.path.join(GFX, name)
    if not ARGS.check:
        img.save(path)
    return path


def pill(draw, text, fnt, center_x, bottom, name, fg=None, bg=(14, 14, 14, 190), pad=(26, 14)):
    width = text_width(text, fnt)
    ascent, descent = fnt.getmetrics()
    height = ascent + descent
    x0 = center_x - width / 2 - pad[0]
    y0 = bottom - height - 2 * pad[1]
    box = (x0, y0, x0 + width + 2 * pad[0], bottom)
    check_safe(name, box)
    draw.rounded_rectangle(box, radius=18, fill=bg)
    draw.text((x0 + pad[0], y0 + pad[1]), text, font=fnt, fill=fg or hexrgb(COL["paper"]))


def label_layer(img):
    d = PLAN["disclosure"]
    if not d.get("illustrative_label"):
        return
    draw = ImageDraw.Draw(img)
    fnt = font("text", 22)
    text = d["text"]
    width = text_width(text, fnt, 2)
    box = (SAFE_X, SAFE_Y, SAFE_X + width + 28, SAFE_Y + 40)
    draw.rounded_rectangle(box, radius=10, fill=(14, 14, 14, 150))
    draw_text(draw, (SAFE_X + 14, SAFE_Y + 7), text, fnt, hexrgb(COL["paper"], 220), tracking=2, name="label")


def caption_png(scene_id, suffix, line, with_label=True, chip=False):
    img = blank()
    if with_label:
        label_layer(img)
    if line and PLAN["captions"]["burn_in"] and not ARGS.no_burn or chip:
        draw = ImageDraw.Draw(img)
        fnt = font("text", PLAN["captions"]["size_px"])
        fg = hexrgb(COL["ink"]) if chip else None
        bg = hexrgb(COL["orange"], 235) if chip else (14, 14, 14, 190)
        pill(draw, line, fnt, W / 2, H - PLAN["captions"]["bottom_px"], "caption:" + scene_id, fg=fg, bg=bg)
    return save(img, "%s_%s.png" % (scene_id, suffix))


# ---------------------------------------------------------------- ffmpeg scene builders

VENC = ["-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-r", "60"]
COVER = "fps=%d,scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1"


def seek(frame, fps):
    return "%.4f" % max(frame / float(fps) - 0.004, 0)


def still(path, dur):
    return ["-loop", "1", "-framerate", str(FPS), "-t", "%.4f" % (dur + 0.5), "-i", path]


def out_path(index, scene):
    return os.path.join(SCENES, "%02d_%s.mp4" % (index, scene["id"]))


def overlay_chain(base, layers, first_input):
    """layers: [(png, t_in or None, t_out)] -> (extra inputs, filter text, out label)."""
    inputs, parts, cur = [], [], base
    for n, (png, t_in, t_out) in enumerate(layers):
        inputs.append(png)
        enable = "" if t_in is None else ":enable='between(t,%.3f,%.3f)'" % (t_in, t_out)
        nxt = "o%d" % n
        parts.append("[%s][%d:v]overlay=0:0%s[%s]" % (cur, first_input + n, enable, nxt))
        cur = nxt
    return inputs, parts, cur


def probe_duration(path):
    """Video stream duration in seconds, or None if ffprobe is unavailable."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, check=True).stdout.strip()
        return float(out.splitlines()[0])
    except Exception:
        return None


def build_video_base(index, scene, src, src_sec, layers, trim_sec=None):
    """trim_sec: decode the clean take from its first frame and trim in the filter
    graph, so the first output frame is exactly the frame at trim_sec (no seek leak)."""
    dur = scene["frames"] / float(FPS)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    head = ""
    if trim_sec is None:
        cmd += ["-ss", src_sec]
    else:
        head = "trim=start=%.4f,setpts=PTS-STARTPTS," % trim_sec
        have = probe_duration(src)
        if have is not None and have + 0.5 / FPS < trim_sec + dur:
            PROBLEMS.append("%s: take is %.3fs, needs %.3fs; it would end on a held frame"
                            % (scene["id"], have, trim_sec + dur))
    cmd += ["-i", src]
    inputs, parts, last = overlay_chain("b", layers, 1)
    for png in inputs:
        cmd += still(png, dur)
    graph = ["[0:v]" + head + COVER % (FPS, W, H, W, H) + ",tpad=stop_mode=clone:stop_duration=1[b]"] + parts
    cmd += ["-filter_complex", ";".join(graph), "-map", "[%s]" % last, "-frames:v", scene["frames"]] + VENC
    run(cmd + [out_path(index, scene)])


def build_take(index, scene):
    v5 = rp(PLAN["source"]["v5"])
    sid = scene["id"]
    if "cues" in scene:
        layers = [(caption_png(sid, "label", None), None, None)]
        for n, cue in enumerate(scene["cues"]):
            layers.append((caption_png(sid, "cue%d" % n, cue["line"], with_label=False), cue["in_sec"], cue["out_sec"]))
        chip = scene.get("chip")
        if chip:
            layers.append((caption_png(sid, "chip", chip["text"], with_label=False, chip=True), chip["in_sec"], chip["out_sec"]))
    elif scene.get("plain"):
        layers = []
    else:
        layers = [(caption_png(sid, "cap", scene.get("line")), None, None)]
    if scene.get("take"):
        build_video_base(index, scene, rp(scene["take"]), None, layers, trim_sec=scene.get("take_in_sec", 0.0))
    else:
        frame = scene.get("picture_v5_frame", scene.get("v5_frame"))
        build_video_base(index, scene, v5, seek(frame, PLAN["source"]["v5_fps"]), layers)


def build_cutaway(index, scene):
    img = blank()
    label_layer(img)
    draw = ImageDraw.Draw(img)
    fnt = font("display", 84)
    text = scene.get("overlay_text", "")
    if text:
        y = H - SAFE_Y - 150
        draw_text(draw, (SAFE_X + 28, y + 3), text, fnt, (0, 0, 0, 150), name="cutaway-shadow")
        draw_text(draw, (SAFE_X + 24, y), text, fnt, hexrgb(COL["paper"]), name="cutaway:" + scene["id"])
    png = save(img, scene["id"] + "_text.png")
    insert = rp(scene["insert"])
    if os.path.exists(insert):
        src, src_sec = insert, "%.3f" % scene.get("insert_in_sec", 0)
        scene["_used"] = "custom insert"
    else:
        src, src_sec = rp(PLAN["source"]["v5"]), seek(scene["fallback_v5_frame"], PLAN["source"]["v5_fps"])
        scene["_used"] = "reference fallback (picture only)"
    build_video_base(index, scene, src, src_sec, [(png, None, None)])


def build_title(index, scene):
    img = blank(hexrgb(COL["ink"]))
    draw = ImageDraw.Draw(img)
    fnt = font("display", 104)
    text, accent = scene["text"], scene.get("accent_word", "")
    x = (W - text_width(text, fnt)) / 2
    y = H / 2 - 70
    draw_text(draw, (x, y), text, fnt, hexrgb(COL["paper"]), name="title")
    if accent and accent in text:
        ax = x + text_width(text[:text.index(accent)], fnt)
        draw.text((ax, y), accent, font=fnt, fill=hexrgb(COL["orange"]))
    png = save(img, "title.png")
    dur = scene["frames"] / float(FPS)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + still(png, dur)
    cmd += ["-vf", "fps=%d,format=yuv420p,fade=t=in:st=0:d=0.15" % FPS, "-frames:v", scene["frames"]] + VENC
    run(cmd + [out_path(index, scene)])


def fit_font(role, text, size, max_width, floor=22):
    while size > floor and text_width(text, font(role, size)) > max_width:
        size -= 1
    return font(role, size)


def build_grid(index, scene):
    with open(rp(scene["apps_json"])) as fh:
        apps = json.load(fh)
    if not 1 <= len(apps) <= 10:
        PROBLEMS.append("app grid expects 1 to 10 apps")
    assets = os.path.dirname(rp(scene["apps_json"]))
    base = blank(hexrgb(COL["ink"]))
    draw = ImageDraw.Draw(base)
    draw.rectangle((SAFE_X + 24, 118, SAFE_X + 24 + 72, 124), fill=hexrgb(COL["orange"]))
    draw_text(draw, (SAFE_X + 24, 144), scene["header"], font("display", 88), hexrgb(COL["paper"]), name="grid-header")
    base_png = save(base, "grid_base.png")

    cols, icon, pitch_x = 5, 172, 320
    x_first = (W - (cols - 1) * pitch_x) / 2.0
    rows_y = [340, 640]
    radius = int(icon * 0.225)
    tiles = []
    for n, app in enumerate(apps):
        row_count = min(cols, len(apps) - (n // cols) * cols)
        cx = (W - (row_count - 1) * pitch_x) / 2.0 + (n % cols) * pitch_x
        top = rows_y[(n // cols) % len(rows_y)]
        layer = blank()
        icon_path = os.path.join(assets, app["icon"])
        if os.path.exists(icon_path):
            art = Image.open(icon_path).convert("RGBA").resize((icon, icon), Image.LANCZOS)
        else:
            PROBLEMS.append("missing icon " + icon_path)
            art = Image.new("RGBA", (icon, icon), (60, 60, 60, 255))
        flat = Image.new("RGBA", (icon, icon), hexrgb(COL["ink"]))
        flat.alpha_composite(art)
        flat.putalpha(rounded_mask((icon, icon), radius))
        layer.alpha_composite(flat, (int(cx - icon / 2), top))
        fnt = fit_font("text", app["name"], 30, pitch_x - 28)
        lw = text_width(app["name"], fnt)
        draw_text(ImageDraw.Draw(layer), (cx - lw / 2, top + icon + 22), app["name"], fnt,
                  hexrgb(COL["paper"]), name="app-label:" + app["name"])
        tiles.append(save(layer, "grid_tile_%02d.png" % n))

    dur = scene["frames"] / float(FPS)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + still(base_png, dur)
    graph, cur = ["[0:v]fps=%d,format=rgba[g0]" % FPS], "g0"
    for n, png in enumerate(tiles):
        cmd += still(png, dur)
        t0 = (scene["first_pop_frame"] + n * scene["pop_step_frames"]) / float(FPS)
        graph.append("[%d:v]fps=%d,format=rgba,fade=t=in:st=%.3f:d=0.22:alpha=1[t%d]" % (n + 1, FPS, t0, n))
        graph.append("[%s][t%d]overlay=0:'if(lt(t,%.3f),18*(1-(t-%.3f)/0.22),0)':enable='gte(t,%.3f)'[g%d]"
                     % (cur, n, t0 + 0.22, t0, t0, n + 1))
        cur = "g%d" % (n + 1)
    graph.append("[%s]format=yuv420p[v]" % cur)
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-frames:v", scene["frames"]] + VENC
    run(cmd + [out_path(index, scene)])


def tile_box(slot):
    m = PLAN["mosaic_layout"]
    x = m["x0"] + (slot % m["cols"]) * (m["tile_w"] + m["gap"])
    y = m["y0"] + (slot // m["cols"]) * (m["tile_h"] + m["gap"])
    return x, y, m["tile_w"], m["tile_h"]


def build_mosaic(index, scene, earlier):
    m = PLAN["mosaic_layout"]
    v5 = rp(PLAN["source"]["v5"])
    v5_fps = PLAN["source"]["v5_fps"]
    size = (m["tile_w"], m["tile_h"])
    mask = rounded_mask(size, m["radius"])
    mask_png = save(mask, "mosaic_mask.png")
    bg = blank(hexrgb(COL["ink"]))
    draw = ImageDraw.Draw(bg)
    for slot in range(m["cols"] * m["rows"]):
        x, y, w, h = tile_box(slot)
        check_safe("mosaic-tile", (x, y, x + w, y + h))
        draw.rounded_rectangle((x, y, x + w, y + h), radius=m["radius"], outline=(255, 255, 255, 28), width=2)
    for prev in earlier:  # hold the last frame of each take that has already spoken
        still_png = os.path.join(GFX, "freeze_%s.png" % prev["id"])
        last = prev["v5_frame"] + prev["frames"] - 1
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", seek(last, v5_fps), "-i", v5,
             "-frames:v", "1", "-vf", "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (size + size),
             still_png])
        if os.path.exists(still_png):
            frame = ImageEnhance.Brightness(Image.open(still_png).convert("RGB")).enhance(0.62).convert("RGBA")
            frame.putalpha(mask)
            x, y, _, _ = tile_box(prev["slot"])
            bg.alpha_composite(frame, (x, y))
    bg_png = save(bg, "mosaic_bg_%s.png" % scene["id"])
    top = blank()
    label_layer(top)
    x, y, w, h = tile_box(scene["slot"])
    ImageDraw.Draw(top).rounded_rectangle((x - 3, y - 3, x + w + 3, y + h + 3), radius=m["radius"] + 3,
                                          outline=hexrgb(COL["orange"]), width=6)
    if PLAN["captions"]["burn_in"] and not ARGS.no_burn:
        pill(ImageDraw.Draw(top), scene["line"], font("text", PLAN["captions"]["size_px"]), W / 2,
             H - PLAN["captions"]["bottom_px"], "caption:" + scene["id"])
    top_png = save(top, "mosaic_top_%s.png" % scene["id"])
    dur = scene["frames"] / float(FPS)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", seek(scene["v5_frame"], v5_fps), "-i", v5]
    cmd += still(bg_png, dur) + still(mask_png, dur) + still(top_png, dur)
    graph = [
        "[0:v]" + COVER % (FPS, w, h, w, h) + ",tpad=stop_mode=clone:stop_duration=1,format=rgba[t]",
        "[2:v]fps=%d,format=gray[m]" % FPS,
        "[t][m]alphamerge[tm]",
        "[1:v]fps=%d,format=rgba[bg]" % FPS,
        "[bg][tm]overlay=%d:%d[b]" % (x, y),
        "[b][3:v]overlay=0:0,format=yuv420p[v]",
    ]
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-frames:v", scene["frames"]] + VENC
    run(cmd + [out_path(index, scene)])


def load_lockup(path):
    try:
        return Image.open(path).convert("RGBA")
    except Exception:  # Pillow built without WebP: let ffmpeg decode it
        png = os.path.join(GFX, "lockup_src.png")
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", path, png])
        return Image.open(png).convert("RGBA") if os.path.exists(png) else None


def build_end_animated(index, scene):
    """Orbit-dot end card from out/end_card.py: PNG frames, then one encode."""
    sys.path.insert(0, HERE)
    import end_card
    frames_dir = os.path.join(GFX, "end_frames")
    if not (ARGS.check or ARGS.dry_run):
        logo = load_lockup(rp(scene["logo"]))
        if logo is None:
            sys.exit("could not read the official lockup: " + scene["logo"])
        scene["_end_card"] = end_card.render_frames(
            logo, frames_dir, W, H, FPS, scene["frames"], hexrgb(COL["ink"]), hexrgb(COL["paper"]),
            hexrgb(COL["orange"]), scene["text"], font(scene.get("text_role", "text"), scene.get("text_size", 46)),
            accent_suffix=scene.get("accent_suffix"), logo_w=scene.get("logo_w", 720), qc_dir=BUILD)
        for name, box in (("lockup", scene["_end_card"]["logo_box"]), ("end-text", scene["_end_card"]["text_box"])):
            check_safe(name, box)
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-framerate", FPS,
         "-i", os.path.join(frames_dir, "end_%04d.png"), "-frames:v", scene["frames"]] + VENC
        + [out_path(index, scene)])


def build_end(index, scene):
    if scene.get("orbit_animation"):
        return build_end_animated(index, scene)
    ink = save(blank(hexrgb(COL["ink"])), "end_bg.png")
    logo_layer, text_layer = blank(), blank()
    logo = load_lockup(rp(scene["logo"]))
    logo_w = 720
    logo_bottom = H / 2 + 60
    if logo is not None:
        logo_h = int(logo.size[1] * logo_w / float(logo.size[0]))
        logo = logo.resize((logo_w, logo_h), Image.LANCZOS)
        top = int(H / 2 - logo_h / 2 - 50)
        logo_layer.alpha_composite(logo, (int((W - logo_w) / 2), top))
        logo_bottom = top + logo_h
        check_safe("lockup", ((W - logo_w) / 2, top, (W + logo_w) / 2, logo_bottom))
    elif not (ARGS.dry_run or ARGS.check):
        sys.exit("could not read the official lockup: " + scene["logo"])
    fnt = font(scene.get("text_role", "text"), scene.get("text_size", 34))
    tracking = scene.get("text_tracking", 5)
    tw = text_width(scene["text"], fnt, tracking)
    tx, ty = (W - tw) / 2, logo_bottom + 56
    end_draw = ImageDraw.Draw(text_layer)
    draw_text(end_draw, (tx, ty), scene["text"], fnt, hexrgb(COL["paper"], scene.get("text_alpha", 215)),
              tracking=tracking, name="end-text")
    accent = scene.get("accent_suffix")
    if accent and scene["text"].endswith(accent) and not tracking:
        ax = tx + fnt.getlength(scene["text"]) - fnt.getlength(accent)
        end_draw.text((ax, ty), accent, font=fnt, fill=hexrgb(COL["orange"]))
    logo_png, text_png = save(logo_layer, "end_logo.png"), save(text_layer, "end_text.png")
    dur = scene["frames"] / float(FPS)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"] + still(ink, dur) + still(logo_png, dur) + still(text_png, dur)
    graph = [
        "[0:v]fps=%d,format=rgba[bg]" % FPS,
        "[1:v]fps=%d,format=rgba,fade=t=in:st=0.10:d=0.60:alpha=1[lg]" % FPS,
        "[2:v]fps=%d,format=rgba,fade=t=in:st=0.90:d=0.60:alpha=1[tx]" % FPS,
        "[bg][lg]overlay=0:0[a]",
        "[a][tx]overlay=0:0,fade=t=out:st=%.3f:d=0.60,format=yuv420p[v]" % (dur - 0.6),
    ]
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-frames:v", scene["frames"]] + VENC
    run(cmd + [out_path(index, scene)])


# ---------------------------------------------------------------- timeline, captions, audio

def layout(scenes):
    cursor = 0
    for scene in scenes:
        scene["start"] = cursor
        cursor += scene["frames"]
    if cursor != PLAN["format"]["total_frames"]:
        PROBLEMS.append("timeline is %d frames, plan says %d" % (cursor, PLAN["format"]["total_frames"]))
    return cursor


def stamp(sec, sep):
    ms = int(round(sec * 1000))
    return "%02d:%02d:%02d%s%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, sep, ms % 1000)


def cues(scenes):
    out = []
    for scene in scenes:
        t0 = scene["start"] / float(FPS)
        if "cues" in scene:
            for cue in scene["cues"]:
                out.append((t0 + cue["in_sec"], t0 + cue["out_sec"], scene["speaker"], cue["line"]))
        elif scene.get("line"):
            out.append((t0, t0 + scene["frames"] / float(FPS), scene["speaker"], scene["line"]))
    return out


def write_captions(scenes):
    items = cues(scenes)
    with open(os.path.join(BUILD, "captions.vtt"), "w") as fh:
        fh.write("WEBVTT\n\n")
        for a, b, who, line in items:
            fh.write("%s --> %s\n<v %s>%s\n\n" % (stamp(a, "."), stamp(b, "."), who, line))
    with open(os.path.join(BUILD, "captions.srt"), "w") as fh:
        for n, (a, b, who, line) in enumerate(items, 1):
            fh.write("%d\n%s --> %s\n%s\n\n" % (n, stamp(a, ","), stamp(b, ","), line))


def audio_spans(scenes, final):
    """Merge takes that are contiguous in v5 so no fade lands inside an original run."""
    spans = []
    for scene in scenes:
        if scene["type"] in ("take", "mosaic") and "v5_frame" in scene:
            frame, kind = scene["v5_frame"], "dialogue"
        elif "audio_v5_frame" in scene and not final:
            frame, kind = scene["audio_v5_frame"], "music_only"
        else:
            continue
        last = spans[-1] if spans else None
        if last and last["kind"] == kind and last["v5"] + last["n"] == frame and last["start"] + last["n"] == scene["start"]:
            last["n"] += scene["frames"]
        else:
            spans.append({"kind": kind, "v5": frame, "n": scene["frames"], "start": scene["start"]})
    return spans


def build_audio(scenes, total_frames, final):
    a = PLAN["audio"]
    v5 = rp(PLAN["source"]["v5"])
    v5_fps = float(PLAN["source"]["v5_fps"])
    stem, music = rp(a["dialogue_stem"]), rp(a["music"])
    total = total_frames / float(FPS)
    fade = a["join_fade_ms"] / 1000.0
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    graph, labels = [], []
    for n, span in enumerate(audio_spans(scenes, final)):
        src = stem if (final and span["kind"] == "dialogue") else v5
        dur = span["n"] / v5_fps
        cmd += ["-ss", "%.4f" % (span["v5"] / v5_fps), "-t", "%.4f" % dur, "-i", src]
        out_fade = 1.2 if span["kind"] == "music_only" and span["start"] + span["n"] == total_frames else fade
        graph.append("[%d:a]aresample=48000,aformat=channel_layouts=stereo,afade=t=in:st=0:d=%.3f,"
                     "afade=t=out:st=%.3f:d=%.3f,adelay=delays=%d:all=1[s%d]"
                     % (n, fade, max(dur - out_fade, 0), out_fade, int(round(span["start"] * 1000.0 / FPS)), n))
        labels.append("[s%d]" % n)
    count = len(labels)
    graph.append("%samix=inputs=%d:normalize=0:duration=longest,apad,atrim=0:%.4f[dlg]" % ("".join(labels), count, total))
    if final or os.path.exists(music):
        cmd += ["-ss", "%.4f" % a["music_start_sec"], "-t", "%.4f" % total, "-i", music]
        graph.append("[%d:a]aresample=48000,aformat=channel_layouts=stereo,volume=%ddB,"
                     "afade=t=out:st=%.3f:d=1.5[mus]" % (count, a["music_gain_db"], total - 1.5))
        graph.append("[dlg]asplit=2[d1][d2]")
        graph.append("[mus][d2]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[duck]")
        graph.append("[d1][duck]amix=inputs=2:normalize=0:duration=first[mix]")
    else:
        graph.append("[dlg]anull[mix]")
    graph.append("[mix]loudnorm=I=%d:TP=-1.5:LRA=11,aresample=48000[a]" % a["loudness_lufs"])
    wav = os.path.join(BUILD, "audio.wav")
    run(cmd + ["-filter_complex", ";".join(graph), "-map", "[a]", "-c:a", "pcm_s16le", wav])
    return wav


def gray_frames(cmd_tail, count):
    """Decode `count` 64x36 gray frames; returns a list of bytes objects."""
    size = 64 * 36
    vf = "fps=%d,scale=64:36:force_original_aspect_ratio=increase,crop=64:36,format=gray" % FPS
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"] + cmd_tail[0] + [
        "-vf", cmd_tail[1] + vf, "-frames:v", str(count), "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return [raw[i * size:(i + 1) * size] for i in range(len(raw) // size)]


def align_takes(scenes):
    """Match each clean take to the picture v5 actually published, so lip sync equals v5.

    v5's picture cuts sit 0-5 frames after its nominal segment starts. For every take this
    compares one v5 frame from well inside the shot (nominal start + 16 frames) with the
    take's frames around the planned in-point, and shifts take_in_sec to the best match.
    """
    probe, span = 16, 8
    v5 = rp(PLAN["source"]["v5"])
    v5_fps = float(PLAN["source"]["v5_fps"])
    rows = []
    for scene in scenes:
        if not scene.get("take") or "v5_frame" not in scene or scene["frames"] <= probe + 6:
            continue
        planned = scene.get("take_in_sec", 0.0)
        first = max(planned + (probe - span) / float(FPS), 0.0)
        try:
            ref = gray_frames((["-ss", "%.4f" % ((scene["v5_frame"] + probe) / v5_fps), "-i", v5], ""), 1)[0]
            cands = gray_frames((["-i", rp(scene["take"])], "trim=start=%.4f,setpts=PTS-STARTPTS," % first),
                                2 * span + 1)
            scores = [sum(abs(a - b) for a, b in zip(ref, c)) / float(len(ref)) for c in cands]
        except Exception as exc:
            rows.append({"id": scene["id"], "error": str(exc)[:120]})
            continue
        best = min(range(len(scores)), key=scores.__getitem__)
        best_in = first + best / float(FPS) - probe / float(FPS)
        zero = int(round((planned - (first - (probe - span) / float(FPS) + 0.0)) * FPS)) + span
        zero = min(max(zero, 0), len(scores) - 1)
        applied = best_in >= 0 and scores[best] < 0.8 * scores[zero]
        rows.append({"id": scene["id"], "planned_in": planned, "matched_in": round(best_in, 4),
                     "shift_frames": int(round((best_in - planned) * FPS)), "score_planned": round(scores[zero], 2),
                     "score_matched": round(scores[best], 2), "applied": bool(applied)})
        if applied:
            scene["take_in_sec"] = round(best_in, 4)
    return rows


def cut_qc(video, scenes):
    """Scene-detect the assembled picture and flag any image jump that is not a planned cut."""
    import re
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-i", video, "-vf", "select='gt(scene,0.25)',showinfo",
                           "-an", "-f", "null", "-"], capture_output=True, text=True)
    found = [float(m) for m in re.findall(r"pts_time:([0-9.]+)", proc.stderr)]
    planned = [s["start"] / float(FPS) for s in scenes]
    tol = 0.6 / FPS
    stray = [round(t, 4) for t in found if min(abs(t - p) for p in planned) > tol]
    return {"detected": [round(t, 4) for t in found], "planned": [round(p, 4) for p in planned],
            "unplanned_jumps": stray, "pass": not stray}


# ---------------------------------------------------------------- main

def main():
    global BUILD, SCENES, GFX
    global ARGS, PLAN, W, H, FPS, SAFE_X, SAFE_Y, COL
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", default=os.path.join(HERE, "edit-plan.json"))
    ap.add_argument("--check", action="store_true", help="validate only; writes nothing")
    ap.add_argument("--dry-run", action="store_true", help="print ffmpeg commands without running them")
    ap.add_argument("--final", action="store_true", help="require dialogue stem and music bed")
    ap.add_argument("--no-burn", action="store_true", help="do not burn captions into picture")
    ap.add_argument("--out", default=BUILD, help="output directory (default out/build); use a new one for a revision")
    ARGS = ap.parse_args()
    BUILD = os.path.abspath(ARGS.out)
    SCENES = os.path.join(BUILD, "scenes")
    GFX = os.path.join(BUILD, "gfx")
    with open(ARGS.plan) as fh:
        PLAN = json.load(fh)
    W, H, FPS = PLAN["format"]["width"], PLAN["format"]["height"], PLAN["format"]["fps"]
    VENC[-1] = str(FPS)
    SAFE_X, SAFE_Y = PLAN["safe_margin_px"]["x"], PLAN["safe_margin_px"]["y"]
    COL = PLAN["colors"]
    scenes = PLAN["scenes"]
    total_frames = layout(scenes)

    v5 = rp(PLAN["source"]["v5"])
    if not os.path.exists(v5):
        PROBLEMS.append("missing source " + v5)
    if not os.path.exists(rp("assets/atom-lockup.webp")):
        PROBLEMS.append("missing official lockup assets/atom-lockup.webp")
    if not ARGS.check and shutil.which("ffmpeg") is None:
        PROBLEMS.append("ffmpeg not found on PATH")
    if ARGS.final:
        for key in ("dialogue_stem", "music"):
            if not os.path.exists(rp(PLAN["audio"][key])):
                PROBLEMS.append("--final needs " + PLAN["audio"][key])
    if PROBLEMS and not (ARGS.check or ARGS.dry_run):
        sys.exit("cannot render:\n  " + "\n  ".join(PROBLEMS))

    if not ARGS.check:
        for folder in (BUILD, SCENES, GFX):
            os.makedirs(folder, exist_ok=True)
        write_captions(scenes)

    alignment = None
    if PLAN.get("auto_align") and not (ARGS.check or ARGS.dry_run):
        alignment = align_takes(scenes)
        print(json.dumps(alignment, indent=1))

    mosaic_seen = []
    for index, scene in enumerate(scenes):
        kind = scene["type"]
        if kind == "take":
            build_take(index, scene)
        elif kind == "cutaway":
            build_cutaway(index, scene)
        elif kind == "title":
            build_title(index, scene)
        elif kind == "grid":
            build_grid(index, scene)
        elif kind == "mosaic":
            build_mosaic(index, scene, list(mosaic_seen))
            mosaic_seen.append(scene)
        elif kind == "end":
            build_end(index, scene)
        else:
            PROBLEMS.append("unknown scene type " + kind)

    if PROBLEMS:
        print("\nPROBLEMS:\n  " + "\n  ".join(PROBLEMS))
        if not ARGS.dry_run:
            sys.exit(1)
    if ARGS.check:
        print("check ok: %d scenes, %d frames, %.3fs" % (len(scenes), total_frames, total_frames / float(FPS)))
        return

    concat = os.path.join(BUILD, "concat.txt")
    with open(concat, "w") as fh:
        for index, scene in enumerate(scenes):
            fh.write("file '%s'\n" % out_path(index, scene))
    video = os.path.join(BUILD, "video.mp4")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat, "-c", "copy", video])
    wav = build_audio(scenes, total_frames, ARGS.final)
    name = "ask-anybody-remake%s.mp4" % ("" if ARGS.final else "-draft")
    final_path = os.path.join(BUILD, name)
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-i", wav, "-c:v", "copy",
         "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", final_path])
    qc = cut_qc(video, scenes) if not ARGS.dry_run else None
    report = {
        "cut_qc": qc,
        "take_alignment": alignment,
        "end_card": next((s.get("_end_card") for s in scenes if s["type"] == "end"), None),
        "output": final_path,
        "executed": not ARGS.dry_run,
        "audio_mode": "final (dialogue stem + music bed)" if ARGS.final else "draft (v5 mixdown audio)",
        "frames": total_frames,
        "cutaways": dict((s["id"], s.get("_used")) for s in scenes if s["type"] == "cutaway"),
    }
    with open(os.path.join(BUILD, "render-report.json"), "w") as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
