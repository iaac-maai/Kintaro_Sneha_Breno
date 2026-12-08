"""Frame capture for the demo video. Runs inside Rhino 8 with HouseGen.gh open.

    exec(open(REPO + "/tools/demo_video/rhino_shots.py").read())
    shot_input()            # each shot_* writes PNG frames to <repo>/video/frames/<shot>/

Works in IronPython 2.7 (Rhino MCP bridge) and Python 3. Grasshopper is driven through its
objects (sliders, value lists, toggles, previews); the viewport is captured with ViewCapture
and the canvas with GH_Canvas.GenerateHiResImageTile. Compositing is done by compose.py.
"""
import math
import os
import json

import System
import System.Drawing as sd
import Rhino
import Rhino.Geometry as rg
import Grasshopper

try:
    REPO = REPO  # noqa: F821
except NameError:
    REPO = r"/Users/snehashenoy/Downloads/grasshopper/house_generator"
OUT = os.path.join(REPO, "video", "frames")
W, H = 1920, 1080
CW, CH = 1100, 760                 # canvas inset size
HERO_SEED = 11

doc = Rhino.RhinoDoc.ActiveDoc
canvas = Grasshopper.Instances.ActiveCanvas
gd = canvas.Document
PNG = System.Drawing.Imaging.ImageFormat.Png


# ------------------------------------------------------------------ grasshopper helpers
def obj(nick, kind=None):
    for o in gd.Objects:
        if o.NickName == nick and (kind is None or type(o).__name__ == kind):
            return o
    raise KeyError(nick)


def comp(nick):
    return obj(nick)


def out_param(cnick, pnick):
    for p in comp(cnick).Params.Output:
        if p.NickName == pnick:
            return p
    raise KeyError(pnick)


def solve():
    gd.NewSolution(False)


def set_slider(nick, val, expire=True):
    s = [o for o in gd.Objects if o.NickName == nick and type(o).__name__ == "GH_NumberSlider"][0]
    s.SetSliderValue(System.Decimal(val))
    if expire:
        s.ExpireSolution(False)


def set_list(nick, name):
    v = [o for o in gd.Objects if o.NickName == nick and type(o).__name__ == "GH_ValueList"][0]
    for i, it in enumerate(v.ListItems):
        if it.Name == name:
            v.SelectItem(i)
    v.ExpireSolution(False)


def set_toggle(nick, val):
    t = [o for o in gd.Objects if o.NickName == nick and type(o).__name__ == "GH_BooleanToggle"][0]
    t.Value = val
    t.ExpireSolution(False)


def previews_of(param):
    """Custom Preview components fed by an output parameter."""
    out = []
    for r in param.Recipients:
        top = r.Attributes.GetTopLevel.DocObject
        if top.Name == "Custom Preview" or "Preview" in top.Name:
            out.append(top)
    return out


def show(param, on):
    for pv in previews_of(param):
        pv.Hidden = not on


def all_previews(on):
    for o in gd.Objects:
        if hasattr(o, "Hidden") and o.Name in ("Custom Preview", "Text Tag 3D", "Curve"):
            o.Hidden = not on


def hide_ladybug(on=False):
    for o in gd.Objects:
        if o.NickName.startswith("Sun hours") or o.Name.startswith("LB "):
            try:
                o.Hidden = not on
            except Exception:
                pass


def set_preview_mode(on):
    gd.PreviewMode = Grasshopper.Kernel.GH_PreviewMode.Shaded if on else \
        Grasshopper.Kernel.GH_PreviewMode.Disabled


# ------------------------------------------------------------------ rhino helpers
def layer_visible(full, on):
    i = doc.Layers.FindByFullPath(full, -1)
    if i < 0:
        return
    lay = doc.Layers[i]
    lay.IsVisible = on
    lay.SetPersistentVisibility(on)
    for ch in lay.GetChildren() or []:
        ch.IsVisible = on
        ch.SetPersistentVisibility(on)


