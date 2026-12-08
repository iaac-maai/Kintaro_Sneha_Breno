"""Roof options: flat, mono (lean-to), gable and hip.

    solids = make_roof(outline_local, style, base_z, pitch_deg, overhang, flip, high_pt)

Works in the plan frame (outline axis-aligned when the footprint is orthogonal).
Returns a dict of lists of solids; each solid is a list of planar 3D faces
[(x, y, z), ...] that together close a volume:
    roof    the roof covering (sheets about 0.15 m thick, with the overhang)
    gables  wall-coloured infill between the wall top and the roof (gable ends,
            the high side of a mono roof, the attic under hips)
    notes   report lines / warnings

Orthogonal footprints are covered by their maximal rectangles; each gets its own
gable or hip and the overlapping volumes meet in valleys, like a real cut roof.
Free (non-orthogonal) footprints: the hip uses the planes of the convex hull edges, the
gable the two long sides of the bounding box; the roof is the lowest of those planes,
cut to the footprint, and the attic walls close it (bays get taller eaves).
Typical pitches: clay tiles 30-40 deg, slate 25-45 deg, metal 5-15 deg (mono).
"""
import math

from .polygon import area, bbox, make_ccw, point_in, offset, is_orthogonal, clip_halfplane
from .geometry import GeometryError

SHEET = 0.15            # roof build-up thickness
LIFT = 0.03             # sheets sit just above the attic infill (no z-fighting)
MONO_RISE = 3.0         # highest rise of a mono roof across the house
PARAPET = 0.45          # flat roof parapet above the slab
PARAPET_T = 0.20

STYLES = ("flat", "mono", "gable", "hip")


# ---------------------------------------------------------------- solids helpers
def prism_faces(poly, z0, z1):
    poly = make_ccw(poly)
    n = len(poly)
    faces = [[(x, y, z0) for x, y in reversed(poly)], [(x, y, z1) for x, y in poly]]
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        faces.append([(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1)])
    return faces


def lifted_solid(poly, zbot, ztop):
    """Volume between z = zbot(x, y) and z = ztop(x, y) over a polygon, both planar."""
    poly = make_ccw(poly)
    n = len(poly)
    top = [(x, y, ztop(x, y)) for x, y in poly]
    bot = [(x, y, zbot(x, y)) for x, y in reversed(poly)]
    faces = [bot, top]
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        faces.append([(a[0], a[1], zbot(*a)), (b[0], b[1], zbot(*b)),
                      (b[0], b[1], ztop(*b)), (a[0], a[1], ztop(*a))])
    return faces


def _clean(face, tol=1e-6):
    out = []
    for p in face:
        if not out or max(abs(p[i] - out[-1][i]) for i in range(3)) > tol:
            out.append(p)
    if len(out) > 1 and max(abs(out[0][i] - out[-1][i]) for i in range(3)) < tol:
        out.pop()
    return out


def _solid(faces):
    faces = [_clean(f) for f in faces]
    return [f for f in faces if len(f) >= 3]


# ---------------------------------------------------------------- rectangle cover
def max_rectangles(pts):
    """Maximal axis-aligned rectangles inside an orthogonal polygon (cover, not partition)."""
    xs = sorted(set(round(p[0], 6) for p in pts))
    ys = sorted(set(round(p[1], 6) for p in pts))
    nx, ny = len(xs) - 1, len(ys) - 1
    cell = [[point_in((xs[i] + xs[i + 1]) / 2.0, (ys[j] + ys[j + 1]) / 2.0, pts)
             for j in range(ny)] for i in range(nx)]

    def full(i0, i1, j0, j1):
        return all(cell[i][j] for i in range(i0, i1) for j in range(j0, j1))

    rects = set()
    for i in range(nx):
        for j in range(ny):
            if not cell[i][j]:
                continue
            for grow_x_first in (True, False):
                i0, i1, j0, j1 = i, i + 1, j, j + 1
                order = ("x", "y") if grow_x_first else ("y", "x")
                for ax in order:
                    changed = True
                    while changed:
                        changed = False
                        if ax == "x":
                            if i0 > 0 and full(i0 - 1, i0, j0, j1):
                                i0 -= 1
                                changed = True
                            if i1 < nx and full(i1, i1 + 1, j0, j1):
                                i1 += 1
                                changed = True
                        else:
                            if j0 > 0 and full(i0, i1, j0 - 1, j0):
                                j0 -= 1
                                changed = True
                            if j1 < ny and full(i0, i1, j1, j1 + 1):
                                j1 += 1
                                changed = True
                rects.add((i0, i1, j0, j1))
    rects = list(rects)
    keep = []
    for r in rects:
        if not any(o != r and o[0] <= r[0] and o[1] >= r[1] and o[2] <= r[2] and o[3] >= r[3]
                   for o in rects):
            keep.append(r)
    # drop rectangles whose every cell is already covered by bigger ones
    keep.sort(key=lambda r: -(xs[r[1]] - xs[r[0]]) * (ys[r[3]] - ys[r[2]]))
    out, covered = [], set()
    for i0, i1, j0, j1 in keep:
        cells = set((i, j) for i in range(i0, i1) for j in range(j0, j1))
        if cells - covered:
            out.append((xs[i0], ys[j0], xs[i1], ys[j1]))
            covered |= cells
    return out


