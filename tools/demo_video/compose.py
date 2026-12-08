"""Compose the demo video from the frames written by rhino_shots.py.

    python3 tools/demo_video/compose.py                  # -> video/kintaro_demo.mp4
    python3 tools/demo_video/compose.py --preview 12.5   # one frame at t=12.5 s -> video/preview.png

Needs Pillow and an ffmpeg binary (FFMPEG env var, imageio-ffmpeg, or ffmpeg on PATH).
No audio: captions only.
"""
import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
F = os.path.join(REPO, "video", "frames")
W, H, FPS = 1920, 1080, 30
XF = 0.5                                   # crossfade between segments (s)
ACCENT = (232, 116, 59)
DARK = (22, 24, 27)
REPO_URL = "github.com/iaac-maai/Kintaro_Sneha_Breno"
ROOMS = ["Living room", "Kitchen", "Dining room", "Bedroom 1", "Bedroom 2", "Bedroom 3",
         "Bathroom"]
SEEDS = [3, 46, 25, 2, 6, 11]
SITE_SEEDS = [0, 4, 9, 13]
ROOFS = [("flat", "Flat roof with parapet"), ("mono", "Mono-pitch, 10°"),
         ("gable", "Gable, 35°"), ("hip", "Hip, 30°")]

AVENIR = "/System/Library/Fonts/Avenir Next.ttc"


def font(size, weight="Regular"):
    idx = {"Bold": 0, "Demi": 2, "Medium": 5, "Regular": 7, "Heavy": 8, "Light": 10}[weight]
    try:
        return ImageFont.truetype(AVENIR, size, index=idx)
    except Exception:
        return ImageFont.load_default()


# ------------------------------------------------------------------ image helpers
_cache = {}


def load(path, size=None):
    key = (path, size)
    if key not in _cache:
        if len(_cache) > 60:
            _cache.clear()
        im = Image.open(path).convert("RGB")
        if size:
            im = im.resize(size, Image.LANCZOS)
        _cache[key] = im
    return _cache[key]


def fit(path):
    im = load(path)
    return im if im.size == (W, H) else load(path, (W, H))


def kenburns(im, u, z0=1.0, z1=1.06, cx=0.5, cy=0.5):
    """Slow zoom: u in 0..1."""
    e = 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, u)))
    z = z0 + (z1 - z0) * e
    w, h = W / z, H / z
    x0 = (W - w) * cx
    y0 = (H - h) * cy
    return im.crop((int(x0), int(y0), int(x0 + w), int(y0 + h))).resize((W, H), Image.BILINEAR)


def blend(a, b, alpha):
    if alpha <= 0:
        return a
    if alpha >= 1:
        return b
    return Image.blend(a, b, alpha)


def ease(u):
    u = max(0.0, min(1.0, u))
    return 0.5 - 0.5 * math.cos(math.pi * u)


def seq(t, items, each, xf=0.4):
    """items shown one after the other for `each` s with crossfades: returns (i, j, alpha)."""
    i = min(int(t // each), len(items) - 1)
    local = t - i * each
    if i < len(items) - 1 and local > each - xf:
        return i, i + 1, ease((local - (each - xf)) / xf)
    return i, i, 0.0


# ------------------------------------------------------------------ overlays
def rounded_mask(size, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), r, fill=255)
    return m


def inset(frame, path, alpha=1.0, width=620, label="GRASSHOPPER"):
    """Grasshopper canvas picture-in-picture, bottom right."""
    if alpha <= 0 or not os.path.isfile(path):
        return frame
    src = load(path)
    h = int(src.height * width / float(src.width))
    im = load(path, (width, h))
    x, y = W - width - 48, H - h - 48
    base = frame.convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x + 6, y + 10, x + width + 6, y + h + 10), 14,
                                         fill=(0, 0, 0, 110))
    sh = sh.filter(ImageFilter.GaussianBlur(12))
    border = Image.new("RGBA", (width + 6, h + 6), (255, 255, 255, 255))
    layer.paste(border, (x - 3, y - 3), rounded_mask(border.size, 15))
    layer.paste(im.convert("RGBA"), (x, y), rounded_mask((width, h), 12))
    d = ImageDraw.Draw(layer)
    f = font(19, "Demi")
    tw = d.textlength(label, font=f)
    d.rounded_rectangle((x, y - 40, x + tw + 28, y - 10), 8, fill=(30, 32, 36, 230))
    d.text((x + 14, y - 37), label, font=f, fill=(140, 200, 90))
    comp = Image.alpha_composite(Image.alpha_composite(base, _fade(sh, alpha)), _fade(layer, alpha))
    return comp.convert("RGB")