def user_curves(on):
    """The plot, house curve and entry point drawn by the user (layer of the plot curve)."""
    for gid in ("2894db43-b4b5-4ecf-bc10-e9156a086ddb", "1edef726-ee85-420f-a671-44b1e43280a9",
                "36470b6a-d25c-4990-a71b-a83c5b372cdf"):
        ro = doc.Objects.FindId(System.Guid(gid))
        if ro is None:
            continue
        if on:
            doc.Objects.Show(ro, True)
        else:
            doc.Objects.Hide(ro, True)


def view():
    for v in doc.Views:
        if v.ActiveViewport.IsPerspectiveProjection:
            return v
    return doc.Views.ActiveView


def mode(name):
    vp = view().ActiveViewport
    vp.DisplayMode = Rhino.Display.DisplayModeDescription.FindByName(name)


def cam(eye, tgt, lens=35.0, parallel=False):
    vp = view().ActiveViewport
    if parallel:
        vp.ChangeToParallelProjection(True)
    else:
        vp.ChangeToPerspectiveProjection(True, lens)
        vp.Camera35mmLensLength = lens
    vp.SetCameraLocations(tgt, eye)
    vp.CameraUp = rg.Vector3d.ZAxis if not parallel else rg.Vector3d.YAxis


def top_view(center, w_m, h_m=None, x_frac=0.36):
    """Parallel plan view of a w_m x h_m metre area; `center` lands at x_frac of the frame.

    ViewCapture of the portrait viewport at 16:9 shows a vertical extent equal to the
    viewport frustum width, so the frustum width is set to the needed 16:9 height."""
    k = 1000.0
    h_m = h_m or 0.0
    need_h = max(h_m, w_m / (2 * x_frac) * H / float(W)) * k
    cx, cy = center.X + (0.5 - x_frac) * need_h * W / float(H), center.Y
    vp = view().ActiveViewport
    vp.ChangeToParallelProjection(True)
    vp.SetCameraLocations(rg.Point3d(cx, cy, 0), rg.Point3d(cx, cy, 100 * k))
    vp.CameraUp = rg.Vector3d.YAxis
    vp.ZoomBoundingBox(rg.BoundingBox(cx - need_h / 2, cy - need_h / 2, -1 * k,
                                      cx + need_h / 2, cy + need_h / 2, 12 * k))


def named(nm):
    vp = view().ActiveViewport
    doc.NamedViews.Restore(doc.NamedViews.FindByName(nm), vp)
    return vp.CameraLocation, vp.CameraTarget, vp.Camera35mmLensLength


def grab(path, passes=0, w=W, h=H):
    vc = Rhino.Display.ViewCapture()
    vc.Width, vc.Height = w, h
    vc.ScaleScreenItems = True
    vc.DrawAxes = vc.DrawGrid = vc.DrawGridAxes = False
    if passes:
        vc.RealtimeRenderPasses = passes
    v = view()
    v.Redraw()
    bmp = vc.CaptureToBitmap(v)
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    bmp.Save(path, PNG)
    return path


def canvas_shot(path, nicks, select=(), pad=60, w=CW, h=CH):
    """Grasshopper canvas region around the named objects; `select` ones drawn selected."""
    objs = [o for o in gd.Objects if o.NickName in nicks]
    xs, ys = [], []
    for o in objs:
        b = o.Attributes.Bounds
        xs += [b.Left, b.Right]
        ys += [b.Top, b.Bottom]
    r = sd.RectangleF(min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad,
                      max(ys) - min(ys) + 2 * pad)
    for o in gd.Objects:
        o.Attributes.Selected = o.NickName in select
    vp = canvas.Viewport.Duplicate()
    vp.Width, vp.Height = w, h
    vp.Zoom = min(w / r.Width, h / r.Height)
    vp.MidPoint = sd.PointF(r.X + r.Width / 2.0, r.Y + r.Height / 2.0)
    bmp = canvas.GenerateHiResImageTile(vp, sd.Color.FromArgb(255, 212, 212, 212))
    for o in gd.Objects:
        o.Attributes.Selected = False
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    bmp.Save(path, PNG)
    return path


