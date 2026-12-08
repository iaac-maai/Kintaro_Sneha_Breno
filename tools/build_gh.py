"""Build HouseGen.gh: Site component -> HouseGen component -> Ladybug sun analysis.

Run inside Rhino 8 (RunPythonScript, the script editor or the Rhino MCP bridge):
    REPO = r"<repo>"; exec(open(REPO + "/tools/build_gh.py").read())
It writes <repo>/HouseGen.gh. Works in IronPython 2.7 and Python 3.
Ladybug Tools must be installed for the sun-analysis group; without it that group is skipped.
"""
import os
import clr

clr.AddReference("Grasshopper")
import System  # noqa: E402
import System.Drawing as sd  # noqa: E402
import Rhino  # noqa: E402
import Rhino.Geometry as rg  # noqa: E402
import Grasshopper  # noqa: E402
from Grasshopper.Kernel import GH_ParameterSide, GH_ParamAccess, GH_DocumentIO  # noqa: E402
from Grasshopper.Kernel.Special import GH_NumberSlider, GH_BooleanToggle, GH_Panel  # noqa: E402
from Grasshopper.Kernel.Special import GH_Group, GH_ValueList, GH_ValueListItem  # noqa: E402
from Grasshopper.Kernel.Special import GH_ButtonObject  # noqa: E402
from Grasshopper.GUI.Base import GH_SliderAccuracy  # noqa: E402
from Grasshopper.Kernel.Types import GH_Curve, GH_Point  # noqa: E402

try:
    REPO = REPO  # noqa: F821  (may be set by the caller)
except NameError:
    REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "HouseGen.gh")
PY3 = System.Guid("719467e6-7cf5-4848-99b0-c5dd57e5442c")
UO_DIR = os.path.join(str(Grasshopper.Folders.DefaultUserObjectFolder), "ladybug_grasshopper",
                      "user_objects")

server = Grasshopper.Instances.ComponentServer
doc = Grasshopper.Kernel.GH_Document()
rdoc = Rhino.RhinoDoc.ActiveDoc
k = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Meters, rdoc.ModelUnitSystem) if rdoc else 1.0


def emit_by_name(name):
    for p in server.ObjectProxies:
        if p.Desc.Name == name and not p.Obsolete:
            return server.EmitObject(p.Guid)
    raise RuntimeError("component not found: " + name)


def place(obj, x, y):
    obj.CreateAttributes()
    obj.Attributes.Pivot = sd.PointF(float(x), float(y))
    doc.AddObject(obj, False)
    return obj


def find_param(params, name):
    for p in params:
        if p.NickName == name or p.Name == name:
            return p
    for p in params:
        if p.NickName.strip("_") == name.strip("_"):
            return p
    raise RuntimeError("no parameter %s in %s" % (name, [q.NickName for q in params]))


def script_component(path, nick, inputs, outputs, x, y):
    comp = server.EmitObject(PY3)
    comp.CreateAttributes()
    comp.SetSource(open(path).read())
    comp.NickName = nick
    for coll in (comp.Params.Input, comp.Params.Output):
        for prm in list(coll):
            comp.Params.UnregisterParameter(prm)

    def make(side, i, name, desc):
        prm = comp.CreateParameter(side, i)
        prm.NickName = name
        prm.Name = name
        prm.Description = desc
        try:
            prm.VariableName = name
        except Exception:
            pass
        if side == GH_ParameterSide.Input:
            comp.Params.RegisterInputParam(prm, i)
        else:
            comp.Params.RegisterOutputParam(prm, i)
        return prm

    for i, (name, typ, access, desc) in enumerate(inputs):
        prm = make(GH_ParameterSide.Input, i, name, desc)
        prm.Optional = True
        prm.Access = GH_ParamAccess.list if access == "list" else GH_ParamAccess.item
        if typ is None:
            continue
        try:
            prm.TypeHints.Select(typ if isinstance(typ, System.Type) else clr.GetClrType(typ))
        except Exception as e:
            print("type hint failed for", name, e)
    for i, (name, desc) in enumerate(outputs):
        make(GH_ParameterSide.Output, i, name, desc)
    comp.VariableParameterMaintenance()
    comp.Params.OnParametersChanged()
    place(comp, x, y)
    comp.Attributes.ExpireLayout()
    comp.Attributes.PerformLayout()
    comp.Hidden = True          # its red preview would cover the coloured geometry
    return comp, {p.NickName: p for p in comp.Params.Input}, \
        {p.NickName: p for p in comp.Params.Output}


