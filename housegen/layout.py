"""Zoned layout: put the room programme inside an orthogonal footprint.

How it works (see README, "System architecture"):
 1. Decompose the wall centre-line polygon into a chain of rectangles ("wings").
 2. Order the rooms as one sequence: day zone -> entrance -> night zone.
 3. Hand the sequence to the wings in order, in proportion to area.
 4. A wing holding both day and night rooms is cut in two.
 5. A wing with two or more bedrooms / bathrooms / stores gets a corridor. The corridor
    position is picked from many candidates by a score: it must meet the corridor or
    room of the previous wing, reach the next wing, and leave room bands 2.3-5.2 m deep.
 6. Each band is cut into columns, one room per column (an en-suite may sit behind
    its bedroom), with widths in proportion to area but never under the minimum width.

Every random choice comes from the `rng` passed in, so a seed always gives the same plan.
"""
import math

from . import standards as S
from .geometry import (Rect, other, shared_edge, rect_touch, rect_contact, seg_length,
                       decompose, order_as_chain)
from .program import Room

TOL = 1e-6


class Params(object):
    def __init__(self, corridor=S.CORRIDOR_CLEAR, ext_wall=S.EXT_WALL, int_wall=S.INT_WALL,
                 height=S.CEILING_MIN, mode="hall"):
        self.corridor = corridor        # corridor clear width
        self.ext_wall = ext_wall
        self.int_wall = int_wall
        self.height = height
        self.mode = mode                # "corridor": full-length corridors, "hall": hall hubs
        self.hall = 1.8                 # hall clear width, set per attempt from the seed

    @property
    def corridor_gross(self):
        """Circulation width between wall centre lines."""
        clear = self.hall if self.mode == "hall" else self.corridor
        return clear + self.int_wall


# How strongly each kind of room takes up spare area when the footprint is generous.
GROW = {"living": 1.0, "lkd": 1.0, "dining": 0.8, "kitchen": 0.6,
        "bedroom_master": 1.0, "bedroom_double": 0.9, "bedroom_single": 0.8,
        "entrance": 0.3, "flex": 1.0}


def gross_area(room, iw):
    """Approximate centre-line area of a room whose net area is room.target."""
    a = max(room.target, 0.0)
    return a + 2.1 * math.sqrt(a) * iw


def gross_minw(room, iw, ew=0.3):
    """Centre-line width a room needs to keep its net minimum width, allowing for one side
    to be the thicker external wall."""
    return room.min_width + 0.5 * (iw + ew) + 0.04


# ------------------------------------------------------------------ sequence
def build_sequence(rooms, rng):
    """Order the rooms: day chain, WC, entrance, night zone."""
    living = [r for r in rooms if r.kind in ("living", "lkd")]
    dining = [r for r in rooms if r.kind == "dining"]
    kitchen = [r for r in rooms if r.kind == "kitchen"]
    util = [r for r in rooms if r.kind == "utility"]
    wcs = [r for r in rooms if r.kind == "wc"]
    entrance = [r for r in rooms if r.kind == "entrance"]

    day = living + dining + kitchen
    if rng.random() < 0.5:
        day.reverse()               # living next to the hall, or kitchen next to the hall
    day = day + util                # utility / boot room by the entrance, beside the WC

    master = [r for r in rooms if r.kind == "bedroom_master"]
    others = [r for r in rooms if r.kind in ("bedroom_double", "bedroom_single")]
    rng.shuffle(others)
    beds = master + others
    if beds and rng.random() < 0.5:
        beds = others + master      # main bedroom nearest or furthest from the hall
    night = []
    for b in beds:
        night.append(b)
        night.extend(r for r in rooms if r.kind == "ensuite" and r.pair == b.name)
    for r in [r for r in rooms if r.kind in ("bathroom", "storage")]:
        # never between a bedroom and its en-suite
        slots = [i for i in range(len(night) + 1)
                 if not (i < len(night) and night[i].kind == "ensuite")]
        night.insert(rng.choice(slots), r)
    leftovers = [r for r in rooms if r.kind == "ensuite" and r not in night]
    night.extend(leftovers)
    return day + wcs + entrance + night