def _fade(layer, alpha):
    if alpha >= 1:
        return layer
    a = layer.split()[3].point(lambda v: int(v * alpha))
    out = layer.copy()
    out.putalpha(a)
    return out


def caption(frame, step, text, alpha=1.0, sub=None):
    """Lower-third caption, bottom left."""
    if alpha <= 0:
        return frame
    base = frame.convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f1, f2, f3 = font(20, "Demi"), font(40, "Demi"), font(26, "Regular")
    w = max(d.textlength(text, font=f2), d.textlength(sub or "", font=f3),
            d.textlength(step, font=f1)) + 56
    h = 128 if sub else 92
    x, y = 48, H - 48 - h
    d.rounded_rectangle((x, y, x + w, y + h), 12, fill=(18, 19, 22, 200))
    d.rectangle((x, y + 14, x + 5, y + h - 14), fill=ACCENT + (255,))
    d.text((x + 28, y + 12), step, font=f1, fill=ACCENT + (255,))
    d.text((x + 28, y + 34), text, font=f2, fill=(255, 255, 255, 255))
    if sub:
        d.text((x + 28, y + 86), sub, font=f3, fill=(200, 200, 200, 255))
    return Image.alpha_composite(base, _fade(layer, alpha)).convert("RGB")


def tag(frame, text, alpha=1.0):
    """Small chip top-left (e.g. the current seed)."""
    if alpha <= 0:
        return frame
    base = frame.convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(34, "Demi")
    tw = d.textlength(text, font=f)
    d.rounded_rectangle((48, 48, 48 + tw + 40, 112), 12, fill=(18, 19, 22, 210))
    d.text((68, 56), text, font=f, fill=(255, 255, 255, 255))
    return Image.alpha_composite(base, _fade(layer, alpha)).convert("RGB")


def card_alpha(t, dur, fade=0.5):
    return ease(t / fade) * ease((dur - t) / fade)


# ------------------------------------------------------------------ segments
def p(*a):
    return os.path.join(F, *a)


def seg_title(t, dur):
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    a = ease((t - 0.3) / 1.0)
    col = tuple(int(DARK[i] + (255 - DARK[i]) * a) for i in range(3))
    f1 = font(190, "Bold")
    tw = d.textlength("Kintaro", font=f1)
    d.text(((W - tw) / 2, H / 2 - 170), "Kintaro", font=f1, fill=col)
    b = ease((t - 1.0) / 1.0)
    lw = 220 * b
    d.rectangle((W / 2 - lw, H / 2 + 70, W / 2 + lw, H / 2 + 74), fill=ACCENT)
    f2 = font(42, "Regular")
    s = "HouseGen  ·  a generative house in Grasshopper"
    sw = d.textlength(s, font=f2)
    c2 = tuple(int(DARK[i] + (210 - DARK[i]) * b) for i in range(3))
    d.text(((W - sw) / 2, H / 2 + 100), s, font=f2, fill=c2)
    return im


def seg_end(t, dur):
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    a = ease(t / 0.8)
    f1 = font(150, "Bold")
    tw = d.textlength("Kintaro", font=f1)
    col = tuple(int(DARK[i] + (255 - DARK[i]) * a) for i in range(3))
    d.text(((W - tw) / 2, H / 2 - 210), "Kintaro", font=f1, fill=col)
    d.rectangle((W / 2 - 180 * a, H / 2 - 10, W / 2 + 180 * a, H / 2 - 6), fill=ACCENT)
    f2, f3 = font(46, "Demi"), font(32, "Regular")
    for txt, f, y, c in ((REPO_URL, f2, H / 2 + 30, (255, 255, 255)),
                         ("HouseGen + HouseSite  ·  Rhino 8  ·  Grasshopper  ·  "
                          "Ladybug", f3, H / 2 + 110, (170, 170, 170)),
                         ("IAAC  ·  MaAI Hackathon", f3, H / 2 + 160, (170, 170, 170))):
        b = ease((t - 0.6) / 0.8)
        cc = tuple(int(DARK[i] + (c[i] - DARK[i]) * b) for i in range(3))
        sw = d.textlength(txt, font=f)
        d.text(((W - sw) / 2, y), txt, font=f, fill=cc)
    return im


