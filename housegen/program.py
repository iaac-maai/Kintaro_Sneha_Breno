"""The room programme: which rooms the house needs, and how big each should be."""
import re

from . import standards as S


class Room(object):
    """One room of the programme. Sizes are net internal (m2, m)."""

    def __init__(self, name, kind, target, min_area, min_width, source, pref=None):
        self.name = name
        self.kind = kind
        self.target = float(target)
        self.min_area = float(min_area)
        self.min_width = float(min_width)
        self.source = source
        self.pref = pref            # (w, l) the designer asked for, or None
        self.pair = None            # name of the room it belongs to (en-suite -> bedroom)
        self.rect = None            # centre-line rectangle after layout
        self.net = None             # net internal rectangle after layout

    def __repr__(self):
        return "Room(%r, %s, %.1f m2)" % (self.name, self.kind, self.target)

    @property
    def zone(self):
        return "day" if self.kind in S.DAY else "night"

    def copy(self):
        r = Room(self.name, self.kind, self.target, self.min_area, self.min_width,
                 self.source, self.pref)
        r.pair = self.pair
        return r


class Program(object):
    def __init__(self, rooms, bedrooms, persons, notes):
        self.rooms = rooms
        self.bedrooms = bedrooms
        self.persons = persons
        self.notes = notes          # list of (level, message)

    def min_total(self):
        return sum(r.min_area for r in self.rooms)

    def target_total(self):
        return sum(r.target for r in self.rooms)


# ------------------------------------------------------------------ size overrides
_ALIASES = {
    "bedroom": ["bedroom_master", "bedroom_double", "bedroom_single"],
    "bedrooms": ["bedroom_master", "bedroom_double", "bedroom_single"],
    "bed": ["bedroom_master", "bedroom_double", "bedroom_single"],
    "double": ["bedroom_master", "bedroom_double"],
    "double bedroom": ["bedroom_master", "bedroom_double"],
    "master": ["bedroom_master"],
    "master bedroom": ["bedroom_master"],
    "main bedroom": ["bedroom_master"],
    "single": ["bedroom_single"],
    "single bedroom": ["bedroom_single"],
    "living": ["living"], "living room": ["living"], "lounge": ["living"],
    "sitting room": ["living"],
    "kitchen": ["kitchen"],
    "dining": ["dining"], "dining room": ["dining"],
    "lkd": ["lkd"], "open plan": ["lkd"], "kitchen/living/dining": ["lkd"],
    "kitchen / living / dining": ["lkd"],
    "bathroom": ["bathroom"], "bath": ["bathroom"],
    "ensuite": ["ensuite"], "en-suite": ["ensuite"], "en suite": ["ensuite"],
    "wc": ["wc"], "toilet": ["wc"], "cloakroom": ["wc"],
    "utility": ["utility"], "utility room": ["utility"],
    "storage": ["storage"], "store": ["storage"],
    "entrance": ["entrance"], "hall": ["entrance"], "entrance hall": ["entrance"],
}

_SIZE_RE = re.compile(
    r"^\s*(?P<key>[A-Za-z][A-Za-z0-9 /_\-]*?)\s*[:=]\s*"
    r"(?P<a>\d+(?:\.\d+)?)\s*(?:(?:x|X|\*|×)\s*(?P<b>\d+(?:\.\d+)?))?\s*"
    r"(?:m2|m²|sqm|m)?\s*$")


def parse_sizes(lines):
    """Parse lines like "bedroom = 12", "Bedroom 2: 3.2 x 3.6", "kitchen=10 m2".

    Returns ({key: (area, (w, l) or None)}, [problems]). Keys are lower case.
    """
    out, problems = {}, []
    for raw in lines or []:
        if raw is None:
            continue
        text = "\n".join(l.split("#")[0] for l in str(raw).splitlines())   # drop comments
        for line in text.replace(";", "\n").replace(",", "\n").splitlines():
            if not line.strip():
                continue
            m = _SIZE_RE.match(line)
            if not m:
                problems.append("Could not read size '%s'. Use 'bedroom = 12' or "
                                "'Bedroom 2 = 3.2 x 3.6'." % line.strip())
                continue
            key = " ".join(m.group("key").lower().split())
            a = float(m.group("a"))
            if m.group("b"):
                b = float(m.group("b"))
                out[key] = (a * b, (min(a, b), max(a, b)))
            else:
                out[key] = (a, None)
    return out, problems


