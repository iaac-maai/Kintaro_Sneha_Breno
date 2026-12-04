"""Paint a rectangle layout onto the real footprint.

The layout engine works on rectangles inside an orthogonal (approximate) footprint. Painting
cuts the real wall-centre-line polygon into grid cells along every room edge, gives each cell
to the room that contains it (or the nearest room, for cells outside the approximation) and
then traces:
    room outlines (any shape, following the real boundary),
    shared walls between rooms (always axis-aligned in the plan frame),
    outside walls of each room (any direction).
For an orthogonal footprint the result is exactly the rectangles.
"""
import math

from .polygon import clip_rect, area as parea, loops_from_segments, simplify, make_ccw

TOL = 1e-6


class Painted(object):
    def __init__(self):
        self.loops = {}         # room index -> list of loops (largest first)
        self.area = {}          # room index -> centre-line area
        self.shared = {}        # (i, j) with i < j -> list of (o, c, s0, s1), merged
        self.ext = {}           # room index -> list of ((x0, y0), (x1, y1))


def _lines(vals, lo, hi, gap):
    vals = sorted(set([round(v, 7) for v in vals] + [round(lo, 7), round(hi, 7)]))
    vals = [v for v in vals if lo - TOL <= v <= hi + TOL]
    out = []
    for a, b in zip(vals[:-1], vals[1:]):
        out.append(a)
        n = int((b - a) / gap)
        for k in range(1, n + 1):
            v = a + (b - a) * k / (n + 1)
            out.append(v)
    out.append(vals[-1])
    return out


def _intervals_on(piece, axis, c):
    """Intervals of the piece's boundary lying on the line axis=c (x=c for 'v')."""
    out = []
    n = len(piece)
    for k in range(n):
        p, q = piece[k], piece[(k + 1) % n]
        if axis == "v" and abs(p[0] - c) < 1e-7 and abs(q[0] - c) < 1e-7:
            a, b = sorted((p[1], q[1]))
        elif axis == "h" and abs(p[1] - c) < 1e-7 and abs(q[1] - c) < 1e-7:
            a, b = sorted((p[0], q[0]))
        else:
            continue
        if b - a > 1e-7:
            out.append((a, b))
    return _merge(out)


def _merge(iv):
    iv = sorted(iv)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + 1e-7:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _inter(A, B):
    out = []
    for a0, a1 in A:
        for b0, b1 in B:
            lo, hi = max(a0, b0), min(a1, b1)
            if hi - lo > 1e-7:
                out.append((lo, hi))
    return _merge(out)


def _minus(A, B):
    out = []
    for a0, a1 in A:
        cur = [(a0, a1)]
        for b0, b1 in B:
            nxt = []
            for c0, c1 in cur:
                if b1 <= c0 or b0 >= c1:
                    nxt.append((c0, c1))
                    continue
                if b0 > c0:
                    nxt.append((c0, b0))
                if b1 < c1:
                    nxt.append((b1, c1))
            cur = nxt
        out += [c for c in cur if c[1] - c[0] > 1e-7]
    return out


def _owner(mx, my, rects, kinds):
    for k, r in enumerate(rects):
        if r.x0 - TOL <= mx <= r.x1 + TOL and r.y0 - TOL <= my <= r.y1 + TOL:
            return k
    best = []
    for k, r in enumerate(rects):
        dx = max(r.x0 - mx, 0.0, mx - r.x1)
        dy = max(r.y0 - my, 0.0, my - r.y1)
        best.append((math.hypot(dx, dy), k))
    best.sort()
    d0 = best[0][0]
    for d, k in best:     # prefer a real room over circulation for left-over corners
        if d > 1.5 * d0 + 0.5:
            break
        if kinds[k] not in ("corridor", "entrance", "storage"):
            return k
    return best[0][1]