# ------------------------------------------------------------------ wings
THIN = 2.4      # wings thinner than this cannot hold a room at its minimum width
FILL = 0.7      # merge a thin wing into a neighbour when the merged box is this full


def _overlap(a, b):
    return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0)) * \
        max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))


def _connected(rects):
    if len(rects) <= 1:
        return True
    from .geometry import adjacency
    adj = adjacency(rects)
    seen, stack = {0}, [0]
    while stack:
        for j in adj[stack.pop()]:
            if j not in seen:
                seen.add(j)
                stack.append(j)
    return len(seen) == len(rects)


def consolidate(rects, thin=None, fill=None):
    """Remove wings too thin for any room.

    Small steps in an outline (a porch, a 20 cm jog, a bay) make the slab decomposition cut
    the whole plan into slices 1-2 m thick, and every room put in such a slice ends up
    below its minimum width (CVC-FP dataset: ~35% of too-narrow rooms). A thin slice is
    merged into a neighbour when their bounding box is mostly filled (the overhang outside
    the real outline is clipped away later by paint), otherwise dropped: paint gives its
    area to the nearest rooms. Slices that are the only link between wings are kept."""
    thin = THIN if thin is None else thin
    fill = FILL if fill is None else fill
    rects = list(rects)
    changed = True
    while changed and len(rects) > 1:
        changed = False
        for t in sorted([r for r in rects if r.min_dim < thin], key=lambda r: r.min_dim):
            others = [r for r in rects if r is not t]
            best = None
            for n in others:
                if seg_length(shared_edge(t, n)) < 0.5:
                    continue
                u = Rect(min(t.x0, n.x0), min(t.y0, n.y0), max(t.x1, n.x1), max(t.y1, n.y1))
                f = (t.area + n.area) / u.area
                if f < fill or any(_overlap(u, o) > 1e-6 for o in others if o is not n):
                    continue
                if best is None or f > best[0]:
                    best = (f, n, u)
            if best is not None:
                rects = [best[2] if r is best[1] else r for r in others]
                changed = True
                break
            if _connected(others):
                rects = others
                changed = True
                break
    return rects


def choose_decomposition(pts, rng):
    best = None
    for axis in ("x", "y"):
        rects = consolidate(decompose(pts, axis))
        ordered, is_path = order_as_chain(rects)
        score = (0 if is_path else 50) + 8 * len(rects)
        score += sum(15 for r in rects if r.min_dim < 2.4)
        score += rng.uniform(0, 16)
        if best is None or score < best[0]:
            best = (score, ordered, is_path)
    return best[1], best[2]


def assign_to_wings(seq, wings, iw, rng=None):
    """Split the room sequence into consecutive groups, one per wing, by area
    (each wing's share jittered a little so different tries explore other splits)."""
    weights = []
    for r in seq:
        w = gross_area(r, iw)
        if r.kind in S.NEEDS_CORRIDOR or r.kind == "entrance":
            w *= 1.18               # share of corridor
        weights.append(w)
    tw = sum(weights) or 1.0
    areas = [w.area * (rng.uniform(0.8, 1.2) if rng else 1.0) for w in wings]
    ta = sum(areas)
    bounds, acc = [], 0.0
    for a in areas:
        acc += a
        bounds.append(acc / ta)
    groups = [[] for _ in wings]
    acc = 0.0
    for r, w in zip(seq, weights):
        mid = (acc + 0.5 * w) / tw
        acc += w
        j = 0
        while j < len(bounds) - 1 and mid > bounds[j]:
            j += 1
        groups[j].append(r)
    # keep an en-suite with its bedroom
    for j, g in enumerate(groups):
        for r in list(g):
            if r.kind == "ensuite" and r.pair:
                for k, h in enumerate(groups):
                    if k != j and any(x.name == r.pair for x in h):
                        g.remove(r)
                        h.append(r) if k < j else h.insert(0, r)
    # no empty wing while a neighbour has two or more rooms
    changed = True
    while changed:
        changed = False
        for j, g in enumerate(groups):
            if g:
                continue
            left = groups[j - 1] if j > 0 else []
            right = groups[j + 1] if j + 1 < len(groups) else []
            if len(left) >= 2 and len(left) >= len(right):
                g.append(left.pop())
                changed = True
            elif len(right) >= 2:
                g.append(right.pop(0))
                changed = True
    return groups


