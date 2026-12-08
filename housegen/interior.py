"""Interior fit-out: simple furniture for every room, plus a camera per room for renders.

    items, cameras = furnish(rooms, openings, P, rng)

Runs in the plan frame. Each room gets the largest axis-aligned rectangle inside its net
outline; pieces are placed against its walls (or free, for tables), clear of door swings
(1.0 m in front of every door) and, for tall pieces, clear of windows. Sizes follow
typical catalogue furniture and the Metric Handbook activity spaces:
    double bed 1.5 x 2.0 (king 1.6 x 2.0), single 0.9 x 2.0, bedside 0.45 x 0.40
    wardrobe 0.6 deep, kitchen worktop 0.6 deep x 0.9 high, tall fridge 0.6 x 0.65
    bath 1.7 x 0.7, basin 0.6 x 0.45, WC pan 0.4 x 0.65, shower tray 0.9 x 0.9
    sofa 2.2 x 0.9, dining table 1.6 x 0.9 (6) or 1.2 x 0.8 (4), chair 0.45 x 0.45
Items are boxes: (polygon, z0, z1, material). Materials are names that the render
component maps to Rhino materials.
"""
import math

from .polygon import point_in, bbox, is_orthogonal, dist_point_seg
from .roof import max_rectangles

EYE = 1.55              # camera height
GAP = 0.03              # gap between a piece and the wall
DOOR_CLEAR = 1.0        # keep this far in front of door openings
STEP = 0.1


# ---------------------------------------------------------------- piece catalogue
def _box(x0, y0, x1, y1, z0, z1, m):
    return (x0, y0, x1, y1, z0, z1, m)


def bed(w, lng=2.0, sides=True):
    """Width w along the wall, headboard on the wall."""
    bs = 0.45 if sides else 0.0
    W = w + 2 * bs
    p = [_box(bs, 0.05, bs + w, lng, 0.0, 0.30, "wood"),           # frame
         _box(bs + 0.03, 0.08, bs + w - 0.03, lng - 0.03, 0.30, 0.52, "mattress"),
         _box(bs, 0.0, bs + w, 0.08, 0.0, 1.05, "fabric_dark"),    # headboard
         _box(bs + 0.03, lng * 0.42, bs + w - 0.03, lng - 0.03, 0.52, 0.58, "fabric")]  # throw
    n = 2 if w > 1.2 else 1
    pw = (w - 0.15 - 0.05 * (n - 1)) / n
    for k in range(n):
        x = bs + 0.075 + k * (pw + 0.05)
        p.append(_box(x, 0.12, x + pw, 0.55, 0.52, 0.66, "white"))   # pillows
    if sides:
        for x in (0.0, bs + w):
            p.append(_box(x + 0.02, 0.02, x + bs - 0.02, 0.42, 0.0, 0.50, "wood"))
            p.append(_box(x + 0.15, 0.12, x + 0.30, 0.27, 0.50, 0.85, "lamp"))
    return dict(w=W, d=lng, parts=p, front=0.6, tall=False)


def wardrobe(w):
    p = [_box(0, 0, w, 0.6, 0.0, 2.10, "white")]
    n = max(1, int(round(w / 0.5)))
    for k in range(1, n):
        x = w * k / n
        p.append(_box(x - 0.005, 0.6, x + 0.005, 0.61, 0.05, 2.05, "dark"))   # door joints
    return dict(w=w, d=0.61, parts=p, front=0.8, tall=True)


def desk(w=1.0):
    return dict(w=w, d=0.55, front=0.8, tall=False, parts=[
        _box(0, 0, w, 0.55, 0.72, 0.75, "wood"),
        _box(0.02, 0.02, 0.06, 0.53, 0.0, 0.72, "steel"),
        _box(w - 0.06, 0.02, w - 0.02, 0.53, 0.0, 0.72, "steel"),
        _box(w / 2 - 0.22, 0.6, w / 2 + 0.22, 1.02, 0.0, 0.45, "fabric_dark"),   # chair
        _box(w / 2 - 0.22, 0.98, w / 2 + 0.22, 1.04, 0.45, 0.9, "fabric_dark")])


