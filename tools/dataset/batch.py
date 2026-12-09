"""Run HouseGen over every extracted CVC-FP plan and record where it works and where it fails.

    python3 tools/dataset/batch.py data/cvcfp [seeds] [fill]   (default seeds 0-4, fill 0.97)

fill = how much of the usable area the brief's minimum room areas (+15%) may take.
0.97 is the "stress" brief (largest programme that fits on paper); 0.80 is "roomy". A fill
other than 0.97 writes results_roomy.json / dataset_results_roomy.md (tag from the fill).

Uses housegen.api.run, the same entry point the web service and Grasshopper use, so the
numbers describe the real system. Writes
    data/cvcfp/results.json      one record per (plan, seed) incl. the plan geometry
    docs/dataset_results.md      the summary tables
"""
import json
import os
import sys
import time
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from housegen.api import run  # noqa: E402
from housegen.program import build_program  # noqa: E402

EXT_WALL = 0.3
FILL = 0.97
TAG = ""


def programme_for(gia):
    """Largest bedroom count (1-4) whose minimum programme fits the usable area.

    The real plans' room labels are not in the masks, so the brief is derived from size,
    the way a designer would size a brief to a plot."""
    best = dict(bedrooms=1, bathrooms=1)
    for b in (1, 2, 3, 4):
        brief = dict(bedrooms=b, bathrooms=1, wc=1 if b >= 3 else 0, ensuite=b >= 4)
        need = build_program(**brief).min_total() * 1.15
        if need <= gia * FILL:
            best = brief
    return best


def approx_gia(outline):
    from housegen.polygon import offset
    from housegen.polygon import area
    try:
        return area(offset([tuple(p) for p in outline], EXT_WALL))
    except Exception:
        return 0.0


def pct(a, b):
    return "%.0f%%" % (100.0 * a / b) if b else "-"


def main(data_dir, seeds):
    plans = json.load(open(os.path.join(data_dir, "plans.json")))["plans"]
    records = []
    t0 = time.time()
    for p in plans:
        if not p.get("usable"):
            records.append(dict(plan=p["id"], seed=None, status="SKIPPED_INPUT",
                                input_flags=p.get("flags", []), categories=[]))
            continue
        gia = approx_gia(p["outline"])
        brief = programme_for(gia)
        for s in seeds:
            req = dict(boundary=p["outline"], seed=s, entry_pt=p.get("entry_pt"), tries=40,
                       **brief)
            o = run(req)
            cats = sorted(set(i["category"] for i in o.get("issues", [])
                              if i["level"] in ("ERROR", "WARN")))
            records.append(dict(
                plan=p["id"], seed=s, status=o["status"], brief=brief, ms=o.get("ms"),
                metrics=o.get("metrics", {}), categories=cats,
                issues=[[i["level"], i["category"], i["message"]] for i in o.get("issues", [])
                        if i["level"] in ("ERROR", "WARN")],
                input_flags=p.get("flags", []), orthogonal=p.get("orthogonal"),
                footprint_real=p.get("footprint_m2"), real=p.get("real"),
                plan_geom=dict(
                    outline=o.get("outline"),
                    rooms=[dict(name=r["name"], kind=r["kind"], area=r["area"], net=r["net"])
                           for r in o.get("rooms", [])],
                    doors=o.get("doors", []), front=o.get("doors_out", {}).get("front"))))
        print(p["id"], brief["bedrooms"], Counter(r["status"] for r in records
                                                if r["plan"] == p["id"]))
    elapsed = time.time() - t0
    with open(os.path.join(data_dir, "results%s.json" % TAG), "w") as fh:
        json.dump(dict(seeds=list(seeds), fill=FILL, elapsed_s=round(elapsed, 1), runs=records), fh)
    write_summary(plans, records, seeds, elapsed)


