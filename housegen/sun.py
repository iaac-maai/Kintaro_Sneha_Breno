"""Sun position (NOAA approximation) and simple direct-sun-hour tests.

Accurate to about a degree, which is enough for placing a patio or a pool. The detailed
analysis in Grasshopper uses Ladybug (LB SunPath, LB Direct Sun Hours) with an EPW file.
"""
import math

from .polygon import segment_hits_polygon, point_in

BARCELONA = (41.39, 2.17, 1.0)          # latitude, longitude, time zone (CET, no DST)
DAYS = ((3, 21), (6, 21), (12, 21))     # equinox, summer and winter solstice
_MDAYS = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)


def sun_position(lat, lon, tz, month, day, hour):
    """(azimuth degrees clockwise from north, altitude degrees) for local standard time."""
    doy = _MDAYS[month - 1] + day
    g = 2 * math.pi / 365.0 * (doy - 1 + (hour - 12) / 24.0)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g)
           - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
           - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    tst = hour * 60.0 + eqt + 4.0 * lon - 60.0 * tz
    ha = math.radians(tst / 4.0 - 180.0)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)
    cz = max(-1.0, min(1.0, cz))
    zen = math.acos(cz)
    alt = 90.0 - math.degrees(zen)
    sz = math.sin(zen)
    if sz < 1e-9:
        return 180.0, alt
    ca = (math.sin(la) * cz - math.sin(dec)) / (math.cos(la) * sz)
    az = math.degrees(math.acos(max(-1.0, min(1.0, ca))))
    az = (180.0 + az) % 360.0 if ha > 0 else (540.0 - az) % 360.0
    return az, alt


def sun_vectors(lat=BARCELONA[0], lon=BARCELONA[1], tz=BARCELONA[2], north=0.0,
                days=DAYS, step=1.0, min_alt=5.0):
    """List of (dx, dy, tan_alt, weight_hours) per day sample, in plan coordinates.
    north: degrees counter-clockwise from +Y to north (as Ladybug's north input).
    The horizontal vector points from the ground towards the sun."""
    n = math.radians(north)
    N = (-math.sin(n), math.cos(n))
    E = (math.cos(n), math.sin(n))
    out = []
    for m, d in days:
        h = step / 2.0
        while h < 24.0:
            az, alt = sun_position(lat, lon, tz, m, d, h)
            if alt > min_alt:
                a = math.radians(az)
                dx = math.sin(a) * E[0] + math.cos(a) * N[0]
                dy = math.sin(a) * E[1] + math.cos(a) * N[1]
                out.append((dx, dy, math.tan(math.radians(alt)), step / len(days)))
            h += step
    return out


def sun_hours(p, suns, prisms=(), trees=()):
    """Average direct sun hours per day at ground point p.
    prisms: [(polygon, height)], trees: [((x, y), radius, height)]."""
    tot = 0.0
    for pr, h in prisms:
        if point_in(p[0], p[1], pr):
            return 0.0
    for dx, dy, ta, w in suns:
        lit = True
        for pr, h in prisms:
            L = h / ta
            if segment_hits_polygon(p, (p[0] + dx * L, p[1] + dy * L), pr):
                lit = False
                break
        if lit:
            for (cx, cy), r, h in trees:
                L = (h - 0.5 * r) / ta          # canopy centre height
                vx, vy = cx - p[0], cy - p[1]
                t = max(0.0, min(L, vx * dx + vy * dy))
                if math.hypot(vx - t * dx, vy - t * dy) < r:
                    lit = False
                    break
        if lit:
            tot += w
    return tot