def sofa(w=2.2, table=True):
    d = 0.9
    p = [_box(0, 0, w, d, 0.10, 0.42, "fabric"),
         _box(0, 0, w, 0.22, 0.10, 0.82, "fabric"),
         _box(0, 0, 0.18, d, 0.10, 0.62, "fabric"),
         _box(w - 0.18, 0, w, d, 0.10, 0.62, "fabric"),
         _box(0.05, 0.05, w - 0.05, d - 0.05, 0.0, 0.10, "dark")]
    for k in range(3):
        x = 0.2 + k * (w - 0.4) / 3.0
        p.append(_box(x + 0.02, 0.24, x + (w - 0.4) / 3.0 - 0.02, d - 0.05, 0.42, 0.50,
                      "fabric"))
    D = d
    if table:
        t0 = d + 0.45
        p.append(_box(w / 2 - 0.6, t0, w / 2 + 0.6, t0 + 0.6, 0.0, 0.40, "wood"))
        p.append(_box(-0.2, d + 0.05, w + 0.2, t0 + 1.0, 0.0, 0.012, "rug"))
        D = t0 + 1.0
    return dict(w=w, d=D, parts=p, front=0.3, tall=False)


def armchair():
    return dict(w=0.8, d=0.8, front=0.4, tall=False, parts=[
        _box(0, 0, 0.8, 0.8, 0.1, 0.42, "fabric"), _box(0, 0, 0.8, 0.18, 0.1, 0.85, "fabric"),
        _box(0, 0, 0.12, 0.8, 0.1, 0.6, "fabric"), _box(0.68, 0, 0.8, 0.8, 0.1, 0.6, "fabric")])


def tv_unit(w=1.6):
    return dict(w=w, d=0.42, front=1.5, tall=False, parts=[
        _box(0, 0, w, 0.42, 0.0, 0.50, "wood"),
        _box(w / 2 - 0.62, 0.12, w / 2 + 0.62, 0.16, 0.55, 1.28, "screen"),
        _box(w / 2 - 0.15, 0.08, w / 2 + 0.15, 0.22, 0.50, 0.55, "dark")])


def shelf(w=1.0, h=2.0):
    p = [_box(0, 0, w, 0.36, 0.0, h, "wood")]
    return dict(w=w, d=0.36, parts=p, front=0.7, tall=h > 1.0)


def plant():
    return dict(w=0.5, d=0.5, front=0.0, tall=False, parts=[
        _box(0.12, 0.12, 0.38, 0.38, 0.0, 0.38, "ceramic"),
        _box(0.22, 0.22, 0.28, 0.28, 0.38, 0.7, "trunk"),
        _box(0.04, 0.10, 0.46, 0.40, 0.7, 1.0, "plant"),
        _box(0.10, 0.04, 0.40, 0.46, 0.95, 1.25, "plant"),
        _box(0.15, 0.15, 0.35, 0.35, 1.2, 1.45, "plant")])


def pendant(R):
    """Ceiling lamp over the middle of the room (glows in Raytraced)."""
    cx, cy = (R[0] + R[2]) / 2.0, (R[1] + R[3]) / 2.0
    return [([(cx - 0.01, cy - 0.01), (cx + 0.01, cy - 0.01), (cx + 0.01, cy + 0.01),
              (cx - 0.01, cy + 0.01)], 1.75, 9.0, "steel"),
            ([(cx - 0.22, cy - 0.22), (cx + 0.22, cy - 0.22), (cx + 0.22, cy + 0.22),
              (cx - 0.22, cy + 0.22)], 1.70, 1.78, "lamp")]


def worktop(w, sink=True, hob=True):
    p = [_box(0, 0, w, 0.6, 0.0, 0.10, "dark"),                   # plinth
         _box(0, 0, w, 0.58, 0.10, 0.87, "cabinet"),
         _box(0, 0, w, 0.62, 0.87, 0.90, "worktop"),
         _box(0, 0, w, 0.02, 0.90, 1.50, "tile"),                  # splashback
         _box(0, 0, w, 0.35, 1.50, 2.20, "cabinet")]               # wall units
    if sink and w >= 1.2:
        p.append(_box(0.25, 0.1, 0.85, 0.5, 0.86, 0.905, "steel"))
    if hob and w >= 2.0:
        p.append(_box(w - 0.85, 0.08, w - 0.25, 0.54, 0.90, 0.91, "glass_black"))
        p.append(_box(w - 0.9, 0.0, w - 0.2, 0.5, 1.65, 1.85, "steel"))   # hood
    return dict(w=w, d=0.62, parts=p, front=1.2, tall=False)