def split_mixed(wings, groups, iw, rng):
    """Cut every wing that holds both day and night rooms into a day part and a night part."""
    out_w, out_g = [], []
    for j, (rect, grp) in enumerate(zip(wings, groups)):
        day = [r for r in grp if r.zone == "day"]
        night = [r for r in grp if r.zone == "night"]
        if not day or not night:
            out_w.append(rect)
            out_g.append(grp)
            continue
        prev = out_w[-1] if out_w else None
        nxt = wings[j + 1] if j + 1 < len(wings) else None
        wd = sum(gross_area(r, iw) for r in day)
        wn = sum(gross_area(r, iw) * (1.18 if r.kind in S.NEEDS_CORRIDOR else 1.0)
                 for r in night)
        frac = wd / (wd + wn)
        best = None
        for axis in ("x", "y"):
            lo, hi = rect.span(axis)
            L = hi - lo
            for day_low in (True, False):
                p = lo + frac * L if day_low else hi - frac * L
                a, b = rect.split(axis, p)
                dpart, npart = (a, b) if day_low else (b, a)
                score = rng.uniform(0, 3)
                for part in (dpart, npart):
                    if part.min_dim < 2.4:
                        score += 60
                    score += 2.0 * abs(math.log(max(part.w, 1e-3) / max(part.h, 1e-3)))
                if prev is not None and seg_length(shared_edge(dpart, prev)) < 0.9:
                    score += 100
                if nxt is not None and seg_length(shared_edge(npart, nxt)) < 0.9:
                    score += 100
                if best is None or score < best[0]:
                    best = (score, dpart, npart)
        if best[0] >= 60:
            out_w.append(rect)
            out_g.append(grp)
        else:
            out_w.extend([best[1], best[2]])
            out_g.extend([day, night])
    return out_w, out_g


# ------------------------------------------------------------------ one wing
def _band_demand(rooms, depth, iw):
    if depth <= TOL:
        return float("inf") if rooms else 0.0
    return sum(max(gross_area(r, iw) / depth, gross_minw(r, iw)) for r in rooms)


def _floor_area(r, iw):
    a = r.min_area if 0 < r.min_area < r.target else r.target
    return 1.04 * a + 2.1 * math.sqrt(max(a, 0.0)) * iw


def _band_floor(rooms, depth, iw):
    if depth <= TOL:
        return float("inf") if rooms else 0.0
    return sum(max(_floor_area(r, iw) / depth, gross_minw(r, iw)) for r in rooms)


def choose_corridor(rect, rooms, prev_contact, next_edge, P, rng):
    cwg = P.corridor_gross
    iw = P.int_wall
    best = None
    for axis in ("x", "y"):
        a0, a1 = rect.span(other(axis))
        L = rect.length(axis)
        if a1 - a0 < cwg + 1.0:
            continue
        cands = set()
        n = int((a1 - cwg - a0) / 0.1)
        for i in range(n + 1):
            cands.add(round(a0 + i * 0.1, 4))
        cands.add(a0)
        cands.add(a1 - cwg)
        for seg in (prev_contact, next_edge):
            if seg is None:
                continue
            if (seg[0] == "v") == (axis == "x"):        # segment runs across the corridor
                for c in (seg[2], seg[3] - cwg, 0.5 * (seg[2] + seg[3]) - 0.5 * cwg):
                    cands.add(min(max(c, a0), a1 - cwg))
        for c in cands:
            corr = rect.sub(axis, rect.span(axis)[0], rect.span(axis)[1], (c, c + cwg))
            dA, dB = c - a0, a1 - c - cwg
            score = rng.uniform(0, 4)
            if prev_contact is not None:
                need = min(0.9, 0.9 * seg_length(prev_contact))
                if rect_touch(corr, prev_contact) < need:
                    score += 200
            if next_edge is not None:
                if rect_touch(corr, next_edge) < min(0.9, 0.9 * seg_length(next_edge)):
                    score += 60
            depths = [d for d in (dA, dB) if d > 0.05]
            for d in (dA, dB):
                if d <= 0.05:
                    continue
                if d < 2.3:
                    score += 30 + 100 * (2.3 - d)
                elif d > 5.2:
                    score += 15 * (d - 5.2)
                else:
                    score += abs(d - 3.6)
            if len(depths) == 1:
                score += 3 if P.mode == "corridor" else 8
            dmean = sum(depths) / len(depths) if depths else 0.0
            demand = _band_demand(rooms, dmean, iw)
            capacity = L * len(depths)
            if demand > capacity:
                score += 20 * (demand - capacity)
            score += 0.3 * corr.area
            if best is None or score < best[0]:
                best = (score, axis, c)
    return best


