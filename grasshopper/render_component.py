#! python3
"""HouseRender - Grasshopper Python 3 component (Rhino 8).

Bakes the house and site with render materials, sets the sun, and makes a named view
for the exterior (garden, street, aerial) and for every room. Optionally saves a PNG of
every view. Render the named views with Rhino Render or the Raytraced display mode.

INPUTS (* optional)
    house      HouseGen 'model' output
    site     * HouseSite 'model' output (adds driveway, pool, garden, trees)
    bake       bool  button: replace the baked model on layer "HouseGen Render"
    capture    bool  button: save a PNG of every view in <folder>/renders
    mode     * str   Rendered (fast, default) or Raytraced (slow, realistic)
    passes   * int   Raytraced samples per image (default 150)
    size     * str   image size, e.g. "1920 x 1080" (default)
    month, day, hour * sun time for Barcelona (default 21 June, 17:00)
    lens     * float interior lens in mm (default 20, wide angle)
    lights   * bool  a ceiling light in every room (default False; icons show in Rendered mode)
    folder   * str   where the renders folder goes (default: next to the .gh file)

Materials are called "HG <name>" in the Materials panel. Edit them there: a new bake
keeps your edits and only creates the ones that are missing.

OUTPUTS
    views    names of the named views
    cams     camera lines (eye -> target) for checking in the viewport
    report
"""
import math
import os
import sys

import System
import System.Drawing as sd
import Rhino
import Rhino.Geometry as rg
import Grasshopper as gh

LAYER = "HouseGen Render"

# name: (colour RGB, reflect 0-1, gloss 0-1, transparency 0-1)
MATS = {
    "wall": ((240, 236, 226), 0.02, 0.1, 0.0), "int_wall": ((236, 230, 218), 0.0, 0.0, 0.0),
    "ceiling": ((250, 250, 248), 0.0, 0.0, 0.0), "slab": ((180, 178, 172), 0.0, 0.0, 0.0),
    "roof_tile": ((168, 82, 52), 0.05, 0.2, 0.0), "roof_zinc": ((120, 126, 130), 0.25, 0.6, 0.0),
    "roof_flat": ((150, 150, 146), 0.02, 0.1, 0.0),
    "glass": ((205, 225, 235), 0.15, 1.0, 0.85), "frame": ((60, 60, 62), 0.1, 0.5, 0.0),
    "floor_oak": ((176, 128, 82), 0.12, 0.6, 0.0), "floor_tile": ((222, 220, 214), 0.1, 0.7, 0.0),
    "wood": ((150, 105, 70), 0.05, 0.4, 0.0), "fabric": ((120, 135, 150), 0.0, 0.0, 0.0),
    "fabric_dark": ((70, 72, 80), 0.0, 0.0, 0.0), "mattress": ((240, 238, 232), 0.0, 0.0, 0.0),
    "white": ((245, 245, 245), 0.05, 0.3, 0.0), "dark": ((40, 40, 42), 0.05, 0.3, 0.0),
    "lamp": ((255, 236, 200), 0.0, 0.0, 0.0), "screen": ((15, 15, 18), 0.3, 0.9, 0.0),
    "ceramic": ((250, 250, 250), 0.25, 0.9, 0.0), "steel": ((190, 192, 195), 0.5, 0.8, 0.0),
    "glass_black": ((10, 10, 12), 0.35, 0.95, 0.0), "mirror": ((230, 235, 240), 0.95, 1.0, 0.0),
    "water": ((70, 160, 210), 0.2, 1.0, 0.5), "cabinet": ((236, 234, 228), 0.05, 0.4, 0.0),
    "worktop": ((60, 58, 56), 0.15, 0.7, 0.0), "tile": ((230, 230, 225), 0.2, 0.8, 0.0),
    "rug": ((200, 190, 170), 0.0, 0.0, 0.0), "plant": ((70, 120, 60), 0.0, 0.0, 0.0),
    "grass": ((105, 150, 70), 0.0, 0.0, 0.0), "paving": ((200, 196, 186), 0.02, 0.1, 0.0),
    "asphalt": ((90, 90, 92), 0.0, 0.1, 0.0), "deck": ((165, 120, 80), 0.03, 0.3, 0.0),
    "pool_tile": ((120, 200, 220), 0.1, 0.8, 0.0), "trunk": ((95, 70, 50), 0.0, 0.0, 0.0),
    "canopy": ((80, 125, 60), 0.0, 0.0, 0.0), "column": ((200, 200, 196), 0.0, 0.1, 0.0),
}
WET = {"bathroom", "ensuite", "wc", "utility", "kitchen"}


