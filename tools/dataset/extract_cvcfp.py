"""Turn the CVC-FP floor-plan dataset (Kaggle: asutoshprad/floor-plan-dataset) into
HouseGen inputs.

The dataset is 121 scanned French house plans (X/<n>.png) with colour segmentation masks
(Y/<n> (2).png):  room = orange, wall = light blue, window = yellow, door = green,
separation = teal, background = black. About half the masks swap the two: rooms are teal
and separations orange, so the room class is whichever of the two covers more pixels.

For every plan this script derives, from the mask only:
  outline    the building's outside face, in metres, simplified to an (ideally orthogonal)
             polygon  -> HouseGen's `boundary`
  entry_pt   the middle of an exterior door                    -> HouseGen's `entry_pt`
  scale      pixels per metre, estimated from door widths (fallback: wall thickness)
  real       what the real architect drew: room count, room areas, doors, windows
  flags      extraction problems (several buildings on one sheet, unclear scale, ...)

Usage (CPython 3 with numpy + opencv-python-headless):
    python tools/dataset/extract_cvcfp.py data/raw  data/cvcfp
writes data/cvcfp/plans.json and a preview PNG per plan in data/cvcfp/previews/.
"""
import json
import math
import os
import sys

import cv2
import numpy as np

CLASSES = {
    "orange": (255, 142, 70),
    "teal": (0, 142, 142),
    "wall": (175, 216, 248),
    "window": (246, 189, 15),
    "door": (139, 186, 0),
}
WORK = 2000          # longest image side used for processing (px)
DOOR_W = 0.93        # door opening as annotated (leaf + frame). Calibrated on plan 10, whose
                     # printed overall dimensions are 13.35 x 10.60 m.
WALL_T = 0.30        # typical exterior wall as drawn on French plans (20 cm block + lining)


def class_masks(rgb):
    out = {}
    for name, col in CLASSES.items():
        d = np.abs(rgb.astype(np.int16) - np.array(col, np.int16)).sum(axis=2)
        out[name] = (d < 60).astype(np.uint8)
    out["any"] = (rgb.astype(np.int16).sum(axis=2) > 90).astype(np.uint8)
    big, small = sorted(("orange", "teal"), key=lambda k: -int(out[k].sum()))
    out["room"], out["separation"] = out[big], out[small]
    return out


def fill_holes(m):
    h, w = m.shape
    flood = m.copy()
    mask = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, mask, (0, 0), 1)
    return m | (1 - flood)


def components(m, min_px):
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    return [(i, stats[i]) for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= min_px], lab


def door_scale(door):
    """px per metre from the door components' long side (doors are ~0.85 m wide)."""
    comps, _ = components(door, 12)
    longs = []
    for _, s in comps:
        w, h = s[cv2.CC_STAT_WIDTH], s[cv2.CC_STAT_HEIGHT]
        if min(w, h) == 0:
            continue
        longs.append(max(w, h))
    if len(longs) < 2:
        return None, len(longs)
    return float(np.median(longs)) / DOOR_W, len(longs)


def wall_scale(wall):
    """px per metre from the thickest walls (exterior), ~WALL_T thick."""
    if wall.sum() < 200:
        return None
    dt = cv2.distanceTransform(wall, cv2.DIST_L2, 3)
    ridge = dt[(dt >= cv2.dilate(dt, np.ones((3, 3), np.uint8))) & (dt > 1)]
    if ridge.size < 50:
        return None
    return 2.0 * float(np.percentile(ridge, 90)) / WALL_T


def drop_short(pts, min_len):
    """Remove vertices that make edges shorter than min_len (annotation jitter)."""
    pts = list(pts)
    changed = True
    while changed and len(pts) > 4:
        changed = False
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            if math.hypot(b[0] - a[0], b[1] - a[1]) < min_len:
                pts.pop((i + 1) % len(pts))
                changed = True
                break
    return pts


def dominant_angle(pts):
    """Plan rotation (deg, in [-45, 45)): length-weighted mean edge direction modulo 90."""
    sx = sy = 0.0
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        t = 4.0 * math.atan2(b[1] - a[1], b[0] - a[0])      # x4 folds 90-degree symmetry
        sx += L * math.cos(t)
        sy += L * math.sin(t)
    return math.degrees(math.atan2(sy, sx)) / 4.0


def rot(pts, deg, c):
    t = math.radians(deg)
    co, si = math.cos(t), math.sin(t)
    return [(c[0] + (x - c[0]) * co - (y - c[1]) * si, c[1] + (x - c[0]) * si + (y - c[1]) * co)
            for x, y in pts]


