"""HouseGen as a headless service: JSON in, JSON out.

This is the boundary between the model and every client (Grasshopper / Hops, the web page,
the dataset batch runner). Nothing here touches Rhino, so it runs in CPython 3 and in
Rhino's IronPython alike.

    from housegen.api import run
    out = run({"boundary": [[0, 0], [14, 0], [14, 9], [0, 9]], "seed": 11, "bedrooms": 3})
    out["status"], out["metrics"]["gia"], [r["name"] for r in out["rooms"]]

Request keys are the keyword arguments of housegen.generate (see GENERATE_KEYS) plus
    detail   "plan" (default: 2D plan data only) or "full" (also 3D walls, roof, furniture)
"""
import time

from .house import generate
from .polygon import area as parea

SCHEMA = "housegen/1"
GENERATE_KEYS = (
    "seed", "bedrooms", "doubles", "bathrooms", "ensuite", "wc", "living", "kitchen",
    "dining", "open_plan", "utility", "storage", "sizes", "height", "corridor", "ext_wall",
    "int_wall", "corridor_on", "entry_pt", "garden_pt", "max_span", "tries", "roof",
    "roof_pitch", "overhang", "roof_flip", "furniture")

# issue text -> failure category (order matters: first match wins)
CATEGORIES = (
    ("No boundary", "bad_input"),
    ("crosses itself", "bad_input"),
    ("Footprint too small", "footprint_too_small"),
    ("Footprint too narrow", "footprint_too_narrow"),
    ("too narrow for the", "outline_too_thin"),
    ("No layout could be made", "no_layout"),
    ("did not fit inside", "room_missing"),
    ("more than one piece", "room_split"),
    ("branches", "wings_not_connected"),
    ("cannot be reached", "room_unreachable"),
    ("no outside wall for a window", "room_without_window"),
    ("wide, below the", "room_too_narrow"),
    ("m2 minimum (", "room_too_small"),
    ("NDSS minimum GIA", "below_ndss_area"),
    ("front door", "front_door"),
    ("garden", "garden_door"),
    ("span", "structure"),
    ("slab", "structure"),
    ("roof", "roof"),
    ("Roof", "roof"),
    ("Corridor width", "parameters"),
    ("Ceiling height", "parameters"),
)


def classify(message):
    for key, cat in CATEGORIES:
        if key in message:
            return cat
    return "other"


def _r(v, n=3):
    return round(float(v), n)


def _pts(pts):
    return [[_r(p[0]), _r(p[1])] + ([_r(p[2])] if len(p) > 2 else []) for p in pts]


def _prisms(items):
    return [dict(poly=_pts(p), z0=_r(z0), z1=_r(z1), kind=k) for p, z0, z1, k in items]


def run(request):
    """Generate one house from a JSON-like dict and return a JSON-serialisable dict."""
    t0 = time.time()
    req = dict(request or {})
    boundary = req.get("boundary") or []
    kwargs = dict((k, req[k]) for k in GENERATE_KEYS if k in req and req[k] is not None)
    for k in ("entry_pt", "garden_pt"):
        if k in kwargs:
            kwargs[k] = tuple(kwargs[k][:2])
    detail = req.get("detail", "plan")
    if detail != "full":
        kwargs.setdefault("furniture", False)
    try:
        h = generate([tuple(p) for p in boundary], **kwargs)
    except Exception as e:          # the model must never take a client down
        return dict(schema=SCHEMA, ok=False, status="CRASH", seed=kwargs.get("seed", 0),
                    issues=[dict(level="ERROR", category="crash",
                                 message="%s: %s" % (type(e).__name__, e))],
                    rooms=[], outline=[], report=[], metrics={},
                    ms=int((time.time() - t0) * 1000))

    rooms = [r for r in h.rooms]
    net_rooms = sum(r.area for r in rooms if r.kind != "corridor")
    circ = sum(r.area for r in rooms if r.kind == "corridor")
    gia = parea(h.inner) if h.inner else 0.0
    out = dict(
        schema=SCHEMA, ok=h.ok, status=h.status, seed=h.seed,
        attempt=h.attempt, hard=_r(h.hard), soft=_r(h.soft), approximated=h.approximated,
        mode=h.mode, roof_style=h.roof_style,
        metrics=dict(
            footprint=_r(parea(h.outline) if h.outline else 0.0, 2), gia=_r(gia, 2),
            rooms_net=_r(net_rooms, 2), circulation=_r(circ, 2),
            efficiency=_r(net_rooms / gia, 3) if gia else 0.0,
            rooms=len([r for r in rooms if r.kind != "corridor"]),
            errors=len([1 for lv, _ in h.issues if lv == "ERROR"]),
            warnings=len([1 for lv, _ in h.issues if lv == "WARN"])),
        outline=_pts(h.outline), inner=_pts(h.inner or []),
        rooms=[dict(name=r.name, kind=r.kind, area=_r(r.area, 2), width=_r(r.width, 2),
                    length=_r(r.length, 2), min_area=_r(r.min_area, 2),
                    min_width=_r(r.min_width, 2), loop=_pts(r.loop), net=_pts(r.net),
                    label=_pts([r.label])[0])
               for r in rooms],
        doors=[dict(line=_pts(s["line"]), arc=_pts(s["arc"])) for s in h.symbols],
        doors_out=dict((k, dict(point=_pts([v[0]])[0], width=_r(v[1]), room=v[2]))
                       for k, v in h.doors_out.items()),
        walls=[dict(poly=_pts(p), kind=k) for p, z0, z1, k in h.walls],
        issues=[dict(level=lv, category=classify(m), message=m) for lv, m in h.issues],
        report=list(h.report))
    if detail == "full":
        out.update(
            height=_r(h.height), walls3d=_prisms(h.walls), glazing=_prisms(h.glazing),
            columns=_prisms(h.columns), beams=_prisms(h.beams),
            roof_parts=[[_pts(f) for f in sol] for sol in h.roof_parts],
            gables=[[_pts(f) for f in sol] for sol in h.gables],
            furniture=[dict(poly=_pts(p), z0=_r(z0), z1=_r(z1), material=m, room=n)
                       for p, z0, z1, m, n in h.furniture],
            cameras=[dict(room=n, eye=_pts([e])[0], target=_pts([t])[0])
                     for n, e, t in h.cameras])
    out["ms"] = int((time.time() - t0) * 1000)
    return out