def house_box():
    """Centre and size (model units) of the house footprint from the site output."""
    fp = list(out_param("HouseSite", "footprint").VolatileData.AllData(True))[0].Value
    bb = fp.GetBoundingBox(True)
    return bb.Center, bb


def plot_box():
    crv = list(obj("Plot").VolatileData.AllData(True))[0].Value
    return crv.GetBoundingBox(True)


def orbit(folder, n, start_deg, end_deg, dist, height, lens=30.0, end_pose=None, z_t=1500,
          first=0):
    """n frames orbiting the house centre. end_pose=(eye, tgt) blends into a fixed camera."""
    c, bb = house_box()
    tgt = rg.Point3d(c.X, c.Y, z_t)
    paths = []
    for i in range(first, n):
        f = i / float(max(1, n - 1))
        e = 0.5 - 0.5 * math.cos(math.pi * f)          # ease in/out
        a = math.radians(start_deg + (end_deg - start_deg) * e)
        eye = rg.Point3d(c.X + math.cos(a) * dist, c.Y + math.sin(a) * dist, height)
        t = tgt
        ln = lens
        if end_pose is not None and f > 0.6:
            g = (f - 0.6) / 0.4
            g = 0.5 - 0.5 * math.cos(math.pi * g)
            eye = eye + (end_pose[0] - eye) * g
            t = t + (end_pose[1] - t) * g
            if len(end_pose) > 2:
                ln = lens + (end_pose[2] - lens) * g
        cam(eye, t, ln)
        paths.append(grab(os.path.join(folder, "f%04d.png" % i)))
    return paths


def log(name, data):
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    p = os.path.join(OUT, "manifest.json")
    m = {}
    if os.path.isfile(p):
        f = open(p)
        try:
            m = json.load(f)
        except ValueError:
            m = {}
        f.close()
    m[name] = data
    f = open(p, "w")
    f.write(json.dumps(m, indent=1))
    f.close()


def msg(cnick):
    return str(comp(cnick).Message)


# ------------------------------------------------------------------ shots
def base_state():
    set_toggle("run sun hours", False)
    layer_visible("HouseGen Render", False)
    set_preview_mode(True)
    hide_ladybug(False)
    mode("Rendered")


def shot_input():
    base_state()
    o = os.path.join(OUT, "01_input")
    set_preview_mode(False)
    user_curves(True)
    bb = plot_box()
    top_view(bb.Center, (bb.Max.X - bb.Min.X) / 1000.0 * 1.15, (bb.Max.Y - bb.Min.Y) / 1000.0 * 1.12)
    grab(os.path.join(o, "view_curve.png"))
    canvas_shot(os.path.join(o, "gh_site.png"),
                ["HouseSite", "House outline", "Plot", "Entry", "site seed"],
                select=["House outline"])
    canvas_shot(os.path.join(o, "gh_boundary.png"),
                ["HouseSite", "HouseGen"], select=["HouseGen"], pad=40)
    log("01_input", {"msg": msg("HouseGen")})


def plan_layers(rooms=True, walls=True, openings=True, struct=False, site=True, roof=False,
                furniture=False, labels=True):
    g = "HouseGen"
    show(out_param(g, "room_srfs"), rooms)
    show(out_param(g, "walls"), walls)
    show(out_param(g, "glazing"), openings)
    show(out_param(g, "floor"), rooms)
    show(out_param(g, "ceiling"), False)
    show(out_param(g, "columns"), struct)
    show(out_param(g, "beams"), struct)
    show(out_param(g, "roof"), roof)
    show(out_param(g, "gables"), roof)
    show(out_param(g, "furniture"), furniture)
    show(out_param(g, "paths"), site)
    for o in gd.Objects:
        if o.Name == "Text Tag 3D":
            src = [s.NickName for p in o.Params.Input for s in p.Sources]
            o.Hidden = not (("labels" in src and labels) or ("grid_text" in src and struct))
        if o.NickName == "Doors + grid":
            o.Hidden = not struct
    for nm in ("green", "driveway", "parking", "patio", "pool", "trees"):
        show(out_param("HouseSite", nm), site)


