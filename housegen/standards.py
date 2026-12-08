"""Default space standards used when the designer gives no size.

All areas are NET internal areas in m2 and all widths are NET internal widths in m
(measured between the finished faces of the walls), which is how the UK standards
measure them.

Sources (abbreviations used in the comments and in the Report output)
    NDSS  DCLG (2015) Technical housing standards - nationally described space standard.
          Bedroom areas and widths, built-in storage, gross internal area (GIA) per
          dwelling type, 2.3 m minimum floor-to-ceiling height.
    LHDG  Mayor of London (2010) London Housing Design Guide (interim edition).
          Combined living/kitchen/dining areas and the minimum living-room width.
    MH    Littlefield (ed.) Metric Handbook: Planning and Design Data (RIBA / Routledge).
          Kitchen, bathroom, WC and hall clearances. These are tool defaults derived from
          its typical layouts, not statutory minimums.
    ADM   Approved Document M, volume 1, M4(1)/M4(2). Corridor and hall widths.

Everything here is a default: the designer can override any target area or give a
W x L for any room type (see program.parse_sizes).
"""

# ----------------------------------------------------------------------- heights
CEILING_MIN = 2.30          # NDSS 10(i): at least 2.3 m for 75% of the GIA
DOOR_HEAD = 2.10            # top of door and window openings
WINDOW_SILL = 0.90          # habitable-room window sill
WET_WINDOW_SILL = 1.40      # bathroom / WC window sill

# ----------------------------------------------------------------------- circulation
CORRIDOR_CLEAR = 1.05       # ADM M4(2) 2.20: 900 mm min, 1050 mm where a door is approached side-on
CORRIDOR_MIN = 0.90         # ADM M4(1) absolute minimum

# ----------------------------------------------------------------------- walls
EXT_WALL = 0.30             # external wall (masonry cavity wall, typical)
INT_WALL = 0.10             # internal stud partition

# ----------------------------------------------------------------------- doors
DOOR_W = 0.90               # internal door leaf (ADM M4(2): 775 mm clear opening)
DOOR_W_SMALL = 0.80         # WC, en-suite, store
FRONT_DOOR_W = 1.00         # entrance door
GARDEN_DOOR_W = 1.80        # glazed sliding door to the garden / patio
OPENING_W = 1.40            # wide opening between day rooms (no leaf)

# ----------------------------------------------------------------------- rooms
# kind: (label, min_area, min_width, default target area, source)
ROOM_TYPES = {
    "bedroom_master": ("Bedroom (double)", 11.5, 2.75, 13.0, "NDSS 10(c,d)"),
    "bedroom_double": ("Bedroom (double)", 11.5, 2.55, 12.0, "NDSS 10(c,d)"),
    "bedroom_single": ("Bedroom (single)", 7.5, 2.15, 8.5, "NDSS 10(b,e)"),
    "living":         ("Living room", 13.0, 3.20, 16.0, "LHDG 4.4.2 width / MH area"),
    "kitchen":        ("Kitchen", 7.0, 2.40, 9.0, "MH (2 x 600 worktop + 1200 clear)"),
    "dining":         ("Dining room", 7.5, 2.60, 9.0, "MH (table for 4-6)"),
    "lkd":            ("Kitchen / living / dining", 27.0, 3.20, 31.0, "LHDG 4.4.1"),
    "bathroom":       ("Bathroom", 3.6, 1.70, 4.5, "MH (1700 bath + basin + WC)"),
    "ensuite":        ("En-suite", 2.5, 1.20, 3.2, "MH (shower room)"),
    "wc":             ("WC", 1.4, 0.90, 1.8, "MH / ADM M4(2) entrance-level WC"),
    "utility":        ("Utility", 2.5, 1.50, 3.5, "MH"),
    "storage":        ("Storage", 1.5, 0.75, 2.0, "NDSS 10(h) (area by bedrooms)"),
    "entrance":       ("Entrance hall", 2.5, 1.20, 4.0, "ADM M4(2) 2.20 / MH"),
    "corridor":       ("Corridor", 0.0, CORRIDOR_MIN, 0.0, "ADM M4(1)/M4(2)"),
    "flex":           ("Flex space", 0.0, 0.0, 0.0, "left-over area"),
}

# Living room width by occupancy (LHDG 4.4.2): 2.8 m for 1-3 people, 3.2 m for 4+.
def living_min_width(persons):
    return 2.8 if persons <= 3 else 3.2


# Combined living / kitchen / dining minimum by occupancy (LHDG 4.4.1).
LKD_MIN = {1: 22.0, 2: 23.0, 3: 25.0, 4: 27.0, 5: 29.0, 6: 31.0}


def lkd_min_area(persons):
    if persons in LKD_MIN:
        return LKD_MIN[persons]
    return 31.0 + 2.0 * (persons - 6) if persons > 6 else 22.0


# NDSS table 1, single-storey dwellings: (bedrooms, persons) -> minimum GIA in m2.
NDSS_GIA_1STOREY = {
    (1, 1): 39.0, (1, 2): 50.0,
    (2, 3): 61.0, (2, 4): 70.0,
    (3, 4): 74.0, (3, 5): 86.0, (3, 6): 95.0,
    (4, 5): 90.0, (4, 6): 99.0, (4, 7): 108.0, (4, 8): 117.0,
    (5, 6): 103.0, (5, 7): 112.0, (5, 8): 121.0,
    (6, 7): 116.0, (6, 8): 125.0,
}

# NDSS table 1: built-in storage by number of bedrooms (m2).
NDSS_STORAGE = {1: 1.5, 2: 2.0, 3: 2.5, 4: 3.0, 5: 3.5, 6: 4.0}


def ndss_gia(bedrooms, persons):
    """Minimum GIA from NDSS, or None when the dwelling type is outside the table."""
    return NDSS_GIA_1STOREY.get((bedrooms, persons))


def ndss_storage(bedrooms):
    if bedrooms <= 0:
        return 1.5
    return NDSS_STORAGE.get(bedrooms, 4.0 + 0.5 * (bedrooms - 6))


# Room kinds a person sleeps or lives in: they need a window.
HABITABLE = {"bedroom_master", "bedroom_double", "bedroom_single",
             "living", "kitchen", "dining", "lkd"}
WET = {"bathroom", "ensuite", "wc", "utility"}
CIRCULATION = {"corridor", "entrance"}
DAY = {"living", "kitchen", "dining", "lkd", "utility", "wc"}
NIGHT = {"bedroom_master", "bedroom_double", "bedroom_single",
         "bathroom", "ensuite", "storage", "entrance", "flex"}
# Rooms that must open onto circulation; two or more of them in one wing need a corridor.
NEEDS_CORRIDOR = {"bedroom_master", "bedroom_double", "bedroom_single", "bathroom", "storage"}

# Plan colours (RGB) for the Custom Preview.
COLOURS = {
    "bedroom_master": (164, 196, 232), "bedroom_double": (178, 206, 236),
    "bedroom_single": (200, 220, 242),
    "living": (246, 200, 140), "kitchen": (240, 170, 130), "dining": (248, 214, 164),
    "lkd": (244, 190, 140),
    "bathroom": (150, 214, 208), "ensuite": (170, 224, 216), "wc": (190, 232, 226),
    "utility": (200, 200, 170), "storage": (210, 210, 210),
    "entrance": (236, 236, 200), "corridor": (240, 240, 226), "flex": (226, 210, 236),
}