def layout_band(band, axis, rooms, start_low, corridor_low, P):
    """Cut a band into columns along `axis`. corridor_low: the corridor (or entry side) is on
    the low side across the band (True), the high side (False) or nowhere (None)."""
    iw = P.int_wall
    lo, hi = band.span(axis)
    a0, a1 = band.span(other(axis))
    D, L = a1 - a0, hi - lo
    cols = []
    for r in rooms:
        # one room per column, so every room touches the corridor and the outside wall
        # (an en-suite sits beside its bedroom and is entered from it)
        cols.append([r])

    def floor_area(r):
        return gross_area(r, iw) if r.target <= r.min_area else \
            1.04 * r.min_area + 2.1 * math.sqrt(max(r.min_area, 0.0)) * iw

    areas = [sum(gross_area(r, iw) for r in c) for c in cols]
    mws = [max(gross_minw(r, iw) for r in c) for c in cols]
    pref = [max(a / D, mw) for a, mw in zip(areas, mws)]
    flo = [max(sum(floor_area(r) for r in c) / D, mw) for c, mw in zip(cols, mws)]
    flo = [min(f, p) for f, p in zip(flo, pref)]
    if sum(pref) <= L:
        # spare length: living rooms and bedrooms take most of it
        grow = [a * max(GROW.get(r.kind, 0.15) for r in c) for a, c in zip(areas, cols)]
        sg = sum(grow) or 1.0
        widths = [n + (L - sum(pref)) * g / sg for n, g in zip(pref, grow)]
    elif sum(flo) <= L:
        # tight: rooms above their minimum give way first
        t = (L - sum(flo)) / max(sum(pref) - sum(flo), 1e-9)
        widths = [f + t * (p - f) for f, p in zip(flo, pref)]
    elif sum(mws) <= L:
        # very tight: every room keeps its minimum width (a hard standard), and the
        # length left over goes to the rooms furthest below their minimum area
        short = [f - mw for f, mw in zip(flo, mws)]
        ss = sum(short) or 1.0
        widths = [mw + (L - sum(mws)) * s / ss for mw, s in zip(mws, short)]
    else:
        widths = [f * L / sum(flo) for f in flo]
    out = []
    s = lo if start_low else hi
    for c, w in zip(cols, widths):
        s0, s1 = (s, s + w) if start_low else (s - w, s)
        s = s1 if start_low else s0
        if len(c) == 1:
            out.append((c[0], band.sub(axis, s0, s1, (a0, a1))))
            continue
        # stacked column: the bedroom on the corridor side, the en-suite behind it
        back = c[1]
        db = min(max(gross_area(back, iw) / w, gross_minw(back, iw)), D - gross_minw(c[0], iw))
        db = max(db, 0.3 * D) if db <= 0 else db
        if corridor_low in (True, None):
            out.append((c[0], band.sub(axis, s0, s1, (a0, a1 - db))))
            out.append((back, band.sub(axis, s0, s1, (a1 - db, a1))))
        else:
            out.append((c[0], band.sub(axis, s0, s1, (a0 + db, a1))))
            out.append((back, band.sub(axis, s0, s1, (a0, a0 + db))))
    return out