# ---------------------------------------------------------------- per-rectangle roofs
def _rect_roof(r, style, zb, t, o, along_x):
    """Gable or hip over rectangle r = (x0, y0, x1, y1). Ridge runs along x when along_x."""
    x0, y0, x1, y1 = r
    if not along_x:                     # solve in swapped coordinates
        sw = _rect_roof((y0, x0, y1, x1), style, zb, t, o, True)
        return {k: [[[(p[1], p[0], p[2]) for p in reversed(f)] for f in s] for s in v]
                for k, v in sw.items()}
    half = (y1 - y0) / 2.0
    yc = (y0 + y1) / 2.0
    zr = zb + t * half                  # ridge height above the wall line
    # eave line drops by the overhang
    ze = zb - t * o
    X0, X1, Y0, Y1 = x0 - o, x1 + o, y0 - o, y1 + o
    if style == "hip":
        inset = min(half, (x1 - x0) / 2.0)
        rx0, rx1 = x0 + inset, x1 - inset
        if rx1 - rx0 < 1e-6:
            rx0 = rx1 = (x0 + x1) / 2.0
        top = [
            [(X0, Y0, ze), (X1, Y0, ze), (rx1, yc, zr), (rx0, yc, zr)],       # front slope
            [(X1, Y1, ze), (X0, Y1, ze), (rx0, yc, zr), (rx1, yc, zr)],       # back slope
            [(X1, Y0, ze), (X1, Y1, ze), (rx1, yc, zr)],                     # hip ends
            [(X0, Y1, ze), (X0, Y0, ze), (rx0, yc, zr)],
        ]
        # attic under the hips, inside the walls
        attic = [
            [(x0, y0, zb), (x0, y1, zb), (x1, y1, zb), (x1, y0, zb)],
            [(x0, y0, zb), (x1, y0, zb), (rx1, yc, zr), (rx0, yc, zr)],
            [(x1, y1, zb), (x0, y1, zb), (rx0, yc, zr), (rx1, yc, zr)],
            [(x1, y0, zb), (x1, y1, zb), (rx1, yc, zr)],
            [(x0, y1, zb), (x0, y0, zb), (rx0, yc, zr)],
        ]
    else:                               # gable
        top = [
            [(X0, Y0, ze), (X1, Y0, ze), (X1, yc, zr), (X0, yc, zr)],
            [(X1, Y1, ze), (X0, Y1, ze), (X0, yc, zr), (X1, yc, zr)],
        ]
        attic = [
            [(x0, y0, zb), (x0, y1, zb), (x1, y1, zb), (x1, y0, zb)],
            [(x0, y0, zb), (x1, y0, zb), (x1, yc, zr), (x0, yc, zr)],
            [(x1, y1, zb), (x0, y1, zb), (x0, yc, zr), (x1, yc, zr)],
            [(x1, y0, zb), (x1, y1, zb), (x1, yc, zr)],
            [(x0, y1, zb), (x0, y0, zb), (x0, yc, zr)],
        ]
    roof = []
    for f in top:                       # each slope becomes a sheet SHEET thick
        roof.append(_sheet(f))
    return {"roof": roof, "gables": [_solid(attic)]}


