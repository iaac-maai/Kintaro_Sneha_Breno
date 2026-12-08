"""General (non-orthogonal) polygon tools in plain Python.

Polygons are lists of (x, y), counter-clockwise, without a repeated closing point.
"""
import math

from .geometry import GeometryError, signed_area

EPS = 1e-9


# ------------------------------------------------------------------ basics
def area(pts):
    return abs(signed_area(pts))


def centroid(pts):
    a = signed_area(pts)
    if abs(a) < EPS:
        n = len(pts)
        return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)
    cx = cy = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        f = x0 * y1 - x1 * y0
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    return (cx / (6 * a), cy / (6 * a))


def bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def rotate(pts, ang, origin=(0.0, 0.0)):
    c, s = math.cos(ang), math.sin(ang)
    ox, oy = origin
    return [(ox + (x - ox) * c - (y - oy) * s, oy + (x - ox) * s + (y - oy) * c) for x, y in pts]


def make_ccw(pts):
    return list(reversed(pts)) if signed_area(pts) < 0 else list(pts)


def perimeter(pts):
    n = len(pts)
    return sum(math.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1])
               for i in range(n))


def simplify(pts, tol=1e-4):
    """Remove duplicate and collinear vertices."""
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > tol:
            out.append(p)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) <= tol * max(1e-9, math.hypot(c[0] - a[0], c[1] - a[1])):
                out.pop(i)
                changed = True
                break
    return out


def _seg_intersect(p1, p2, p3, p4):
    d1x, d1y = p2[0] - p1[0], p2[1] - p1[1]
    d2x, d2y = p4[0] - p3[0], p4[1] - p3[1]
    den = d1x * d2y - d1y * d2x
    if abs(den) < EPS:
        return None
    t = ((p3[0] - p1[0]) * d2y - (p3[1] - p1[1]) * d2x) / den
    u = ((p3[0] - p1[0]) * d1y - (p3[1] - p1[1]) * d1x) / den
    return t, u


def is_simple(pts):
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = pts[j], pts[(j + 1) % n]
            r = _seg_intersect(a, b, c, d)
            if r and -1e-9 <= r[0] <= 1 + 1e-9 and -1e-9 <= r[1] <= 1 + 1e-9:
                return False
    return True


def segment_hits_polygon(p, q, pts):
    """True when segment p-q crosses an edge of the polygon or q lies inside it."""
    n = len(pts)
    for i in range(n):
        r = _seg_intersect(p, q, pts[i], pts[(i + 1) % n])
        if r and 0 < r[0] <= 1 and 0 <= r[1] <= 1:
            return True
    return False


def point_in(x, y, pts):
    inside = False
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            if x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def dist_point_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < EPS else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy), t


def nearest_on_polygon(p, pts):
    """(distance, edge index, t along edge, point)."""
    best = None
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        d, t = dist_point_seg(p, a, b)
        if best is None or d < best[0]:
            best = (d, i, t, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return best


# ------------------------------------------------------------------ offsets
def offset(pts, dists):
    """Offset a CCW polygon inwards; dists is one number or one number per edge (edge i runs
    from pts[i] to pts[i+1]). Vertex count and order are kept, so offsets line up index by
    index. Raises GeometryError when the result folds over itself."""
    n = len(pts)
    if not isinstance(dists, (list, tuple)):
        dists = [dists] * n
    lines = []
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0) or 1e-12
        nx, ny = -(y1 - y0) / L, (x1 - x0) / L       # left normal = inward for CCW
        d = dists[i]
        lines.append(((x0 + nx * d, y0 + ny * d), ((x1 - x0) / L, (y1 - y0) / L), (nx, ny), d))
    out = []
    for i in range(n):
        (pa, da, na, ra), (pb, db, nb, rb) = lines[i - 1], lines[i]
        den = da[0] * db[1] - da[1] * db[0]
        if abs(den) < 1e-6:                            # (almost) straight on
            x, y = pts[i]
            out.append((x + nb[0] * rb, y + nb[1] * rb))
            continue
        t = ((pb[0] - pa[0]) * db[1] - (pb[1] - pa[1]) * db[0]) / den
        x, y = pa[0] + t * da[0], pa[1] + t * da[1]
        # cap very sharp mitres
        px, py = pts[i]
        lim = 4.0 * max(abs(ra), abs(rb), 1e-9)
        if math.hypot(x - px, y - py) > lim:
            mx, my = na[0] + nb[0], na[1] + nb[1]
            m = math.hypot(mx, my) or 1.0
            x, y = px + mx / m * lim, py + my / m * lim
        out.append((x, y))
    if signed_area(out) <= 0:
        raise GeometryError("The boundary is too narrow for the wall thickness somewhere.")
    for i in range(n):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
        (cx, cy), (dx_, dy_) = out[i], out[(i + 1) % n]
        if (bx - ax) * (dx_ - cx) + (by - ay) * (dy_ - cy) < -1e-9:
            raise GeometryError("The boundary is too narrow for the wall thickness somewhere.")
    return out