def slider(target, lo, hi, val, x, y, decimals=0, name=None):
    s = GH_NumberSlider()
    s.CreateAttributes()
    s.Slider.Minimum = System.Decimal(lo)
    s.Slider.Maximum = System.Decimal(hi)
    s.Slider.DecimalPlaces = decimals
    s.Slider.Type = GH_SliderAccuracy.Integer if decimals == 0 else GH_SliderAccuracy.Float
    s.SetSliderValue(System.Decimal(val))
    s.NickName = name or target.NickName
    place(s, x, y)
    target.AddSource(s)
    return s


def toggle(target, val, x, y, name=None):
    t = GH_BooleanToggle()
    t.CreateAttributes()
    t.Value = val
    t.NickName = name or target.NickName
    place(t, x, y)
    target.AddSource(t)
    return t


def panel(text, x, y, w, h, colour=None, name=""):
    p = GH_Panel()
    p.CreateAttributes()
    p.UserText = text
    p.NickName = name
    if colour is not None:
        p.Properties.Colour = colour
    doc.AddObject(p, False)
    p.Attributes.Pivot = sd.PointF(float(x), float(y))
    p.Attributes.Bounds = sd.RectangleF(float(x), float(y), float(w), float(h))
    return p


def value_list(target, items, selected, x, y, name=None):
    v = GH_ValueList()
    v.CreateAttributes()
    v.ListItems.Clear()
    for it in items:
        v.ListItems.Add(GH_ValueListItem(it, '"%s"' % it))
    v.SelectItem(items.index(selected))
    v.NickName = name or target.NickName
    place(v, x, y)
    target.AddSource(v)
    return v


def button(target, x, y, name=None):
    b = GH_ButtonObject()
    b.CreateAttributes()
    b.NickName = name or target.NickName
    place(b, x, y)
    target.AddSource(b)
    return b


def preview(source, colour, x, y):
    pv = place(emit_by_name("Custom Preview"), x, y)
    pv.Params.Input[0].AddSource(source)
    sw = emit_by_name("Colour Swatch")
    try:
        sw.SwatchColour = colour
    except Exception:
        pass
    place(sw, x - 110, y + 20)
    pv.Params.Input[1].AddSource(sw)
    return pv


def group(objs, name, colour):
    g = GH_Group()
    g.CreateAttributes()
    g.NickName = name
    g.Colour = colour
    for o in objs:
        g.AddObject(o.InstanceGuid)
    doc.AddObject(g, False)
    return g


def C(a, r, g_, b):
    return sd.Color.FromArgb(a, r, g_, b)


def geo_param(kind, nick, geom, x, y):
    prm = (Grasshopper.Kernel.Parameters.Param_Curve() if kind == "curve"
           else Grasshopper.Kernel.Parameters.Param_Point())
    prm.CreateAttributes()
    prm.NickName = nick
    prm.PersistentData.Append(GH_Curve(geom) if kind == "curve" else GH_Point(geom))
    place(prm, x, y)
    return prm


before = set()