def shot_build():
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "02_build")
    set_slider("seed", HERO_SEED)
    solve()
    c, bb = house_box()
    top_view(c, (bb.Max.X - bb.Min.X) / 1000.0 * 1.3, (bb.Max.Y - bb.Min.Y) / 1000.0 * 1.3)
    mode("Rendered")
    steps = [("a_outline", dict(rooms=False, walls=True, openings=False, site=False,
                                labels=False)),
             ("b_rooms", dict(rooms=True, walls=True, openings=False, site=False)),
             ("c_openings", dict(rooms=True, walls=True, openings=True, site=False)),
             ("d_structure", dict(rooms=True, walls=True, openings=True, struct=True,
                                  site=False, labels=False)),
             ("e_site", dict(rooms=True, walls=True, openings=True, site=True))]
    for nm, kw in steps:
        plan_layers(**kw)
        solve()
        grab(os.path.join(o, nm + ".png"))
    canvas_shot(os.path.join(o, "gh_house.png"), ["HouseGen", "seed", "bedrooms", "sizes"],
                select=["HouseGen"], pad=30)
    canvas_shot(os.path.join(o, "gh_report.png"), ["report", "ok"], pad=10)
    log("02_build", {"steps": [s[0] for s in steps], "msg": msg("HouseGen")})


def shot_seeds(seeds=(3, 46, 25, 2, 6, HERO_SEED)):
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "03_seeds")
    plan_layers(rooms=True, walls=True, openings=True, site=False)
    c = None
    info = []
    for s in seeds:
        set_slider("seed", s)
        solve()
        if c is None:
            c, bb = house_box()
            top_view(c, (bb.Max.X - bb.Min.X) / 1000.0 * 1.3, (bb.Max.Y - bb.Min.Y) / 1000.0 * 1.3)
        grab(os.path.join(o, "seed_%02d.png" % s))
        canvas_shot(os.path.join(o, "gh_seed_%02d.png" % s),
                    ["seed", "bedrooms", "doubles", "bathrooms", "ensuite", "wc", "living"],
                    select=["seed"], pad=24, w=1000, h=560)
        info.append((s, msg("HouseGen")))
    log("03_seeds", {"seeds": info})


def shot_footprints(seeds=(0, 4, 9, 13)):
    """Clear the drawn outline for a moment: the site generates footprints itself."""
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "04_footprints")
    own = obj("House outline")
    keep = own.PersistentData.Duplicate()
    own.PersistentData.Clear()
    own.ExpireSolution(False)
    set_slider("seed", 0)
    plan_layers(rooms=True, walls=True, openings=True, site=True)
    bb = plot_box()
    info = []
    try:
        for s in seeds:
            set_slider("site seed", s)
            solve()
            top_view(bb.Center, (bb.Max.X - bb.Min.X) / 1000.0 * 1.15, (bb.Max.Y - bb.Min.Y) / 1000.0 * 1.12)
            grab(os.path.join(o, "site_%02d.png" % s))
            canvas_shot(os.path.join(o, "gh_site_%02d.png" % s),
                        ["HouseSite", "site seed", "House outline", "house_area"],
                        select=["site seed"], pad=30, w=900, h=620)
            info.append((s, msg("HouseSite")))
    finally:
        own.PersistentData.Clear()
        own.PersistentData.AppendRange(keep.AllData(False))
        own.ExpireSolution(False)
        set_slider("site seed", 0)
        set_slider("seed", HERO_SEED)
        solve()
    log("04_footprints", {"seeds": info})


