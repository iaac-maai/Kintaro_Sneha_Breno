"""Site planner: places the house footprint and the outdoor elements on a plot.

    site = plan_site(boundary, entry, seed=0, house_area=140)
    house = generate(site.footprint, entry_pt=site.door, garden_pt=site.garden_pt, ...)

Everything is laid out in a local frame whose x axis runs along the plot edge where the
entry is (the street) and whose y axis points into the plot, then turned back to world.

Defaults (all inputs can override them):
    setbacks      front 5 m, sides 2 m, rear 6 m. These are typical values only; the real
                  ones come from the local plan (UK: none fixed nationally; Barcelona:
                  the municipal PGM zone rules).
    driveway      3.0 m wide (Manual for Streets: 2.75-3.2 m for a single drive)
    parking bay   2.4 x 4.8 m (UK standard bay)
    path          1.2 m wide (Approved Doc M4(2) approach route, min 0.9 m)
    patio         3.5 m deep on the sunniest facade
    pool          8 x 4 m, 1.5 m clear of house and boundary, where it gets most sun
    trees         about 6 m apart, 2.5 m from the boundary, 5 m from the house,
                  preferring the north side so they do not shade the garden
Sun: NOAA sun positions on 21 Mar, 21 Jun and 21 Dec for the given location
(default Barcelona 41.39 N, 2.17 E), shading by the house and the trees.
"""
import math
import random

from .geometry import GeometryError
from .polygon import (area, centroid, bbox, rotate, make_ccw, point_in, offset,
                      nearest_on_polygon, segment_hits_polygon, simplify_curve, _seg_intersect, is_simple,
                      dist_point_seg)
from .sun import sun_vectors, sun_hours, BARCELONA
from . import standards as S

HOUSE_H = 3.5           # eaves height used for shadows (2.3 m ceiling + slab + parapet)


class Site(object):
    def __init__(self):
        self.boundary = []
        self.buildable = []
        self.footprint = []
        self.entry = None           # point on the plot boundary (street access)
        self.door = None            # front door point on the footprint -> HouseGen entry_pt
        self.garden_pt = None       # -> HouseGen garden_pt
        self.driveway = []
        self.parking = []           # list of bay rectangles
        self.path = []
        self.patio = []
        self.pool = []
        self.trees = []             # ((x, y), radius, height)
        self.green_area = 0.0
        self.sun = {}               # element -> average direct sun hours per day
        self.issues = []
        self.report = []
        self.status = "OK"
        self.ok = True
        self.shape = None
        self.angle = 0.0
        self.location = BARCELONA


# ---------------------------------------------------------------- polygon helpers
def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def overlap(a, b):
    """True when polygons a and b overlap (touching edges count as not overlapping)."""
    for p in a:
        if point_in(p[0], p[1], b) and nearest_on_polygon(p, b)[0] > 1e-6:
            return True
    for p in b:
        if point_in(p[0], p[1], a) and nearest_on_polygon(p, a)[0] > 1e-6:
            return True
    na, nb = len(a), len(b)
    for i in range(na):
        for j in range(nb):
            r = _seg_intersect(a[i], a[(i + 1) % na], b[j], b[(j + 1) % nb])
            if r and 1e-6 < r[0] < 1 - 1e-6 and 1e-6 < r[1] < 1 - 1e-6:
                return True
    return False


def inside(a, b):
    """True when polygon a lies inside polygon b."""
    if not all(point_in(p[0], p[1], b) or nearest_on_polygon(p, b)[0] < 1e-6 for p in a):
        return False
    na, nb = len(a), len(b)
    for i in range(na):
        for j in range(nb):
            r = _seg_intersect(a[i], a[(i + 1) % na], b[j], b[(j + 1) % nb])
            if r and 1e-6 < r[0] < 1 - 1e-6 and 1e-6 < r[1] < 1 - 1e-6:
                return False
    return True


def grow(poly, d):
    """Outward offset (convex-ish shapes; used only for clearance tests)."""
    try:
        return offset(make_ccw(poly), -d)
    except GeometryError:
        return poly


def poly_dist(p, poly):
    return 0.0 if point_in(p[0], p[1], poly) else nearest_on_polygon(p, poly)[0]