def _partition(rooms, dA, dB, L, P, rng):
    """Split rooms into two consecutive groups for bands of depth dA and dB."""
    iw = P.int_wall
    best = None
    for k in range(len(rooms) + 1):
        A, B = rooms[:k], rooms[k:]
        if (A and dA <= TOL) or (B and dB <= TOL):
            continue
        fa = _band_demand(A, dA, iw) / L if A else 0.0
        fb = _band_demand(B, dB, iw) / L if B else 0.0
        # overfilling a band forces rooms below their minimum width: weigh it heavily
        cost = abs(fa - fb) + 12 * max(0.0, fa - 1) + 12 * max(0.0, fb - 1)
        if not A or not B:
            cost += 0.3
        if 0 < k < len(rooms) and rooms[k].kind == "ensuite" and rooms[k].pair == rooms[k - 1].name:
            cost += 1.0
        cost += rng.uniform(0, 0.08)
        if best is None or cost < best[0]:
            best = (cost, A, B)
    return best[1], best[2]


def _start_low(rect, axis, prev_contact, rng):
    if prev_contact is None:
        return rng.random() < 0.5
    lo, hi = rect.span(axis)
    o, c, s0, s1 = prev_contact
    mid = c if (o == "v") == (axis == "x") else 0.5 * (s0 + s1)
    if abs((mid - lo) - (hi - mid)) < 1e-3:
        return rng.random() < 0.5
    return (mid - lo) < (hi - mid)


def _end_cap(rooms):
    """Rooms that wrap around the end of a hall: the main bedroom (+ its en-suite)."""
    beds = [r for r in rooms if r.kind.startswith("bedroom")]
    if not beds:
        return []
    main = next((r for r in beds if r.kind == "bedroom_master"), None) or \
        max(beds, key=lambda r: r.target)
    cap = [main] + [r for r in rooms if r.kind == "ensuite" and r.pair == main.name]
    return cap


def layout_wing(rect, rooms, prev_contact, next_edge, P, rng):
    """Lay out one wing. Returns (placements, circulation Rect or None, contact for next).

    P.mode == "corridor": a corridor runs the full length of the wing, rooms both sides.
    P.mode == "hall": a wider hall only as long as the side rooms need; the main bedroom
    (and its en-suite) closes the far end, so it reads as a family hall, not a corridor.
    """
    if len(rooms) == 1:
        placed = [(rooms[0], rect)]
        return placed, None, next_edge
    access = [r for r in rooms if r.kind in S.NEEDS_CORRIDOR]
    corridor = None
    placed = []
    choice = choose_corridor(rect, rooms, prev_contact, next_edge, P, rng) \
        if len(access) >= 2 else None
    if choice is not None:
        _, axis, c = choice
        cwg = P.corridor_gross
        a0, a1 = rect.span(other(axis))
        lo, hi = rect.span(axis)
        c0, c1 = c, c + cwg
        if 0 < c0 - a0 < 1.2:           # a sliver band joins the circulation
            c0 = a0
        if 0 < a1 - c1 < 1.2:
            c1 = a1
        start_low = _start_low(rect, axis, prev_contact, rng)
        L = hi - lo
        W = a1 - a0
        side_rooms, cap, Lh = rooms, [], L
        if P.mode == "hall" and next_edge is None and len(access) >= 3:
            cap = _end_cap(rooms)
            rest = [r for r in rooms if r not in cap]
            if cap and rest:
                A, B = _partition(rest, c0 - a0, a1 - c1, L, P, rng)
                iw = P.int_wall
                need = max(_band_demand(A, c0 - a0, iw) if A else 0.0,
                           _band_demand(B, a1 - c1, iw) if B else 0.0)
                need_min = max(_band_floor(A, c0 - a0, iw) if A else 0.0,
                               _band_floor(B, a1 - c1, iw) if B else 0.0)
                cap_min = max(sum(_floor_area(r, iw) for r in cap) / W,
                              max(gross_minw(r, iw) for r in cap), 2.6)
                cap_pref = max(sum(gross_area(r, iw) for r in cap) / W, cap_min)
                # share the length: side rooms and end room each between minimum and target
                spare = L - need_min - cap_min
                if spare >= 0 and need_min >= 1.5:
                    want = (need - need_min) + (cap_pref - cap_min)
                    f = 1.0 if want <= 1e-9 else min(1.0, spare / want)
                    Lh = need_min + f * (need - need_min)
                    Lh += max(0.0, spare - want) * 0.5      # extra length split evenly
                    side_rooms = rest
                else:
                    cap = []
        h0, h1 = (lo, lo + Lh) if start_low else (hi - Lh, hi)
        corridor = rect.sub(axis, h0, h1, (c0, c1))
        full = rect.sub(axis, lo, hi, (c0, c1))
        if prev_contact is not None and cap and rect_touch(corridor, prev_contact) < 0.8 \
                and rect_touch(full, prev_contact) >= 0.8:
            # the shortened hall would miss the previous wing: run it full length
            cap, side_rooms, Lh = [], rooms, L
            h0, h1 = lo, hi
            corridor = rect.sub(axis, h0, h1, (c0, c1))
        bandA = rect.sub(axis, h0, h1, (a0, c0)) if c0 - a0 > TOL else None
        bandB = rect.sub(axis, h0, h1, (c1, a1)) if a1 - c1 > TOL else None
        A, B = _partition(side_rooms, c0 - a0, a1 - c1, h1 - h0, P, rng)
        if bandA is not None and A:
            placed += layout_band(bandA, axis, A, start_low, False, P)
        elif bandA is not None:
            placed.append((Room("Store", "storage", 0, 0, 0, "left-over"), bandA))
        if bandB is not None and B:
            placed += layout_band(bandB, axis, B, start_low, True, P)
        elif bandB is not None:
            placed.append((Room("Store", "storage", 0, 0, 0, "left-over"), bandB))
        if cap:
            e0, e1 = (h1, hi) if start_low else (lo, h0)
            end = rect.sub(axis, e0, e1, (a0, a1))
            hall_mid = 0.5 * (c0 + c1)
            first_low = (hall_mid - a0) <= (a1 - hall_mid)
            # the end rooms are cut across the wing; the hall faces the low or high side
            placed += layout_band(end, other(axis), cap, first_low, start_low, P)
        contact = next_edge
        if next_edge is not None:
            cc = rect_contact(corridor, next_edge)
            if cc is not None and seg_length(cc) >= 0.8:
                contact = cc
        return placed, corridor, contact

    # no circulation: open day zone, cut up by binary space partition
    placed = layout_bsp(rect, rooms, P, rng, prev_contact, next_edge)
    return placed, None, next_edge