def write_summary(plans, records, seeds, elapsed):
    runs = [r for r in records if r["seed"] is not None]
    skipped = [r for r in records if r["seed"] is None]
    n = len(runs)
    st = Counter(r["status"] for r in runs)
    L = []
    L.append("# HouseGen on the CVC-FP floor-plan dataset (%s brief, fill %.2f)\n"
             % ("stress" if not TAG else TAG.strip("_"), FILL))
    L.append("Source: 121 French house plans with segmentation masks "
             "(kaggle.com/datasets/asutoshprad/floor-plan-dataset, a PNG version of CVC-FP). "
             "Each plan's outside wall outline, scale and front door were extracted from its "
             "mask by `tools/dataset/extract_cvcfp.py`; HouseGen was then asked to lay out a "
             "house inside that outline with seeds %s (`tools/dataset/batch.py`).\n"
             % ", ".join(str(s) for s in seeds))
    L.append("## Overall\n")
    L.append("| | count | share |\n|---|---:|---:|")
    L.append("| plans in dataset | %d | |" % len(plans))
    L.append("| plans skipped (input could not be extracted reliably) | %d | %s |"
             % (len(skipped), pct(len(skipped), len(plans))))
    L.append("| generator runs (plans x seeds) | %d | |" % n)
    for k in ("OK", "WARNINGS", "ERROR", "CRASH"):
        L.append("| runs %s | %d | %s |" % (k, st.get(k, 0), pct(st.get(k, 0), n)))
    by_plan = defaultdict(list)
    for r in runs:
        by_plan[r["plan"]].append(r)
    any_ok = sum(1 for v in by_plan.values() if any(r["status"] == "OK" for r in v))
    all_err = sum(1 for v in by_plan.values() if all(r["status"] in ("ERROR", "CRASH")
                                                     for r in v))
    L.append("| plans with at least one fully OK seed | %d | %s |"
             % (any_ok, pct(any_ok, len(by_plan))))
    L.append("| plans where every seed failed (ERROR) | %d | %s |"
             % (all_err, pct(all_err, len(by_plan))))
    ms = sorted(r["ms"] for r in runs if r.get("ms") is not None)
    if ms:
        L.append("| median / max time per run | %d ms / %d ms | |" % (ms[len(ms) // 2], ms[-1]))
    L.append("")

    L.append("## Where it fails (share of runs with each problem)\n")
    cat = Counter(c for r in runs for c in r["categories"])
    L.append("| problem | runs | share |\n|---|---:|---:|")
    for c, k in cat.most_common():
        L.append("| %s | %d | %s |" % (c, k, pct(k, n)))
    L.append("")

    def table(title, key):
        groups = defaultdict(list)
        for r in runs:
            groups[key(r)].append(r)
        L.append("## %s\n" % title)
        L.append("| group | runs | OK | WARNINGS | ERROR |\n|---|---:|---:|---:|---:|")
        for g in sorted(groups):
            v = groups[g]
            c = Counter(r["status"] for r in v)
            L.append("| %s | %d | %s | %s | %s |" % (g, len(v), pct(c["OK"], len(v)),
                                                   pct(c["WARNINGS"], len(v)),
                                                   pct(c["ERROR"] + c["CRASH"], len(v))))
        L.append("")

    table("By outline shape", lambda r: "orthogonal" if r["orthogonal"] else
          "angled / curved walls")

    def band(r):
        a = r["metrics"].get("footprint", 0)
        return ("a) < 70 m2" if a < 70 else "b) 70-110 m2" if a < 110 else
                "c) 110-160 m2" if a < 160 else "d) >= 160 m2")
    table("By footprint size", band)
    table("By brief (bedrooms derived from area)", lambda r: "%d bedrooms" % r["brief"]["bedrooms"])
    table("By outline complexity", lambda r: ("a) 4-6 corners" if len(r["plan_geom"]["outline"] or [])
                                              <= 6 else "b) 7-12 corners"
                                              if len(r["plan_geom"]["outline"] or []) <= 12
                                              else "c) 13+ corners"))

    L.append("## Seed sensitivity\n")
    oks = Counter(sum(1 for r in v if r["status"] == "OK") for v in by_plan.values())
    L.append("How many of the %d seeds give a fully OK plan, per plan:\n" % len(seeds))
    L.append("| OK seeds | plans |\n|---:|---:|")
    for k in range(len(seeds) + 1):
        L.append("| %d | %d |" % (k, oks.get(k, 0)))
    L.append("")

    L.append("## Generated vs the architect's plan\n")
    pairs = [(r["metrics"].get("rooms", 0), r["real"]["rooms"]) for r in runs
             if r.get("real") and r["status"] != "ERROR"]
    if pairs:
        d = sorted(a - b for a, b in pairs)
        L.append("Room count, generated minus real (median %+d, middle half %+d to %+d). "
                 "The real count comes from the mask's room regions, so open-plan areas and "
                 "cupboards make it approximate.\n" % (d[len(d) // 2], d[len(d) // 4],
                                                       d[3 * len(d) // 4]))
    eff = sorted(r["metrics"]["efficiency"] for r in runs if r["status"] != "ERROR"
                 and r["metrics"].get("efficiency"))
    if eff:
        L.append("Generated room area / usable area: median %.0f%%." % (100 * eff[len(eff) // 2]))
    real_cov = sorted(r["real"]["room_cover"] for r in runs if r.get("real"))
    if real_cov:
        L.append(" Architects' room area / footprint in the masks: median %.0f%%.\n"
                 % (100 * real_cov[len(real_cov) // 2]))

    L.append("## Input extraction problems (plans skipped)\n")
    sk = Counter(f for r in skipped for f in r["input_flags"])
    L.append("| flag | plans |\n|---|---:|")
    for f, k in sk.most_common():
        L.append("| %s | %d |" % (f, k))
    L.append("")

    L.append("## Example failures\n")
    shown = set()
    for c, _ in cat.most_common(8):
        for r in runs:
            m = [i for i in r["issues"] if i[1] == c]
            if m and (c, r["plan"]) not in shown:
                L.append("- **%s**, plan %s seed %s: %s" % (c, r["plan"], r["seed"], m[0][2]))
                shown.add((c, r["plan"]))
                break
    L.append("\nBatch time: %.0f s." % elapsed)
    with open(os.path.join(ROOT, "docs", "dataset_results%s.md" % TAG), "w") as fh:
        fh.write("\n".join(L) + "\n")


if __name__ == "__main__":
    seeds = range(5)
    if len(sys.argv) > 2:
        seeds = [int(s) for s in sys.argv[2].split(",")]
    if len(sys.argv) > 3:
        FILL = float(sys.argv[3])
        TAG = "" if abs(FILL - 0.97) < 1e-9 else "_roomy"
    main(sys.argv[1], list(seeds))
