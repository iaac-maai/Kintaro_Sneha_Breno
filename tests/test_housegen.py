"""Run with:  python3 -m unittest discover tests   (from the repository root)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from housegen import generate  # noqa: E402
from housegen.geometry import signed_area, offset_inward, decompose  # noqa: E402
from housegen.program import build_program, parse_sizes  # noqa: E402
from housegen.polygon import area as parea  # noqa: E402
from housegen.site import plan_site, inside, overlap  # noqa: E402
from housegen.sun import sun_position  # noqa: E402
import math  # noqa: E402

RECT = [(0, 0), (14, 0), (14, 9), (0, 9)]
L_SHAPE = [(0, 0), (16, 0), (16, 7), (7, 7), (7, 14), (0, 14)]
U_SHAPE = [(0, 0), (18, 0), (18, 13), (12, 13), (12, 6), (6, 6), (6, 13), (0, 13)]
ANGLED = [(0, 0), (17, 0), (19, 7), (12, 13), (0, 10)]
CIRCLE = [(8 * math.cos(a / 40.0 * 2 * math.pi), 8 * math.sin(a / 40.0 * 2 * math.pi))
          for a in range(40)]


def plan_signature(h):
    return [(r.name, tuple((round(x, 3), round(y, 3)) for x, y in r.loop)) for r in h.rooms]


class TestGeometry(unittest.TestCase):
    def test_offset_and_decompose(self):
        inner = offset_inward(L_SHAPE, 0.15)
        self.assertAlmostEqual(abs(signed_area(inner)),
                               (16 - 0.3) * (7 - 0.3) + (7 - 0.3) * 7, places=6)
        for axis in "xy":
            rects = decompose(U_SHAPE, axis)
            self.assertAlmostEqual(sum(r.area for r in rects), abs(signed_area(U_SHAPE)))


class TestProgram(unittest.TestCase):
    def test_defaults_follow_ndss(self):
        p = build_program(bedrooms=3, doubles=2)
        beds = [r for r in p.rooms if r.kind.startswith("bedroom")]
        self.assertEqual(len(beds), 3)
        self.assertEqual(beds[0].min_width, 2.75)     # first double
        self.assertEqual(beds[1].min_width, 2.55)     # other double
        self.assertEqual(beds[2].min_area, 7.5)       # single
        store = [r for r in p.rooms if r.kind == "storage"][0]
        self.assertEqual(store.min_area, 2.5)         # NDSS for 3 bedrooms
        self.assertEqual(p.persons, 5)

    def test_size_overrides(self):
        parsed, bad = parse_sizes(["bedroom = 12", "Kitchen: 3 x 3.6", "nonsense"])
        self.assertEqual(parsed["bedroom"], (12.0, None))
        self.assertAlmostEqual(parsed["kitchen"][0], 10.8)
        self.assertEqual(len(bad), 1)
        p = build_program(bedrooms=2, sizes=["bedroom = 14", "Bedroom 2 = 3 x 3.5"])
        b1 = [r for r in p.rooms if r.name == "Bedroom 1"][0]
        b2 = [r for r in p.rooms if r.name == "Bedroom 2"][0]
        self.assertEqual(b1.target, 14.0)             # type-level override
        self.assertAlmostEqual(b2.target, 10.5)       # name-level wins
        self.assertEqual(b2.pref, (3.0, 3.5))


class TestGenerate(unittest.TestCase):
    def test_rectangle_meets_standards(self):
        h = generate(RECT, seed=0, bedrooms=3, doubles=2, wc=1)
        self.assertTrue(h.ok, "\n".join(h.report))
        self.assertEqual(h.hard, 0)

    def test_same_seed_same_plan_and_seeds_vary(self):
        a = generate(L_SHAPE, seed=5, bedrooms=3)
        b = generate(L_SHAPE, seed=5, bedrooms=3)
        self.assertEqual(plan_signature(a), plan_signature(b))
        sigs = {tuple(plan_signature(generate(L_SHAPE, seed=s, bedrooms=3))) for s in range(6)}
        self.assertGreater(len(sigs), 3)

    def test_rooms_tile_the_footprint(self):
        shapes = (RECT, L_SHAPE, U_SHAPE, ANGLED, CIRCLE)
        for shape in shapes:
            for seed in range(3):
                h = generate(shape, seed=seed, bedrooms=3, ensuite=True, utility=True, wc=1)
                total = sum(parea(r.loop) for r in h.rooms)
                self.assertAlmostEqual(total, parea(h.centre), places=3)

    def test_too_small_is_an_error_with_report(self):
        h = generate([(0, 0), (8, 0), (8, 6), (0, 6)], seed=0, bedrooms=3)
        self.assertFalse(h.ok)
        self.assertEqual(h.status, "ERROR")
        self.assertTrue(any("Footprint too small" in line for line in h.report))
        self.assertTrue(h.rooms, "a best-effort layout is still drawn")

    def test_free_shapes_are_accepted(self):
        h = generate(ANGLED, seed=0, bedrooms=3)
        self.assertTrue(h.ok, "\n".join(h.report))
        self.assertTrue(h.approximated)

    def test_self_crossing_is_an_error(self):
        h = generate([(0, 0), (10, 10), (10, 0), (0, 10)], seed=0)
        self.assertEqual(h.status, "ERROR")
        self.assertTrue(any("crosses itself" in line for line in h.report))

    def test_low_ceiling_warns(self):
        h = generate(RECT, seed=0, bedrooms=2, height=2.2)
        self.assertTrue(any("Ceiling height" in m for lv, m in h.issues if lv == "WARN"))

    def test_hall_and_corridor_modes(self):
        hall = generate(RECT, seed=0, bedrooms=3, ensuite=True, wc=1)
        corr = generate(RECT, seed=0, bedrooms=3, ensuite=True, wc=1, corridor_on=True)
        self.assertEqual((hall.mode, corr.mode), ("hall", "corridor"))
        self.assertTrue(hall.ok and corr.ok)
        self.assertNotEqual(plan_signature(hall), plan_signature(corr))

    def test_3d_and_structure(self):
        h = generate(U_SHAPE, seed=1, bedrooms=3, ensuite=True, wc=1)
        self.assertTrue(h.walls and h.glazing and h.symbols and h.roof)
        self.assertTrue(h.columns and h.beams and h.grid)
        for p, q, span, depth in h.structure["beams"]:
            self.assertLessEqual(span, 6.0 + 1e-6)
            self.assertGreaterEqual(depth, max(0.3, span / 12.0) - 1e-9)


class TestSite(unittest.TestCase):
    PLOT = [(0, 0), (30, 0), (30, 40), (0, 40)]

    def test_site_places_everything(self):
        st = plan_site(self.PLOT, (12, 0), seed=0, house_area=140)
        self.assertTrue(st.ok, "\n".join(st.report))
        self.assertAlmostEqual(parea(st.footprint), 140, places=3)
        self.assertTrue(st.driveway and st.parking and st.patio and st.pool and st.trees)
        self.assertTrue(inside(st.footprint, st.buildable))
        for el in [st.patio, st.pool] + st.parking:
            self.assertFalse(overlap(el, st.footprint))
        h = generate(st.footprint, seed=0, bedrooms=3, entry_pt=st.door,
                     garden_pt=st.garden_pt)
        self.assertTrue(h.ok, "\n".join(h.report))

    def test_site_too_small(self):
        st = plan_site([(0, 0), (12, 0), (12, 15), (0, 15)], (6, 0), house_area=140)
        self.assertFalse(st.ok)
        self.assertTrue(any("too small" in line for line in st.report))

    def test_sun_barcelona(self):
        az, alt = sun_position(41.39, 2.17, 1.0, 6, 21, 12.85)
        self.assertAlmostEqual(alt, 90 - 41.39 + 23.44, delta=1.0)
        self.assertAlmostEqual(az, 180, delta=5)

    def test_custom_house_outline(self):
        blob = [(15 + 6 * math.cos(a / 40.0 * 2 * math.pi) * (1 + 0.25 * math.sin(3 * a / 40.0
                 * 2 * math.pi)), 20 + 7 * math.sin(a / 40.0 * 2 * math.pi)) for a in range(40)]
        st = plan_site(self.PLOT, (12, 0), house=blob, pool=False)
        self.assertTrue(st.ok, "\n".join(st.report))
        self.assertEqual(st.shape, "custom")
        self.assertAlmostEqual(parea(st.footprint), parea(blob), places=3)
        self.assertFalse(st.pool)
        out = plan_site(self.PLOT, (12, 0), house=[(25, 30), (40, 30), (40, 45), (25, 45)])
        self.assertFalse(out.ok)
        # a curve cut into short pieces still gets windows and a front door
        h = generate(st.footprint, seed=0, bedrooms=2, entry_pt=st.door,
                     garden_pt=st.garden_pt)
        self.assertTrue(h.glazing)
        self.assertFalse(any("front door" in m for _, m in h.issues if "No outside" in m))


    def test_paths_reach_the_real_doors(self):
        from housegen.site import connect
        from housegen.polygon import nearest_on_polygon
        for seed in (0, 3):
            st = plan_site(self.PLOT, (12, 0), seed=seed)
            h = generate(st.footprint, seed=seed, bedrooms=3, entry_pt=st.door,
                         garden_pt=st.garden_pt)
            self.assertIn("front", h.doors_out)
            self.assertIn("garden", h.doors_out)
            paths, notes = connect(st, h)
            self.assertTrue(paths)
            for kind in ("front", "garden"):
                p = h.doors_out[kind][0]
                d = min(min(nearest_on_polygon(p, q)[0], 0 if inside([p], q) else 9)
                        for q in paths + [st.patio])
                self.assertLess(d, 0.4, kind)
            for q in paths:        # no path through the house
                c = (sum(x for x, _ in q) / 4.0, sum(y for _, y in q) / 4.0)
                self.assertFalse(inside([c], st.footprint))


class TestRoofAndInterior(unittest.TestCase):
    L = [(0, 0), (16, 0), (16, 8), (8, 8), (8, 15), (0, 15)]

    def test_roof_styles(self):
        from housegen.roof import make_roof, max_rectangles
        self.assertEqual(sorted(max_rectangles(self.L)), [(0, 0, 8, 15), (0, 0, 16, 8)])
        for style in ("flat", "mono", "gable", "hip"):
            h = generate(self.L, seed=1, bedrooms=3, roof=style)
            self.assertEqual(h.roof_style, style)
            self.assertTrue(h.roof_parts)
            top = max(p[2] for sol in h.roof_parts for f in sol for p in f)
            if style != "flat":
                self.assertGreater(top, h.height + 1.0)
        blob = [(6 * math.cos(a / 30.0 * 2 * math.pi), 4 * math.sin(a / 30.0 * 2 * math.pi)
                 * (1.2 + math.cos(a / 30.0 * 2 * math.pi))) for a in range(30)]
        r = make_roof(blob, "hip", 2.5)
        self.assertEqual(r["style"], "hip")
        for sol in r["roof"] + r["gables"]:
            for f in sol:
                self.assertGreaterEqual(len(f), 3)

    def test_furniture_clear_of_doors(self):
        h = generate(self.L, seed=1, bedrooms=3, ensuite=True)
        self.assertGreater(len(h.furniture), 40)
        self.assertEqual(len(h.cameras), len([r for r in h.rooms
                                              if r.kind not in ("corridor", "flex")]))
        beds = [f for f in h.furniture if f[3] == "mattress"]
        self.assertGreaterEqual(len(beds), 3)
        # every piece lies inside its room
        from housegen.polygon import point_in
        rooms = {r.name: r.net for r in h.rooms}
        for poly, z0, z1, m, room in h.furniture:
            cx = sum(p[0] for p in poly) / 4.0
            cy = sum(p[1] for p in poly) / 4.0
            self.assertTrue(point_in(cx, cy, rooms[room]), (room, m))
        self.assertFalse(generate(self.L, seed=1, furniture=False).furniture)


if __name__ == "__main__":
    unittest.main()
