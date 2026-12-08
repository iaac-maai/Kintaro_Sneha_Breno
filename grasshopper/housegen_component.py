#! python3
"""HouseGen - Grasshopper Python 3 component (Rhino 8).

Generates a single-storey house inside a footprint curve, following UK space standards
(NDSS 2015, London Housing Design Guide, Approved Document M) with a preliminary RC frame.
Inputs marked * can be left empty: the UK standard default is used.

INPUTS
    code_folder  str       * folder that contains "housegen" (empty = the .gh file's folder)
    boundary     Curve       closed curve = outside face of the external walls. Any shape:
                             orthogonal shapes give rectangular rooms, others are approximated
    seed         int       * variation number (default 0)
    bedrooms     int       * (default 2)          doubles   int * (default 1)
    bathrooms    int       * (default 1)          ensuite   bool * (default False)
    wc           int       * separate WCs (0)     living / kitchen / dining  int * (1 each)
    open_plan    bool      * one kitchen/living/dining room
    utility      bool      * utility room
    sizes        str list  * overrides: "bedroom = 12", "Kitchen = 3 x 3.6", "Bedroom 2 = 9.5"
    height       float     * floor-to-ceiling height (default 2.3 m, NDSS minimum)
    corridor     float     * corridor clear width (default 1.05 m, Approved Doc M4(2))
    ext_wall     float     * external wall thickness (default 0.30 m)
    int_wall     float     * internal wall thickness (default 0.10 m)
    corridor_on  bool      * True = full-length corridors, False = compact hall hub (default)
    entry_pt     Point3d   * front door goes on the wall nearest this point (Site -> door)
    garden_pt    Point3d   * living spaces face this point (Site -> garden_pt)
    max_span     float     * longest beam span before an extra column (default 6.0 m)
    roof_type    str       * flat (default), mono, gable or hip
    roof_pitch   float     * degrees (default flat 0, mono 10, gable 35, hip 30)
    overhang     float     * eaves overhang in m (default 0.4 pitched, 0 flat)
    roof_flip    bool      * turn the ridge / mono slope by 90 degrees
    add_furniture bool     * add furniture and room cameras (default True)
    site         object    * HouseSite 'model': paths are routed to the real front door and
                             from the garden door to the patio and pool

OUTPUTS
    rooms, room_srfs, colours, names, areas, label_pts, labels   coloured plan
    walls, glazing, doors, floor, ceiling                         3D model
    roof, gables   roof covering and the wall-coloured infill under it (gable ends)
    furniture      furniture boxes
    paths          paths to the front door and from the garden door (needs 'site')
    model          the house data -> HouseRender
    columns, beams, grid, grid_pts, grid_text                     preliminary structure
    facades      outside wall surfaces (for Ladybug facade sun hours)
    report       the full check report -> connect a Panel
    ok           False when there is an ERROR
"""
import importlib
import os
import sys

import Rhino.Geometry as rg
import System.Drawing as sd
import Grasshopper as gh


def _locate(folder):
    cands = [str(folder)] if folder else []
    try:
        path = ghenv.Component.OnPingDocument().FilePath  # noqa: F821
        if path:
            here = os.path.dirname(path)
            cands += [here, os.path.dirname(here)]
    except Exception:
        pass
    for c in cands:
        if os.path.isdir(os.path.join(c, "housegen")):
            return c
    return None


_IN = dict(globals())        # inputs, read before any output variable is assigned


def _input(name, default=None):
    v = _IN.get(name, None)
    return default if v is None else v


comp = ghenv.Component  # noqa: F821
ERR = gh.Kernel.GH_RuntimeMessageLevel.Error
WARN = gh.Kernel.GH_RuntimeMessageLevel.Warning

rooms = room_srfs = colours = names = areas = label_pts = labels = None
walls = glazing = doors = floor = roof = gables = ceiling = furniture = model = paths = None
columns = beams = grid = grid_pts = grid_text = None
facades = None
report, ok = [], False
root = _locate(_input("code_folder"))

if root is None:
    comp.AddRuntimeMessage(ERR, "Cannot find the 'housegen' folder. Save the .gh file in the "
                                "repository or set code_folder.")
    report = ["Cannot find the housegen package. Set code_folder to the repository folder."]
