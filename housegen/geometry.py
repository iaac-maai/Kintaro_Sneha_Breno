"""Plain-Python 2D geometry for orthogonal (axis-aligned) polygons and rectangles.

No Rhino imports here, so everything can be tested with ordinary Python.
A polygon is a list of (x, y) tuples, counter-clockwise, without a repeated last point.
A segment on an axis line is (orient, coord, s0, s1):
    orient "h": horizontal line y = coord, running from x = s0 to x = s1
    orient "v": vertical line x = coord, running from y = s0 to y = s1
"""
import math

TOL = 1e-6


class GeometryError(ValueError):
    """The boundary cannot be used. The message is shown to the designer."""


class Rect(object):
    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, x0, y0, x1, y1):
        self.x0, self.x1 = min(x0, x1), max(x0, x1)
        self.y0, self.y1 = min(y0, y1), max(y0, y1)

    def __repr__(self):
        return "Rect(%.3f, %.3f, %.3f, %.3f)" % (self.x0, self.y0, self.x1, self.y1)

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def area(self):
        return self.w * self.h

    @property
    def cx(self):
        return 0.5 * (self.x0 + self.x1)

    @property
    def cy(self):
        return 0.5 * (self.y0 + self.y1)

    @property
    def min_dim(self):
        return min(self.w, self.h)

    @property
    def max_dim(self):
        return max(self.w, self.h)

    def span(self, axis):
        return (self.x0, self.x1) if axis == "x" else (self.y0, self.y1)

    def length(self, axis):
        a, b = self.span(axis)
        return b - a

    def long_axis(self):
        return "x" if self.w >= self.h else "y"

    def corners(self):
        return [(self.x0, self.y0), (self.x1, self.y0), (self.x1, self.y1), (self.x0, self.y1)]

    def edges(self):
        return [("h", self.y0, self.x0, self.x1), ("v", self.x1, self.y0, self.y1),
                ("h", self.y1, self.x0, self.x1), ("v", self.x0, self.y0, self.y1)]

    def split(self, axis, p):
        """Cut with a line perpendicular to `axis` at coordinate p. Returns (low, high)."""
        if axis == "x":
            return Rect(self.x0, self.y0, p, self.y1), Rect(p, self.y0, self.x1, self.y1)
        return Rect(self.x0, self.y0, self.x1, p), Rect(self.x0, p, self.x1, self.y1)

    def sub(self, axis, a, b, cross=None):
        """Rectangle running from a to b along `axis`, and over `cross` (c0, c1) across it."""
        c0, c1 = cross if cross else self.span(other(axis))
        if axis == "x":
            return Rect(a, c0, b, c1)
        return Rect(c0, a, c1, b)

    def shrink(self, left, right, bottom, top):
        return Rect(self.x0 + left, self.y0 + bottom, self.x1 - right, self.y1 - top)


def other(axis):
    return "y" if axis == "x" else "x"


def overlap(a0, a1, b0, b1):
    return min(a1, b1) - max(a0, b0)


def shared_edge(a, b, tol=1e-4):
    """Segment shared by the boundaries of two touching rectangles, or None."""
    for xa, xb in ((a.x1, b.x0), (a.x0, b.x1)):
        if abs(xa - xb) < tol:
            lo, hi = max(a.y0, b.y0), min(a.y1, b.y1)
            if hi - lo > tol:
                return ("v", xa, lo, hi)
    for ya, yb in ((a.y1, b.y0), (a.y0, b.y1)):
        if abs(ya - yb) < tol:
            lo, hi = max(a.x0, b.x0), min(a.x1, b.x1)
            if hi - lo > tol:
                return ("h", ya, lo, hi)
    return None


def seg_length(seg):
    return seg[3] - seg[2] if seg else 0.0


def rect_touch(rect, seg, tol=1e-4):
    """Length along which the boundary of `rect` lies on segment `seg`."""
    if seg is None:
        return 0.0
    o, c, s0, s1 = seg
    if o == "v":
        if abs(rect.x0 - c) < tol or abs(rect.x1 - c) < tol:
            return max(0.0, overlap(rect.y0, rect.y1, s0, s1))
    else:
        if abs(rect.y0 - c) < tol or abs(rect.y1 - c) < tol:
            return max(0.0, overlap(rect.x0, rect.x1, s0, s1))
    return 0.0


def rect_contact(rect, seg, tol=1e-4):
    """The part of `seg` that lies on the boundary of `rect` (a segment), or None."""
    if rect_touch(rect, seg, tol) <= tol:
        return None
    o, c, s0, s1 = seg
    lo, hi = (rect.y0, rect.y1) if o == "v" else (rect.x0, rect.x1)
    return (o, c, max(s0, lo), min(s1, hi))


# ---------------------------------------------------------------------- polygons
def signed_area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return 0.5 * s


def clean_polygon(pts, tol=1e-4):
    """Drop z, the repeated closing point, duplicates and collinear points; make CCW."""
    p = [(float(x), float(y)) for x, y in [(q[0], q[1]) for q in pts]]
    if len(p) > 1 and math.hypot(p[0][0] - p[-1][0], p[0][1] - p[-1][1]) < tol:
        p = p[:-1]
    out = []
    for q in p:
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > tol:
            out.append(q)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) < tol:
        out.pop()
    changed = True
    while changed and len(out) >= 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) < tol * max(1.0, math.hypot(c[0] - a[0], c[1] - a[1])):
                out.pop(i)
                changed = True
                break
    if len(out) < 3:
        raise GeometryError("The boundary curve has fewer than 3 distinct corners.")
    if signed_area(out) < 0:
        out.reverse()
    return out