def paint(center, rooms, gap=1.0):
    rects = [r.rect for r in rooms]
    kinds = [r.kind for r in rooms]
    xs_all = [p[0] for p in center]
    ys_all = [p[1] for p in center]
    bx0, bx1, by0, by1 = min(xs_all), max(xs_all), min(ys_all), max(ys_all)
    from .polygon import is_orthogonal
    vx, vy = (xs_all, ys_all) if is_orthogonal(center, 1e-6) else ([], [])
    xs = _lines([v for r in rects for v in (r.x0, r.x1)] + vx, bx0, bx1, gap)
    ys = _lines([v for r in rects for v in (r.y0, r.y1)] + vy, by0, by1, gap)
    ortho_exact = all(any(abs(p[0] - x) < 1e-6 for x in xs) and
                      any(abs(p[1] - y) < 1e-6 for y in ys) for p in center)
    nx, ny = len(xs) - 1, len(ys) - 1
    cells = {}
    res = Painted()
    for i in range(nx):
        for j in range(ny):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            piece = clip_rect(center, x0, y0, x1, y1)
            if not piece:
                continue
            a = parea(piece)
            if a < 1e-8:
                continue
            if abs(a - (x1 - x0) * (y1 - y0)) < 1e-7:
                piece = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            k = _owner(0.5 * (x0 + x1), 0.5 * (y0 + y1), rects, kinds)
            cells[(i, j)] = (k, piece)
            res.area[k] = res.area.get(k, 0.0) + a
    _reassign_islands(cells, xs, ys, res)
    segs = {}           # room -> list of point segments (outline)
    shared = {}

    def add_ext(k, p, q):
        res.ext.setdefault(k, []).append((p, q))
        segs.setdefault(k, []).append((p, q))

    # cut edges: piece edges that are not on the piece's own cell border
    for (i, j), (k, piece) in cells.items():
        x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
        n = len(piece)
        for e in range(n):
            p, q = piece[e], piece[(e + 1) % n]
            if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-8:
                continue
            on_border = ((abs(p[0] - x0) < 1e-7 and abs(q[0] - x0) < 1e-7) or
                         (abs(p[0] - x1) < 1e-7 and abs(q[0] - x1) < 1e-7) or
                         (abs(p[1] - y0) < 1e-7 and abs(q[1] - y0) < 1e-7) or
                         (abs(p[1] - y1) < 1e-7 and abs(q[1] - y1) < 1e-7))
            if not on_border:
                add_ext(k, p, q)

    def sweep(axis):
        lines = xs if axis == "v" else ys
        other_n = ny if axis == "v" else nx
        for li, c in enumerate(lines):
            for m in range(other_n):
                lo_cell = (li - 1, m) if axis == "v" else (m, li - 1)
                hi_cell = (li, m) if axis == "v" else (m, li)
                A = cells.get(lo_cell)
                B = cells.get(hi_cell)
                ia = _intervals_on(A[1], axis, c) if A else []
                ib = _intervals_on(B[1], axis, c) if B else []
                if not ia and not ib:
                    continue
                ka = A[0] if A else None
                kb = B[0] if B else None
                both = _inter(ia, ib)
                if ka is not None and kb is not None and ka != kb and both:
                    key = (min(ka, kb), max(ka, kb))
                    for s0, s1 in both:
                        shared.setdefault(key, []).append((axis, c, s0, s1))
                for k, only in ((ka, _minus(ia, ib)), (kb, _minus(ib, ia))):
                    if k is None:
                        continue
                    for s0, s1 in only:
                        if axis == "v":
                            add_ext(k, (c, s0), (c, s1))
                        else:
                            add_ext(k, (s0, c), (s1, c))

    sweep("v")
    sweep("h")
    # merge shared pieces that continue along the same line
    for key, lst in shared.items():
        merged = []
        for o, c, s0, s1 in sorted(lst, key=lambda t: (t[0], round(t[1], 6), t[2])):
            if merged and merged[-1][0] == o and abs(merged[-1][1] - c) < 1e-7 \
                    and s0 <= merged[-1][3] + 1e-7:
                merged[-1] = (o, merged[-1][1], merged[-1][2], max(merged[-1][3], s1))
            else:
                merged.append((o, c, s0, s1))
        res.shared[key] = merged
        for o, c, s0, s1 in merged:
            for k in key:
                if o == "v":
                    segs.setdefault(k, []).append(((c, s0), (c, s1)))
                else:
                    segs.setdefault(k, []).append(((s0, c), (s1, c)))
    pieces = {}
    for key, (k, piece) in cells.items():
        pieces.setdefault(k, []).append(piece)
    for k, pl in pieces.items():
        loops = [simplify(make_ccw(l)) for l in _union_loops(pl)]
        loops = [l for l in loops if len(l) >= 3 and parea(l) > 1e-6]
        loops.sort(key=lambda l: -parea(l))
        res.loops[k] = loops
    res.ortho_exact = ortho_exact
    return res


def _split_at_vertices(segs):
    """Split segments wherever another segment's endpoint lies on them, so that every
    outline vertex has exactly two edges and the loops chain up."""
    pts = []
    for a, b in segs:
        pts += [a, b]
    out = []
    for a, b in segs:
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        if L2 < 1e-14:
            continue
        ts = [0.0, 1.0]
        for p in pts:
            t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2
            if 1e-6 < t < 1 - 1e-6:
                px, py = a[0] + t * dx, a[1] + t * dy
                if math.hypot(px - p[0], py - p[1]) < 1e-6:
                    ts.append(t)
        ts = sorted(set(round(t, 9) for t in ts))
        for t0, t1 in zip(ts[:-1], ts[1:]):
            out.append(((a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy)))
    return out