# ------------------------------------------------------------------ clipping
def clip_halfplane(pts, a, b, c):
    """Keep the part of the polygon where a*x + b*y <= c (Sutherland-Hodgman)."""
    out = []
    n = len(pts)
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        fp = a * p[0] + b * p[1] - c
        fq = a * q[0] + b * q[1] - c
        if fp <= 0:
            out.append(p)
        if (fp < 0 < fq) or (fq < 0 < fp):
            t = fp / (fp - fq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def clip_rect(pts, x0, y0, x1, y1):
    r = clip_halfplane(pts, -1, 0, -x0)
    if len(r) >= 3:
        r = clip_halfplane(r, 1, 0, x1)
    if len(r) >= 3:
        r = clip_halfplane(r, 0, -1, -y0)
    if len(r) >= 3:
        r = clip_halfplane(r, 0, 1, y1)
    return r if len(r) >= 3 else []


# ------------------------------------------------------------------ frames
def frame_candidates(pts):
    """Candidate plan orientations (radians, in [0, pi/2)): the directions of the longest
    edges, weighted by length, plus the minimum-area bounding box."""
    n = len(pts)
    weight = {}
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0)
        if L < 1e-9:
            continue
        a = math.atan2(y1 - y0, x1 - x0) % (math.pi / 2)
        key = round(a, 3) % round(math.pi / 2, 3)
        weight[key] = weight.get(key, 0.0) + L
    ranked = sorted(weight.items(), key=lambda kv: -kv[1])
    cands = [k for k, _ in ranked[:3]]
    best = None
    for k in [k for k, _ in ranked[:12]]:
        r = rotate(pts, -k)
        x0, y0, x1, y1 = bbox(r)
        a = (x1 - x0) * (y1 - y0)
        if best is None or a < best[0]:
            best = (a, k)
    if best and best[1] not in cands:
        cands.append(best[1])
    return cands or [0.0]


def is_orthogonal(pts, tol=1e-3):
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if abs(x1 - x0) > tol and abs(y1 - y0) > tol:
            return False
    return True


def snap_orthogonal(pts, tol=None):
    """Make an almost-orthogonal polygon exactly orthogonal: each edge is called vertical
    or horizontal by its larger delta and its two ends get the edge's mean x (or y)."""
    n = len(pts)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    for i in range(n):
        j = (i + 1) % n
        (x0, y0), (x1, y1) = pts[i], pts[j]
        if abs(x1 - x0) < abs(y1 - y0):
            xs[i] = xs[j] = 0.5 * (x0 + x1)
        else:
            ys[i] = ys[j] = 0.5 * (y0 + y1)
    return list(zip(xs, ys))