# ================================================================== 1. SITE
SITE_IN = [
    ("code_folder", System.String, "item", "Folder that contains 'housegen'"),
    ("site", rg.Curve, "item", "Closed curve: plot boundary"),
    ("entry", rg.Point3d, "item", "Street access point on the boundary"),
    ("house", rg.Curve, "item", "Optional: your own house outline (used as drawn)"),
    ("seed", System.Int32, "item", "Variation number"),
    ("house_area", System.Double, "item", "Footprint area m2 incl. walls (default 140)"),
    ("shape", System.String, "item", "auto, rect, L, U or T"),
    ("front", System.Double, "item", "Front setback m (default 5)"),
    ("side", System.Double, "item", "Side setback m (default 2)"),
    ("rear", System.Double, "item", "Rear setback m (default 6)"),
    ("cars", System.Int32, "item", "Parking bays (default 2)"),
    ("add_pool", System.Boolean, "item", "Add a pool"),
    ("pool_size", System.String, "item", "Pool size, e.g. '8 x 4'"),
    ("latitude", System.Double, "item", "Default 41.39 (Barcelona)"),
    ("longitude", System.Double, "item", "Default 2.17"),
    ("time_zone", System.Double, "item", "Default +1"),
    ("north", System.Double, "item", "Degrees CCW from +Y to north"),
]
SITE_OUT = [
    ("footprint", "House footprint -> HouseGen boundary"), ("door", "-> HouseGen entry_pt"),
    ("garden_pt", "-> HouseGen garden_pt"), ("buildable", "Area inside the setbacks"),
    ("driveway", "Driveway"), ("parking", "Parking bays"), ("path", "First-guess path (HouseGen paths is final)"),
    ("patio", "Patio"), ("pool", "Pool (1.5 m deep)"), ("green", "Green space"),
    ("trees", "Trees (trunk + canopy)"), ("ground", "Surfaces for sun-hour analysis"),
    ("report", "Site report"), ("ok", "False on ERROR"), ("model", "Site data -> HouseRender"),
]
site, si, so = script_component(os.path.join(REPO, "grasshopper", "site_component.py"),
                                "HouseSite", SITE_IN, SITE_OUT, 420, 140)
folder = panel("", 20, 20, 300, 40, name="code_folder")  # empty = folder of the .gh file
si["code_folder"].AddSource(folder)
PLOT = [(0, 0), (30, 0), (30, 40), (0, 40), (0, 0)]
plot = geo_param("curve", "Plot", rg.Polyline([rg.Point3d(x * k, y * k, 0) for x, y in PLOT])
                 .ToPolylineCurve(), 220, 90)
si["site"].AddSource(plot)
entry = geo_param("point", "Entry", rg.Point3d(12 * k, 0, 0), 220, 120)
si["entry"].AddSource(entry)
own = Grasshopper.Kernel.Parameters.Param_Curve()
own.CreateAttributes()
own.NickName = "House outline"
place(own, 220, 60)
si["house"].AddSource(own)
own_note = panel("OPTIONAL - your own house shape:\nright-click 'House outline' > Set one Curve "
                 "and pick a closed curve inside the plot. Empty = the site generates one "
                 "(house_area, seed).\nPlot and Entry: right-click > Set one Curve / Point.",
                 -120, -60, 330, 75, C(255, 255, 240, 160))
s_objs = [site, plot, entry, own, own_note,
          slider(si["seed"], 0, 100, 0, 120, 160, name="site seed"),
          slider(si["house_area"], 80, 260, 140, 120, 185),
          slider(si["cars"], 0, 4, 2, 120, 210),
          toggle(si["add_pool"], True, 120, 235)]
site_rep = panel("", 20, 290, 380, 230, C(255, 235, 245, 230), name="site report")
site_rep.AddSource(so["report"])
s_objs.append(site_rep)
s_objs += [preview(so["green"], C(255, 200, 225, 180), 700, 20),
           preview(so["driveway"], C(255, 170, 170, 170), 700, 80),
           preview(so["parking"], C(255, 130, 130, 130), 700, 140),
           preview(so["patio"], C(255, 230, 205, 160), 700, 260),
           preview(so["pool"], C(255, 110, 190, 235), 700, 320),
           preview(so["trees"], C(200, 80, 140, 70), 700, 380)]
group(s_objs, "1  SITE - places the house, parking, patio, pool, trees", C(60, 120, 200, 120))

