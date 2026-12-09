#! python3
"""HouseGen Client - Grasshopper Python 3 component (Rhino 8). Display only.

Grasshopper does no layout work here: it sends the inputs as JSON to the HouseGen service
(service/server.py) and draws the JSON that comes back. The same service feeds the web page
and the dataset batch runner, so all three clients see exactly the same model.

Start the service first:   python3 service/server.py        (http://127.0.0.1:8765)

INPUTS
    url        str      * service address (default http://127.0.0.1:8765)
    boundary   Curve      closed curve = outside face of the external walls (polyline)
    seed       int      * (default 0)
    bedrooms   int      * (default 2)
    bathrooms  int      * (default 1)
    entry_pt   Point3d  * front door goes on the wall nearest this point
    detail     bool     * True: also 3D walls and roof
OUTPUTS
    rooms, colours, names, areas, doors, walls, roof, report, status, ms
"""
import json
import urllib.request

import Rhino
import Rhino.Geometry as rg
import System.Drawing as sd
import Grasshopper as gh

_IN = dict(globals())


def _in(name, default=None):
    v = _IN.get(name, None)
    return default if v is None else v


doc = Rhino.RhinoDoc.ActiveDoc
to_m = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, Rhino.UnitSystem.Meters) if doc else 1.0
k = 1.0 / to_m
tol = doc.ModelAbsoluteTolerance if doc else 0.001
COLOURS = {}


def P(p, z=0.0):
    return rg.Point3d(p[0] * k, p[1] * k, (p[2] if len(p) > 2 else z) * k)


def pline(pts, z=0.0):
    return rg.Polyline([P(p, z) for p in pts] + [P(pts[0], z)]).ToPolylineCurve()


def prism(pts, z0, z1):
    s = rg.Surface.CreateExtrusion(pline(pts, z0), rg.Vector3d(0, 0, (z1 - z0) * k))
    return s.ToBrep().CapPlanarHoles(tol) if s else None


rooms = colours = names = areas = doors = walls = roof = None
report, status, ms = [], "NO INPUT", 0
comp = ghenv.Component  # noqa: F821
crv = _in("boundary")
if crv is not None:
    ok, pl = crv.TryGetPolyline()
    if not ok:
        pl = crv.ToPolyline(0.05 * k, 2.0, 0.1 * k, 0).ToPolyline()
    pts = [[p.X * to_m, p.Y * to_m] for p in pl]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    req = dict(boundary=pts, seed=int(_in("seed", 0)), bedrooms=int(_in("bedrooms", 2)),
               bathrooms=int(_in("bathrooms", 1)),
               detail="full" if _in("detail", False) else "plan")
    e = _in("entry_pt")
    if e is not None:
        req["entry_pt"] = [e.X * to_m, e.Y * to_m]
    base = str(_in("url", "http://127.0.0.1:8765")).rstrip("/")
    try:
        if not COLOURS:
            COLOURS.update(json.loads(urllib.request.urlopen(base + "/api/meta", timeout=5)
                                      .read())["colours"])
        r = urllib.request.Request(base + "/api/generate", data=json.dumps(req).encode(),
                                   headers={"Content-Type": "application/json"})
        out = json.loads(urllib.request.urlopen(r, timeout=60).read())
    except Exception as ex:
        out = None
        comp.AddRuntimeMessage(gh.Kernel.GH_RuntimeMessageLevel.Error,
                               "HouseGen service not reachable at %s (%s). Start it with "
                               "python3 service/server.py" % (base, ex))
    if out:
        status, ms, report = out["status"], out.get("ms", 0), out.get("report", [])
        rooms = [pline(r["net"], 0.005) for r in out["rooms"]]
        names = [r["name"] for r in out["rooms"]]
        areas = [r["area"] for r in out["rooms"]]
        colours = [sd.Color.FromArgb(*COLOURS.get(r["kind"], (220, 220, 220)))
                   for r in out["rooms"]]
        doors = []
        for d in out.get("doors", []):
            doors.append(rg.LineCurve(P(d["line"][0], 0.01), P(d["line"][1], 0.01)))
            a, m, b = d["arc"]
            doors.append(rg.ArcCurve(rg.Arc(P(a, 0.01), P(m, 0.01), P(b, 0.01))))
        if "walls3d" in out:
            walls = [prism(w["poly"], w["z0"], w["z1"]) for w in out["walls3d"]]
            roof = [rg.Brep.CreateFromCornerPoints(P(f[0]), P(f[1]), P(f[2]),
                                                   P(f[3]) if len(f) > 3 else P(f[2]), tol)
                    for sol in out.get("roof_parts", []) for f in sol if len(f) in (3, 4)]
        if status == "ERROR":
            comp.AddRuntimeMessage(gh.Kernel.GH_RuntimeMessageLevel.Warning,
                                   "Model returned ERROR - see report")
