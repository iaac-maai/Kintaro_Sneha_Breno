"""Doors, windows, walls and net room outlines for a painted layout. Plain Python, no Rhino.

Coordinates are in the plan frame (the footprint rotated so its main walls run along X/Y).
Shared walls between rooms are axis-aligned segments (orient, coord, s0, s1); outside walls
follow the real boundary in any direction.

Solids are prisms: (polygon [(x, y), ...], z0, z1, kind).
"""
import math
from collections import deque

from . import standards as S
from .polygon import offset, nearest_on_polygon, dist_point_seg, area as parea, bbox, centroid

TOL = 1e-5
SQ = 0.70710678


# ------------------------------------------------------------------ small helpers
GARDEN_ROOMS = ["living", "lkd", "dining", "kitchen"]


def _len(p, q):
    return math.hypot(q[0] - p[0], q[1] - p[1])


def merge_collinear(segs, tol=1e-5):
    """Join outside-wall pieces that continue each other in a straight line."""
    segs = [s for s in segs if _len(*s) > tol]
    changed = True
    while changed:
        changed = False
        for i in range(len(segs)):
            for j in range(len(segs)):
                if i == j:
                    continue
                a, b = segs[i]
                c, d = segs[j]
                for p, q, r, t in ((a, b, c, d), (a, b, d, c), (b, a, c, d), (b, a, d, c)):
                    # q == r and p-q-t collinear -> p..t
                    if _len(q, r) < tol:
                        cross = (q[0] - p[0]) * (t[1] - r[1]) - (q[1] - p[1]) * (t[0] - r[0])
                        if abs(cross) < tol * max(_len(p, q), 1e-9) * max(_len(r, t), 1e-9) * 10 \
                                and ((q[0] - p[0]) * (t[0] - r[0]) + (q[1] - p[1]) * (t[1] - r[1])) > 0:
                            segs[i] = (p, t)
                            segs.pop(j)
                            changed = True
                            break
                if changed:
                    break
            if changed:
                break
    return segs


def _rect_poly(o, c, s0, s1, t):
    if o == "h":
        return [(s0, c - t / 2.0), (s1, c - t / 2.0), (s1, c + t / 2.0), (s0, c + t / 2.0)]
    return [(c - t / 2.0, s0), (c + t / 2.0, s0), (c + t / 2.0, s1), (c - t / 2.0, s1)]


def _place_axis(seg, width, margin, at_start):
    o, c, s0, s1 = seg
    if (s1 - s0) - 2 * margin < width - TOL:
        if (s1 - s0) - 0.1 >= width:
            margin = 0.5 * ((s1 - s0) - width)
        else:
            return None
    if at_start:
        return (o, c, s0 + margin, s0 + margin + width)
    return (o, c, s1 - margin - width, s1 - margin)


def _place_free(seg, width, margin, at=None):
    """Opening of `width` on a free segment, centred, or as close to point `at` as fits."""
    p, q = seg
    L = _len(p, q)
    if L - 2 * margin < width - TOL:
        return None
    if at is None:
        t0 = 0.5 * (L - width)
    else:
        _, t = dist_point_seg(at, p, q)
        t0 = min(max(t * L - 0.5 * width, margin), L - margin - width)
    ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
    return ((p[0] + ux * t0, p[1] + uy * t0), (p[0] + ux * (t0 + width), p[1] + uy * (t0 + width)))


def door_width(kind):
    return S.DOOR_W_SMALL if kind in ("wc", "ensuite", "storage") else S.DOOR_W