# ================================================================== 2. HOUSE
HOUSE_IN = [
    ("code_folder", System.String, "item", "Folder that contains 'housegen'"),
    ("boundary", rg.Curve, "item", "Closed curve: outside face of the walls"),
    ("seed", System.Int32, "item", "Variation number"),
    ("bedrooms", System.Int32, "item", "Bedrooms (default 2)"),
    ("doubles", System.Int32, "item", "Double bedrooms (default 1)"),
    ("bathrooms", System.Int32, "item", "Bathrooms (default 1)"),
    ("ensuite", System.Boolean, "item", "En-suite to bedroom 1"),
    ("wc", System.Int32, "item", "Separate WCs (default 0)"),
    ("living", System.Int32, "item", "Living rooms (default 1)"),
    ("kitchen", System.Int32, "item", "Kitchens (default 1)"),
    ("dining", System.Int32, "item", "Dining rooms (default 1)"),
    ("open_plan", System.Boolean, "item", "One kitchen/living/dining room"),
    ("utility", System.Boolean, "item", "Utility room"),
    ("sizes", System.String, "list", "Overrides: 'bedroom = 12', 'Kitchen = 3 x 3.6'"),
    ("height", System.Double, "item", "Ceiling height m (default 2.3, NDSS)"),
    ("corridor", System.Double, "item", "Corridor clear width m (default 1.05)"),
    ("ext_wall", System.Double, "item", "External wall m (default 0.30)"),
    ("int_wall", System.Double, "item", "Internal wall m (default 0.10)"),
    ("corridor_on", System.Boolean, "item", "True: full corridors, False: hall hub"),
    ("entry_pt", rg.Point3d, "item", "Front door goes nearest to this point"),
    ("garden_pt", rg.Point3d, "item", "Living rooms face this point"),
    ("max_span", System.Double, "item", "Max beam span m (default 6)"),
    ("roof_type", System.String, "item", "flat, mono, gable or hip"),
    ("roof_pitch", System.Double, "item", "Roof pitch in degrees"),
    ("overhang", System.Double, "item", "Eaves overhang m"),
    ("roof_flip", System.Boolean, "item", "Turn ridge / slope by 90 degrees"),
    ("add_furniture", System.Boolean, "item", "Furniture and room cameras"),
    ("site", None, "item", "HouseSite model: paths to the real doors"),
]
HOUSE_OUT = [
    ("rooms", "Room outlines"), ("room_srfs", "Room floor surfaces"), ("colours", "Colours"),
    ("names", "Room names"), ("areas", "Net areas m2"), ("label_pts", "Label points"),
    ("labels", "Label text"), ("walls", "Walls"), ("glazing", "Windows"),
    ("doors", "Door symbols"), ("floor", "Floor slab"), ("ceiling", "Ceiling / roof slab"),
    ("roof", "Roof covering"), ("gables", "Gable ends / parapets"),
    ("furniture", "Furniture"), ("paths", "Paths to the front and garden doors"),
    ("model", "House data -> HouseRender"),
    ("columns", "Columns"), ("beams", "Beams"), ("grid", "Structural grid"),
    ("grid_pts", "Grid label points"), ("grid_text", "Grid labels"),
    ("facades", "Outside wall surfaces"), ("report", "Check report"), ("ok", "False on ERROR"),
]
X = 1100
house, hi_, ho = script_component(os.path.join(REPO, "grasshopper", "housegen_component.py"),
                                  "HouseGen", HOUSE_IN, HOUSE_OUT, X + 420, 140)