def fridge():
    return dict(w=0.62, d=0.66, front=1.0, tall=True, parts=[
        _box(0, 0, 0.62, 0.66, 0.0, 1.90, "steel"), _box(0, 0, 0.62, 0.66, 1.90, 2.20,
                                                        "cabinet")])


def dining(n):
    if n >= 6:
        w, d = 1.6, 0.9
    else:
        w, d = 1.2, 0.8
    c = 0.55
    W, D = w, d + 2 * c
    p = [_box(0, c, w, c + d, 0.72, 0.76, "wood")]
    for x, y in ((0.06, c + 0.06), (w - 0.12, c + 0.06), (0.06, c + d - 0.12),
                 (w - 0.12, c + d - 0.12)):
        p.append(_box(x, y, x + 0.06, y + 0.06, 0.0, 0.72, "wood"))
    per = n // 2
    for k in range(per):
        x = (k + 0.5) * w / per
        p += [_box(x - 0.22, 0.05, x + 0.22, 0.49, 0.0, 0.45, "fabric_dark"),
              _box(x - 0.22, 0.0, x + 0.22, 0.06, 0.45, 0.88, "fabric_dark"),
              _box(x - 0.22, D - 0.49, x + 0.22, D - 0.05, 0.0, 0.45, "fabric_dark"),
              _box(x - 0.22, D - 0.06, x + 0.22, D, 0.45, 0.88, "fabric_dark")]
    p.append(_box(w / 2 - 0.25, c + d / 2 - 0.25, w / 2 + 0.25, c + d / 2 + 0.25, 1.55, 1.62,
                  "lamp"))
    return dict(w=W, d=D, parts=p, front=0.3, tall=False, free=True)


def bath():
    return dict(w=1.7, d=0.72, front=0.7, tall=False, parts=[
        _box(0, 0, 1.7, 0.72, 0.0, 0.55, "ceramic"),
        _box(0.08, 0.08, 1.62, 0.64, 0.30, 0.56, "water")])


def shower():
    return dict(w=0.9, d=0.9, front=0.7, tall=True, parts=[
        _box(0, 0, 0.9, 0.9, 0.0, 0.06, "ceramic"),
        _box(0.88, 0, 0.9, 0.9, 0.06, 2.0, "glass"),
        _box(0, 0.88, 0.9, 0.9, 0.06, 2.0, "glass")])


def basin():
    return dict(w=0.6, d=0.47, front=0.7, tall=False, parts=[
        _box(0.02, 0, 0.58, 0.45, 0.30, 0.78, "wood"),
        _box(0, 0, 0.6, 0.47, 0.78, 0.86, "ceramic"),
        _box(0.05, 0, 0.55, 0.02, 1.0, 1.7, "mirror")])


def toilet():
    return dict(w=0.42, d=0.68, front=0.6, tall=False, parts=[
        _box(0.03, 0, 0.39, 0.18, 0.0, 0.85, "ceramic"),
        _box(0.04, 0.18, 0.38, 0.68, 0.0, 0.40, "ceramic")])


def washer():
    return dict(w=0.6, d=0.62, front=0.9, tall=False, parts=[
        _box(0, 0, 0.6, 0.6, 0.0, 0.85, "white"), _box(0.15, 0.6, 0.45, 0.62, 0.3, 0.6,
                                                       "glass_black")])


def console():
    return dict(w=1.0, d=0.35, front=0.6, tall=False, parts=[
        _box(0, 0, 1.0, 0.35, 0.0, 0.8, "wood"), _box(0.1, 0, 0.9, 0.02, 1.2, 1.9, "mirror")])


