"""generate(): boundary + programme + seed -> a checked house layout with a report."""
import math
import random

from . import standards as S
from .geometry import GeometryError, clean_polygon, signed_area, decompose
from .polygon import (simplify_curve, rotate, frame_candidates, is_orthogonal,
                      snap_orthogonal, offset,
                      ortho_approx, is_simple, area as parea, centroid, point_in)
from .program import build_program
from .layout import Params, layout
from .paint import paint
from .details import plan_openings, build_walls, net_loop, measure, door_symbol
from .roof import make_roof
from .interior import furnish
from .structure import plan_structure, prisms as structure_prisms, SLAB


class House(object):
    """Everything the Grasshopper component needs, as plain Python data in world metres."""

    def __init__(self):
        self.ok = False
        self.status = "ERROR"
        self.seed = 0
        self.outline = []           # outside face of the external walls (input curve)
        self.centre = []            # wall centre line
        self.inner = []             # inner face of the external walls
        self.rooms = []             # Room objects: .loop, .net, .area, .width, .length, .label
        self.walls = []             # prisms (polygon, z0, z1, kind)
        self.glazing = []
        self.symbols = []           # door plan symbols (line, 3-point arc)
        self.columns = []
        self.beams = []
        self.grid = []              # structural grid lines
        self.grid_labels = []       # (point, text)
        self.roof = None            # prism
        self.floor = None
        self.facades = []           # outside wall faces as (p, q) segments
        self.roof_parts = []        # roof covering solids, each a list of 3D planar faces
        self.gables = []            # wall-coloured infill under pitched roofs / parapets
        self.roof_style = "flat"
        self.entry_pt = self.garden_pt = None
        self.furniture = []         # (polygon, z0, z1, material, room name)
        self.cameras = []           # (room name, (x, y, z) eye, (x, y, z) target)
        self.doors_out = {}         # "front" / "garden" -> (point just outside, width, room)
        self.paths = []             # path polygons when connected to a site
        self.height = S.CEILING_MIN
        self.issues = []
        self.report = []
        self.hard = 0.0
        self.soft = 0.0
        self.attempt = 0
        self.angle = 0.0
        self.approximated = False
        self.mode = "hall"


def _fmt(a):
    return "%.1f" % a


def _evaluate(rooms, openings, missing, garden, entry, scale):
    hard = soft = 0.0
    for r in rooms:
        if r.kind in ("corridor", "flex") or r.target <= 0:
            continue
        a, w = r.area, r.width
        if a < r.min_area - 0.05:
            hard += 2.0 * (r.min_area - a)
        if w < r.min_width - 0.01:
            hard += 20.0 * (r.min_width - w)
        soft += abs(a - r.target) / r.target
        ratio = r.length / max(w, 0.01)
        if ratio > 2.5 and r.kind != "storage":
            soft += 0.8 * (ratio - 2.5)
        if r.pref:
            soft += 0.3 * (abs(w - r.pref[0]) + abs(r.length - r.pref[1]))
    hard += 30.0 * len(openings["unreachable"]) + 8.0 * len(openings["no_window"])
    hard += 40.0 * len(missing)
    if garden is not None:
        day = [r for r in rooms if r.kind in ("living", "lkd")]
        if day:
            c = centroid(day[0].loop_local)
            soft += 3.0 * math.hypot(c[0] - garden[0], c[1] - garden[1]) / scale
    if entry is not None:
        ent = [r for r in rooms if r.kind == "entrance"]
        if ent:
            c = centroid(ent[0].loop_local)
            soft += 3.0 * math.hypot(c[0] - entry[0], c[1] - entry[1]) / scale
        # the front door itself should be where the path arrives
        for d in openings["doors"]:
            if d["kind"] == "front":
                (a, b) = d["seg"]
                soft += 6.0 * math.hypot((a[0] + b[0]) / 2 - entry[0],
                                         (a[1] + b[1]) / 2 - entry[1]) / scale
    if garden is not None and not any(d["kind"] == "garden" for d in openings["doors"]):
        soft += 2.0
    return hard, soft