ACCESS_ORDER = {
    "ensuite": ["bedroom_master", "bedroom_double", "bedroom_single", "corridor", "entrance"],
    "kitchen": ["corridor", "entrance", "dining", "lkd", "living"],
    "dining": ["corridor", "entrance", "living", "lkd", "kitchen"],
    "living": ["entrance", "corridor", "dining", "lkd", "kitchen"],
    "lkd": ["entrance", "corridor", "living", "dining"],
    "utility": ["corridor", "entrance", "kitchen", "lkd", "dining"],
}
DEFAULT_ACCESS = ["corridor", "entrance", "living", "lkd", "dining"]
NO_PASS = {"bathroom", "ensuite", "wc", "storage", "utility",
           "bedroom_master", "bedroom_double", "bedroom_single"}


# ------------------------------------------------------------------ openings
def plan_openings(rooms, painted, center, P, rng, entry_pt=None, garden_pt=None):
    """Doors, front door, garden door, wide openings, open (wall-less) joints and windows."""
    n = len(rooms)
    margin = 0.15 + P.int_wall
    shared = {}
    for (i, j), segs in painted.shared.items():
        segs = [s for s in segs if s[3] - s[2] > 0.3]
        if segs:
            shared[(i, j)] = segs
            shared[(j, i)] = segs
    ext = {i: merge_collinear(painted.ext.get(i, [])) for i in range(n)}

    def longest(i, j):
        return max(shared[(i, j)], key=lambda s: s[3] - s[2])

    def nbrs(i):
        return [j for j in range(n) if (i, j) in shared]

    links = {i: set() for i in range(n)}
    doors, open_segs, notes = [], [], []
    linked = set()

    def link(i, j):
        links[i].add(j)
        links[j].add(i)
        linked.add((min(i, j), max(i, j)))

    for i in range(n):
        for j in nbrs(i):
            if i < j and rooms[i].kind in S.CIRCULATION and rooms[j].kind in S.CIRCULATION:
                open_segs += shared[(i, j)]
                link(i, j)

    def add_door(i, j, kind="door"):
        seg = longest(i, j)
        w = S.OPENING_W if kind == "opening" else door_width(rooms[i].kind)
        d = _place_axis(seg, w, margin, rng.random() < 0.5)
        if d is None and kind == "opening":
            kind = "door"
            d = _place_axis(seg, S.DOOR_W, margin, rng.random() < 0.5)
        if d is None:
            return False
        doors.append(dict(where="int", seg=d, kind=kind, into=i, frm=j))
        link(i, j)
        return True

    for i, r in enumerate(rooms):
        if r.kind in S.CIRCULATION:
            continue
        order = ACCESS_ORDER.get(r.kind, DEFAULT_ACCESS)
        cands = []
        for j in nbrs(i):
            k = rooms[j].kind
            if r.kind == "ensuite" and rooms[j].name == r.pair:
                rank = -1
            elif k in order:
                rank = order.index(k)
            else:
                continue
            s = longest(i, j)
            cands.append((rank, -(s[3] - s[2]), j))
        for _, _, j in sorted(cands):
            if add_door(i, j):
                break

    day = {"living", "dining", "kitchen", "lkd"}
    for i in range(n):
        for j in nbrs(i):
            if i < j and rooms[i].kind in day and rooms[j].kind in day and (i, j) not in linked:
                add_door(i, j, "opening")

    # front door: entrance hall first, nearest the entry point when one is given
    start = None
    for group in (["entrance"], ["corridor", "living", "lkd", "dining", "kitchen"]):
        best = None
        for i, r in enumerate(rooms):
            if r.kind not in group:
                continue
            for seg in ext[i]:
                L = _len(*seg)
                if L < S.DOOR_W + 0.1:
                    continue
                if entry_pt is not None:
                    key = dist_point_seg(entry_pt, seg[0], seg[1])[0] - 0.01 * L
                else:
                    key = -L
                if best is None or key < best[0]:
                    best = (key, i, seg)
        if best is not None:
            _, i, seg = best
            d = (_place_free(seg, S.FRONT_DOOR_W, 0.25, entry_pt) or
                 _place_free(seg, S.DOOR_W, 0.2, entry_pt) or
                 _place_free(seg, S.DOOR_W, 0.05, entry_pt))
            if d is not None:
                doors.append(dict(where="ext", seg=d, kind="front", into=i, frm=None))
                start = i
                if group != ["entrance"]:
                    notes.append(("WARN", "The entrance hall has no outside wall long enough "
                                          "for a front door; the front door opens into the %s."
                                  % rooms[i].name))
                break
    if start is None:
        notes.append(("WARN", "No outside wall found for a front door."))
        start = next((i for i, r in enumerate(rooms) if r.kind == "entrance"), 0)

    def reach():
        seen, q = {start}, deque([start])
        while q:
            i = q.popleft()
            for j in links[i]:
                if j not in seen:
                    seen.add(j)
                    if rooms[j].kind not in NO_PASS or j == start:
                        q.append(j)
        return seen

    for _ in range(n):
        seen = reach()
        missing = [i for i in range(n) if i not in seen]
        if not missing:
            break
        added = False
        for i in missing:
            cands = [j for j in nbrs(i) if j in seen and
                     (rooms[j].kind not in NO_PASS or j == start)]
            cands.sort(key=lambda j: -(longest(i, j)[3] - longest(i, j)[2]))
            for j in cands:
                if add_door(i, j):
                    added = True
                    break
            if added:
                break
        if not added:
            break
    seen = reach()
    unreachable = [rooms[i] for i in range(n) if i not in seen]

    # garden door: a glazed door from the day room nearest the garden (patio / pool)
    front_segs = [d["seg"] for d in doors if d["kind"] == "front"]
    best = None
    for i, r in enumerate(rooms):
        if r.kind not in GARDEN_ROOMS:
            continue
        for seg in ext[i]:
            L = _len(*seg)
            if L < S.DOOR_W + 0.1:
                continue
            if any(dist_point_seg((0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])), seg[0], seg[1])[0]
                   < 1e-4 for a, b in front_segs):
                continue
            m = (0.5 * (seg[0][0] + seg[1][0]), 0.5 * (seg[0][1] + seg[1][1]))
            if garden_pt is not None:
                key = dist_point_seg(garden_pt, seg[0], seg[1])[0]
            else:
                key = -L
            key += 1.5 * GARDEN_ROOMS.index(r.kind)        # living first
            if best is None or key < best[0]:
                best = (key, i, seg)
    if best is not None:
        _, i, seg = best
        w = S.GARDEN_DOOR_W if _len(*seg) >= S.GARDEN_DOOR_W + 0.5 else S.DOOR_W
        d = _place_free(seg, w, 0.25, garden_pt) or _place_free(seg, S.DOOR_W, 0.05, garden_pt)
        if d is not None:
            doors.append(dict(where="ext", seg=d, kind="garden", into=i, frm=None))

    # windows, never on the wall stretch of an outside door
    front = [d["seg"] for d in doors if d["where"] == "ext"]

    def free(seg):
        for a, b in front:
            m = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
            if dist_point_seg(m, seg[0], seg[1])[0] < 1e-4:
                return False
        return True

    windows, no_window = [], []
    for i, r in enumerate(rooms):
        segs = sorted([s for s in ext[i] if free(s)], key=lambda s: -_len(*s))
        if r.kind in S.HABITABLE:
            count = 2 if r.kind in ("living", "lkd") else 1
            placed = 0
            for seg in segs:
                L = _len(*seg)
                if L < 1.2:
                    continue
                w = min(max(0.45 * L, 0.9), 2.4)
                win = _place_free(seg, w, margin)
                if win:
                    windows.append(dict(seg=win, sill=S.WINDOW_SILL, room=i))
                    placed += 1
                if placed >= count:
                    break
            if not placed:
                no_window.append(r)
        elif r.kind in S.WET and segs and _len(*segs[0]) >= 1.0:
            win = _place_free(segs[0], 0.6, margin)
            if win:
                windows.append(dict(seg=win, sill=S.WET_WINDOW_SILL, room=i))
    return dict(doors=doors, windows=windows, open_segs=open_segs, unreachable=unreachable,
                no_window=no_window, notes=notes, ext=ext, shared=shared)