else:
    if root not in sys.path:
        sys.path.insert(0, root)
    import housegen
    for m in ("standards", "geometry", "polygon", "program", "layout", "paint", "details",
              "structure", "roof", "interior", "house", "sun", "site", "rhino_io"):
        importlib.reload(importlib.import_module("housegen." + m))
    importlib.reload(housegen)
    from housegen.rhino_io import Units, curve_points, point_xy

    U = Units()
    pts, problem = curve_points(_input("boundary"), U)

    def num(name, default, cast=float):
        v = _input(name)
        return default if v is None else cast(v)

    sizes_in = _input("sizes") or []
    if isinstance(sizes_in, str):
        sizes_in = [sizes_in]
    house = housegen.generate(
        pts if problem is None else [],
        seed=num("seed", 0, int), bedrooms=num("bedrooms", 2, int),
        doubles=num("doubles", None, int), bathrooms=num("bathrooms", 1, int),
        ensuite=bool(_input("ensuite", False)), wc=num("wc", 0, int),
        living=num("living", 1, int), kitchen=num("kitchen", 1, int),
        dining=num("dining", 1, int), open_plan=bool(_input("open_plan", False)),
        utility=bool(_input("utility", False)), sizes=list(sizes_in),
        height=_input("height"), corridor=_input("corridor"),
        ext_wall=_input("ext_wall"), int_wall=_input("int_wall"),
        corridor_on=bool(_input("corridor_on", False)),
        entry_pt=point_xy(_input("entry_pt"), U), garden_pt=point_xy(_input("garden_pt"), U),
        max_span=num("max_span", 6.0), roof=str(_input("roof_type", "flat")),
        roof_pitch=_input("roof_pitch"), overhang=_input("overhang"),
        roof_flip=bool(_input("roof_flip", False)), furniture=bool(_input("add_furniture", True)))
    model = house
    st = _input("site")
    if st is not None and hasattr(st, "footprint") and house.rooms:
        from housegen.site import connect
        house.paths, notes = connect(st, house)
        house.report += notes
    paths = [U.srf(p, 0.02) for p in house.paths]
    report = list(house.report)
    if problem:
        report.insert(1, "ERROR: boundary - " + problem)

    # ---- plan
    rooms, room_srfs, colours, names, areas, label_pts, labels = [], [], [], [], [], [], []
    for r in house.rooms:
        rooms.append(U.polyline(r.net, 0.005))     # 5 mm above the slab: no z-fighting
        room_srfs.append(U.srf(r.net, 0.005))
        c = housegen.standards.COLOURS.get(r.kind, (220, 220, 220))
        colours.append(sd.Color.FromArgb(c[0], c[1], c[2]))
        names.append(r.name)
        areas.append(round(r.area, 2))
        label_pts.append(U.P(r.label[0], r.label[1], 0.01))
        labels.append("%s\n%.1f m2" % (r.name, r.area))

    # ---- 3D
    walls = U.prisms(house.walls)
    glazing = U.prisms(house.glazing)
    doors = []
    for s in house.symbols:
        (hx, hy), (lx, ly) = s["line"]
        doors.append(U.line((hx, hy), (lx, ly), 0.01))
        a0, am, a1 = s["arc"]
        try:
            doors.append(rg.ArcCurve(rg.Arc(U.P(a0[0], a0[1], 0.01), U.P(am[0], am[1], 0.01),
                                            U.P(a1[0], a1[1], 0.01))))
        except Exception:
            pass
    if house.floor:
        floor = U.prism(*house.floor[:3])
    if house.roof:
        ceiling = U.prism(*house.roof[:3])
    roof = [b for b in (U.solid(f) for f in house.roof_parts) if b is not None]
    gables = [b for b in (U.solid(f) for f in house.gables) if b is not None]
    furniture = [b for b in (U.prism(p, z0, z1) for p, z0, z1, m, _ in house.furniture)
                 if b is not None]
    facades = [U.wall_srf(p, q, 0.0, house.height) for p, q in house.facades]
    facades = [f for f in facades if f is not None]

    # ---- structure
    columns = U.prisms(house.columns)
    beams = U.prisms(house.beams)
    grid = [U.line(a, b, 0.02) for a, b in house.grid]
    grid_pts = [U.P(p[0], p[1], 0.02) for p, _ in house.grid_labels]
    grid_text = [t for _, t in house.grid_labels]

    ok = house.ok and problem is None
    errors = [m for lv, m in house.issues if lv == "ERROR"]
    if problem:
        errors.insert(0, problem)
    warns = [m for lv, m in house.issues if lv == "WARN"]
    for m in errors:
        comp.AddRuntimeMessage(ERR, m + "  (details in 'report')")
    if warns:
        comp.AddRuntimeMessage(WARN, "%d warning(s): %s  (all in 'report')"
                               % (len(warns), warns[0]))
    comp.Message = "seed %d - %s" % (house.seed, "ERROR" if errors else house.status)