def _cell_neighbours(cells, xs, ys, key):
    """Cells sharing a boundary piece with this cell (both pieces lie on the common line)."""
    i, j = key
    k, piece = cells[key]
    out = []
    for (di, dj, axis, c, mine_hi) in ((1, 0, "v", xs[i + 1], True), (-1, 0, "v", xs[i], False),
                                       (0, 1, "h", ys[j + 1], True), (0, -1, "h", ys[j], False)):
        nb = (i + di, j + dj)
        if nb not in cells:
            continue
        a = _intervals_on(piece, axis, c)
        b = _intervals_on(cells[nb][1], axis, c)
        shared = sum(t1 - t0 for t0, t1 in _inter(a, b))
        if shared > 1e-6:
            out.append((nb, shared))
    return out


def _reassign_islands(cells, xs, ys, res, rounds=6):
    """A room must be one connected piece: give its smaller detached pieces to the
    neighbouring room they share the longest border with."""
    nbrs = {key: _cell_neighbours(cells, xs, ys, key) for key in cells}
    for _ in range(rounds):
        changed = False
        by_room = {}
        for key, (k, _) in cells.items():
            by_room.setdefault(k, []).append(key)
        for k, keys in by_room.items():
            left = set(keys)
            comps = []
            while left:
                start = left.pop()
                comp, stack = [start], [start]
                while stack:
                    cur = stack.pop()
                    for nb, _ in nbrs[cur]:
                        if nb in left and cells[nb][0] == k:
                            left.discard(nb)
                            comp.append(nb)
                            stack.append(nb)
                comps.append(comp)
            if len(comps) < 2:
                continue
            comps.sort(key=lambda c: -sum(parea(cells[q][1]) for q in c))
            for comp in comps[1:]:
                votes = {}
                cs = set(comp)
                for q in comp:
                    for nb, L in nbrs[q]:
                        if nb not in cs:
                            o = cells[nb][0]
                            votes[o] = votes.get(o, 0.0) + L
                if not votes:
                    continue
                new = max(votes, key=votes.get)
                for q in comp:
                    a = parea(cells[q][1])
                    res.area[k] -= a
                    res.area[new] = res.area.get(new, 0.0) + a
                    cells[q] = (new, cells[q][1])
                changed = True
        if not changed:
            break


def _union_loops(pieces):
    """Outline loops of a union of CCW cell pieces: directed edges that run both ways
    cancel (shared borders and clipping bridges), the rest chain into loops."""
    edges = []
    for pc in pieces:
        pc = make_ccw(pc)
        n = len(pc)
        for e in range(n):
            edges.append((pc[e], pc[(e + 1) % n]))
    edges = _split_axis(edges)

    def key(p):
        return (round(p[0], 5), round(p[1], 5))
    count = {}
    pts = {}
    for a, b in edges:
        ka, kb = key(a), key(b)
        if ka == kb:
            continue
        pts[ka], pts[kb] = a, b
        count[(ka, kb)] = count.get((ka, kb), 0) + 1
    left = {}
    for (ka, kb), c in count.items():
        net = c - count.get((kb, ka), 0)
        for _ in range(max(0, net)):
            left.setdefault(ka, []).append(kb)
    loops = []
    while left:
        start = next(iter(left))
        loop, cur = [start], start
        for _ in range(100000):
            nxt = left[cur].pop()
            if not left[cur]:
                del left[cur]
            if nxt == start:
                break
            loop.append(nxt)
            cur = nxt
            if cur not in left:
                break
        if len(loop) >= 3:
            loops.append([pts[q] for q in loop])
    return loops


def _split_axis(edges):
    """Split axis-aligned edges at any vertex lying on them (fast: indexed by line)."""
    onx, ony = {}, {}
    for a, b in edges:
        for p in (a, b):
            onx.setdefault(round(p[0], 5), set()).add(p[1])
            ony.setdefault(round(p[1], 5), set()).add(p[0])
    out = []
    for a, b in edges:
        if abs(a[0] - b[0]) < 1e-7:
            lo, hi = sorted((a[1], b[1]))
            ts = [y for y in onx.get(round(a[0], 5), ()) if lo + 1e-6 < y < hi - 1e-6]
            ts.sort(reverse=a[1] > b[1])
            seq = [a] + [(a[0], y) for y in ts] + [b]
        elif abs(a[1] - b[1]) < 1e-7:
            lo, hi = sorted((a[0], b[0]))
            ts = [x for x in ony.get(round(a[1], 5), ()) if lo + 1e-6 < x < hi - 1e-6]
            ts.sort(reverse=a[0] > b[0])
            seq = [a] + [(x, a[1]) for x in ts] + [b]
        else:
            seq = [a, b]
        out += list(zip(seq[:-1], seq[1:]))
    return out