hi_["code_folder"].AddSource(folder)
hi_["boundary"].AddSource(so["footprint"])
hi_["entry_pt"].AddSource(so["door"])
hi_["garden_pt"].AddSource(so["garden_pt"])
hi_["site"].AddSource(so["model"])
y0 = 140
h_objs = [house,
          slider(hi_["seed"], 0, 100, 0, X + 200, y0),
          slider(hi_["bedrooms"], 0, 6, 3, X + 200, y0 + 25),
          slider(hi_["doubles"], 0, 6, 2, X + 200, y0 + 50),
          slider(hi_["bathrooms"], 0, 3, 1, X + 200, y0 + 75),
          toggle(hi_["ensuite"], True, X + 200, y0 + 100),
          slider(hi_["wc"], 0, 2, 1, X + 200, y0 + 125),
          slider(hi_["living"], 0, 2, 1, X + 200, y0 + 150),
          slider(hi_["kitchen"], 0, 2, 1, X + 200, y0 + 175),
          slider(hi_["dining"], 0, 2, 1, X + 200, y0 + 200),
          toggle(hi_["open_plan"], False, X + 200, y0 + 225),
          toggle(hi_["utility"], True, X + 200, y0 + 250),
          slider(hi_["height"], 2.1, 3.5, 2.4, X + 200, y0 + 380, decimals=2),
          toggle(hi_["corridor_on"], False, X + 200, y0 + 405),
          slider(hi_["max_span"], 3.0, 9.0, 6.0, X + 200, y0 + 430, decimals=1),
          value_list(hi_["roof_type"], ["flat", "mono", "gable", "hip"], "hip", X + 200, y0 + 470),
          slider(hi_["roof_pitch"], 0, 60, 30, X + 200, y0 + 500),
          slider(hi_["overhang"], 0.0, 1.2, 0.4, X + 200, y0 + 525, decimals=2),
          toggle(hi_["roof_flip"], False, X + 200, y0 + 550),
          toggle(hi_["add_furniture"], True, X + 200, y0 + 575)]
sizes = panel("# one per line, net m2 or W x L in m\n# bedroom = 12\n# Bedroom 2 = 3 x 3.5\n"
              "living = 18", X + 40, y0 + 275, 260, 90, name="sizes")
hi_["sizes"].AddSource(sizes)
h_objs.append(sizes)
rep = panel("", X + 760, -320, 520, 440, C(255, 255, 250, 235), name="report")
rep.AddSource(ho["report"])
ok_panel = panel("", X + 760, 130, 120, 24, name="ok")
ok_panel.AddSource(ho["ok"])
h_objs += [rep, ok_panel,
           preview(ho["room_srfs"], C(255, 0, 0, 0), X + 860, 200),
           preview(ho["walls"], C(255, 235, 235, 230), X + 860, 260),
           preview(ho["glazing"], C(120, 120, 190, 240), X + 860, 320),
           preview(ho["floor"], C(255, 150, 150, 150), X + 860, 380),
           preview(ho["ceiling"], C(60, 210, 210, 210), X + 860, 440),
           preview(ho["columns"], C(255, 225, 120, 0), X + 860, 500),
           preview(ho["beams"], C(160, 225, 120, 0), X + 860, 560),
           preview(ho["roof"], C(255, 168, 82, 52), X + 1060, 200),
           preview(ho["gables"], C(255, 235, 235, 230), X + 1060, 260),
           preview(ho["furniture"], C(255, 160, 120, 85), X + 1060, 320),
           preview(ho["paths"], C(255, 215, 210, 200), X + 1060, 440)]
# room colours come from the 'colours' output, not the swatch
h_objs[-11].Params.Input[1].RemoveAllSources()
h_objs[-11].Params.Input[1].AddSource(ho["colours"])
h_objs.append(panel("Roof preview hides the plan. To see rooms and furniture, right-click "
                    "the roof Custom Preview > Preview off, or set roof = flat.",
                    X + 1000, 380, 260, 60, C(255, 255, 240, 160)))
tag = place(emit_by_name("Text Tag 3D"), X + 860, 620)
for prm in tag.Params.Input:
    nm = prm.Name.lower()
    if nm.startswith("location"):
        prm.AddSource(ho["label_pts"])
    elif nm.startswith("text"):
        prm.AddSource(ho["labels"])
    elif nm.startswith("size"):
        prm.PersistentData.Clear()
        prm.PersistentData.Append(Grasshopper.Kernel.Types.GH_Number(0.25 * k))
