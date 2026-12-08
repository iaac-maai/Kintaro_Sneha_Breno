"""Conversions between the plain-Python geometry of housegen and RhinoCommon.

Imported only inside Rhino / Grasshopper. The core works in metres in the XY plane;
`Units` scales to the model units and lifts everything to the boundary's elevation.
"""
import Rhino
import Rhino.Geometry as rg


class Units(object):
    def __init__(self, z0=0.0):
        doc = Rhino.RhinoDoc.ActiveDoc
        self.to_m = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, Rhino.UnitSystem.Meters) \
            if doc else 1.0
        self.k = 1.0 / self.to_m            # metres -> model units
        self.z0 = z0
        self.tol = doc.ModelAbsoluteTolerance if doc else 0.001

    def P(self, x, y, z=0.0):
        return rg.Point3d(x * self.k, y * self.k, self.z0 + z * self.k)

    def polyline(self, pts, z=0.0):
        pl = rg.Polyline([self.P(x, y, z) for x, y in pts] + [self.P(pts[0][0], pts[0][1], z)])
        return pl.ToPolylineCurve()

    def line(self, a, b, z=0.0):
        return rg.LineCurve(self.P(a[0], a[1], z), self.P(b[0], b[1], z))

    def srf(self, pts, z=0.0, holes=()):
        crvs = [self.polyline(pts, z)] + [self.polyline(h, z) for h in holes if h]
        b = rg.Brep.CreatePlanarBreps(crvs, self.tol)
        if not b:
            return None
        if len(b) == 1:
            return b[0]
        b = sorted(b, key=lambda x: -rg.AreaMassProperties.Compute(x).Area)
        return b[0]

    def prism(self, pts, z0, z1):
        c = self.polyline(pts, z0)
        s = rg.Surface.CreateExtrusion(c, rg.Vector3d(0, 0, (z1 - z0) * self.k))
        if s is None:
            return None
        b = s.ToBrep().CapPlanarHoles(self.tol)
        if b is None:
            return None
        if b.SolidOrientation == rg.BrepSolidOrientation.Inward:
            b.Flip()
        return b

    def prisms(self, items):
        out = []
        for pts, z0, z1, _ in items:
            b = self.prism(pts, z0, z1)
            if b is not None:
                out.append(b)
        return out

    def wall_srf(self, a, b, z0, z1):
        """Vertical surface along segment a-b (for facade analysis)."""
        p = [self.P(a[0], a[1], z0), self.P(b[0], b[1], z0), self.P(b[0], b[1], z1),
             self.P(a[0], a[1], z1)]
        return rg.Brep.CreateFromCornerPoints(p[0], p[1], p[2], p[3], self.tol)

    def solid(self, faces):
        """Closed volume from planar 3D faces [(x, y, z), ...] (metres)."""
        parts = []
        for f in faces:
            pl = rg.Polyline([self.P(*q) for q in f] + [self.P(*f[0])])
            b = rg.Brep.CreatePlanarBreps(pl.ToPolylineCurve(), self.tol)
            if b:
                parts += list(b)
        if not parts:
            return None
        j = rg.Brep.JoinBreps(parts, self.tol * 10)
        if not j:
            return None
        b = j[0] if len(j) == 1 else max(j, key=lambda x: x.Faces.Count)
        if b.IsSolid and b.SolidOrientation == rg.BrepSolidOrientation.Inward:
            b.Flip()
        return b

    def tree(self, c, r, h):
        """Trunk + canopy sphere."""
        trunk = rg.Cylinder(rg.Circle(rg.Plane(self.P(c[0], c[1]), rg.Vector3d.ZAxis),
                                      0.15 * self.k), (h - r) * self.k).ToBrep(True, True)
        canopy = rg.Sphere(self.P(c[0], c[1], h - r), r * self.k).ToBrep()
        return trunk, canopy


def curve_points(crv, units, max_seg=0.8):
    """Closed curve -> list of (x, y) in metres. Polylines keep their corners, any other
    curve is divided into segments of at most max_seg metres. Returns (pts, problem)."""
    if crv is None:
        return None, "Connect a closed curve."
    if not crv.IsClosed:
        return None, "The curve is not closed."
    ok, pl = crv.TryGetPolyline()
    if not ok:
        simp = crv.Simplify(rg.CurveSimplifyOptions.All, units.tol, 0.01)
        if simp is not None:
            ok, pl = simp.TryGetPolyline()
    if ok:
        pts = [pl[i] for i in range(pl.Count)]
    else:
        n = max(24, int(crv.GetLength() * units.to_m / max_seg))
        ts = crv.DivideByCount(n, True)
        pts = [crv.PointAt(t) for t in ts]
    if len(pts) > 1 and pts[0].DistanceTo(pts[-1]) < units.tol:
        pts = pts[:-1]
    units.z0 = pts[0].Z
    return [(p.X * units.to_m, p.Y * units.to_m) for p in pts], None


def point_xy(pt, units):
    if pt is None:
        return None
    return (pt.X * units.to_m, pt.Y * units.to_m)