def _leaf_cost(r, room, P):
    """How badly rectangle r (centre line) suits one room. 0 = meets its standards."""
    iw = P.int_wall
    w, L = r.min_dim - iw, r.max_dim - iw
    cost = 0.0
    if room.min_width:
        cost += 20.0 * max(0.0, room.min_width - w)
    if room.min_area:
        cost += 2.0 * max(0.0, room.min_area - w * L)
    cost += 0.6 * max(0.0, L / max(w, 0.01) - 2.0)
    ext = getattr(P, "exterior", None)
    if ext is not None:
        touches = max([rect_touch(r, e) for e in ext] or [0.0])
        if room.kind in S.HABITABLE and touches < 1.2:
            cost += 8.0             # needs a window
        elif room.kind == "entrance" and touches < 1.3:
            cost += 3.0             # needs the front door
    return cost


def _bsp(rect, rooms, alloc, P, rng, prev_contact, next_edge, beam):
    """Best (cost, placements) for the rooms in this rectangle, searching a beam of cuts."""
    if len(rooms) == 1:
        return _leaf_cost(rect, rooms[0], P), [(rooms[0], rect)]
    iw = P.int_wall
    cands = []
    for k in range(1, len(rooms)):
        A, B = rooms[:k], rooms[k:]
        aA, aB = sum(alloc[:k]) or 0.1, sum(alloc[k:]) or 0.1
        mwA = max(gross_minw(x, iw) for x in A)
        mwB = max(gross_minw(x, iw) for x in B)
        for axis in ("x", "y"):
            lo, hi = rect.span(axis)
            span = hi - lo
            fa = aA / (aA + aB)
            # cut by area, or move the cut so the smaller side reaches its minimum width
            fracs = {round(fa, 4)}
            if fa * span < mwA < span - mwB:
                fracs.add(round(mwA / span, 4))
            if (1 - fa) * span < mwB < span - mwA:
                fracs.add(round(1 - mwB / span, 4))
            for fa_, a_low in [(f, s) for f in fracs for s in (True, False)]:
                f = fa_ if a_low else 1 - fa_
                low, high = rect.split(axis, lo + span * f)
                ra, rb = (low, high) if a_low else (high, low)
                quick = 6.0 * (max(0.0, mwA - ra.min_dim) + max(0.0, mwB - rb.min_dim))
                if len(A) == 1:
                    quick += _leaf_cost(ra, A[0], P)
                if len(B) == 1:
                    quick += _leaf_cost(rb, B[0], P)
                if prev_contact is not None and rect_touch(ra, prev_contact) < 0.9 \
                        and rect_touch(rb, prev_contact) >= 0.9:
                    quick += 0.6
                if next_edge is not None and rect_touch(rb, next_edge) < 0.9 \
                        and rect_touch(ra, next_edge) >= 0.9:
                    quick += 0.6
                quick += rng.uniform(0, 0.4)
                cands.append((quick, k, ra, rb))
    cands.sort(key=lambda c: c[0])
    best = None
    for quick, k, ra, rb in cands[:beam]:
        ca, pa = _bsp(ra, rooms[:k], alloc[:k], P, rng, prev_contact, None, beam)
        cb, pb = _bsp(rb, rooms[k:], alloc[k:], P, rng, None, next_edge, beam)
        total = ca + cb + (quick - int(quick)) * 0.0
        if best is None or total < best[0]:
            best = (total, pa + pb)
    return best