# ------------------------------------------------------------------ loops
def loops_from_segments(segs, tol=1e-5):
    """Chain undirected segments [((x0,y0),(x1,y1)), ...] into closed loops."""
    def key(p):
        return (round(p[0] / tol), round(p[1] / tol))

    adj = {}
    pts = {}
    edges = []
    for a, b in segs:
        ka, kb = key(a), key(b)
        if ka == kb:
            continue
        pts.setdefault(ka, a)
        pts.setdefault(kb, b)
        idx = len(edges)
        edges.append((ka, kb))
        adj.setdefault(ka, []).append(idx)
        adj.setdefault(kb, []).append(idx)
    used = [False] * len(edges)
    loops = []
    for start in range(len(edges)):
        if used[start]:
            continue
        used[start] = True
        k0, k = edges[start]
        loop = [pts[k0]]
        prev = k0
        guard = 0
        while k != k0 and guard < len(edges) + 5:
            guard += 1
            loop.append(pts[k])
            nxt = None
            # prefer the unused edge that turns least sharply (keeps loops apart at pinches)
            for e in adj.get(k, []):
                if not used[e]:
                    nxt = e
                    break
            if nxt is None:
                break
            used[nxt] = True
            a, b = edges[nxt]
            prev, k = k, (b if a == k else a)
        if k == k0 and len(loop) >= 3:
            loops.append(loop)
    return loops


def ortho_approx(pts, cell, phase=(0.0, 0.0), fill=0.5):
    """Orthogonal approximation of a polygon: union of grid cells that are at least `fill`
    covered. Returns the largest resulting outline (CCW), or None."""
    x0, y0, x1, y1 = bbox(pts)
    gx0 = x0 - cell + (phase[0] % cell)
    gy0 = y0 - cell + (phase[1] % cell)
    nx = int(math.ceil((x1 - gx0) / cell)) + 1
    ny = int(math.ceil((y1 - gy0) / cell)) + 1
    full = set()
    for i in range(nx):
        for j in range(ny):
            cx0, cy0 = gx0 + i * cell, gy0 + j * cell
            piece = clip_rect(pts, cx0, cy0, cx0 + cell, cy0 + cell)
            if piece and area(piece) >= fill * cell * cell:
                full.add((i, j))
    if not full:
        return None
    # keep the largest 4-connected group of cells
    groups, seen = [], set()
    for c in full:
        if c in seen:
            continue
        stack, g = [c], []
        seen.add(c)
        while stack:
            i, j = stack.pop()
            g.append((i, j))
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = (i + d[0], j + d[1])
                if nb in full and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        groups.append(g)
    g = set(max(groups, key=len))
    segs = []
    for i, j in g:
        cx0, cy0 = gx0 + i * cell, gy0 + j * cell
        cx1, cy1 = cx0 + cell, cy0 + cell
        if (i, j - 1) not in g:
            segs.append(((cx0, cy0), (cx1, cy0)))
        if (i + 1, j) not in g:
            segs.append(((cx1, cy0), (cx1, cy1)))
        if (i, j + 1) not in g:
            segs.append(((cx1, cy1), (cx0, cy1)))
        if (i - 1, j) not in g:
            segs.append(((cx0, cy1), (cx0, cy0)))
    loops = loops_from_segments(segs)
    if not loops:
        return None
    best = max(loops, key=area)
    best = simplify(make_ccw(best))
    return best if len(best) >= 4 else None


def simplify_curve(pts, tol=0.12):
    """Douglas-Peucker on a closed polygon: drop vertices that lie within tol of the chord.
    A curve divided into short pieces becomes fewer, longer straight walls (long enough for
    windows and doors) while staying within tol of the drawn shape."""
    n = len(pts)
    if n <= 8:
        return list(pts)
    # split the ring at the two vertices furthest apart
    i0 = 0
    i1 = max(range(n), key=lambda k: (pts[k][0] - pts[0][0]) ** 2 + (pts[k][1] - pts[0][1]) ** 2)
    i0 = max(range(n), key=lambda k: (pts[k][0] - pts[i1][0]) ** 2 + (pts[k][1] - pts[i1][1]) ** 2)

    def dp(chain):
        if len(chain) <= 2:
            return chain
        a, b = chain[0], chain[-1]
        d, k = max((dist_point_seg(p, a, b)[0], j) for j, p in enumerate(chain[1:-1], 1))
        if d <= tol:
            return [a, b]
        return dp(chain[:k + 1])[:-1] + dp(chain[k:])

    ring = pts[i0:] + pts[:i0]
    j = (i1 - i0) % n
    out = dp(ring[:j + 1])[:-1] + dp(ring[j:] + [ring[0]])[:-1]
    return out if len(out) >= 3 else list(pts)