def _apply(room, value):
    area, dims = value
    if area <= 0:
        return
    room.target = area
    room.pref = dims


def build_program(bedrooms=2, doubles=None, bathrooms=1, ensuite=False, wc=0,
                  living=1, kitchen=1, dining=1, open_plan=False, utility=False,
                  storage=True, sizes=None):
    """Make the room list. Anything not given falls back to the standards defaults."""
    notes = []
    bedrooms = max(0, int(bedrooms or 0))
    if doubles is None:
        doubles = 1 if bedrooms else 0
    doubles = max(0, min(int(doubles), bedrooms))
    singles = bedrooms - doubles
    persons = max(1, 2 * doubles + singles)
    bathrooms = max(0, int(bathrooms if bathrooms is not None else 1))
    if bathrooms == 0:
        notes.append(("WARN", "No bathroom requested. Every dwelling needs at least one."))

    rooms = []

    def add(kind, name, **kw):
        label, amin, wmin, target, source = S.ROOM_TYPES[kind]
        r = Room(name, kind, kw.get("target", target), kw.get("min_area", amin),
                 kw.get("min_width", wmin), source)
        rooms.append(r)
        return r

    # day zone
    lw = S.living_min_width(persons)
    if open_plan:
        amin = S.lkd_min_area(persons)
        add("lkd", "Kitchen / Living / Dining", target=round(amin * 1.15, 1),
            min_area=amin, min_width=lw)
        extra_living = max(0, int(living or 0) - 1)
        for i in range(extra_living):
            add("living", "Living room %d" % (i + 2), min_width=lw)
    else:
        nl, nk, nd = max(0, int(living or 0)), max(0, int(kitchen or 0)), max(0, int(dining or 0))
        for i in range(nl):
            add("living", "Living room" if nl == 1 else "Living room %d" % (i + 1), min_width=lw)
        for i in range(nk):
            add("kitchen", "Kitchen" if nk == 1 else "Kitchen %d" % (i + 1))
        for i in range(nd):
            add("dining", "Dining room" if nd == 1 else "Dining room %d" % (i + 1))
        if nl == 0 and nk == 0:
            notes.append(("WARN", "No living room or kitchen requested."))
    if utility:
        add("utility", "Utility")
    nwc = max(0, int(wc or 0))
    for i in range(nwc):
        add("wc", "WC" if nwc == 1 else "WC %d" % (i + 1))
    add("entrance", "Entrance hall")

    # night zone
    for i in range(bedrooms):
        if i < doubles:
            kind = "bedroom_master" if i == 0 else "bedroom_double"
        else:
            kind = "bedroom_single"
        add(kind, "Bedroom %d" % (i + 1))
    if ensuite and bedrooms:
        e = add("ensuite", "En-suite")
        e.pair = "Bedroom 1"
    for i in range(bathrooms):
        add("bathroom", "Bathroom" if bathrooms == 1 else "Bathroom %d" % (i + 1))
    if storage:
        st = S.ndss_storage(bedrooms)
        add("storage", "Storage", target=st, min_area=st)

    # designer overrides: room names first, then room types
    parsed, problems = parse_sizes(sizes)
    for p in problems:
        notes.append(("WARN", p))
    by_name = {r.name.lower(): r for r in rooms}
    used = set()
    for key, value in parsed.items():
        if key in by_name:
            continue
        kinds = _ALIASES.get(key)
        if kinds is None:
            continue
        for r in rooms:
            if r.kind in kinds:
                _apply(r, value)
        used.add(key)
    for key, value in parsed.items():
        if key in by_name:
            _apply(by_name[key], value)
            used.add(key)
    for key in parsed:
        if key not in used:
            notes.append(("WARN", "Size '%s' does not match any room type or room name; "
                                  "ignored." % key))
    for r in rooms:
        if r.target < r.min_area - 1e-6:
            notes.append(("WARN", "%s: requested %.1f m2 is below the %.1f m2 minimum (%s)."
                          % (r.name, r.target, r.min_area, r.source)))
        if r.pref and r.pref[0] < r.min_width - 1e-6:
            notes.append(("WARN", "%s: requested width %.2f m is below the %.2f m minimum "
                                  "(%s)." % (r.name, r.pref[0], r.min_width, r.source)))
    return Program(rooms, bedrooms, persons, notes)