def orthogonalise(pts, tol_deg=12.0):
    """Snap near-horizontal / near-vertical edges to the axes; keep true diagonals."""
    n = len(pts)
    edges = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ang = abs(math.degrees(math.atan2(dy, dx))) % 180
        if ang < tol_deg or ang > 180 - tol_deg:
            edges.append(("H", (a[1] + b[1]) / 2.0, a, b))
        elif abs(ang - 90) < tol_deg:
            edges.append(("V", (a[0] + b[0]) / 2.0, a, b))
        else:
            edges.append(("D", None, a, b))
    # merge runs of the same axis orientation (average their coordinate)
    merged = []
    for e in edges:
        if merged and e[0] in "HV" and merged[-1][0] == e[0]:
            k, c, a, _ = merged[-1]
            merged[-1] = (k, (c + e[1]) / 2.0, a, e[3])
        else:
            merged.append(e)
    if len(merged) > 1 and merged[0][0] in "HV" and merged[0][0] == merged[-1][0]:
        k, c, a, _ = merged[-1]
        merged[0] = (k, (c + merged[0][1]) / 2.0, a, merged[0][3])
        merged.pop()
    out = []
    m = len(merged)
    for i in range(m):
        p, q = merged[i - 1], merged[i]
        if p[0] == "H" and q[0] == "V":
            out.append((q[1], p[1]))
        elif p[0] == "V" and q[0] == "H":
            out.append((p[1], q[1]))
        else:
            out.append(tuple(q[2]))
    return out


def poly_area(pts):
    return abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] -
                   pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2.0