# ---------------------------------------------------------------- room programme
def _programme(kind, R, persons):
    w = min(R[2] - R[0], R[3] - R[1])
    L = max(R[2] - R[0], R[3] - R[1])
    out = []          # (variants, prefer) ; prefer: "door_far", "window", "centre", "corner"
    if kind == "bedroom_master":
        out = [([bed(1.6), bed(1.5), bed(1.5, sides=False), bed(1.35, 1.9, False)], "door_far"),
               ([wardrobe(1.8), wardrobe(1.2), wardrobe(0.9)], "corner"),
               ([desk(1.0)], "window")]
    elif kind == "bedroom_double":
        out = [([bed(1.5), bed(1.35, 1.9), bed(1.35, 1.9, False)], "door_far"),
               ([wardrobe(1.5), wardrobe(1.0), wardrobe(0.8)], "corner"),
               ([desk(1.0)], "window")]
    elif kind == "bedroom_single":
        out = [([bed(0.9, 2.0, False)], "corner"),
               ([desk(1.0), desk(0.8)], "window"),
               ([wardrobe(1.0), wardrobe(0.8)], "corner")]
    elif kind == "living":
        out = [([sofa(2.2), sofa(1.9), sofa(1.8, False)], "door_far"),
               ([tv_unit(1.6), tv_unit(1.2)], "opposite"),
               ([armchair()], "corner"), ([shelf(1.0)], "corner"), ([plant()], "window")]
    elif kind == "kitchen":
        out = [([worktop(x) for x in _runs(L)], "corner"),
               ([fridge()], "corner"),
               ([worktop(x, sink=False, hob=False) for x in _runs(w, 1.2)], "corner")]
    elif kind == "dining":
        out = [([dining(6), dining(4)], "centre"), ([shelf(1.2, 0.9)], "corner"),
               ([plant()], "window")]
    elif kind == "lkd":
        out = [([worktop(x) for x in _runs(L * 0.6)], "corner"), ([fridge()], "corner"),
               ([sofa(2.2), sofa(1.9)], "door_far"), ([tv_unit(1.6)], "opposite"),
               ([dining(6), dining(4)], "centre"), ([plant()], "window")]
    elif kind == "bathroom":
        out = [([bath(), shower()], "corner"), ([basin()], "window"), ([toilet()], "corner")]
    elif kind == "ensuite":
        out = [([shower()], "corner"), ([basin()], "any"), ([toilet()], "corner")]
    elif kind == "wc":
        out = [([toilet()], "door_far"), ([basin()], "any")]
    elif kind == "utility":
        out = [([worktop(x, hob=False) for x in _runs(L, 1.2)], "corner"),
               ([washer()], "corner"), ([washer()], "corner")]
    elif kind == "storage":
        out = [([shelf(x) for x in _runs(L, 0.6)], "corner"),
               ([shelf(x) for x in _runs(L, 0.6)], "corner")]
    elif kind == "entrance":
        out = [([console()], "any"), ([plant()], "corner")]
    return out


def _runs(L, lo=1.2):
    """Worktop lengths to try, longest first, in 0.3 m modules."""
    top = max(lo, math.floor((L - 0.05) / 0.3) * 0.3)
    return [round(top - 0.3 * k, 2) for k in range(int((top - lo) / 0.3) + 1)]