def _report(house, program, P, gia, required, rows, struct_lines):
    lines = ["HOUSE GENERATOR  -  seed %d  -  %s" % (house.seed, house.status), "=" * 60]
    errs = [m for lv, m in house.issues if lv == "ERROR"]
    warns = [m for lv, m in house.issues if lv == "WARN"]
    infos = [m for lv, m in house.issues if lv == "INFO"]
    if errs:
        lines.append("ERRORS")
        lines += ["  [ERROR] " + m for m in errs]
        lines.append("")
    lines.append("LAYOUT  circulation: %s%s" % (
        "full-length corridor" if P.mode == "corridor" else "hall hub",
        "   (free-form footprint: rooms follow the curve)" if house.approximated else ""))
    gross = parea(house.outline) if house.outline else 0.0
    lines.append("AREA")
    lines.append("  Footprint (outside of walls)       %7s m2" % _fmt(gross))
    lines.append("  Usable internal area (GIA)         %7s m2" % _fmt(gia))
    lines.append("  Minimum needed (rooms x 1.15)      %7s m2   %s"
                 % (_fmt(required), "OK" if gia >= required else "TOO SMALL"))
    ndss = S.ndss_gia(program.bedrooms, program.persons)
    if ndss:
        lines.append("  NDSS GIA for %db%dp, 1 storey       %7s m2   %s"
                     % (program.bedrooms, program.persons, _fmt(ndss),
                        "OK" if gia >= ndss else "BELOW"))
    if house.rooms:
        lines.append("  Rooms (net)                        %7s m2"
                     % _fmt(sum(r.area for r in house.rooms if r.kind != "corridor")))
        lines.append("  Circulation (net)                  %7s m2"
                     % _fmt(sum(r.area for r in house.rooms if r.kind == "corridor")))
    lines.append("  Ceiling height %.2f m (NDSS min %.2f)  %s"
                 % (P.height, S.CEILING_MIN, "OK" if P.height >= S.CEILING_MIN - 1e-6 else "BELOW"))
    if house.rooms:
        st_need = S.ndss_storage(program.bedrooms)
        st = sum(r.area for r in house.rooms if r.kind == "storage")
        lines.append("  Built-in storage %.1f m2 (NDSS %.1f)   %s"
                     % (st, st_need, "OK" if st >= st_need - 0.05 else "BELOW"))
    lines.append("")
    if rows:
        lines.append("ROOMS (net internal; width of a non-rectangular room = average width)")
        lines += rows
        lines.append("")
    if struct_lines:
        lines += struct_lines
        lines.append("")
    if warns:
        lines.append("WARNINGS")
        lines += ["  [WARN] " + m for m in warns]
        lines.append("")
    if infos:
        lines += ["  " + m for m in infos]
    lines.append("Sources: NDSS 2015, London Housing Design Guide, Metric Handbook, "
                 "Approved Doc M; structure: Concrete Centre rules of thumb.")
    return lines


def _finish_status(house):
    if any(lv == "ERROR" for lv, _ in house.issues):
        house.status, house.ok = "ERROR", False
    elif any(lv == "WARN" for lv, _ in house.issues):
        house.status, house.ok = "WARNINGS", True
    else:
        house.status, house.ok = "OK", True