def seg_input(t, dur):
    im = kenburns(fit(p("01_input", "view_curve.png")), t / dur, 1.0, 1.04, 0.36, 0.3)
    half = dur / 2.0
    ga = 1.0 - ease((t - half + 0.3) / 0.6)
    im = inset(im, p("01_input", "gh_site.png"), ease((t - 0.6) / 0.5) * ga, width=820)
    im = inset(im, p("01_input", "gh_housegen.png"), ease((t - half) / 0.5), width=430)
    if t < half:
        return caption(im, "01  INPUT", "Draw any closed curve in Rhino",
                       ease((t - 0.3) / 0.5), "plot, house outline and entry point")
    return caption(im, "01  INPUT", "Plug it into HouseSite, then HouseGen", 1.0,
                   "set one curve on 'House outline'")


def manifest():
    try:
        return json.load(open(p("manifest.json")))
    except Exception:
        return {}


_SM = {}


def seed_metrics():
    if not _SM:
        for row in manifest().get("03_seeds", {}).get("seeds", []):
            if len(row) > 2:
                _SM[row[0]] = row[2]
    return _SM


def stats(frame, rows, alpha=1.0, widths=None):
    """Numbers card, top right (values from the HouseGen report)."""
    if alpha <= 0:
        return frame
    base = frame.convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    fl, fv = font(22, "Medium"), font(40, "Demi")
    widths = widths or [230] * len(rows)
    w = sum(widths) + 24
    x0, y0 = W - 48 - w, 48
    d.rounded_rectangle((x0, y0, x0 + w, y0 + 104), 12, fill=(18, 19, 22, 210))
    for k, (lab, val) in enumerate(rows):
        x = x0 + 24 + sum(widths[:k])
        d.text((x, y0 + 14), lab.upper(), font=fl, fill=ACCENT + (255,))
        col = (255, 255, 255, 255)
        if lab == "Warnings" and val != "0":
            col = (255, 214, 150, 255)
        d.text((x, y0 + 44), val, font=fv, fill=col)
    return Image.alpha_composite(base, _fade(layer, alpha)).convert("RGB")


def seg_edit(t, dur):
    fs = sorted(glob.glob(p("01b_edit", "f*.png")))
    if not fs:
        return Image.new("RGB", (W, H), DARK)
    # hold the untouched plan, then step through the re-solves (no blending: two different
    # layouts cross-faded read as mush; hard cuts read like the live canvas)
    u = max(0.0, min(1.0, (t - 1.0) / (dur - 2.0))) * (len(fs) - 1)
    i = int(round(u))
    im = fit(fs[i])
    rows = manifest().get("01b_edit", {}).get("frames", [])
    if rows:
        r = rows[min(len(rows) - 1, int(round(u)))]
        im = stats(im, [("Footprint", "%.1f m²" % (r[1] or 0)),
                        ("Usable area", "%.1f m²" % (r[2] or 0))])
    im = inset(im, p("01b_edit", "gh_outline.png"), ease((t - 0.4) / 0.5), width=700)
    return caption(im, "01  INPUT", "Pull the curve, the plan follows", 1.0,
                   "HouseGen re-solves the rooms on every change")


BUILD = [("a_outline", "Walls follow the outline", "external walls offset from the curve"),
         ("b_rooms", "Rooms packed to RIBA sizes", "3 bedrooms, living, kitchen, dining, bath"),
         ("c_openings", "Doors and windows", "front door at the entry, garden door to the patio"),
         ("d_structure", "Preliminary RC frame", "columns at junctions, spans ≤ 6 m"),
         ("e_site", "Site: path, patio, pool, parking", "paths routed to the real doors")]


def seg_build(t, dur):
    each = dur / len(BUILD)
    i, j, a = seq(t, BUILD, each, 0.5)
    im = blend(fit(p("02_build", BUILD[i][0] + ".png")), fit(p("02_build", BUILD[j][0] + ".png")), a)
    im = inset(im, p("02_build", "gh_house.png"), ease((t - 0.3) / 0.5), width=430)
    k = j if a > 0.5 else i
    return caption(im, "02  GENERATE  %d/5" % (k + 1), BUILD[k][1], 1.0, BUILD[k][2])