gtag = place(emit_by_name("Text Tag 3D"), X + 860, 690)
for prm in gtag.Params.Input:
    nm = prm.Name.lower()
    if nm.startswith("location"):
        prm.AddSource(ho["grid_pts"])
    elif nm.startswith("text"):
        prm.AddSource(ho["grid_text"])
    elif nm.startswith("size"):
        prm.PersistentData.Clear()
        prm.PersistentData.Append(Grasshopper.Kernel.Types.GH_Number(0.4 * k))
door_crv = Grasshopper.Kernel.Parameters.Param_Curve()
door_crv.NickName = "Doors + grid"
place(door_crv, X + 860, 760)
door_crv.AddSource(ho["doors"])
door_crv.AddSource(ho["grid"])
h_objs += [tag, gtag, door_crv]
group(h_objs, "2  HOUSE - rooms (UK standards), walls, structure", C(60, 120, 160, 230))

# ================================================================== 3. LADYBUG
def lb(name, x, y):
    path = os.path.join(UO_DIR, name + ".ghuser")
    uo = Grasshopper.Kernel.GH_UserObject(path)
    obj = uo.InstantiateObject()
    place(obj, x, y)
    return obj


if os.path.isdir(UO_DIR):
    LX, LY = 1100, 1000
    loc = lb("LB Construct Location", LX + 200, LY)
    l_objs = [loc]
    for nm, val, dy in (("_name_", "Barcelona", 0), ("_latitude_", "41.39", 30),
                        ("_longitude_", "2.17", 60), ("_time_zone_", "1", 90)):
        p = panel(val, LX, LY + dy, 120, 22, name=nm.strip("_"))
        find_param(loc.Params.Input, nm).AddSource(p)
        l_objs.append(p)
    per = lb("LB Analysis Period", LX + 200, LY + 170)
    l_objs.append(per)
    for nm, val, dy in (("_start_month_", "3", 0), ("_start_day_", "21", 25),
                        ("_end_month_", "3", 50), ("_end_day_", "21", 75)):
        p = panel(val, LX, LY + 150 + dy, 120, 22, name=nm.strip("_"))
        find_param(per.Params.Input, nm).AddSource(p)
        l_objs.append(p)
    l_objs.append(panel("Analysis day: 21 March (equinox).\nChange month/day for 21 Jun or "
                        "21 Dec, or the start/end to cover a season.", LX - 10, LY + 260, 300,
                        50, C(255, 255, 255, 200)))
    sp = lb("LB SunPath", LX + 450, LY + 60)
    find_param(sp.Params.Input, "_location").AddSource(find_param(loc.Params.Output, "location"))
    find_param(sp.Params.Input, "hoys_").AddSource(find_param(per.Params.Output, "hoys"))
    find_param(sp.Params.Input, "_center_pt_").AddSource(so["door"])
    scale = panel(str(0.3), LX + 300, LY + 330, 60, 22, name="sunpath scale")
    find_param(sp.Params.Input, "_scale_").AddSource(scale)
    l_objs += [sp, scale]
    run = GH_BooleanToggle()
    run.CreateAttributes()
    run.Value = True
    run.NickName = "run sun hours"
    place(run, LX + 450, LY + 420)
    l_objs.append(run)
    grid_m = panel(str(1.0 * k), LX + 450, LY + 450, 80, 22, name="grid size (1 m)")
    l_objs.append(grid_m)
    for title, geo, ctx, dy in (("ground", so["ground"],
                                 [ho["walls"], ho["ceiling"], ho["roof"], ho["gables"],
                                  so["trees"]], 0),
                                ("facades", ho["facades"],
                                 [ho["ceiling"], ho["roof"], so["trees"]], 260)):
        dsh = lb("LB Direct Sun Hours", LX + 700, LY + dy)
        dsh.NickName = "Sun hours " + title
        find_param(dsh.Params.Input, "_vectors").AddSource(find_param(sp.Params.Output, "vectors"))
        find_param(dsh.Params.Input, "_geometry").AddSource(geo)
        for c in ctx:
            find_param(dsh.Params.Input, "context_").AddSource(c)
        find_param(dsh.Params.Input, "_grid_size").AddSource(grid_m)
        find_param(dsh.Params.Input, "_run").AddSource(run)
        l_objs.append(dsh)
    group(l_objs, "3  LADYBUG - sun path and direct sun hours (Barcelona)", C(60, 240, 190, 80))
