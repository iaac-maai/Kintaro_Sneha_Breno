"""Draw generated plans to PNG with matplotlib (outside Rhino), for testing and the docs.

    python tools/preview.py                      # contact sheet of example footprints
    python tools/preview.py --shape L --seeds 0 1 2 3 --out docs/img/L.png
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle, Polygon, Arc  # noqa: E402

from housegen import generate, standards as S  # noqa: E402

import math as _m

SHAPES = {
    "rect": [(0, 0), (14, 0), (14, 9), (0, 9)],
    "L": [(0, 0), (16, 0), (16, 7), (7, 7), (7, 14), (0, 14)],
    "U": [(0, 0), (18, 0), (18, 13), (12, 13), (12, 6), (6, 6), (6, 13), (0, 13)],
    "T": [(0, 6), (6, 6), (6, 0), (12, 0), (12, 6), (18, 6), (18, 12), (0, 12)],
    "small": [(0, 0), (8, 0), (8, 6), (0, 6)],
    "angled": [(0, 0), (17, 0), (19, 7), (12, 13), (0, 10)],
    "rot": [(0, 0), (12.12, 7.0), (7.62, 14.79), (-4.5, 7.79)],
    "circle": [(8 * _m.cos(a / 40.0 * 2 * _m.pi), 8 * _m.sin(a / 40.0 * 2 * _m.pi)) for a in range(40)],
    "blob": [((7 + 2.2 * _m.sin(3 * a / 48.0 * 2 * _m.pi)) * _m.cos(a / 48.0 * 2 * _m.pi) * 1.3,
              (7 + 2.2 * _m.sin(3 * a / 48.0 * 2 * _m.pi)) * _m.sin(a / 48.0 * 2 * _m.pi))
             for a in range(48)],
}


def draw(ax, house, title=None, structure=False):
    ax.set_aspect("equal")
    ax.axis("off")
    if house.outline:
        ax.add_patch(Polygon(house.outline, closed=True, fill=False, lw=0.6, ec="#999"))
    for r in house.rooms:
        c = [v / 255.0 for v in S.COLOURS.get(r.kind, (220, 220, 220))]
        ax.add_patch(Polygon(r.net, closed=True, fc=c, ec="none"))
        if r.kind != "corridor":
            ax.text(r.label[0], r.label[1], "%s\n%.1f m²" % (r.name, r.area), ha="center",
                    va="center", fontsize=5)
    for poly, z0, z1, kind in house.walls:
        if z0 > 1e-6:
            continue
        ax.add_patch(Polygon(poly, closed=True, fc="#222" if kind == "ext" else "#555",
                             ec="none"))
    for poly, z0, z1, kind in house.glazing:
        ax.add_patch(Polygon(poly, closed=True, fc="#3aa0ff", ec="#3aa0ff", lw=1.2))
    for sy in house.symbols:
        (hx, hy), (lx, ly) = sy["line"]
        ax.plot([hx, lx], [hy, ly], color="#c33", lw=0.6)
        p0, pm, p1 = sy["arc"]
        ax.plot([p0[0], pm[0], p1[0]], [p0[1], pm[1], p1[1]], color="#c33", lw=0.4, ls=":")
    if structure:
        for (a, b) in house.grid:
            ax.plot([a[0], b[0]], [a[1], b[1]], color="#888", lw=0.3, ls="-.")
        for poly, z0, z1, kind in house.beams:
            ax.add_patch(Polygon(poly, closed=True, fc="none", ec="#e07b00", lw=0.6, ls="--"))
        for poly, z0, z1, kind in house.columns:
            ax.add_patch(Polygon(poly, closed=True, fc="#e07b00", ec="#a05000", lw=0.4))
    if house.outline:
        xs = [p[0] for p in house.outline]
        ys = [p[1] for p in house.outline]
        ax.set_xlim(min(xs) - 0.8, max(xs) + 0.8)
        ax.set_ylim(min(ys) - 0.8, max(ys) + 0.8)
    ax.set_title(title or ("seed %d - %s" % (house.seed, house.status)), fontsize=7)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shape", default=None)
    ap.add_argument("--seeds", type=int, nargs="*", default=[0, 1, 2])
    ap.add_argument("--bedrooms", type=int, default=3)
    ap.add_argument("--doubles", type=int, default=2)
    ap.add_argument("--bathrooms", type=int, default=1)
    ap.add_argument("--ensuite", action="store_true")
    ap.add_argument("--wc", type=int, default=1)
    ap.add_argument("--open-plan", action="store_true")
    ap.add_argument("--utility", action="store_true")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "docs", "img",
                                                  "contact_sheet.png"))
    ap.add_argument("--report", action="store_true", help="print the report of each plan")
    ap.add_argument("--corridor", action="store_true", help="full-length corridors")
    ap.add_argument("--structure", action="store_true", help="draw columns, beams and grid")
    ap.add_argument("--shapes", nargs="*", default=None)
    a = ap.parse_args()
    shapes = a.shapes or ([a.shape] if a.shape else ["rect", "L", "U", "T"])
    fig, axes = plt.subplots(len(shapes), len(a.seeds),
                             figsize=(3.2 * len(a.seeds), 3.0 * len(shapes)), squeeze=False)
    for i, sh in enumerate(shapes):
        for j, seed in enumerate(a.seeds):
            h = generate(SHAPES[sh], seed=seed, bedrooms=a.bedrooms, doubles=a.doubles,
                         bathrooms=a.bathrooms, ensuite=a.ensuite, wc=a.wc,
                         open_plan=a.open_plan, utility=a.utility, corridor_on=a.corridor)
            draw(axes[i][j], h, "%s  seed %d  %s (try %d)" % (sh, seed, h.status, h.attempt),
                 a.structure)
            if a.report:
                print("\n".join(h.report))
                print()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    fig.tight_layout()
    fig.savefig(a.out, dpi=170)
    print("saved", a.out)


if __name__ == "__main__":
    main()