_IN = dict(globals())        # inputs, read before any output variable is assigned


def _input(name, default=None):
    v = _IN.get(name, None)
    return default if v is None else v


def _locate():
    try:
        path = ghenv.Component.OnPingDocument().FilePath  # noqa: F821
        if path:
            here = os.path.dirname(path)
            for c in (here, os.path.dirname(here)):
                if os.path.isdir(os.path.join(c, "housegen")):
                    return c
            return here
    except Exception:
        pass
    return None


comp = ghenv.Component  # noqa: F821
doc = Rhino.RhinoDoc.ActiveDoc
views, cams, report = [], [], []
H = _input("house")
S_ = _input("site")
root = _locate()
if root and root not in sys.path:
    sys.path.insert(0, root)


def layer(name, colour=(120, 120, 120)):
    full = LAYER + "::" + name
    i = doc.Layers.FindByFullPath(full, -1)
    if i >= 0:
        return i
    p = doc.Layers.FindByFullPath(LAYER, -1)
    if p < 0:
        lay = Rhino.DocObjects.Layer()
        lay.Name = LAYER
        p = doc.Layers.Add(lay)
    lay = Rhino.DocObjects.Layer()
    lay.Name = name
    lay.ParentLayerId = doc.Layers[p].Id
    lay.Color = sd.Color.FromArgb(*colour)
    return doc.Layers.Add(lay)


def material(name):
    """Index of material 'HG <name>' in the document, created when missing."""
    full = "HG " + name
    i = doc.Materials.Find(full, True)
    if i >= 0:
        return i
    rgb, refl, gloss, transp = MATS.get(name, ((200, 200, 200), 0, 0, 0))
    m = Rhino.DocObjects.Material()
    m.Name = full
    m.DiffuseColor = sd.Color.FromArgb(*rgb)
    m.Reflectivity = refl
    m.ReflectionGlossiness = gloss
    m.ReflectionColor = sd.Color.FromArgb(255, 255, 255)
    m.Shine = gloss * Rhino.DocObjects.Material.MaxShine
    m.Transparency = transp
    if name == "lamp":                       # glows in Raytraced
        m.EmissionColor = sd.Color.FromArgb(255, 226, 180)
    if transp > 0:
        m.IndexOfRefraction = 1.33 if name == "water" else 1.52
        m.TransparentColor = sd.Color.FromArgb(*rgb)
    return doc.Materials.Add(m)


def add(geo, lay, mat, name=None):
    if geo is None:
        return
    a = Rhino.DocObjects.ObjectAttributes()
    a.LayerIndex = lay
    if name:
        a.Name = name
    a.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
    a.MaterialIndex = material(mat)
    a.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromMaterial
    if isinstance(geo, rg.Brep):
        doc.Objects.AddBrep(geo, a)
    elif isinstance(geo, rg.Mesh):
        doc.Objects.AddMesh(geo, a)


def clear_layer():
    p = doc.Layers.FindByFullPath(LAYER, -1)
    if p < 0:
        return 0
    n = 0
    for lay in [doc.Layers[p]] + list(doc.Layers[p].GetChildren() or []):
        for o in doc.Objects.FindByLayer(lay) or []:
            doc.Objects.Delete(o, True)
            n += 1
    for lt in list(doc.Lights):
        if lt.Name and lt.Name.startswith("HG light"):
            doc.Lights.Delete(lt.Index, True)
    return n