def layout_bsp(rect, rooms, P, rng, prev_contact=None, next_edge=None):
    """Recursive cuts: split the room sequence in two, cut the rectangle by area, repeat.
    The first rooms of the sequence go towards the previous wing, the last towards the next.
    Spare area goes mostly to living rooms and bedrooms (GROW)."""
    if len(rooms) == 1:
        return [(rooms[0], rect)]
    iw = P.int_wall
    g = [gross_area(r, iw) for r in rooms]
    extra = max(0.0, rect.area - sum(g))
    wg = [x * GROW.get(r.kind, 0.15) for x, r in zip(g, rooms)]
    sw = sum(wg) or 1.0
    alloc = [x + extra * w / sw for x, w in zip(g, wg)]
    beam = 4 if len(rooms) <= 5 else 3
    return _bsp(rect, rooms, alloc, P, rng, prev_contact, next_edge, beam)[1]


# ------------------------------------------------------------------ whole plan
def layout(center_pts, rooms, P, rng):
    """One layout attempt. Returns (list of (Room, Rect)) with corridors included."""
    from .geometry import polygon_edges
    P.exterior = polygon_edges(center_pts)
    P.hall = round(rng.uniform(1.5, 2.1), 2)
    wings, is_path = choose_decomposition(center_pts, rng)
    if rng.random() < 0.5:
        wings = list(reversed(wings))
    seq = build_sequence([r.copy() for r in rooms], rng)
    groups = assign_to_wings(seq, wings, P.int_wall, rng)
    wings, groups = split_mixed(wings, groups, P.int_wall, rng)
    placed = []
    prev_contact = None
    ncorr = 0
    for j, (rect, grp) in enumerate(zip(wings, groups)):
        if not grp:
            grp = [Room("Flex space", "flex", 0, 0, 0, S.ROOM_TYPES["flex"][4])]
        next_edge = shared_edge(rect, wings[j + 1]) if j + 1 < len(wings) else None
        if j > 0 and prev_contact is not None and rect_touch(rect, prev_contact) <= TOL:
            prev_contact = None
        p, corr, contact = layout_wing(rect, grp, prev_contact if j > 0 else None,
                                       next_edge, P, rng)
        placed += p
        if corr is not None:
            ncorr += 1
            base = "Hall" if P.mode == "hall" else "Corridor"
            label = base if ncorr == 1 else "%s %d" % (base, ncorr)
            placed.append((Room(label, "corridor", 0, 0, P.corridor, S.ROOM_TYPES["corridor"][4]),
                           corr))
        prev_contact = contact
    for r, rect in placed:
        r.rect = rect
    return [r for r, _ in placed], is_path, wings
