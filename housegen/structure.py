"""Preliminary reinforced-concrete frame: columns, beams, grid and sizes.

RIBA does not set structural rules; this follows common UK preliminary-sizing rules of thumb
(The Concrete Centre, "Economic Concrete Frame Elements to Eurocode 2"; IStructE "Manual for
the design of concrete building structures to EC2"):
    - columns where walls meet and at every corner of the outside wall,
    - beams along the wall lines, no beam span over MAX_SPAN (extra columns are added),
    - beam depth about span / 12 (simply supported), never under 300 mm, width 250 mm,
    - columns 250 x 250 mm for a single-storey roof load (the fire-resistance minimum),
    - 200 mm flat slab spanning onto the beams; spans over MAX_SPAN are flagged.
All sizes are for early design only and must be checked by a structural engineer.
"""
import math

MAX_SPAN = 6.0
COLUMN = 0.25
BEAM_W = 0.25
SLAB = 0.20
SNAP = 0.45


def beam_depth(span):
    return max(0.30, math.ceil(span / 12.0 / 0.05) * 0.05)


def _dist_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1]), 0.0
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
    tc = max(0.0, min(1.0, t))
    return math.hypot(p[0] - a[0] - tc * dx, p[1] - a[1] - tc * dy), t


def _turn(a, b, c):
    """Turning angle (degrees) at b."""
    v1 = (b[0] - a[0], b[1] - a[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    l1, l2 = math.hypot(*v1), math.hypot(*v2)
    if l1 < 1e-9 or l2 < 1e-9:
        return 0.0
    cs = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
    return math.degrees(math.acos(cs))


def _add(cols, p):
    if all(math.hypot(p[0] - q[0], p[1] - q[1]) > SNAP for q in cols):
        cols.append(p)
        return True
    return False


def plan_structure(center, wall_lines, H, max_span=MAX_SPAN, rooms=None, corner_deg=20.0):
    """center: wall centre-line polygon (plan frame). wall_lines: interior wall centre lines
    as point pairs. Returns dict(columns, beams, grid, labels, report, slab_warnings).
    On curved outlines columns go only at real corners (turn > corner_deg), wall junctions
    and every <= max_span along the perimeter; the edge beam follows the curve."""
    n = len(center)
    wall_lines = [l for l in wall_lines
                  if math.hypot(l[1][0] - l[0][0], l[1][1] - l[0][1]) > 0.3]
    cols = []
    for k in range(n):
        if _turn(center[k - 1], center[k], center[(k + 1) % n]) > corner_deg:
            _add(cols, center[k])
    for a, b in wall_lines:
        _add(cols, a)
        _add(cols, b)
    for i in range(len(wall_lines)):
        for j in range(i + 1, len(wall_lines)):
            (a, b), (c, d) = wall_lines[i], wall_lines[j]
            r = _cross(a, b, c, d)
            if r is not None:
                _add(cols, r)

    beams = []
    # ---- perimeter: arc-length positions of columns on the outline
    cum = [0.0]
    for k in range(n):
        p, q = center[k], center[(k + 1) % n]
        cum.append(cum[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
    per = cum[-1]

    def at(s):
        s %= per
        for k in range(n):
            if cum[k + 1] >= s - 1e-12:
                p, q = center[k], center[(k + 1) % n]
                L = cum[k + 1] - cum[k]
                t = 0.0 if L < 1e-12 else (s - cum[k]) / L
                return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
        return center[0]

    stops = []
    for c in cols:
        for k in range(n):
            p, q = center[k], center[(k + 1) % n]
            d, t = _dist_seg(c, p, q)
            if d < 0.08 and -1e-6 <= t <= 1 + 1e-6:
                stops.append(cum[k] + max(0.0, min(1.0, t)) * (cum[k + 1] - cum[k]))
                break
    stops = sorted(set(round(x, 6) for x in stops)) or [0.0]
    full = []
    for s0, s1 in zip(stops, stops[1:] + [stops[0] + per]):
        k = int(math.ceil((s1 - s0) / max_span - 1e-9))
        for m in range(k):
            full.append(s0 + (s1 - s0) * m / k)
    for s0 in full:
        _add(cols, at(s0))
    full = sorted(set(round(x % per, 6) for x in full))
    for s0, s1 in zip(full, full[1:] + [full[0] + per]):
        span = s1 - s0
        if span < 0.3:
            continue
        mids = []
        for base in (0.0, per):
            for k in range(n):
                if s0 + 1e-6 < cum[k] + base < s1 - 1e-6:
                    mids.append((cum[k] + base, center[k]))
        pts = [at(s0)] + [p for _, p in sorted(mids)] + [at(s1)]
        depth = beam_depth(span)
        for p, q in zip(pts[:-1], pts[1:]):
            if math.hypot(q[0] - p[0], q[1] - p[1]) > 1e-6:
                beams.append((p, q, span, depth))

    # ---- interior wall lines
    for a, b in wall_lines:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        on = sorted(set([0.0, 1.0] + [round(t, 6) for c in cols
                                      for d, t in [_dist_seg(c, a, b)]
                                      if d < 0.08 and -1e-6 <= t <= 1 + 1e-6]))
        st = [on[0]]
        for t0, t1 in zip(on[:-1], on[1:]):
            k = int(math.ceil((t1 - t0) * L / max_span - 1e-9))
            for m in range(1, k):
                t = t0 + (t1 - t0) * m / k
                _add(cols, (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                st.append(t)
            st.append(t1)
        for t0, t1 in zip(st[:-1], st[1:]):
            span = (t1 - t0) * L
            if span < 0.3:
                continue
            p = (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0)
            q = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
            beams.append((p, q, span, beam_depth(span)))
    # structural grid: column lines shared by two or more columns, along plan X and Y
    def gridvals(idx):
        vals = sorted(c[idx] for c in cols)
        groups = []
        for v in vals:
            if groups and abs(v - groups[-1][-1]) < 0.05:
                groups[-1].append(v)
            else:
                groups.append([v])
        return [sum(g) / len(g) for g in groups if len(g) >= 2]

    xs, ys = gridvals(0), gridvals(1)
    x0 = min(p[0] for p in center) - 1.5
    x1 = max(p[0] for p in center) + 1.5
    y0 = min(p[1] for p in center) - 1.5
    y1 = max(p[1] for p in center) + 1.5
    grid, labels = [], []
    for k, x in enumerate(xs):
        grid.append(((x, y0), (x, y1)))
        labels.append(((x, y0 - 0.6), str(k + 1)))
    for k, y in enumerate(ys):
        grid.append(((x0, y), (x1, y)))
        labels.append(((x0 - 0.6, y), _letter(k)))

    report = ["STRUCTURE (preliminary RC frame - check with an engineer)"]
    if beams:
        spans = [b[2] for b in beams]
        report.append("  %d columns %dx%d mm, %d beams, longest span %.2f m (limit %.1f m)"
                      % (len(cols), COLUMN * 1000, COLUMN * 1000, len(beams), max(spans),
                         max_span))
        sizes = {}
        for b in beams:
            key = (int(round(BEAM_W * 1000)), int(round(b[3] * 1000)))
            sizes[key] = sizes.get(key, 0) + 1
        for (w, d), c in sorted(sizes.items()):
            report.append("  beam %d x %d mm (w x d): %d" % (w, d, c))
        report.append("  roof slab %d mm, grid %d x %d lines" % (SLAB * 1000, len(xs), len(ys)))
    slab_warn = []
    for r in rooms or []:
        if getattr(r, "width", 0) > max_span and r.kind != "corridor":
            slab_warn.append("%s spans %.1f m both ways: the slab needs a downstand beam or a "
                             "thicker slab." % (r.name, r.width))
    return dict(columns=cols, beams=beams, grid=grid, labels=labels, report=report,
                slab_warnings=slab_warn, height=H)


def _letter(k):
    s = ""
    k += 1
    while k:
        k, r = divmod(k - 1, 26)
        s = chr(65 + r) + s
    return s


def _cross(a, b, c, d):
    d1 = (b[0] - a[0], b[1] - a[1])
    d2 = (d[0] - c[0], d[1] - c[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-12:
        return None
    t = ((c[0] - a[0]) * d2[1] - (c[1] - a[1]) * d2[0]) / den
    u = ((c[0] - a[0]) * d1[1] - (c[1] - a[1]) * d1[0]) / den
    if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
        return (a[0] + t * d1[0], a[1] + t * d1[1])
    return None


def prisms(st):
    """Column and beam solids as prisms (polygon, z0, z1, kind)."""
    H = st["height"]
    out_c, out_b = [], []
    h = COLUMN / 2.0
    for x, y in st["columns"]:
        out_c.append(([(x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h)],
                      0.0, H, "column"))
    for p, q, span, depth in st["beams"]:
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
        nx, ny = -uy * BEAM_W / 2.0, ux * BEAM_W / 2.0
        out_b.append(([(p[0] - nx, p[1] - ny), (q[0] - nx, q[1] - ny),
                       (q[0] + nx, q[1] + ny), (p[0] + nx, p[1] + ny)], H - depth, H, "beam"))
    return out_c, out_b