def do_bake(U):
    removed = clear_layer()
    L = {k: layer(k, c) for k, c in (("Walls", (230, 230, 225)), ("Glazing", (120, 170, 230)),
                                     ("Roof", (170, 80, 50)), ("Floors", (190, 150, 105)),
                                     ("Furniture", (150, 105, 70)), ("Structure", (225, 120, 0)),
                                     ("Site", (105, 150, 70)), ("Trees", (80, 125, 60)))}
    for p, z0, z1, kind in H.walls:
        add(U.prism(p, z0, z1), L["Walls"], "wall" if kind == "ext" else "int_wall")
    for p, z0, z1, kind in H.glazing:
        add(U.prism(p, z0, z1), L["Glazing"], "glass")
    if H.floor:
        add(U.prism(*H.floor[:3]), L["Floors"], "slab")
    if H.roof:
        add(U.prism(*H.roof[:3]), L["Roof"], "ceiling")
    rmat = {"flat": "roof_flat", "mono": "roof_zinc"}.get(H.roof_style, "roof_tile")
    for f in H.roof_parts:
        add(U.solid(f), L["Roof"], rmat)
    for f in H.gables:
        add(U.solid(f), L["Walls"], "wall")
    for r in H.rooms:
        if r.kind in ("corridor", "entrance", "flex") or r.kind not in WET:
            m = "floor_oak"
        else:
            m = "floor_tile"
        add(U.prism(r.net, 0.0, 0.012), L["Floors"], m, r.name)
    for p, z0, z1, m, room in H.furniture:
        add(U.prism(p, max(z0, 0.012), z1), L["Furniture"], m, room)
    n_light = 0
    if bool(_input("lights", False)):
        for r in H.rooms:
            if r.kind in ("corridor",):
                continue
            c = r.label
            lt = rg.Light()
            lt.LightStyle = rg.LightStyle.WorldPoint
            lt.Location = U.P(c[0], c[1], H.height - 0.25)
            lt.Diffuse = sd.Color.FromArgb(255, 236, 205)
            lt.Intensity = 0.6
            lt.Name = "HG light " + r.name
            lt.IsEnabled = True
            doc.Lights.Add(lt)
            n_light += 1
    if S_ is not None and S_.ok:
        holes = [h for h in [S_.footprint, S_.driveway, S_.patio, S_.pool] + S_.parking
                 if h]
        add(U.srf(S_.boundary, 0.0, holes), L["Site"], "grass")
        if S_.driveway:
            add(U.prism(S_.driveway, -0.12, 0.01), L["Site"], "asphalt")
        for b in S_.parking:
            add(U.prism(b, -0.12, 0.01), L["Site"], "paving")
        for p in (H.paths or S_.path):
            add(U.prism(p, -0.12, 0.01), L["Site"], "paving")
        if S_.patio:
            add(U.prism(S_.patio, -0.12, 0.04), L["Site"], "deck")
        if S_.pool:
            add(U.prism(S_.pool, -1.5, -0.12), L["Site"], "pool_tile")
            add(U.prism(S_.pool, -1.4, -0.1), L["Site"], "water")
        for c, r_, h_ in S_.trees:
            trunk, canopy = U.tree(c, r_, h_)
            add(trunk, L["Trees"], "trunk")
            add(canopy, L["Trees"], "canopy")
    return removed, n_light


def set_sun():
    sun = doc.Lights.Sun
    lat, lon, tz = (41.39, 2.17, 1.0)
    if S_ is not None and getattr(S_, "location", None):
        lat, lon, tz = S_.location
    m, d, h = int(_input("month", 6)), int(_input("day", 21)), float(_input("hour", 17.0))
    sun.Enabled = True
    sun.ManualControlOn = False
    sun.Latitude, sun.Longitude, sun.TimeZone = lat, lon, tz
    sun.DaylightSavingOn = False
    hh = int(h)
    mm = int(round((h - hh) * 60)) % 60
    sun.SetDateTime(System.DateTime(2026, m, d, hh, mm, 0), System.DateTimeKind.Local)
    try:
        sun.SkylightOn = True
    except Exception:
        pass
    return "Sun: %d/%d %02d:%02d at %.2f, %.2f (UTC%+g)" % (d, m, hh, mm, lat, lon, tz)


def camera_list(U):
    """(name, eye, target, lens) in model units."""
    out = []
    xs = [p[0] for p in H.outline]
    ys = [p[1] for p in H.outline]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    g = H.garden_pt or (S_.garden_pt if S_ is not None else None) or (cx, cy - 10)
    e = H.entry_pt or (S_.door if S_ is not None else None) or (cx, cy + 10)

    def around(pt, dist, turn, z, tz=1.5, lens=28):
        a = math.atan2(pt[1] - cy, pt[0] - cx) + math.radians(turn)
        return (U.P(cx + math.cos(a) * dist, cy + math.sin(a) * dist, z), U.P(cx, cy, tz), lens)
    for nm, args in (("Exterior 1 - garden", (g, diag * 0.85, 30, 1.7, 2.6)),
                     ("Exterior 2 - street", (e, diag * 0.85, -30, 1.7, 2.6)),
                     ("Exterior 3 - aerial", (g, diag * 1.4, 60, diag * 0.9, 0.0, 35))):
        eye, tgt, lens = around(*args)
        out.append((nm, eye, tgt, lens))
    lens_in = float(_input("lens", 20.0))
    for k, (room, a, b) in enumerate(H.cameras):
        out.append(("Interior %02d - %s" % (k + 1, room), U.P(*a), U.P(*b), lens_in))
    return out