# ------------------------------------------------------------------ net outlines
def net_loop(loop, center, P, open_segs=()):
    """Room outline shrunk to the finished wall faces."""
    n = len(loop)
    d = []
    for k in range(n):
        p, q = loop[k], loop[(k + 1) % n]
        m = (0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1]))
        if nearest_on_polygon(m, center)[0] < 1e-4:
            d.append(P.ext_wall / 2.0)
            continue
        is_open = False
        for o, c, s0, s1 in open_segs:
            if o == "v" and abs(m[0] - c) < 1e-5 and s0 - 1e-5 <= m[1] <= s1 + 1e-5:
                is_open = True
            if o == "h" and abs(m[1] - c) < 1e-5 and s0 - 1e-5 <= m[0] <= s1 + 1e-5:
                is_open = True
        d.append(0.0 if is_open else P.int_wall / 2.0)
    try:
        return offset(loop, d)
    except Exception:
        return loop


def measure(loop):
    """(area, width, length) of a room outline. For a rectangle these are exact; for other
    shapes width is the average width = area / longest side of its bounding box."""
    a = parea(loop)
    x0, y0, x1, y1 = bbox(loop)
    L = max(x1 - x0, y1 - y0, 1e-6)
    return a, a / L, L


# ------------------------------------------------------------------ door symbols
def door_symbol(door, rooms_loops, center):
    """Plan symbol: open leaf line + 3-point swing arc."""
    if door["kind"] in ("opening", "garden"):           # garden door slides: no swing
        return None
    if door["where"] == "int":
        o, c, a, b = door["seg"]
        w = b - a
        cx, cy = centroid(rooms_loops[door["into"]])
        if o == "v":
            sign = 1.0 if cx > c else -1.0
            return dict(line=((c, a), (c + sign * w, a)),
                        arc=((c, b), (c + sign * w * SQ, a + w * SQ), (c + sign * w, a)))
        sign = 1.0 if cy > c else -1.0
        return dict(line=((a, c), (a, c + sign * w)),
                    arc=((b, c), (a + w * SQ, c + sign * w * SQ), (a, c + sign * w)))
    (p, q) = door["seg"]
    w = _len(p, q)
    ux, uy = (q[0] - p[0]) / w, (q[1] - p[1]) / w
    nx, ny = -uy, ux                               # left normal
    m = (0.5 * (p[0] + q[0]) + nx * 0.3, 0.5 * (p[1] + q[1]) + ny * 0.3)
    if not _inside(m, center):
        nx, ny = -nx, -ny
    leaf = (p[0] + nx * w, p[1] + ny * w)
    mid = (p[0] + (ux * SQ + nx * SQ) * w, p[1] + (uy * SQ + ny * SQ) * w)
    return dict(line=(p, leaf), arc=(q, mid, leaf))