def seg_seeds(t, dur):
    each = dur / (len(SEEDS) + 0.6)           # the last (hero) seed holds a little longer
    i, j, a = seq(t, SEEDS, each, 0.3)
    im = blend(fit(p("03_seeds", "seed_%02d.png" % SEEDS[i])),
               fit(p("03_seeds", "seed_%02d.png" % SEEDS[j])), a)
    k = j if a > 0.5 else i
    im = inset(im, p("03_seeds", "gh_seed_%02d.png" % SEEDS[k]), 1.0, width=800)
    hero = k == len(SEEDS) - 1
    im = tag(im, "seed %d%s" % (SEEDS[k], "  —  chosen" if hero else ""))
    m = seed_metrics().get(SEEDS[k])
    if m:
        st = m.get("status", "")
        im = stats(im, [("Front door into", m.get("door", "?")),
                        ("Living room", "%.1f m²" % m.get("living", 0)),
                        ("Warnings", "%d" % m.get("warnings", 0))],
                   widths=(330, 230, 190))
    return caption(im, "03  SEEDS", "Same brief, new seed, new plan", 1.0,
                   "seed 11 kept: front door opens into the entrance hall"
                   if hero else "one slider, a different valid layout each time")


def seg_footprints(t, dur):
    each = dur / len(SITE_SEEDS)
    i, j, a = seq(t, SITE_SEEDS, each, 0.25)
    im = blend(fit(p("04_footprints", "site_%02d.png" % SITE_SEEDS[i])),
               fit(p("04_footprints", "site_%02d.png" % SITE_SEEDS[j])), a)
    k = j if a > 0.5 else i
    im = inset(im, p("04_footprints", "gh_site_%02d.png" % SITE_SEEDS[k]), 1.0, width=760)
    im = tag(im, "site seed %d" % SITE_SEEDS[k])
    return caption(im, "04  NO OUTLINE?", "HouseSite grows its own footprint", 1.0,
                   "outline cleared: area + site seed drive the shape")


def seg_roofs(t, dur):
    each = dur / len(ROOFS)
    i, j, a = seq(t, ROOFS, each, 0.35)

    def frame(k, tt):
        fs = sorted(glob.glob(p("05_roofs", ROOFS[k][0], "f*.png")))
        n = int(max(0, min(len(fs) - 1, tt * FPS * len(fs) / (each * FPS))))
        return fit(fs[n])
    im = frame(i, t - i * each)
    if a > 0:
        im = blend(im, frame(j, 0), a)
    k = j if a > 0.5 else i
    im = inset(im, p("05_roofs", "gh_%s.png" % ROOFS[k][0]), 1.0, width=540)
    return caption(im, "05  ROOF", ROOFS[k][1], 1.0, "roof_type value list + roof_pitch slider")


def seg_sun(t, dur):
    fs = sorted(glob.glob(p("06_sun", "orbit", "f*.png")))
    u = t / dur * (len(fs) - 1)
    i = int(u)
    a = u - i
    im = fit(fs[i])
    if a > 0.01 and i + 1 < len(fs):
        im = blend(im, fit(fs[i + 1]), a)
    ga = ease((t - 0.4) / 0.5) * (1.0 - ease((t - (dur - 2.0)) / 0.6))
    im = inset(im, p("06_sun", "gh_ladybug.png"), ga, width=560, label="LADYBUG")
    return caption(im, "06  SUN", "Ladybug: sun path + direct sun hours",
                   1.0 - ease((t - (dur - 1.2)) / 0.6),
                   "Barcelona, 21 March  ·  ground and façades")


def render_path(name):
    return p("07_renders", name.replace(" ", "_") + ".png")


def seg_morph(t, dur):
    fs = sorted(glob.glob(p("06_sun", "orbit", "f*.png")))
    a = ease((t - 0.3) / (dur - 0.8))
    im = blend(fit(fs[-1]), fit(render_path("Exterior 1 - garden")), a)
    return caption(im, "07  RENDER", "Same camera, raytraced", ease((t - 1.0) / 0.6),
                   "HouseRender bakes materials, sun and named views")


EXT = [("Exterior 1 - garden", "Garden side", (0.5, 0.55)),
       ("Exterior 2 - street", "Street side", (0.5, 0.5)),
       ("Exterior 3 - aerial", "Aerial", (0.5, 0.5))]