def _sheet(face):
    """Close a sloped face into a thin solid by copying it SHEET lower."""
    face = [(x, y, z + LIFT) for x, y, z in face]
    n = len(face)
    bot = [(x, y, z - SHEET) for x, y, z in reversed(face)]
    faces = [list(face), bot]
    for i in range(n):
        a, b = face[i], face[(i + 1) % n]
        faces.append([(b[0], b[1], b[2]), (a[0], a[1], a[2]),
                      (a[0], a[1], a[2] - SHEET), (b[0], b[1], b[2] - SHEET)])
    return _solid(faces)


# ---------------------------------------------------------------- main
def make_roof(outline, style="flat", base_z=2.5, pitch=None, overhang=None, flip=False,
              high_pt=None):
    style = (style or "flat").lower().strip()
    if style not in STYLES:
        style = "flat"
    notes = []
    F = make_ccw(list(outline))
    x0, y0, x1, y1 = bbox(F)
    ortho = is_orthogonal(F, 1e-3)
    if pitch is None:
        pitch = {"flat": 0.0, "mono": 10.0, "gable": 35.0, "hip": 30.0}[style]
    if overhang is None:
        overhang = 0.0 if style == "flat" else 0.4
    pitch = max(0.0, min(60.0, float(pitch)))
    o = max(0.0, float(overhang))
    t = math.tan(math.radians(pitch))
    zb = base_z
    roof, gables = [], []

    if style == "flat":
        try:
            ring_in = offset(F, PARAPET_T)
        except GeometryError:
            ring_in = None
        cover = F if o <= 0 else _grow(F, o)
        roof.append(_solid(prism_faces(cover, zb, zb + 0.05)))
        n = len(F)
        if ring_in and len(ring_in) == n:      # parapet: one quad per edge
            for i in range(n):
                quad = [F[i], F[(i + 1) % n], ring_in[(i + 1) % n], ring_in[i]]
                if area(quad) > 1e-4:
                    gables.append(_solid(prism_faces(quad, zb, zb + PARAPET)))
        notes.append(("INFO", "Roof: flat, %.2f m parapet (falls of 1:40 to outlets not "
                              "modelled)." % PARAPET))
    elif style == "mono":
        along_y = (y1 - y0) <= (x1 - x0)       # slope across the short side
        if flip:
            along_y = not along_y
        lo, hi = (y0, y1) if along_y else (x0, x1)
        if t * (hi - lo) > MONO_RISE:           # long spans: keep the high wall sensible
            t = MONO_RISE / (hi - lo)
            notes.append(("INFO", "Mono pitch reduced to %.0f deg to keep the rise at %.1f m."
                          % (math.degrees(math.atan(t)), MONO_RISE)))
            pitch = math.degrees(math.atan(t))
        rising = 1.0
        if high_pt is not None:                # high side faces the garden (more glass)
            c = high_pt[1] if along_y else high_pt[0]
            rising = 1.0 if c >= (lo + hi) / 2.0 else -1.0

        def zf(x, y, base=zb):
            u = y if along_y else x
            d = (u - lo) if rising > 0 else (hi - u)
            return base + t * d
        cover = _grow(F, o) if o > 0 else F
        roof.append(_solid(lifted_solid(cover, lambda x, y: zf(x, y) + LIFT - SHEET,
                                        lambda x, y: zf(x, y) + LIFT)))
        gables.append(_solid(lifted_solid(F, lambda x, y: zb, lambda x, y: zf(x, y))))
        notes.append(("INFO", "Roof: mono-pitch %.0f deg, %.2f m overhang, rise %.2f m."
                      % (pitch, o, t * (hi - lo))))
    elif ortho:
        rects = max_rectangles(F)
        for r in rects:
            along_x = (r[2] - r[0]) >= (r[3] - r[1])
            if flip:
                along_x = not along_x
            s = _rect_roof(r, style, zb, t, o, along_x)
            roof += s["roof"]
            gables += s["gables"]
        notes.append(("INFO", "Roof: %s %.0f deg, %.2f m overhang, %d roof part(s), ridge "
                              "%.2f m above the wall plate."
                      % (style, pitch, o, len(rects),
                         t * max(min(r[2] - r[0], r[3] - r[1]) for r in rects) / 2.0)))
    else:                                      # free shape: lower envelope of planes
        H_ = _hull(F)
        planes = []
        if style == "hip":
            for i in range(len(H_)):
                planes.append(_edge_plane(H_[i], H_[(i + 1) % len(H_)], zb, t))
        else:                                  # gable: the two long sides of the bbox
            along_x = (x1 - x0) >= (y1 - y0)
            if flip:
                along_x = not along_x
            if along_x:
                planes = [_edge_plane((x0, y0), (x1, y0), zb, t),
                          _edge_plane((x1, y1), (x0, y1), zb, t)]
            else:
                planes = [_edge_plane((x1, y0), (x1, y1), zb, t),
                          _edge_plane((x0, y1), (x0, y0), zb, t)]
        cover = _grow(F, o) if o > 0 else F
        faces, att = _envelope(F, cover, planes)
        roof += [_sheet(f) for f in faces]
        gables.append(_solid(att))
        notes.append(("INFO", "Roof: %s %.0f deg on a free shape (%d slopes), %.2f m overhang."
                      % (style, pitch, len(faces), o)))
    return {"roof": roof, "gables": gables, "notes": notes, "style": style}