else:
    print("Ladybug Tools not found in", UO_DIR, "- sun-analysis group skipped")

# ================================================================== 4. RENDER
RENDER_IN = [
    ("house", None, "item", "HouseGen model"), ("site", None, "item", "HouseSite model"),
    ("bake", System.Boolean, "item", "Bake with materials, sun and named views"),
    ("capture", System.Boolean, "item", "Save a PNG of every view"),
    ("mode", System.String, "item", "Rendered or Raytraced"),
    ("passes", System.Int32, "item", "Raytraced samples"),
    ("size", System.String, "item", "Image size '1920 x 1080'"),
    ("month", System.Int32, "item", "Sun month"), ("day", System.Int32, "item", "Sun day"),
    ("hour", System.Double, "item", "Sun hour"),
    ("lens", System.Double, "item", "Interior lens mm"),
    ("lights", System.Boolean, "item", "Ceiling light per room"),
    ("folder", System.String, "item", "Output folder (default next to the .gh)"),
]
RENDER_OUT = [("views", "Named views"), ("cams", "Camera lines"), ("report", "Report")]
RX, RY = 2500, 140
rnd, ri, ro = script_component(os.path.join(REPO, "grasshopper", "render_component.py"),
                               "HouseRender", RENDER_IN, RENDER_OUT, RX + 300, RY)
ri["house"].AddSource(ho["model"])
ri["site"].AddSource(so["model"])
r_objs = [rnd, button(ri["bake"], RX + 120, RY + 40, "BAKE"),
          button(ri["capture"], RX + 120, RY + 65, "SAVE IMAGES"),
          value_list(ri["mode"], ["Rendered", "Raytraced"], "Rendered", RX + 80, RY + 90),
          slider(ri["passes"], 20, 1000, 150, RX + 100, RY + 120),
          slider(ri["month"], 1, 12, 6, RX + 100, RY + 170),
          slider(ri["day"], 1, 31, 21, RX + 100, RY + 195),
          slider(ri["hour"], 6.0, 21.0, 17.0, RX + 100, RY + 220, decimals=1),
          slider(ri["lens"], 10.0, 35.0, 16.0, RX + 100, RY + 245, decimals=0),
          toggle(ri["lights"], False, RX + 100, RY + 270)]
size_p = panel("1920 x 1080", RX + 100, RY + 145, 120, 20, name="size")
ri["size"].AddSource(size_p)
rrep = panel("", RX + 560, RY, 380, 160, C(255, 240, 240, 255), name="render report")
rrep.AddSource(ro["report"])
howto = panel("1  Click BAKE: model on layer 'HouseGen Render' with materials, the sun "
              "(Barcelona) and a named view per room + 3 exterior views.\n"
              "2  Turn the Grasshopper preview off (Display > Preview > No Preview).\n"
              "3  Named Views panel: double-click a view, set the viewport to Raytraced, or "
              "use Render.\n4  SAVE IMAGES writes every view to renders/ (Raytraced is slow: "
              "about a minute per view at 150 passes).\nEdit 'HG ...' materials in the "
              "Materials panel; a new bake keeps your edits.",
              RX + 560, RY + 180, 380, 150, C(255, 255, 250, 220))
r_objs += [size_p, rrep, howto]
group(r_objs, "4  RENDER - materials, sun, named views per room, image capture",
      C(60, 230, 160, 230))

# ------------------------------------------------------------------ save
doc.Enabled = True
doc.NewSolution(True)
io = GH_DocumentIO(doc)
io.SaveQuiet(OUT)
print("saved", OUT)