def generate(boundary, seed=0, bedrooms=2, doubles=None, bathrooms=1, ensuite=False, wc=0,
             living=1, kitchen=1, dining=1, open_plan=False, utility=False, storage=True,
             sizes=None, height=None, corridor=None, ext_wall=None, int_wall=None,
             corridor_on=False, entry_pt=None, garden_pt=None, max_span=6.0, tries=40,
             roof="flat", roof_pitch=None, overhang=None, roof_flip=False, furniture=True):
    """Make a house.

    boundary     (x, y[, z]) corners of a closed polyline: the outside face of the external
                 walls. Any shape; orthogonal shapes give rectangular rooms.
    corridor_on  True: full-length corridors. False (default): compact hall hubs.
    entry_pt     optional (x, y): where the path arrives; the front door goes nearest to it.
    garden_pt    optional (x, y): the garden side; living spaces are placed towards it.
    roof         flat, mono, gable or hip (roof_pitch in degrees, overhang in m, roof_flip
                 turns the ridge / slope direction by 90 degrees)
    furniture    add simple furniture and one camera per room (for renders)
    """
    house = House()
    seed = int(seed or 0)
    house.seed = seed
    P = Params(
        corridor=S.CORRIDOR_CLEAR if corridor is None else float(corridor),
        ext_wall=S.EXT_WALL if ext_wall is None else float(ext_wall),
        int_wall=S.INT_WALL if int_wall is None else float(int_wall),
        height=S.CEILING_MIN if height is None else float(height),
        mode="corridor" if corridor_on else "hall")
    house.height, house.mode = P.height, P.mode
    program = build_program(bedrooms=bedrooms, doubles=doubles, bathrooms=bathrooms,
                            ensuite=ensuite, wc=wc, living=living, kitchen=kitchen,
                            dining=dining, open_plan=open_plan, utility=utility,
                            storage=storage, sizes=sizes)
    house.issues += program.notes
    if P.height < S.CEILING_MIN - 1e-6:
        house.issues.append(("WARN", "Ceiling height %.2f m is below the NDSS minimum of "
                                     "%.2f m." % (P.height, S.CEILING_MIN)))
    if P.corridor < S.CORRIDOR_MIN - 1e-6:
        house.issues.append(("WARN", "Corridor width %.2f m is below the %.2f m minimum "
                                     "(Approved Doc M)." % (P.corridor, S.CORRIDOR_MIN)))
    required = program.min_total() * 1.15
    gia = 0.0

    # ---- boundary
    try:
        if boundary is None or len(boundary) < 3:
            raise GeometryError("No boundary curve. Connect a closed curve to 'boundary'.")
        outline = clean_polygon(boundary)
        if len(outline) > 8 and not is_orthogonal(outline, 1e-3):
            outline = simplify_curve(outline, 0.12)
        if not is_simple(outline):
            raise GeometryError("The boundary curve crosses itself.")
        house.outline = outline
        inner_w = offset(outline, P.ext_wall)
        gia = parea(inner_w)
        house.centre = offset(outline, P.ext_wall / 2.0)
        house.inner = inner_w
    except GeometryError as e:
        house.issues.insert(0, ("ERROR", str(e)))
        _finish_status(house)
        house.report = _report(house, program, P, gia, required, [], [])
        return house

    if gia < required:
        house.issues.insert(0, ("ERROR", (
            "Footprint too small: %.1f m2 usable inside the walls, but the rooms need at "
            "least %.1f m2 (sum of room minimums %.1f m2 + 15%% for circulation and internal "
            "walls). Enlarge the curve by about %.1f m2 or remove rooms. The layout below "
            "is drawn anyway so you can see what is short.")
            % (gia, required, program.min_total(), required - gia)))
    ndss = S.ndss_gia(program.bedrooms, program.persons)
    if ndss and required <= gia < ndss:
        house.issues.append(("WARN", "Usable area %.1f m2 is below the NDSS minimum GIA of "
                                     "%.0f m2 for a %d-bedroom %d-person single-storey home."
                             % (gia, ndss, program.bedrooms, program.persons)))

    # ---- plan frames
    pivot = centroid(outline)
    frames = frame_candidates(outline)
    ortho_frame = None
    for a in frames:
        if is_orthogonal(rotate(outline, -a, pivot), 1e-3 * max(1.0, math.sqrt(gia))):
            ortho_frame = a
            break
    if ortho_frame is not None:
        loc = snap_orthogonal(rotate(outline, -ortho_frame, pivot))
        narrow = max(r.min_dim for r in decompose(offset(loc, P.ext_wall), "x") +
                     decompose(offset(loc, P.ext_wall), "y"))
        smallest = min([r.min_width for r in program.rooms if r.kind.startswith("bedroom")]
                       or [2.15])
        if narrow < smallest:
            house.issues.insert(0, ("ERROR", (
                "Footprint too narrow: its widest part is %.2f m inside the walls, less than "
                "the %.2f m a bedroom needs (NDSS).") % (narrow, smallest)))
    scale = math.sqrt(max(gia, 1.0))

    # ---- try variants of this seed; among the first few that meet every standard keep the
    #      one that best fits the garden / entry, otherwise the least bad
    master = random.Random(seed)
    good, best = [], None
    for t in range(max(1, int(tries))):
        rng = random.Random(master.random())
        ang = ortho_frame if ortho_frame is not None else rng.choice(frames)
        loc_out = rotate(outline, -ang, pivot)
        if ortho_frame is not None:
            loc_out = snap_orthogonal(loc_out)
        try:
            center = offset(loc_out, P.ext_wall / 2.0)
        except GeometryError:
            continue
        if ortho_frame is not None:
            approx = center
        else:
            cell = rng.uniform(1.5, 2.6)
            approx = ortho_approx(center, cell, (rng.uniform(0, cell), rng.uniform(0, cell)))
            if approx is None:
                continue
        try:
            rooms, is_path, wings = layout(approx, program.rooms, P, rng)
        except (ValueError, ZeroDivisionError, IndexError, TypeError):   # TypeError: CVC-FP plan 16
            continue
        painted = paint(center, rooms)
        keep = [k for k in range(len(rooms)) if painted.loops.get(k)]
        missing = [rooms[k] for k in range(len(rooms)) if not painted.loops.get(k)]
        if missing:     # renumber painted data to the rooms that survived
            remap = {k: i for i, k in enumerate(keep)}
            painted.loops = {remap[k]: v for k, v in painted.loops.items() if k in remap}
            painted.area = {remap[k]: v for k, v in painted.area.items() if k in remap}
            painted.ext = {remap[k]: v for k, v in painted.ext.items() if k in remap}
            painted.shared = {(min(remap[a], remap[b]), max(remap[a], remap[b])): v
                              for (a, b), v in painted.shared.items()
                              if a in remap and b in remap}
            rooms = [rooms[k] for k in keep]
        for k, r in enumerate(rooms):
            r.loop_local = max(painted.loops[k], key=lambda lp: abs(parea(lp)))
        openings = plan_openings(rooms, painted, center, P, rng,
                                 _local(entry_pt, ang, pivot), _local(garden_pt, ang, pivot))
        for k, r in enumerate(rooms):
            r.net_local = net_loop(r.loop_local, center, P, openings["open_segs"])
            r.area, r.width, r.length = measure(r.net_local)
        hard, soft = _evaluate(rooms, openings, missing, _local(garden_pt, ang, pivot),
                               _local(entry_pt, ang, pivot), scale)
        # a room painted in several pieces loses the small ones: never prefer that layout
        hard += 40.0 * sum(len(painted.loops[k]) - 1 for k in range(len(rooms)))
        cand = (hard, soft, t, ang, center, rooms, painted, openings, is_path, missing)
        if best is None or (hard, soft) < (best[0], best[1]):
            best = cand
        if hard <= 1e-9:
            good.append(cand)
            if len(good) >= (4 if (garden_pt or entry_pt) else 1):
                break
    if good:
        best = min(good, key=lambda c: c[1])
    if best is None:
        house.issues.insert(0, ("ERROR", "No layout could be made for this boundary."))
        _finish_status(house)
        house.report = _report(house, program, P, gia, required, [], [])
        return house

    hard, soft, t, ang, center, rooms, painted, openings, is_path, missing = best
    house.hard, house.soft, house.attempt, house.angle = hard, soft, t, ang
    for k, r in enumerate(rooms):
        if len(painted.loops.get(k, [])) > 1:
            house.issues.append(("WARN", "%s came out in more than one piece; only the largest "
                                         "is drawn." % r.name))
    house.approximated = ortho_frame is None

    # ---- walls, structure (plan frame), then everything to world coordinates
    walls, glazing, outer, inner = build_walls(rooms, painted, center, openings, P)
    wall_lines = []
    for (i, j), segs in painted.shared.items():
        for o, c, s0, s1 in segs:
            wall_lines.append(((c, s0), (c, s1)) if o == "v" else ((s0, c), (s1, c)))
    wall_lines = _merge_lines(wall_lines)
    st = plan_structure(center, wall_lines, P.height, max_span, rooms)
    cols, bms = structure_prisms(st)

    W = lambda pts: rotate(pts, ang, pivot)         # noqa: E731
    Wp = lambda p: rotate([p], ang, pivot)[0]       # noqa: E731
    for r in rooms:
        r.loop = W(r.loop_local)
        r.net = W(r.net_local)
        c = centroid(r.net_local)
        if not point_in(c[0], c[1], r.net_local):
            c = r.net_local[0]
        r.label = Wp(c)
    house.rooms = rooms
    house.walls = [(W(p), z0, z1, k) for p, z0, z1, k in walls]
    house.glazing = [(W(p), z0, z1, k) for p, z0, z1, k in glazing]
    house.doors_out = {}
    for d in openings["doors"]:
        if d["where"] == "ext":
            a, b = d["seg"]
            L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-9
            m = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            nx, ny = -(b[1] - a[1]) / L, (b[0] - a[0]) / L
            if point_in(m[0] + nx * 0.4, m[1] + ny * 0.4, center):
                nx, ny = -nx, -ny
            out = (m[0] + nx * (P.ext_wall / 2.0 + 0.05), m[1] + ny * (P.ext_wall / 2.0 + 0.05))
            house.doors_out[d["kind"]] = (tuple(Wp(out)), L, rooms[d["into"]].name)
        s = door_symbol(d, [r.loop_local for r in rooms], center)
        if s:
            house.symbols.append(dict(line=W(list(s["line"])), arc=W(list(s["arc"]))))
    house.columns = [(W(p), z0, z1, k) for p, z0, z1, k in cols]
    house.beams = [(W(p), z0, z1, k) for p, z0, z1, k in bms]
    house.grid = [W(list(g)) for g in st["grid"]]
    house.grid_labels = [(Wp(p), s) for p, s in st["labels"]]
    house.roof = (list(house.outline), P.height, P.height + SLAB, "roof")
    # ---- roof covering (plan frame -> world)
    loc_o = rotate(house.outline, -ang, pivot)
    if ortho_frame is not None:
        loc_o = snap_orthogonal(loc_o)
    hp = _local(garden_pt, ang, pivot) if garden_pt else None
    rf = make_roof(loc_o, roof, P.height + SLAB, roof_pitch, overhang, roof_flip, hp)

    def W3(faces):
        return [[(q[0], q[1], z) for q, (_, _, z) in zip(W([(x, y) for x, y, _ in f]), f)]
                for f in faces]
    house.roof_parts = [W3(sol) for sol in rf["roof"]]
    house.gables = [W3(sol) for sol in rf["gables"]]
    house.roof_style = rf["style"]
    house.entry_pt, house.garden_pt = entry_pt, garden_pt
    house.issues += [n for n in rf["notes"] if n[0] == "WARN"]
    roof_note = [m for k, m in rf["notes"] if k == "INFO"]
    # ---- furniture and cameras
    house.furniture, house.cameras = [], []
    if furniture:
        persons = sum(2 if r.kind in ("bedroom_master", "bedroom_double") else
                      1 if r.kind == "bedroom_single" else 0 for r in rooms) or 2
        items, cams = furnish(rooms, openings, P, persons)
        house.furniture = [(W(p), z0, z1, m, rooms[k].name) for p, z0, z1, m, k in items]
        for k, (pos, tgt) in cams:
            house.cameras.append((rooms[k].name, tuple(Wp(pos[:2])) + (pos[2],),
                                  tuple(Wp(tgt[:2])) + (tgt[2],)))
    house.floor = (list(house.outline), -0.2, 0.0, "floor")
    n = len(house.outline)
    house.facades = [(house.outline[i], house.outline[(i + 1) % n]) for i in range(n)]
    house.structure = st

    house.issues += openings["notes"]
    for r in missing:
        house.issues.append(("WARN", "%s did not fit inside this footprint shape." % r.name))
    if not is_path:
        house.issues.append(("WARN", "This footprint shape branches; halls in different "
                                     "wings may not join up. Check the plan."))
    for r in openings["unreachable"]:
        house.issues.append(("WARN", "%s cannot be reached from the front door without "
                                     "passing through a bedroom or bathroom." % r.name))
    for r in openings["no_window"]:
        house.issues.append(("WARN", "%s has no outside wall for a window." % r.name))
    for m in st["slab_warnings"]:
        house.issues.append(("WARN", m))
    rows = []
    for r in rooms:
        if r.kind == "corridor":
            rows.append("  %-26s %6s m2   clear width %.2f m (min %.2f)"
                        % (r.name, _fmt(r.area), r.width, S.CORRIDOR_MIN))
            continue
        flags = []
        if r.min_area and r.area < r.min_area - 0.05:
            flags.append("AREA < %.1f" % r.min_area)
            house.issues.append(("WARN", "%s is %.1f m2, below the %.1f m2 minimum (%s)."
                                 % (r.name, r.area, r.min_area, r.source)))
        if r.min_width and r.width < r.min_width - 0.01:
            flags.append("WIDTH < %.2f" % r.min_width)
            house.issues.append(("WARN", "%s is %.2f m wide, below the %.2f m minimum (%s)."
                                 % (r.name, r.width, r.min_width, r.source)))
        if r.pref and (abs(r.width - r.pref[0]) > 0.15 or abs(r.length - r.pref[1]) > 0.15):
            flags.append("asked %.2f x %.2f" % r.pref)
        shape = "" if len(r.net_local) == 4 else " (shaped)"
        rows.append("  %-26s %6s m2   %.2f x %.2f m%s   (min %s m2, %.2f m)  %s"
                    % (r.name, _fmt(r.area), r.width, r.length, shape, _fmt(r.min_area),
                       r.min_width, "OK" if not flags else ", ".join(flags)))
    if hard > 0:
        house.issues.append(("INFO", "Best of %d variants for this seed still breaks a "
                                     "standard. Try another seed or a larger footprint."
                             % max(1, int(tries))))
    _finish_status(house)
    house.report = _report(house, program, P, gia, required, rows, st["report"])
    house.report += [""] + roof_note
    if house.furniture:
        house.report.append("Furniture: %d pieces in %d rooms (indicative, for renders); "
                            "%d room cameras." % (len(house.furniture),
                                                  len(set(f[4] for f in house.furniture)),
                                                  len(house.cameras)))
    return house


def _local(p, ang, pivot):
    if p is None:
        return None
    return rotate([(p[0], p[1])], -ang, pivot)[0]


def _merge_lines(lines):
    """Join collinear touching axis-aligned wall lines."""
    by = {}
    for a, b in lines:
        if abs(a[0] - b[0]) < 1e-7:
            by.setdefault(("v", round(a[0], 6)), []).append(tuple(sorted((a[1], b[1]))))
        else:
            by.setdefault(("h", round(a[1], 6)), []).append(tuple(sorted((a[0], b[0]))))
    out = []
    for (o, c), iv in by.items():
        iv.sort()
        cur = None
        for s0, s1 in iv:
            if cur and s0 <= cur[1] + 1e-6:
                cur[1] = max(cur[1], s1)
            else:
                if cur:
                    out.append((o, c, cur[0], cur[1]))
                cur = [s0, s1]
        if cur:
            out.append((o, c, cur[0], cur[1]))
    return [((c, s0), (c, s1)) if o == "v" else ((s0, c), (s1, c)) for o, c, s0, s1 in out]