def _strip(a, b, w):
    """Rectangle of width w along segment a-b."""
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-9
    nx, ny = -(b[1] - a[1]) / L * w / 2.0, (b[0] - a[0]) / L * w / 2.0
    return make_ccw([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                     (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])


# ---------------------------------------------------------------- footprint shapes
def _unit_shape(kind, rng):
    """Footprint outline of the given kind, about 1 m2, plus its narrowest arm fraction."""
    if kind == "rect":
        a = rng.uniform(1.25, 1.9)
        w, d = math.sqrt(a), 1 / math.sqrt(a)
        return _rect(0, 0, w, d), d
    if kind == "L":
        W, D = rng.uniform(1.0, 1.4), 1.0
        fx, fy = rng.uniform(0.45, 0.58), rng.uniform(0.42, 0.55)
        pts = [(0, 0), (W, 0), (W, D * (1 - fy)), (W * (1 - fx), D * (1 - fy)),
               (W * (1 - fx), D), (0, D)]
        return pts, min(D * (1 - fy), W * (1 - fx))
    if kind == "U":
        W, D = rng.uniform(1.4, 1.8), 1.0
        nw, nd = rng.uniform(0.3, 0.38) * W, rng.uniform(0.4, 0.5) * D
        a0 = (W - nw) / 2.0
        pts = [(0, 0), (W, 0), (W, D), (W - a0, D), (W - a0, D - nd), (a0, D - nd),
               (a0, D), (0, D)]
        return pts, min(a0, D - nd)
    if kind == "T":
        W, D = rng.uniform(1.5, 1.9), 1.0
        bar = rng.uniform(0.45, 0.55) * D
        sw = rng.uniform(0.35, 0.45) * W
        s0 = (W - sw) / 2.0
        pts = [(s0, 0), (s0 + sw, 0), (s0 + sw, D - bar), (W, D - bar), (W, D), (0, D),
               (0, D - bar), (s0, D - bar)]
        return pts, min(bar, sw)
    raise ValueError(kind)


def footprint_variant(kind, A, rng):
    pts, arm = _unit_shape(kind, rng)
    s = math.sqrt(A / area(pts))
    pts = [(x * s, y * s) for x, y in pts]
    k = rng.randrange(4)                    # turn by k * 90 degrees
    pts = rotate(pts, k * math.pi / 2.0)
    if rng.random() < 0.5:
        pts = [(-x, y) for x, y in pts]
    pts = make_ccw(pts)
    x0, y0, _, _ = bbox(pts)
    return [(x - x0, y - y0) for x, y in pts], arm * s


# ---------------------------------------------------------------- main
def plan_site(boundary, entry, seed=0, house_area=140.0, shape="auto",
              front=5.0, side=2.0, rear=6.0, cars=2, pool=True, pool_size=(8.0, 4.0),
              patio_depth=3.5, tree_spacing=6.0, location=BARCELONA, north=0.0,
              candidates=40, house=None):
    """house: optional outline [(x, y), ...] drawn by the designer. When given it is used
    as the footprint exactly where it is drawn (no search); house_area and shape are ignored."""
    site = Site()
    rng = random.Random(int(seed or 0))
    try:
        if boundary is None or len(boundary) < 3:
            raise GeometryError("No site boundary. Connect a closed curve to 'site'.")
        B = make_ccw([(p[0], p[1]) for p in boundary])
        if not is_simple(B):
            raise GeometryError("The site boundary crosses itself.")
        if entry is None:
            raise GeometryError("No entry point. Connect a point on the site boundary.")
    except GeometryError as e:
        return _fail(site, str(e))
    site.boundary = B
    site.location = location
    # ---- local frame on the entry edge
    d, ei, t, e = nearest_on_polygon((entry[0], entry[1]), B)
    a, b = B[ei], B[(ei + 1) % len(B)]
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    site.angle = ang
    toL = lambda pts: [(x - e[0], y - e[1]) for x, y in rotate(pts, -ang, e)]  # noqa: E731
    toW = lambda pts: rotate([(x + e[0], y + e[1]) for x, y in pts], ang, e)   # noqa: E731
    P = toL(B)
    E = (0.0, 0.0)
    if d > 1.0:
        site.issues.append(("WARN", "The entry point is %.1f m off the boundary; it was moved "
                                    "onto the nearest edge." % d))
    # local sun vectors (frame turned by -ang)
    suns = [(dx * math.cos(-ang) - dy * math.sin(-ang), dx * math.sin(-ang) + dy * math.cos(-ang),
             ta, w) for dx, dy, ta, w in sun_vectors(location[0], location[1], location[2], north)]

    # ---- setbacks: the entry edge is the front, edges facing away are the rear
    n = len(P)
    dists = []
    for i in range(n):
        p, q = P[i], P[(i + 1) % n]
        L = math.hypot(q[0] - p[0], q[1] - p[1]) or 1e-9
        ox, oy = (q[1] - p[1]) / L, -(q[0] - p[0]) / L        # outward normal (CCW)
        if i == ei:
            dists.append(front)
        elif oy > 0.7:
            dists.append(rear)
        else:
            dists.append(side)
    try:
        buildable = offset(P, dists)
        if not is_simple(buildable) or area(buildable) < 1.0:
            raise GeometryError("fold")
    except GeometryError:
        return _fail(site, "The site is too small or narrow for the setbacks (front %.1f m, "
                           "side %.1f m, rear %.1f m)." % (front, side, rear))
    site.buildable = toW(buildable)
    custom = None
    if house is not None and len(house) >= 3:
        custom = make_ccw(toL([(p[0], p[1]) for p in house]))
        if not is_simple(custom):
            return _fail(site, "The house outline crosses itself.")
        if not inside(custom, P):
            return _fail(site, "The house outline is not inside the site boundary.")
        if not inside(custom, buildable):
            site.issues.append(("WARN", "The house outline crosses the setbacks (front %.1f m, "
                                        "side %.1f m, rear %.1f m)." % (front, side, rear)))
    A = area(custom) if custom else float(house_area or 140.0)
    if custom is None and area(buildable) < A:
        return _fail(site, (
            "Site too small: %.0f m2 can be built on after the setbacks, but the house needs "
            "%.0f m2. Reduce house_area or the setbacks, or enlarge the site.")
            % (area(buildable), A))

    # ---- garden sample points (2 m grid)
    x0, y0, x1, y1 = bbox(P)
    grid = []
    gy = y0 + 1.0
    while gy < y1:
        gx = x0 + 1.0
        while gx < x1:
            if point_in(gx, gy, P):
                grid.append((gx, gy))
            gx += 2.0
        gy += 2.0
    eq = [s for s in suns][::2]            # every other hour for the placement search

    # ---- footprint: seeded shape variants, positions inside the buildable area
    kinds = ["rect", "L", "U", "T"] if shape in (None, "", "auto") else [shape]
    best = (0.0, custom, "custom") if custom else None
    bx0, by0, bx1, by1 = bbox(buildable)
    for trial in range(0 if custom else candidates):
        kind = rng.choice(kinds)
        fp, arm = footprint_variant(kind, A, rng)
        if arm < 4.8 and kind != "rect":
            continue
        fx0, fy0, fx1, fy1 = bbox(fp)
        if fx1 > bx1 - bx0 + 1e-6 or fy1 > by1 - by0 + 1e-6:
            continue
        for _ in range(8):
            ox = rng.uniform(bx0, bx1 - fx1)
            oy = rng.uniform(by0, by1 - fy1)
            cand = [(x + ox, y + oy) for x, y in fp]
            if not inside(cand, buildable):
                continue
            open_pts = [g for g in grid if not point_in(g[0], g[1], cand)]
            lit = sum(sun_hours(g, eq, [(cand, HOUSE_H)]) for g in open_pts[::2]) * 2
            depth = min(y for _, y in cand) - by0      # longer drive = worse
            score = lit * 4.0 - depth * 6.0 + rng.uniform(0, 20)
            if best is None or score > best[0]:
                best = (score, cand, kind)
    if best is None:
        return _fail(site, "No %s footprint of %.0f m2 fits the buildable area (%.0f m2); "
                           "try another shape, a smaller house_area or smaller setbacks."
                     % ("/".join(kinds), A, area(buildable)))
    _, F, site.shape = best
    houseP = [(F, HOUSE_H)]

    used = [F]
    # ---- parking and driveway
    bays = []
    pw, pd = 2.4 * max(0, int(cars)), 4.8
    yf = min(y for x, y in F if abs(x - E[0]) < 1e9)
    pad = None
    if cars:
        for dy in (0.0, 1.0, 2.0):
            for sx in [0, 1.5, -1.5, 3, -3, 4.5, -4.5, 6, -6, 8, -8]:
                py1 = yf - 1.0 - dy
                py0 = py1 - pd
                if py0 < 0.3:
                    continue
                cx = E[0] + sx
                c = make_ccw(_rect(cx - pw / 2.0, py0, cx + pw / 2.0, py1))
                if inside(grow(c, 0.3), P) and not overlap(c, F):
                    pad = c
                    break
            if pad:
                break
        if pad is None:         # beside the house
            for sx in [x for k in range(1, 30) for x in (k * 1.0, -k * 1.0)]:
                cx = E[0] + sx
                c = make_ccw(_rect(cx - pw / 2.0, 0.5, cx + pw / 2.0, 0.5 + pd))
                if inside(grow(c, 0.3), P) and not overlap(grow(c, 0.5), F):
                    pad = c
                    break
        if pad is None:
            site.issues.append(("WARN", "No room for %d parking bays (2.4 x 4.8 m each)." % cars))
        else:
            px0, py0, px1, py1 = bbox(pad)
            for k in range(int(cars)):
                bays.append(_rect(px0 + 2.4 * k, py0, px0 + 2.4 * (k + 1), py1))
            # driveway from the street edge to the pad, 3 m wide, kept inside the plot
            dx = min(max(E[0], px0 + 1.5), px1 - 1.5)
            drive = make_ccw(_rect(dx - 1.5, 0.0, dx + 1.5, py0))
            if py0 > 0.05:
                site.driveway = toW(drive)
                used.append(drive)
            used.append(pad)
    # ---- front door and path
    start = (E[0], 0.0)
    if pad is not None:
        px0, py0, px1, py1 = bbox(pad)
        start = ((px0 + px1) / 2.0, py1)
    _, fi, ft, door = nearest_on_polygon(start, F)
    path_line = [start, door] if pad is None else [start, (door[0], start[1]), door] \
        if abs(door[0] - start[0]) > 1.2 else [start, door]
    path_polys = []
    for a2, b2 in zip(path_line[:-1], path_line[1:]):
        if math.hypot(b2[0] - a2[0], b2[1] - a2[1]) > 0.2:
            path_polys.append(_strip(a2, b2, 1.2))
    site.path = [toW(p) for p in path_polys]
    path_line_pad = [start, door]

    # ---- patio on the sunniest facade
    best = None
    Fs = make_ccw(simplify_curve(F, 0.12)) if len(F) > 8 else F     # long walls of a curve
    gap = 0.15 if Fs is not F else 0.0
    nF = len(Fs)
    for i in range(nF):
        p, q = Fs[i], Fs[(i + 1) % nF]
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        if L < 3.0:
            continue
        ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
        ox, oy = uy, -ux                        # outward for CCW
        pl = min(L - 0.4, 7.0)
        m = ((p[0] + q[0]) / 2.0 + ox * gap, (p[1] + q[1]) / 2.0 + oy * gap)
        a2 = (m[0] - ux * pl / 2.0, m[1] - uy * pl / 2.0)
        b2 = (m[0] + ux * pl / 2.0, m[1] + uy * pl / 2.0)
        pt = make_ccw([a2, b2, (b2[0] + ox * patio_depth, b2[1] + oy * patio_depth),
                       (a2[0] + ox * patio_depth, a2[1] + oy * patio_depth)])
        if not inside(pt, P) or any(overlap(pt, u) for u in used[1:]) or \
                any(overlap(pt, pp) for pp in path_polys) or overlap(pt, F):
            continue
        c = centroid(pt)
        hrs = sun_hours((c[0] + ox * 0.5, c[1] + oy * 0.5), suns, houseP)
        if dist_point_seg(door, p, q)[0] < 1.0:
            hrs -= 3.0                          # not on the front-door facade
        if best is None or hrs > best[0]:
            best = (hrs, pt, (c[0], c[1]))
    patio = None
    if best is None:
        site.issues.append(("WARN", "No facade has room for a %.1f m deep patio." % patio_depth))
    else:
        patio = best[1]
        site.patio = toW(patio)
        used.append(patio)
    garden_local = centroid(patio) if patio else None

    # ---- pool where it gets the most sun
    pool_local = None
    if pool:
        pl, pwid = float(pool_size[0]), float(pool_size[1])
        best = None
        keep = [grow(F, 1.5)] + [grow(u, 1.0) for u in used[1:]] + \
               [grow(p, 1.0) for p in path_polys]
        for g in grid:
            for w_, h_ in ((pl, pwid), (pwid, pl)):
                c = make_ccw(_rect(g[0] - w_ / 2.0, g[1] - h_ / 2.0,
                                   g[0] + w_ / 2.0, g[1] + h_ / 2.0))
                if not inside(grow(c, 1.5), P) or any(overlap(c, k) for k in keep):
                    continue
                hrs = sum(sun_hours(p, suns, houseP) for p in c + [g]) / 5.0
                near = min(poly_dist(g, patio), 15.0) if patio else 0.0
                score = hrs - 0.08 * near
                if best is None or score > best[0]:
                    best = (score, c, hrs)
        if best is None:
            site.issues.append(("WARN", "The %.0f x %.0f m pool does not fit with 1.5 m "
                                        "clearance." % (pl, pwid)))
        else:
            site.pool = toW(best[1])
            pool_local = best[1]
            used.append(best[1])
            if garden_local is None:
                garden_local = centroid(best[1])

    # ---- trees: spaced out, away from house and hard surfaces, north side preferred
    nvec = (suns[len(suns) // 2][0], suns[len(suns) // 2][1]) if suns else (0.0, -1.0)
    cands = []
    for _ in range(600):
        p = (rng.uniform(x0, x1), rng.uniform(y0, y1))
        if not point_in(p[0], p[1], P) or nearest_on_polygon(p, P)[0] < 2.5:
            continue
        if poly_dist(p, F) < 5.0:
            continue
        if any(poly_dist(p, u) < 3.0 for u in used[1:] + path_polys):
            continue
        cx, cy = centroid(F)
        # away from the sun direction = shading nothing useful
        score = -((p[0] - cx) * nvec[0] + (p[1] - cy) * nvec[1]) + rng.uniform(0, 6)
        cands.append((score, p))
    cands.sort(key=lambda c: -c[0])
    green = area(P) - sum(area(u) for u in used) - sum(area(p) for p in path_polys)
    max_trees = max(0, min(10, int(green / 90.0)))
    trees = []
    for _, p in cands:
        if len(trees) >= max_trees:
            break
        if all(math.hypot(p[0] - q[0], p[1] - q[1]) >= tree_spacing for q, _, _ in trees):
            trees.append((p, rng.uniform(2.0, 3.0), rng.uniform(6.0, 8.0)))
    site.green_area = green

    # ---- sun hours with house + trees
    shade = houseP
    if patio:
        site.sun["patio"] = sun_hours(centroid(patio), suns, shade, trees)
    if pool_local:
        site.sun["pool"] = sun_hours(centroid(pool_local), suns, shade, trees)
    open_pts = [g for g in grid if not any(point_in(g[0], g[1], u) for u in used)]
    if open_pts:
        site.sun["garden"] = sum(sun_hours(g, suns, shade, trees) for g in open_pts) / \
            len(open_pts)

    # ---- back to world
    site.footprint = toW(F)
    site.parking = [toW(bb) for bb in bays]
    site.trees = [(toW([p])[0], r, h) for p, r, h in trees]
    site.door = toW([door])[0]
    site.entry = toW([E])[0]
    if garden_local is None:
        cx, cy = centroid(F)
        garden_local = (cx, cy + 10.0)
    site.garden_pt = toW([garden_local])[0]
    site.local_to_world = toW
    site.to_local = toL
    site.pad_local = pad
    site.path_local = path_polys
    _finish(site, B, F, A, front, side, rear, cars, path_line_pad)
    return site


def connect(site, house):
    """Paths from the parking (or the street) to the house's real front door, and from its
    garden door to the patio and on to the pool. Returns world polygons and report lines."""
    if site is None or not site.ok or not getattr(site, "to_local", None):
        return [], []
    toL, toW = site.to_local, site.local_to_world
    F = toL(site.footprint)
    E = (0.0, 0.0)
    pad = site.pad_local
    used = [toL(u) for u in [site.patio, site.pool] + site.parking if u]
    if site.driveway:
        used.append(toL(site.driveway))
    polys, notes = [], []

    def run(line):
        out = []
        for a2, b2 in zip(line[:-1], line[1:]):
            if math.hypot(b2[0] - a2[0], b2[1] - a2[1]) > 0.2:
                out.append(_strip(a2, b2, 1.2))
        return out

    def clear(line):
        for a2, b2 in zip(line[:-1], line[1:]):
            if segment_hits_polygon(a2, b2, F):
                return False
            mid = ((a2[0] + b2[0]) / 2.0, (a2[1] + b2[1]) / 2.0)
            if site.pool and point_in(mid[0], mid[1], toL(site.pool)):
                return False
        return True

    def route(a2, b2):
        """Straight, else an L either way round, else around the house corner nearest b."""
        for line in ([a2, b2], [a2, (b2[0], a2[1]), b2], [a2, (a2[0], b2[1]), b2]):
            if clear(line):
                return line
        # walk around the house, 0.9 m out, the shorter way round
        g = make_ccw(grow(F, 0.9))
        n = len(g)

        def seen(p):
            ok = [i for i in range(n) if not segment_hits_polygon(p, g[i], F)]
            return min(ok, key=lambda i: math.hypot(g[i][0] - p[0], g[i][1] - p[1])) \
                if ok else min(range(n), key=lambda i: math.hypot(g[i][0] - p[0],
                                                                    g[i][1] - p[1]))
        ia, ib = seen(a2), seen(b2)
        fwd = [g[(ia + k) % n] for k in range((ib - ia) % n + 1)]
        bwd = [g[(ia - k) % n] for k in range((ia - ib) % n + 1)]

        def length(line):
            return sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(line[:-1], line[1:]))
        return min(([a2] + fwd + [b2], [a2] + bwd + [b2]), key=length)

    fd = house.doors_out.get("front")
    if fd:
        door = toL([fd[0]])[0]
        if pad is not None:
            px0, py0, px1, py1 = bbox(pad)
            start = (min(max(door[0], px0 + 0.6), px1 - 0.6), py1)
        else:
            start = E
        polys += run(route(start, door))
        notes.append("Path: parking -> front door (%s)." % fd[2])
    gd = house.doors_out.get("garden")
    if gd:
        door = toL([gd[0]])[0]
        target = None
        if site.patio:
            P_ = toL(site.patio)
            if poly_dist(door, P_) > 0.3:
                target = nearest_on_polygon(door, P_)[3]
            else:
                target = door
            if site.pool:
                Q = toL(site.pool)
                c = centroid(Q)
                pp = nearest_on_polygon(c, P_)[3]
                qq = nearest_on_polygon(pp, Q)[3]
                if math.hypot(qq[0] - pp[0], qq[1] - pp[1]) > 0.3:
                    polys += run(route(pp, qq))
            notes.append("Garden door (%s) -> patio%s." % (gd[2], " -> pool" if site.pool
                                                            else ""))
        elif site.pool:
            Q = toL(site.pool)
            target = nearest_on_polygon(door, Q)[3]
            notes.append("Garden door (%s) -> pool." % gd[2])
        if target is not None and math.hypot(target[0] - door[0], target[1] - door[1]) > 0.3:
            polys += run(route(door, target))
    return [toW(p) for p in polys], notes


def _fail(site, msg):
    site.issues.insert(0, ("ERROR", msg))
    site.status, site.ok = "ERROR", False
    site.report = ["SITE: ERROR", "ERROR: " + msg]
    return site


def _finish(site, B, F, A, front, side, rear, cars, path_line):
    errs = [m for k, m in site.issues if k == "ERROR"]
    warns = [m for k, m in site.issues if k == "WARN"]
    site.status = "ERROR" if errs else ("WARNINGS" if warns else "OK")
    site.ok = not errs
    sa = area(B)
    r = ["SITE: %s" % site.status]
    for m in errs:
        r.append("ERROR: " + m)
    for m in warns:
        r.append("WARN: " + m)
    r.append("")
    r.append("Plot %.0f m2, buildable %.0f m2 after setbacks (front %.1f, side %.1f, rear "
             "%.1f m)" % (sa, area(site.buildable), front, side, rear))
    r.append("House footprint (%s) %.0f m2 = %.0f%% site coverage"
             % (site.shape, area(F), 100.0 * area(F) / sa))
    r.append("Parking %d bay(s) 2.4 x 4.8 m, driveway 3.0 m, path 1.2 m"
             % len(site.parking))
    if site.patio:
        r.append("Patio %.1f m2, %.1f h direct sun/day (avg of 21 Mar, 21 Jun, 21 Dec)"
                 % (area(site.patio), site.sun.get("patio", 0.0)))
    if site.pool:
        r.append("Pool %.0f m2, %.1f h direct sun/day" % (area(site.pool),
                                                          site.sun.get("pool", 0.0)))
    r.append("Trees %d, green space %.0f m2 (%.0f%% of plot), garden %.1f h sun/day"
             % (len(site.trees), site.green_area, 100.0 * site.green_area / sa,
                site.sun.get("garden", 0.0)))
    r.append("")
    r.append("Setbacks, pool and tree rules are typical defaults, not planning rules: check "
             "the local plan.")
    site.report = r