def seg_exteriors(t, dur):
    each = dur / len(EXT)
    i, j, a = seq(t, EXT, each, 0.6)

    def fr(k, tt):
        return kenburns(fit(render_path(EXT[k][0])), tt / (each + 1.0), 1.0, 1.07, *EXT[k][2])
    im = fr(i, t - i * each + (0 if i == 0 else 0.6))
    if a > 0:
        im = blend(im, fr(j, 0.0), a)
    k = j if a > 0.5 else i
    return caption(im, "07  RENDER", EXT[k][1], 1.0, "Rhino Raytraced, 150 passes")


# per-room framing for the slow zoom: (zoom start, zoom end, centre x, centre y)
CROP = {"Bedroom 1": (1.3, 1.36, 0.2, 0.55)}   # narrow room: crop the near wall on the right


def interiors():
    out = []
    for r in ROOMS:
        fs = sorted(glob.glob(p("07_renders", "Interior_*_-_" + r.replace(" ", "_") + ".png")))
        if fs:
            out.append((fs[0], r))
    return out


def seg_interiors(t, dur):
    items = interiors()
    if not items:
        return Image.new("RGB", (W, H), DARK)
    each = dur / len(items)
    i, j, a = seq(t, items, each, 0.5)

    def fr(k, tt):
        z0, z1, cx, cy = CROP.get(items[k][1], (1.0, 1.06, 0.5, 0.5))
        return kenburns(fit(items[k][0]), tt / (each + 0.5), z0, z1, cx, cy)
    im = fr(i, t - i * each + (0 if i == 0 else 0.5))
    if a > 0:
        im = blend(im, fr(j, 0.0), a)
    k = j if a > 0.5 else i
    return caption(im, "08  INTERIORS  %d/%d" % (k + 1, len(items)), items[k][1], 1.0,
                   "furnished automatically, 20 mm camera")


def timeline():
    n_int = max(1, len(interiors()))
    return [(seg_title, 4.0), (seg_input, 8.0), (seg_edit, 7.0), (seg_build, 12.0),
            (seg_seeds, 13.0),
            (seg_footprints, 4.5), (seg_roofs, 11.0), (seg_sun, 11.0), (seg_morph, 4.0),
            (seg_exteriors, 9.0), (seg_interiors, 3.0 * n_int), (seg_end, 5.0)]


def frame_at(T, tl):
    start = 0.0
    spans = []
    for k, (fn, dur) in enumerate(tl):
        spans.append((start, fn, dur))
        start += dur - (XF if k < len(tl) - 1 else 0)
    total = start
    cur = None
    for k, (s, fn, dur) in enumerate(spans):
        if s <= T < s + dur:
            if cur is None:
                cur = (k, s, fn, dur)
            else:
                # overlap with the next segment: crossfade (morph segment fades itself)
                pk, ps, pfn, pdur = cur
                a = ease((T - s) / XF)
                return blend(pfn(T - ps, pdur), fn(T - s, dur), a)
    if cur is None:
        s, fn, dur = spans[-1]
        return fn(min(T - s, dur - 1e-3), dur)
    k, s, fn, dur = cur
    return fn(T - s, dur)


def total_time(tl):
    return sum(d for _, d in tl) - XF * (len(tl) - 1)


def ffmpeg_exe():
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", type=float, nargs="*")
    ap.add_argument("--out", default=os.path.join(REPO, "video", "kintaro_demo.mp4"))
    args = ap.parse_args()
    tl = timeline()
    T = total_time(tl)
    if args.preview is not None:
        for k, t in enumerate(args.preview):
            frame_at(t, tl).save(os.path.join(REPO, "video", "preview_%02d.png" % k))
        print("total %.1f s" % T)
        return
    exe = ffmpeg_exe()
    if not exe:
        sys.exit("ffmpeg not found (set FFMPEG or pip install imageio-ffmpeg)")
    n = int(round(T * FPS))
    cmd = [exe, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-", "-c:v", "libx264",
           "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
           args.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(frame_at(i / float(FPS), tl).tobytes())
        if i % 150 == 0:
            print("%d/%d" % (i, n), flush=True)
    proc.stdin.close()
    proc.wait()
    print("wrote %s (%.1f s)" % (args.out, T))


if __name__ == "__main__":
    main()
