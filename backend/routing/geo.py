"""Small geometry helpers (miles, [lat, lon] tuples)."""
import math
from bisect import bisect_right

EARTH_RADIUS_MI = 3958.8


def haversine(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def cumulative(coords) -> list:
    """Running distance (miles) at every vertex."""
    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + haversine(coords[i - 1], coords[i]))
    return cum


def point_at(coords, cum, d):
    """Point d miles along the polyline."""
    if d <= 0:
        return coords[0]
    if d >= cum[-1]:
        return coords[-1]
    i = bisect_right(cum, d)  # cum[i-1] <= d < cum[i]
    seg = cum[i] - cum[i - 1]
    t = (d - cum[i - 1]) / seg if seg > 0 else 0.0
    (lat_a, lon_a), (lat_b, lon_b) = coords[i - 1], coords[i]
    return (lat_a + (lat_b - lat_a) * t, lon_a + (lon_b - lon_a) * t)


def simplify(coords, min_gap_miles=0.5):
    """Thin a dense polyline so the browser draws fewer points."""
    kept = [coords[0]]
    for p in coords[1:-1]:
        if haversine(kept[-1], p) >= min_gap_miles:
            kept.append(p)
    kept.append(coords[-1])
    return kept