def check_orthogonal(pts, tol=1e-3):
    """Raise unless every edge is parallel to the X or Y axis; return snapped points."""
    n = len(pts)
    bad = []
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if abs(x1 - x0) > tol and abs(y1 - y0) > tol:
            bad.append(i)
    if bad:
        raise GeometryError(
            "The boundary must be an orthogonal polyline (every edge parallel to the X or Y "
            "axis). %d edge(s) are angled or curved. Rotate the curve to the world axes or "
            "redraw it with Ortho on." % len(bad))
    snapped = list(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = snapped[i], snapped[(i + 1) % n]
        j = (i + 1) % n
        if abs(x1 - x0) <= tol:
            snapped[j] = (x0, snapped[j][1])
        else:
            snapped[j] = (snapped[j][0], y0)
    return snapped


def polygon_edges(pts):
    """Edges as segments (orient, coord, s0, s1) with s0 < s1."""
    segs = []
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if abs(y1 - y0) < TOL:
            segs.append(("h", y0, min(x0, x1), max(x0, x1)))
        else:
            segs.append(("v", x0, min(y0, y1), max(y0, y1)))
    return segs


def is_simple(pts, tol=1e-6):
    """True when no two non-adjacent edges of the orthogonal polygon touch."""
    n = len(pts)
    segs = polygon_edges(pts)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            a, b = segs[i], segs[j]
            if a[0] == b[0]:
                if abs(a[1] - b[1]) < tol and overlap(a[2], a[3], b[2], b[3]) > -tol:
                    return False
            else:
                h, v = (a, b) if a[0] == "h" else (b, a)
                if (v[2] - tol <= h[1] <= v[3] + tol) and (h[2] - tol <= v[1] <= h[3] + tol):
                    return False
    return True


def offset_inward(pts, d):
    """Offset a CCW orthogonal polygon inwards by d. Raises when it collapses."""
    n = len(pts)
    lines = []
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        nx, ny = -dy / L, dx / L          # left normal = inward for CCW
        if abs(dy) < TOL:
            lines.append(("h", y0 + ny * d))
        else:
            lines.append(("v", x0 + nx * d))
    out = []
    for i in range(n):
        a, b = lines[i - 1], lines[i]
        if a[0] == "h":
            out.append((b[1], a[1]))
        else:
            out.append((a[1], b[1]))
    if signed_area(out) <= 0 or not is_simple(out):
        raise GeometryError(
            "The boundary is too narrow for the %.2f m wall offset somewhere along it." % d)
    # each edge must keep its direction, otherwise a narrow part has flipped inside out
    for i in range(n):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
        (cx, cy), (dx_, dy_) = out[i], out[(i + 1) % n]
        if (bx - ax) * (dx_ - cx) + (by - ay) * (dy_ - cy) <= 0:
            raise GeometryError(
                "The boundary is too narrow for the %.2f m wall offset somewhere along it." % d)
    return out


def point_in_polygon(x, y, pts):
    inside = False
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if xi > x:
                inside = not inside
    return inside


# ---------------------------------------------------------------- decomposition
def _decompose_x(pts):
    xs = sorted(set(round(p[0], 6) for p in pts))
    hsegs = [s for s in polygon_edges(pts) if s[0] == "h"]
    rects = []
    active = {}                     # (y0, y1) -> index into rects, for cells ending at xa
    for xa, xb in zip(xs[:-1], xs[1:]):
        xm = 0.5 * (xa + xb)
        ys = sorted(s[1] for s in hsegs if s[2] < xm < s[3])
        new_active = {}
        for k in range(0, len(ys) - 1, 2):
            key = (round(ys[k], 6), round(ys[k + 1], 6))
            if key in active:
                r = rects[active[key]]
                rects[active[key]] = Rect(r.x0, r.y0, xb, r.y1)
                new_active[key] = active[key]
            else:
                rects.append(Rect(xa, ys[k], xb, ys[k + 1]))
                new_active[key] = len(rects) - 1
        active = new_active
    return rects


def decompose(pts, axis="x"):
    """Split an orthogonal polygon into rectangles with cuts perpendicular to `axis`."""
    if axis == "x":
        return _decompose_x(pts)
    tr = [(y, x) for x, y in pts]
    return [Rect(r.y0, r.x0, r.y1, r.x1) for r in _decompose_x(tr)]


def adjacency(rects, min_len=0.5):
    n = len(rects)
    adj = {i: [] for i in range(n)}
    for i in range(n):
        for j in range(i + 1, n):
            seg = shared_edge(rects[i], rects[j])
            if seg and seg_length(seg) >= min_len:
                adj[i].append(j)
                adj[j].append(i)
    return adj


def order_as_chain(rects):
    """Return (ordered rects, is_path). Path order when the adjacency graph is a path,
    otherwise a depth-first order from the most remote rectangle."""
    n = len(rects)
    if n == 1:
        return list(rects), True
    adj = adjacency(rects)
    edges = sum(len(v) for v in adj.values()) // 2
    degrees = [len(adj[i]) for i in range(n)]
    start = degrees.index(min(degrees))
    order, seen, stack = [], set(), [start]
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        order.append(i)
        for j in sorted(adj[i], key=lambda k: -rects[k].area):
            if j not in seen:
                stack.append(j)
    connected = len(seen) == n
    is_path = connected and edges == n - 1 and max(degrees) <= 2
    for i in range(n):              # unreachable leftovers (should not happen)
        if i not in seen:
            order.append(i)
    return [rects[i] for i in order], is_path
