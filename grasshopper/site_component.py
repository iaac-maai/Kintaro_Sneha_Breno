#! python3
"""HouseSite - Grasshopper Python 3 component (Rhino 8).

Places a house footprint on a plot and lays out driveway, parking, path, patio, pool,
trees and green space, using the sun (default location Barcelona). Feed `footprint`,
`door` and `garden_pt` into HouseGen (boundary, entry_pt, garden_pt).

INPUTS (* optional)
    code_folder  str     * folder that contains "housegen"
    site         Curve     closed curve: the plot boundary
    entry        Point3d   access point from the street, on (or near) the boundary
    house        Curve   * your own house outline (closed curve). When connected it is used
                           as drawn and house_area / shape are ignored
    seed         int     * variation number
    house_area   float   * footprint area in m2 including walls (default 140)
    shape        str     * auto, rect, L, U or T (default auto)
    front, side, rear float * setbacks in m (default 5 / 2 / 6; check the local plan)
    cars         int     * parking bays 2.4 x 4.8 m (default 2)
    add_pool     bool    * add a pool (default True)
    pool_size    str     * "8 x 4" (m)
    latitude, longitude, time_zone  float * (default Barcelona 41.39, 2.17, +1)
    north        float   * degrees counter-clockwise from +Y to north (as Ladybug)

OUTPUTS
    footprint  -> HouseGen boundary         door -> HouseGen entry_pt
    garden_pt  -> HouseGen garden_pt        buildable  area inside the setbacks
    driveway, parking, path, patio, pool, green   surfaces (path = first guess; HouseGen
               'paths' re-routes it to the real front door and adds the garden paths)
    trees      trunk + canopy breps (also Ladybug context)
    ground     surfaces to analyse for direct sun hours (patio, pool, green)
    report, ok
    model      the site data -> HouseRender
"""
import importlib
import os
import sys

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

footprint = door = garden_pt = buildable = driveway = parking = path = patio = None
pool = green = trees = ground = model = None
report, ok = [], False
root = _locate(_input("code_folder"))

if root is None:
    comp.AddRuntimeMessage(ERR, "Cannot find the 'housegen' folder. Set code_folder.")
    report = ["Cannot find the housegen package. Set code_folder to the repository folder."]
else:
    if root not in sys.path:
        sys.path.insert(0, root)
    for m in ("geometry", "polygon", "standards", "sun", "site", "rhino_io"):
        importlib.reload(importlib.import_module("housegen." + m))
    from housegen.site import plan_site
    from housegen.rhino_io import Units, curve_points, point_xy

    U = Units()
    pts, problem = curve_points(_input("site"), U)
    E = point_xy(_input("entry"), U)
    if problem is None and E is None:
        problem = "Connect a point on the site boundary to 'entry'."
    H = None
    if _input("house") is not None and problem is None:
        H, hp = curve_points(_input("house"), Units())
        if hp:
            problem = "house outline: " + hp

    def num(name, default, cast=float):
        v = _input(name)
        return default if v is None else cast(v)

    psize = (8.0, 4.0)
    ps = _input("pool_size")
    if ps:
        try:
            a, b = [float(x) for x in str(ps).lower().replace("*", "x").split("x")]
            psize = (a, b)
        except ValueError:
            comp.AddRuntimeMessage(WARN, "pool_size should look like '8 x 4'; using 8 x 4.")
    st = plan_site(
        pts if problem is None else None, E, seed=num("seed", 0, int),
        house_area=num("house_area", 140.0), shape=str(_input("shape", "auto")),
        front=num("front", 5.0), side=num("side", 2.0), rear=num("rear", 6.0),
        cars=num("cars", 2, int), pool=bool(_input("add_pool", True)), pool_size=psize,
        location=(num("latitude", 41.39), num("longitude", 2.17), num("time_zone", 1.0)),
        north=num("north", 0.0), house=H)
    report = list(st.report)
    model = st
    if problem:
        report.insert(1, "ERROR: " + problem)

    if st.footprint:
        footprint = U.polyline(st.footprint)
        door = U.P(*st.door)
        garden_pt = U.P(*st.garden_pt)
    if st.buildable:
        buildable = U.polyline(st.buildable, 0.01)
    driveway = U.srf(st.driveway, 0.02) if st.driveway else None
    parking = [U.srf(b, 0.03) for b in st.parking]
    path = [U.srf(p, 0.02) for p in st.path]
    patio = U.srf(st.patio, 0.05) if st.patio else None
    pool = U.prism(st.pool, -1.5, 0.0) if st.pool else None
    holes = [h for h in [st.footprint, st.driveway, st.patio, st.pool] + st.parking if h]
    green = U.srf(st.boundary, 0.0, holes) if st.boundary and st.ok else None
    trees = []
    for c, r, h in st.trees:
        trees += list(U.tree(c, r, h))
    ground = [g for g in [patio, U.srf(st.pool, 0.01) if st.pool else None, green]
              if g is not None]

    ok = st.ok and problem is None
    errors = [m for lv, m in st.issues if lv == "ERROR"]
    if problem:
        errors.insert(0, problem)
    for m in errors:
        comp.AddRuntimeMessage(ERR, m + "  (details in 'report')")
    warns = [m for lv, m in st.issues if lv == "WARN"]
    if warns:
        comp.AddRuntimeMessage(WARN, "%d warning(s): %s" % (len(warns), warns[0]))
    comp.Message = "seed %s - %s" % (num("seed", 0, int), "ERROR" if errors else st.status)