def make_views(cl):
    view = None
    for v in doc.Views.GetViewList(True, False):
        if v.ActiveViewport.IsPerspectiveProjection:
            view = v
            break
    if view is None:
        view = doc.Views.ActiveView
    vp = view.ActiveViewport
    vp.PushViewProjection()
    for k in range(doc.NamedViews.Count - 1, -1, -1):     # views of an earlier layout
        if doc.NamedViews[k].Name.startswith(("Exterior ", "Interior ")):
            doc.NamedViews.Delete(k)
    for nm, eye, tgt, lens in cl:
        i = doc.NamedViews.FindByName(nm)
        if i >= 0:
            doc.NamedViews.Delete(i)
        vp.ChangeToPerspectiveProjection(True, lens)
        vp.SetCameraLocations(tgt, eye)
        vp.Camera35mmLensLength = lens
        vp.CameraUp = rg.Vector3d.ZAxis
        doc.NamedViews.Add(nm, vp.Id)
    vp.PopViewProjection()
    view.Redraw()
    return view


def capture_views(view, cl, out_dir):
    mode_name = str(_input("mode", "Rendered"))
    mode = Rhino.Display.DisplayModeDescription.FindByName(mode_name) or \
        Rhino.Display.DisplayModeDescription.FindByName("Rendered")
    w, h = 1920, 1080
    try:
        w, h = [int(float(x)) for x in str(_input("size", "1920 x 1080")).lower().split("x")]
    except Exception:
        pass
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    ghdoc = comp.OnPingDocument()
    old_prev = ghdoc.PreviewMode
    ghdoc.PreviewMode = gh.Kernel.GH_PreviewMode.Disabled
    vp = view.ActiveViewport
    vp.PushViewProjection()
    old_mode = vp.DisplayMode
    saved = []
    try:
        vp.DisplayMode = mode
        for nm, eye, tgt, lens in cl:
            vp.ChangeToPerspectiveProjection(True, lens)
            vp.SetCameraLocations(tgt, eye)
            vp.Camera35mmLensLength = lens
            vp.CameraUp = rg.Vector3d.ZAxis
            vc = Rhino.Display.ViewCapture()
            vc.Width, vc.Height = w, h
            vc.ScaleScreenItems = False
            vc.DrawAxes = vc.DrawGrid = vc.DrawGridAxes = False
            if "ray" in mode.EnglishName.lower():
                vc.RealtimeRenderPasses = int(_input("passes", 150))
            bmp = vc.CaptureToBitmap(view)
            if bmp is None:
                continue
            fn = os.path.join(out_dir, "".join(ch if ch.isalnum() or ch in " -_" else "_"
                                               for ch in nm) + ".png")
            bmp.Save(fn, System.Drawing.Imaging.ImageFormat.Png)
            saved.append(fn)
    finally:
        vp.DisplayMode = old_mode
        vp.PopViewProjection()
        ghdoc.PreviewMode = old_prev
        view.Redraw()
    return saved, mode.EnglishName


if H is None or not hasattr(H, "rooms"):
    comp.AddRuntimeMessage(gh.Kernel.GH_RuntimeMessageLevel.Warning,
                           "Connect HouseGen 'model' to 'house'.")
    report = ["Connect HouseGen 'model' to 'house'."]
elif not H.ok or not H.rooms:
    report = ["The house has errors; fix them before rendering."]
else:
    from housegen.rhino_io import Units
    U = Units(0.0)
    cl = camera_list(U)
    views = [c[0] for c in cl]
    cams = [rg.Line(e, t) for _, e, t, _ in cl]
    report.append("%d views: 3 exterior + %d rooms" % (len(cl), len(cl) - 3))
    if _input("bake", False):
        removed, nl = do_bake(U)
        report.append(set_sun())
        view = make_views(cl)
        report.append("Baked to layer '%s' (%d old objects replaced), %d room lights, "
                      "named views saved." % (LAYER, removed, nl))
        doc.Views.Redraw()
    if _input("capture", False):
        view = make_views(cl)
        base = str(_input("folder", "") or "") or root or os.path.expanduser("~")
        saved, mname = capture_views(view, cl, os.path.join(base, "renders"))
        report.append("Saved %d %s images to %s" % (len(saved), mname,
                                                     os.path.join(base, "renders")))
    report.append("")
    report.append("To render: bake, then open a named view (Named Views panel) and use the "
                  "Raytraced display mode or the Render command. Bake hides nothing: turn "
                  "the Grasshopper preview off (Display > Preview > No Preview) for clean "
                  "images.")
comp.Message = "%d views" % len(views)
