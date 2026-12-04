"""Draw site plans (site component + house) to PNG.

    python tools/site_preview.py --seeds 0 1 2 --out docs/img/site.png
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon, Circle  # noqa: E402

from housegen import generate  # noqa: E402
from housegen.site import plan_site  # noqa: E402
from preview import draw  # noqa: E402

SITES = {
    "plot": ([(0, 0), (30, 0), (30, 40), (0, 40)], (12, 0)),
    "wide": ([(0, 0), (45, 0), (45, 28), (0, 28)], (8, 0)),
    "odd": ([(0, 0), (34, -4), (40, 30), (6, 38), (-4, 20)], (17, -2)),
    "turned": ([(0, 0), (26, 15), (8, 46), (-18, 31)], (13, 7.5)),
}


def draw_site(ax, st, h):
    ax.add_patch(Polygon(st.boundary, closed=True, fc="#d9ecc8", ec="#333", lw=1))
    if st.buildable:
        ax.add_patch(Polygon(st.buildable, closed=True, fill=False, ec="#999", lw=0.5, ls="--"))
    for poly, fc in [(st.driveway, "#bbb"), (st.patio, "#e8d3a8"), (st.pool, "#7cc6f0")]:
        if poly:
            ax.add_patch(Polygon(poly, closed=True, fc=fc, ec="#666", lw=0.4))
    for pp in st.path:
        ax.add_patch(Polygon(pp, closed=True, fc="#ccc", ec="#888", lw=0.3))
    for b in st.parking:
        ax.add_patch(Polygon(b, closed=True, fc="#999", ec="#fff", lw=0.6))
    if h is not None:
        draw(ax, h, " ")
    for (x, y), r, _ in st.trees:
        ax.add_patch(Circle((x, y), r, fc="#5a9a4a", ec="#2f6b2a", alpha=0.7, lw=0.5))
    if st.entry:
        ax.plot([st.entry[0]], [st.entry[1]], "v", color="#c33")
    xs = [p[0] for p in st.boundary]
    ys = [p[1] for p in st.boundary]
    ax.set_xlim(min(xs) - 2, max(xs) + 2)
    ax.set_ylim(min(ys) - 2, max(ys) + 2)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.annotate("N", (0.95, 0.9), xycoords="axes fraction", ha="center", fontsize=8)
    ax.annotate("", (0.95, 0.88), (0.95, 0.78), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="->"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", nargs="*", default=list(SITES))
    ap.add_argument("--seeds", type=int, nargs="*", default=[0, 1, 2])
    ap.add_argument("--area", type=float, default=140)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "docs", "img",
                                                  "site.png"))
    a = ap.parse_args()
    fig, axes = plt.subplots(len(a.sites), len(a.seeds),
                             figsize=(3.6 * len(a.seeds), 4.0 * len(a.sites)), squeeze=False)
    for i, name in enumerate(a.sites):
        B, E = SITES[name]
        for j, seed in enumerate(a.seeds):
            st = plan_site(B, E, seed=seed, house_area=a.area)
            h = None
            if st.ok:
                h = generate(st.footprint, seed=seed, bedrooms=3, doubles=2, ensuite=True,
                             wc=1, entry_pt=st.door, garden_pt=st.garden_pt)
            draw_site(axes[i][j], st, h)
            axes[i][j].set_title("%s seed %d  site %s / house %s" % (
                name, seed, st.status, h.status if h else "-"), fontsize=7)
            if a.report:
                print("\n".join(st.report + ([""] + h.report if h else [])))
                print()
    fig.tight_layout()
    fig.savefig(a.out, dpi=160)
    print("saved", a.out)


if __name__ == "__main__":
    main()