def process(mask_path, img_id, prev_dir):
    bgr = cv2.imread(mask_path, cv2.IMREAD_COLOR)
    H0, W0 = bgr.shape[:2]
    f = WORK / float(max(H0, W0))
    bgr = cv2.resize(bgr, (int(W0 * f), int(H0 * f)), interpolation=cv2.INTER_NEAREST)
    rgb = bgr[:, :, ::-1]
    M = class_masks(rgb)
    flags = []

    # ---- scale
    s_door, n_doors = door_scale(M["door"])
    s_wall = wall_scale(M["wall"])
    if s_door and s_wall and not (0.6 < s_door / s_wall < 1.6):
        flags.append("scale_disagree")
    if not (s_door or s_wall):
        return dict(id=img_id, ok=False, usable=False, flags=["no_scale"])

    # ---- building footprint: largest filled blob of anything annotated
    k = 9
    body = cv2.morphologyEx(M["any"], cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    body = fill_holes(body)
    comps, lab = components(body, int(0.002 * body.size))
    if not comps:
        return dict(id=img_id, ok=False, usable=False, flags=["no_building"])
    comps.sort(key=lambda c: -c[1][cv2.CC_STAT_AREA])
    if len(comps) > 1 and comps[1][1][cv2.CC_STAT_AREA] > 0.25 * comps[0][1][cv2.CC_STAT_AREA]:
        flags.append("several_buildings_on_sheet")
    bld = (lab == comps[0][0]).astype(np.uint8)

    # ---- pick the scale: doors first, walls second, whichever gives a plausible house
    if (M["door"] & bld).sum() > 0.08 * bld.sum():
        flags.append("door_colour_misused")         # green used for rooms/walls on this sheet
        s_door = None
    ppm, usable = None, True
    for cand in (s_door, s_wall):
        if cand and 40.0 <= bld.sum() / (cand * cand) <= 350.0:
            ppm = cand
            break
    if ppm is None:
        ppm = s_door or s_wall
        usable = False
        flags.append("scale_unreliable")
    elif ppm != (s_door or s_wall):
        flags.append("scale_from_walls")
    k = max(3, int(round(0.25 * ppm)) | 1)
    cs, _ = cv2.findContours(bld, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)
    approx = cv2.approxPolyDP(c, 0.15 * ppm, True)[:, 0, :].astype(float)
    raw_px = drop_short([tuple(p) for p in approx], 0.35 * ppm)
    # scans are often a degree or two off square: rotate to the dominant axis, snap, rotate back
    tilt = dominant_angle(raw_px)
    ctr = (float(np.mean([p[0] for p in raw_px])), float(np.mean([p[1] for p in raw_px])))
    pts_px = rot(orthogonalise(rot(raw_px, -tilt, ctr)), tilt, ctr)
    pts_px = drop_short(pts_px, 0.2 * ppm)
    # pixels -> metres, y up, origin at the bounding-box corner
    straight = rot(pts_px, -tilt, ctr)
    xs = [p[0] for p in straight]
    ys = [p[1] for p in straight]
    x0, y1 = min(xs), max(ys)

    def to_m(p):        # image px -> metres in the straightened frame, y up
        q = rot([p], -tilt, ctr)[0]
        return (round((q[0] - x0) / ppm, 3), round((y1 - q[1]) / ppm, 3))
    outline = [to_m(p) for p in pts_px]
    if len(outline) >= 3:
        # counter-clockwise
        s = sum(outline[i][0] * outline[(i + 1) % len(outline)][1] -
                outline[(i + 1) % len(outline)][0] * outline[i][1] for i in range(len(outline)))
        if s < 0:
            outline.reverse()
    ortho = all(abs(a[0] - b[0]) < 0.02 or abs(a[1] - b[1]) < 0.02
                for a, b in zip(outline, outline[1:] + outline[:1]))
    area = poly_area(outline)
    blob_area = bld.sum() / (ppm * ppm)

    # ---- exterior doors -> entry point
    ring = cv2.dilate(bld, np.ones((k, k), np.uint8)) - cv2.erode(
        bld, np.ones((int(0.6 * ppm) | 1, int(0.6 * ppm) | 1), np.uint8))
    dcomps, dlab = components(M["door"], 12)
    ext = []
    for i, s in dcomps:
        on = ((dlab == i) & (ring > 0)).sum()
        if on > 0.5 * s[cv2.CC_STAT_AREA]:
            cx = s[cv2.CC_STAT_LEFT] + s[cv2.CC_STAT_WIDTH] / 2.0
            cy = s[cv2.CC_STAT_TOP] + s[cv2.CC_STAT_HEIGHT] / 2.0
            ext.append(((cx, cy), int(s[cv2.CC_STAT_AREA])))
    entry = None
    if ext:
        (cx, cy), _ = max(ext, key=lambda e: e[1])
        entry = to_m((cx, cy))
    else:
        flags.append("no_exterior_door")

    # ---- what the architect drew (inside the main building)
    rooms_m = M["room"] & bld
    rcomps, _ = components(rooms_m, int(1.5 * ppm * ppm))
    room_areas = sorted([round(s[cv2.CC_STAT_AREA] / (ppm * ppm), 1) for _, s in rcomps],
                        reverse=True)
    wcomps, _ = components(M["window"] & cv2.dilate(bld, np.ones((k, k), np.uint8)), 12)
    room_cover = rooms_m.sum() / float(bld.sum())
    if room_cover < 0.45:
        flags.append("incomplete_annotation")
    if not ortho:
        flags.append("non_orthogonal")
    if area < 50:
        flags.append("small_or_bad_scale")
    if area > 300:
        flags.append("large_or_bad_scale")

    # ---- preview: mask crop with the extracted outline and entry
    x, y, w, h = cv2.boundingRect(c)
    pad = int(0.8 * ppm)
    crop = bgr[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad].copy()
    off = np.array([max(0, x - pad), max(0, y - pad)], float)
    poly = (np.array(pts_px) - off).astype(np.int32)
    cv2.polylines(crop, [poly], True, (255, 255, 255), max(2, int(0.06 * ppm)))
    if entry:
        cv2.circle(crop, tuple(int(v) for v in (np.array([cx, cy]) - off)),
                   max(4, int(0.3 * ppm)), (60, 60, 255), -1)
    sc = 480.0 / max(crop.shape[:2])
    crop = cv2.resize(crop, (int(crop.shape[1] * sc), int(crop.shape[0] * sc)),
                      interpolation=cv2.INTER_AREA)
    cv2.imwrite(os.path.join(prev_dir, "%s.png" % img_id), crop)

    return dict(
        id=img_id, ok=len(outline) >= 3, usable=usable and len(outline) >= 3,
        outline=outline, entry_pt=entry,
        ppm=round(ppm, 2), ppm_door=s_door and round(s_door, 2),
        ppm_wall=s_wall and round(s_wall, 2), orthogonal=ortho, tilt_deg=round(tilt, 2),
        footprint_m2=round(area, 1), blob_m2=round(blob_area, 1),
        width_m=round(max(p[0] for p in outline), 2),
        depth_m=round(max(p[1] for p in outline), 2), vertices=len(outline),
        real=dict(rooms=len(room_areas), room_areas=room_areas,
                  room_area_total=round(sum(room_areas), 1), doors=n_doors,
                  exterior_doors=len(ext), windows=len(wcomps),
                  room_cover=round(room_cover, 2)),
        flags=flags)


def main(raw, out):
    prev = os.path.join(out, "previews")
    os.makedirs(prev, exist_ok=True)
    ids = sorted((n[:-4] for n in os.listdir(os.path.join(raw, "X")) if n.endswith(".png")),
                 key=lambda s: int(s) if s.isdigit() else 1e9)
    plans = []
    for i in ids:
        mp = os.path.join(raw, "Y", "%s (2).png" % i)
        if not os.path.exists(mp):
            plans.append(dict(id=i, ok=False, flags=["no_mask"]))
            continue
        try:
            p = process(mp, i, prev)
        except Exception as e:      # keep going; record the failure
            p = dict(id=i, ok=False, flags=["extract_error: %s" % e])
        plans.append(p)
        print(i, p.get("footprint_m2"), p.get("ppm"), p.get("vertices"), p.get("flags"))
    with open(os.path.join(out, "plans.json"), "w") as fh:
        json.dump(dict(source="CVC-FP via kaggle.com/datasets/asutoshprad/floor-plan-dataset",
                       door_width_m=DOOR_W, wall_thickness_m=WALL_T, plans=plans), fh, indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