# ---------------------------------------------------------------- geometry helpers
def inner_rect(poly):
    """Largest axis-aligned rectangle inside the room outline (x0, y0, x1, y1)."""
    if is_orthogonal(poly, 1e-3):
        rs = max_rectangles(poly)
        if rs:
            return max(rs, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    x0, y0, x1, y1 = bbox(poly)
    n = 10
    xs = [x0 + (x1 - x0) * i / n for i in range(n + 1)]
    ys = [y0 + (y1 - y0) * i / n for i in range(n + 1)]
    best = None

    def ok(a, b, c, d):
        for t in (0.0, 0.25, 0.5, 0.75):
            for p in ((a + (c - a) * t, b), (c, b + (d - b) * t), (c - (c - a) * t, d),
                      (a, d - (d - b) * t)):
                if not point_in(p[0], p[1], poly):
                    return False
        return True
    for i in range(n):
        for k in range(i + 1, n + 1):
            for j in range(n):
                for m in range(j + 1, n + 1):
                    A = (xs[k] - xs[i]) * (ys[m] - ys[j])
                    if best is not None and A <= best[0]:
                        continue
                    if ok(xs[i] + 1e-6, ys[j] + 1e-6, xs[k] - 1e-6, ys[m] - 1e-6):
                        best = (A, (xs[i], ys[j], xs[k], ys[m]))
    return best[1] if best else (x0, y0, x1, y1)


def _place(side, R, s, u, v):
    x0, y0, x1, y1 = R
    if side == "S":
        return (x0 + s + u, y0 + v)
    if side == "N":
        return (x1 - s - u, y1 - v)
    if side == "W":
        return (x0 + v, y1 - s - u)
    return (x1 - v, y0 + s + u)                     # E


def _wall_len(side, R):
    return (R[2] - R[0]) if side in "SN" else (R[3] - R[1])


def _aabb(side, R, s, u0, v0, u1, v1):
    a = _place(side, R, s, u0, v0)
    b = _place(side, R, s, u1, v1)
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _hit(a, b, gap=0.0):
    return a[0] < b[2] - gap and b[0] < a[2] - gap and a[1] < b[3] - gap and b[1] < a[3] - gap


def _seg_box_dist(p, q, box):
    best = 1e9
    for k in range(11):
        t = k / 10.0
        x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
        dx = max(box[0] - x, 0.0, x - box[2])
        dy = max(box[1] - y, 0.0, y - box[3])
        best = min(best, math.hypot(dx, dy))
    return best


def _opening_segs(openings, i):
    doors, wins = [], []
    for d in openings["doors"]:
        if d["where"] == "int":
            if i not in (d["into"], d["frm"]):
                continue
            o, c, a, b = d["seg"]
            seg = ((c, a), (c, b)) if o == "v" else ((a, c), (b, c))
        else:
            if d["into"] != i:
                continue
            seg = d["seg"]
        doors.append(seg)
    for o, c, a, b in openings.get("open_segs", []):
        doors.append(((c, a), (c, b)) if o == "v" else ((a, c), (b, c)))
    for w in openings["windows"]:
        if w["room"] == i:
            wins.append(w["seg"])
    return doors, wins


# ---------------------------------------------------------------- main
def furnish(rooms, openings, P=None, persons=4):
    items, cameras = [], []
    for i, r in enumerate(rooms):
        net = r.net_local
        R = inner_rect(net)
        doors, wins = _opening_segs(openings, i)
        doors = [s for s in doors if _seg_box_dist(s[0], s[1], R) < 0.6]
        placed = []                         # (box, front_box, side)
        for variants, prefer in _programme(r.kind, R, persons):
            done = False
            for it in variants:
                cand = _best_spot(it, prefer, R, doors, wins, placed)
                if cand is None:
                    continue
                side, s, box, fbox = cand
                placed.append((box, fbox, side))
                for (u0, v0, u1, v1, z0, z1, m) in it["parts"]:
                    if it.get("free"):
                        bx = (box[0] + u0, box[1] + v0, box[0] + u1, box[1] + v1)
                    else:
                        bx = _aabb(side, R, s, u0, v0 + GAP, u1, v1 + GAP)
                    poly = [(bx[0], bx[1]), (bx[2], bx[1]), (bx[2], bx[3]), (bx[0], bx[3])]
                    items.append((poly, z0, z1, m, i))
                done = True
                break
            if not done:
                continue
        if r.kind not in ("corridor", "flex", "storage"):
            ceil = getattr(P, "height", 2.4) if P is not None else 2.4
            stem, shade = pendant(R)
            items.append((stem[0], ceil - 0.62, ceil, stem[3], i))
            items.append((shade[0], ceil - 0.70, ceil - 0.62, shade[3], i))
        if r.kind not in ("corridor", "flex"):
            cameras.append((i, _camera(R, doors)))
    return items, cameras


def _best_spot(it, prefer, R, doors, wins, placed):
    w, d = it["w"], it["d"]
    cx, cy = (R[0] + R[2]) / 2.0, (R[1] + R[3]) / 2.0
    best = None
    if it.get("free"):
        spots = []
        for fx in range(0, 11):
            for fy in range(0, 11):
                x0 = R[0] + 0.1 + (R[2] - R[0] - w - 0.2) * fx / 10.0
                y0 = R[1] + 0.1 + (R[3] - R[1] - d - 0.2) * fy / 10.0
                spots.append((x0, y0))
        for x0, y0 in spots:
            box = (x0, y0, x0 + w, y0 + d)
            if box[0] < R[0] - 1e-6 or box[1] < R[1] - 1e-6 or box[2] > R[2] + 1e-6 or \
                    box[3] > R[3] + 1e-6:
                continue
            if any(_hit(box, b) or _hit(box, f) for b, f, _ in placed):
                continue
            if any(_seg_box_dist(p, q, box) < DOOR_CLEAR for p, q in doors):
                continue
            sc = -math.hypot((x0 + w / 2) - cx, (y0 + d / 2) - cy)
            if best is None or sc > best[0]:
                best = (sc, ("F", 0.0, box, box))
        return best[1] if best else None
    for side in "SNWE":
        L = _wall_len(side, R)
        if w > L + 1e-6:
            continue
        n = int((L - w) / STEP + 1e-6)
        for k in range(n + 1):
            s = min(k * STEP, L - w)
            box = _aabb(side, R, s, 0, 0, w, d + GAP)
            if (box[2] - box[0]) > (R[2] - R[0]) + 1e-6 or (box[3] - box[1]) > (R[3] - R[1]) + 1e-6:
                continue
            fbox = _aabb(side, R, s, 0, d, w, d + it["front"])
            fbox = (max(fbox[0], R[0]), max(fbox[1], R[1]), min(fbox[2], R[2]), min(fbox[3], R[3]))
            if any(_hit(box, b) or _hit(box, f, 0.05) or _hit(fbox, b, 0.05)
                   for b, f, _ in placed):
                continue
            if any(_seg_box_dist(p, q, box) < DOOR_CLEAR for p, q in doors):
                continue
            # tall pieces never block a window; others only under a sill
            near_win = any(_seg_box_dist(p, q, box) < 0.35 for p, q in wins)
            if it["tall"] and near_win:
                continue
            mid = _place(side, R, s, w / 2.0, 0.0)
            ddoor = min([dist_point_seg(mid, p, q)[0] for p, q in doors] or [5.0])
            sc = 0.0
            if prefer == "door_far":
                sc = ddoor * 2.0 - abs(s + w / 2.0 - L / 2.0)
                sc -= 3.0 if near_win else 0.0
            elif prefer == "window":
                sc = (4.0 if near_win else 0.0) - abs(s + w / 2.0 - L / 2.0) * 0.3
            elif prefer == "corner":
                sc = -min(s, L - w - s) + 0.2 * L - (1.0 if near_win else 0.0)
            elif prefer == "opposite":
                opp = {"S": "N", "N": "S", "W": "E", "E": "W"}
                anchor = [sd for _, _, sd in placed[-1:]]
                sc = (5.0 if anchor and opp.get(anchor[0]) == side else 0.0) - \
                    abs(s + w / 2.0 - L / 2.0)
            elif prefer == "centre":
                sc = -abs(s + w / 2.0 - L / 2.0)
            sc += 0.3 * min(ddoor, 3.0)
            if best is None or sc > best[0]:
                best = (sc, (side, s, box, fbox))
    return best[1] if best else None


def _camera(R, doors):
    """Camera in the corner nearest a door (as you walk in), looking at the far corner."""
    ins = 0.3
    w, d = R[2] - R[0], R[3] - R[1]

    def dd(c):
        return min(dist_point_seg(c, p, q)[0] for p, q in doors) if doors else 0.0
    if max(w, d) > 1.8 * min(w, d):
        # long narrow room: a corner view would stare at the near wall, so stand in the
        # middle of the short end nearest a door and look down the length of the room
        cx, cy = (R[0] + R[2]) / 2.0, (R[1] + R[3]) / 2.0
        ends = ([(R[0] + ins, cy), (R[2] - ins, cy)] if w > d else
                [(cx, R[1] + ins), (cx, R[3] - ins)])
        k = min(range(2), key=lambda j: dd(ends[j]))
        pos, tgt = ends[k], ends[1 - k]
        return (pos[0], pos[1], EYE), (tgt[0], tgt[1], 1.0)
    corners = [(R[0] + ins, R[1] + ins), (R[2] - ins, R[1] + ins), (R[2] - ins, R[3] - ins),
               (R[0] + ins, R[3] - ins)]
    if doors:
        k = min(range(4), key=lambda j: dd(corners[j]))
    else:
        k = 0
    pos = corners[k]
    tgt = corners[(k + 2) % 4]
    return (pos[0], pos[1], EYE), (tgt[0], tgt[1], 1.0)