def _grow(F, o):
    try:
        g = offset(F, -o)
        return g if len(g) >= 3 else F
    except GeometryError:
        return F


def _hull(pts):
    P_ = sorted(set((round(x, 9), round(y, 9)) for x, y in pts))

    def cross(o_, a, b):
        return (a[0] - o_[0]) * (b[1] - o_[1]) - (a[1] - o_[1]) * (b[0] - o_[0])
    lo, hi = [], []
    for p in P_:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(P_):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]                   # CCW


def _edge_plane(a, b, zb, t):
    """Plane through edge a-b at height zb rising at slope t to the left (inside, CCW)."""
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-9
    nx, ny = -(b[1] - a[1]) / L, (b[0] - a[0]) / L
    return (nx * t, ny * t, zb - t * (nx * a[0] + ny * a[1]))


def _zp(pl, x, y):
    return pl[0] * x + pl[1] * y + pl[2]


def _region(poly, planes, i):
    """Part of poly where plane i is the lowest."""
    pl = planes[i]
    for j, q in enumerate(planes):
        if j == i or not poly:
            continue
        A, B, C = pl[0] - q[0], pl[1] - q[1], pl[2] - q[2]
        poly = clip_halfplane(poly, A, B, -C)
    return poly if poly and len(poly) >= 3 and abs(area(poly)) > 1e-4 else None


def _envelope(F, cover, planes):
    """Roof faces over cover, and the closed attic volume over F up to the roof."""
    faces, tops = [], []
    for i, pl in enumerate(planes):
        r = _region(list(cover), planes, i)
        if r:
            faces.append([(x, y, _zp(pl, x, y)) for x, y in make_ccw(r)])
        r = _region(list(F), planes, i)
        if r:
            tops.append([(x, y, _zp(pl, x, y)) for x, y in make_ccw(r)])
    zb = min(_zp(min(planes, key=lambda q: _zp(q, *p)), *p) for p in F)
    att = [[(x, y, zb) for x, y in reversed(make_ccw(F))]] + tops
    n = len(F)
    Fc = make_ccw(F)
    for k in range(n):
        a, b = Fc[k], Fc[(k + 1) % n]
        for i, pl in enumerate(planes):
            seg = _clip_seg(a, b, planes, i)
            if seg is None:
                continue
            p, q = seg
            att.append([(p[0], p[1], zb), (q[0], q[1], zb), (q[0], q[1], _zp(pl, *q)),
                        (p[0], p[1], _zp(pl, *p))])
    return faces, att


def _clip_seg(a, b, planes, i):
    t0, t1 = 0.0, 1.0
    pl = planes[i]
    for j, q in enumerate(planes):
        if j == i:
            continue
        A, B, C = pl[0] - q[0], pl[1] - q[1], pl[2] - q[2]
        fa = A * a[0] + B * a[1] + C
        fb = A * b[0] + B * b[1] + C
        if fa > 1e-9 and fb > 1e-9:
            return None
        if fa > 1e-9 or fb > 1e-9:
            tc = fa / (fa - fb)
            if fa > 1e-9:
                t0 = max(t0, tc)
            else:
                t1 = min(t1, tc)
    if t1 - t0 < 1e-6:
        return None
    lerp = lambda t: (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)  # noqa: E731
    return lerp(t0), lerp(t1)


def _convex(F):
    n = len(F)
    for i in range(n):
        a, b, c = F[i], F[(i + 1) % n], F[(i + 2) % n]
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) < -1e-9:
            return False
    return True