def _inside(pt, pts):
    from .polygon import point_in
    return point_in(pt[0], pt[1], pts)


# ------------------------------------------------------------------ walls
def build_walls(rooms, painted, center, openings, P):
    """Wall and glazing prisms."""
    H = P.height
    head = min(S.DOOR_HEAD, H - 0.05)
    walls, glazing = [], []

    # interior: every shared segment that is not an open circulation joint
    open_keys = set()
    for o, c, s0, s1 in openings["open_segs"]:
        open_keys.add((o, round(c, 5), round(s0, 5), round(s1, 5)))
    lines = {}
    for (i, j), segs in painted.shared.items():
        for o, c, s0, s1 in segs:
            if (o, round(c, 5), round(s0, 5), round(s1, 5)) in open_keys:
                continue
            lines.setdefault((o, round(c, 6)), []).append((s0, s1))
    gaps = {}
    for d in openings["doors"]:
        if d["where"] == "int":
            o, c, a, b = d["seg"]
            gaps.setdefault((o, round(c, 6)), []).append((a, b, 0.0, head, d["kind"]))
    t = P.int_wall
    for (o, c), spans in lines.items():
        spans.sort()
        parts = []
        for a, b in spans:
            if parts and a <= parts[-1][1] + 1e-6:
                parts[-1][1] = max(parts[-1][1], b)
            else:
                parts.append([a, b])
        for s0, s1 in parts:
            e = t / 2.0
            cuts = sorted(g for g in gaps.get((o, c), []) if g[0] >= s0 - 1e-4 and g[1] <= s1 + 1e-4)
            cursor = s0 - e
            for a, b, z0, z1, gk in cuts:
                if a - cursor > 1e-4:
                    walls.append((_rect_poly(o, c, cursor, a, t), 0.0, H, "int"))
                if z1 < H - 1e-4:
                    walls.append((_rect_poly(o, c, a, b, t), z1, H, "int"))
                cursor = b
            if s1 + e - cursor > 1e-4:
                walls.append((_rect_poly(o, c, cursor, s1 + e, t), 0.0, H, "int"))

    # exterior: one mitred quad per boundary edge, cut by its openings
    outer = offset(center, -P.ext_wall / 2.0)
    inner = offset(center, P.ext_wall / 2.0)
    n = len(center)
    per_edge = {}
    for d in openings["doors"]:
        if d["where"] == "ext":
            per_edge.setdefault(_edge_of(d["seg"], center), []).append(
                (d["seg"], 0.0, head, "window" if d["kind"] == "garden" else "door"))
    for w in openings["windows"]:
        per_edge.setdefault(_edge_of(w["seg"], center), []).append(
            (w["seg"], w["sill"], head, "window"))
    for i in range(n):
        A, B = center[i], center[(i + 1) % n]
        L = _len(A, B)
        if L < 1e-9:
            continue
        o0, o1 = outer[i], outer[(i + 1) % n]
        i0, i1 = inner[i], inner[(i + 1) % n]

        def quad(f0, f1):
            lerp = lambda p, q, f: (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
            return [lerp(o0, o1, f0), lerp(o0, o1, f1), lerp(i0, i1, f1), lerp(i0, i1, f0)]

        cuts = []
        for (p, q), z0, z1, kind in per_edge.get(i, []):
            fa = dist_point_seg(p, A, B)[1]
            fb = dist_point_seg(q, A, B)[1]
            cuts.append((min(fa, fb), max(fa, fb), z0, z1, kind))
        cuts.sort()
        cursor = 0.0
        for fa, fb, z0, z1, kind in cuts:
            if fa - cursor > 1e-6:
                walls.append((quad(cursor, fa), 0.0, H, "ext"))
            if z0 > 1e-6:
                walls.append((quad(fa, fb), 0.0, z0, "ext"))
            if z1 < H - 1e-4:
                walls.append((quad(fa, fb), z1, H, "ext"))
            if kind == "window":
                ux, uy = (B[0] - A[0]) / L, (B[1] - A[1]) / L
                nx, ny = -uy * 0.015, ux * 0.015
                pa = (A[0] + ux * fa * L, A[1] + uy * fa * L)
                pb = (A[0] + ux * fb * L, A[1] + uy * fb * L)
                glazing.append(([(pa[0] - nx, pa[1] - ny), (pb[0] - nx, pb[1] - ny),
                                 (pb[0] + nx, pb[1] + ny), (pa[0] + nx, pa[1] + ny)],
                                z0, z1, "glass"))
            cursor = fb
        if 1.0 - cursor > 1e-6:
            walls.append((quad(cursor, 1.0), 0.0, H, "ext"))
    return walls, glazing, outer, inner


def _edge_of(seg, center):
    p, q = seg
    m = (0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1]))
    return nearest_on_polygon(m, center)[1]