def shot_roofs(n=75):
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "05_roofs")
    set_slider("seed", HERO_SEED)
    plan_layers(rooms=False, walls=True, openings=True, site=True, roof=True, labels=False)
    show(out_param("HouseSite", "trees"), False)
    c, bb = house_box()
    span = max(bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y)
    k = 0
    for i, st in enumerate(["flat", "mono", "gable", "hip"]):
        set_list("roof_type", st)
        set_slider("roof_pitch", {"flat": 0, "mono": 10, "gable": 35, "hip": 30}[st])
        solve()
        a0 = 200 + i * 30
        orbit(os.path.join(o, st), n, a0, a0 + 30, span * 1.9, span * 1.05, lens=32)
        canvas_shot(os.path.join(o, "gh_%s.png" % st), ["roof_type", "roof_pitch", "overhang",
                                                        "roof_flip"],
                    select=["roof_type"], pad=24, w=1000, h=560)
        k += n
    set_list("roof_type", "hip")
    set_slider("roof_pitch", 30)
    solve()
    log("05_roofs", {"n": n})


def shot_sun(n=150, first=0):
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "06_sun")
    set_slider("seed", HERO_SEED)
    set_list("roof_type", "hip")
    plan_layers(rooms=False, walls=True, openings=True, site=False, roof=True, labels=False)
    show(out_param("HouseSite", "trees"), True)
    show(out_param("HouseSite", "pool"), True)
    hide_ladybug(True)
    set_toggle("run sun hours", True)
    solve()
    c, bb = house_box()
    span = max(bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y)
    eye, tgt, lens = named("Exterior 1 - garden")
    a_end = math.degrees(math.atan2(eye.Y - c.Y, eye.X - c.X))
    orbit(os.path.join(o, "orbit"), n, a_end - 140, a_end, span * 2.2, span * 1.4, lens=30,
          end_pose=(eye, tgt, lens), first=first)
    ladybug_canvas(o)
    set_toggle("run sun hours", False)
    hide_ladybug(False)
    log("06_sun", {"n": n})


def ladybug_canvas(o):
    canvas_shot(os.path.join(o, "gh_ladybug.png"),
                ["3  LADYBUG - sun path and direct sun hours (Barcelona)"],
                select=["DirectSunHours", "run sun hours"], pad=20)


def bake():
    btn = obj("BAKE")
    btn.ButtonDown = True
    btn.ExpireSolution(True)
    btn.ButtonDown = False
    btn.ExpireSolution(True)


def shot_renders(passes=150, rooms=("Living room", "Kitchen", "Dining room", "Bedroom 1",
                                    "Bedroom 2", "Bedroom 3", "Bathroom")):
    base_state()
    user_curves(False)
    o = os.path.join(OUT, "07_renders")
    set_slider("seed", HERO_SEED)
    set_list("roof_type", "hip")
    solve()
    bake()
    set_preview_mode(False)
    layer_visible("HouseGen Render", True)
    mode("Raytraced")
    done = []
    names = [doc.NamedViews[i].Name for i in range(doc.NamedViews.Count)]
    wanted = ["Exterior 1 - garden", "Exterior 2 - street", "Exterior 3 - aerial"]
    for r in rooms:
        wanted += [n for n in names if n.startswith("Interior") and n.endswith(" - " + r)]
    for nm in wanted:
        fn = os.path.join(o, nm.replace(" ", "_") + ".png")
        if os.path.isfile(fn):
            done.append(nm)
            continue
        named(nm)
        grab(fn, passes=passes)
        done.append(nm)
    mode("Rendered")
    layer_visible("HouseGen Render", False)
    set_preview_mode(True)
    log("07_renders", {"views": done})
