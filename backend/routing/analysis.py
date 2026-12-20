"""Trip planning: checkpoints -> ETAs -> weather risk -> route metrics -> recommendation."""
from bisect import bisect_left
from datetime import datetime, timedelta

from . import providers
from .geo import cumulative, point_at, simplify
from .risk import HIGH, LEVEL_NAMES, NO_TRAVEL, SEVERE, assess

METERS_PER_MILE = 1609.344
TRUCK_SPEED_FACTOR = 1.10  # OSRM models cars; stretch durations ~10% for a loaded truck
HEAT_HOURS = 48  # heatmap slider covers departure + 0..48 h
MILE_TOLERANCE = 5.0  # weather-mile differences under ~5 mi are treated as ties (see rank_key)
MAX_CHECKPOINTS = 400  # per route; protects the weather API quota
ALLOWED_INTERVALS = (10, 25, 50)


class InputError(ValueError):
    """The request is invalid (maps to HTTP 400)."""


# ------------------------------------------------------------- checkpoints
def checkpoint_miles(total: float, step: float) -> list:
    """0, step, 2*step ... and always the destination."""
    miles, m = [0.0], float(step)
    while m < total:
        miles.append(m)
        m += step
    if total - miles[-1] >= 1.0 or len(miles) == 1:
        miles.append(total)
    else:
        miles[-1] = total  # avoid a duplicate checkpoint right next to the destination
    return miles


def segment_spans(miles: list) -> list:
    """Miles of road each checkpoint represents: halfway to its neighbours on either side."""
    total, spans = miles[-1], []
    for i, m in enumerate(miles):
        lo = 0.0 if i == 0 else (miles[i - 1] + m) / 2
        hi = total if i == len(miles) - 1 else (m + miles[i + 1]) / 2
        spans.append(hi - lo)
    return spans


def prepare_route(route: dict, departure: datetime, step: int) -> dict:
    total = route["distance_m"] / METERS_PER_MILE
    if total <= 0:
        raise InputError("Origin and destination are the same place.")
    coords = route["coords"]
    cum = cumulative(coords)
    scale = total / cum[-1] if cum[-1] else 1.0  # make our haversine length match the router's
    cum = [c * scale for c in cum]
    miles = checkpoint_miles(total, step)
    if len(miles) > MAX_CHECKPOINTS:
        raise InputError(f"That trip is too long for {step}-mile sampling. Pick a larger interval.")
    duration_h = route["duration_s"] * TRUCK_SPEED_FACTOR / 3600
    checkpoints = []
    for m in miles:
        lat, lon = point_at(coords, cum, m)
        eta = departure + timedelta(hours=duration_h * m / total)  # progress is proportional to distance
        checkpoints.append({"mile": m, "lat": lat, "lon": lon, "eta": eta})
    return {
        "total": total,
        "duration_h": duration_h,
        "coords": coords,
        "checkpoints": checkpoints,
        "spans": segment_spans(miles),
    }


# ------------------------------------------------------------------- risk
def score_route(prep: dict, series: dict, departure: datetime, load_lbs: float) -> None:
    """Attach weather + risk to every checkpoint (at its ETA) and compute route metrics."""
    miles_by_level, weighted = [0.0] * 5, 0.0
    for cp, span in zip(prep["checkpoints"], prep["spans"]):
        s = series[providers.weather_key(cp["lat"], cp["lon"])]
        wind, rain, snow = s.at(cp["eta"])
        a = assess(wind, rain, snow, load_lbs)
        cp.update(
            wind_mph=wind, rain_in_hr=rain, snow_in_hr=snow, level=a.level, load_rule=a.load_rule,
            wind_level=a.wind, rain_level=a.rain, snow_level=a.snow,
        )
        # Risk at this location for each hour after departure, for the heatmap slider.
        cp["heat"] = [
            assess(*s.at(departure + timedelta(hours=k)), load_lbs).level for k in range(HEAT_HOURS + 1)
        ]
        miles_by_level[a.level] += span
        weighted += a.level * span
    total = prep["total"]
    prep["metrics"] = {
        "miles_by_level": dict(zip(["low", "moderate", "high", "severe", "no_travel"], miles_by_level)),
        "no_travel_miles": miles_by_level[NO_TRAVEL],
        "severe_miles": miles_by_level[SEVERE],
        "high_miles": miles_by_level[HIGH],
        "avg_risk": weighted / total,  # 0 (Low) .. 4 (No Travel), weighted by miles
        "max_level": max(c["level"] for c in prep["checkpoints"]),
    }


# --------------------------------------------------------- recommendation
CRITERIA = [  # (field, label, format) in priority order
    ("no_travel_miles", "No Travel miles", "{:.0f} mi"),
    ("severe_miles", "Severe miles", "{:.0f} mi"),
    ("high_miles", "High-risk miles", "{:.0f} mi"),
    ("avg_risk", "average risk (0-4)", "{:.2f}"),
    ("duration_hours", "travel time", "{:.1f} h"),
]


def _value(route: dict, field: str):
    return route["metrics"][field] if field in route["metrics"] else route[field]


def rank_key(route: dict) -> tuple:
    """Lexicographic preference, lowest wins:

    No Travel miles (a road you cannot drive is worse than Severe) -> Severe miles ->
    High miles -> average risk -> travel time.
    Mile counts are bucketed to MILE_TOLERANCE and average risk rounded to 0.1, so
    trivial weather differences do not completely override travel time.
    """
    bucket = lambda x: int(x / MILE_TOLERANCE + 0.5)  # noqa: E731
    m = route["metrics"]
    return (
        bucket(m["no_travel_miles"]), bucket(m["severe_miles"]), bucket(m["high_miles"]),
        round(m["avg_risk"], 1), route["duration_hours"],
    )


def explain(ranked: list) -> str:
    best = ranked[0]
    if len(ranked) == 1:
        return f"{best['name']} is the only route available."
    other = ranked[1]
    for (field, label, fmt), a, b in zip(CRITERIA, rank_key(best), rank_key(other)):
        if a != b:
            return (
                f"{best['name']} is recommended: {label} {fmt.format(_value(best, field))} "
                f"vs {fmt.format(_value(other, field))} on {other['name']}."
            )
    return f"{best['name']} is recommended: weather risk is equivalent across routes, and it is the fastest."


# ----------------------------------------------------------------- output
def _serialize(i: int, prep: dict, departure: datetime) -> dict:
    simple = simplify(prep["coords"])
    sc = cumulative(simple)
    scale = prep["total"] / sc[-1] if sc[-1] else 1.0
    sc = [x * scale for x in sc]
    m = prep["metrics"]
    h, mins = divmod(round(prep["duration_h"] * 60), 60)
    return {
        "id": "ABC"[i],
        "name": f"Route {'ABC'[i]}",
        "distance_miles": round(prep["total"], 1),
        "duration_hours": round(prep["duration_h"], 3),
        "departure": departure.isoformat(),
        "arrival": prep["checkpoints"][-1]["eta"].isoformat(),
        "summary": (
            f"{prep['total']:.0f} mi, {h}h {mins:02d}m, worst conditions: {LEVEL_NAMES[m['max_level']]}; "
            f"{m['severe_miles'] + m['no_travel_miles']:.0f} mi Severe or worse, {m['high_miles']:.0f} mi High"
        ),
        "geometry": [[round(lat, 5), round(lon, 5)] for lat, lon in simple],
        "metrics": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in m.items() if k != "miles_by_level"}
        | {"miles_by_level": {k: round(v, 1) for k, v in m["miles_by_level"].items()}},
        "checkpoints": [
            {
                "mile": round(c["mile"], 1),
                "lat": round(c["lat"], 4),
                "lon": round(c["lon"], 4),
                "geom_index": min(bisect_left(sc, c["mile"]), len(simple) - 1),
                "eta": c["eta"].isoformat(),
                "wind_mph": round(c["wind_mph"], 1),
                "rain_in_hr": round(c["rain_in_hr"], 2),
                "snow_in_hr": round(c["snow_in_hr"], 2),
                "level": c["level"],
                "level_name": LEVEL_NAMES[c["level"]],
                "load_rule": c["load_rule"],
                "heat": c["heat"],
            }
            for c in prep["checkpoints"]
        ],
    }


def _place(value) -> dict:
    if isinstance(value, dict):
        return {"label": value.get("label", ""), "lat": float(value["lat"]), "lon": float(value["lon"])}
    return providers.geocode(value)


def plan_trip(origin, destination, departure: datetime, load_lbs: float, interval: int) -> dict:
    o, d = _place(origin), _place(destination)
    routes = providers.get_route_options(o, d, 3)
    if not routes:
        raise providers.ProviderError("No drivable route found between these locations.")
    prepared = [prepare_route(r, departure, interval) for r in routes]

    horizon = departure + timedelta(hours=max(HEAT_HOURS, max(p["duration_h"] for p in prepared)))
    points = [(c["lat"], c["lon"]) for p in prepared for c in p["checkpoints"]]
    series = providers.fetch_weather(points, departure.date(), horizon.date())  # one batched fetch for all routes

    out = []
    for i, prep in enumerate(prepared):
        score_route(prep, series, departure, load_lbs)
        out.append(_serialize(i, prep, departure))

    order = sorted(range(len(out)), key=lambda i: rank_key(out[i]))
    for rank, i in enumerate(order, start=1):
        out[i]["rank"], out[i]["recommended"] = rank, rank == 1
    best = out[order[0]]
    warnings = []
    if best["metrics"]["no_travel_miles"] > 0:
        warnings.append(
            f"Every route has No Travel conditions (best: {best['metrics']['no_travel_miles']:.0f} mi). "
            "Consider a different departure time."
        )
    return {
        "origin": o,
        "destination": d,
        "departure": departure.isoformat(),
        "load_lbs": load_lbs,
        "interval_miles": interval,
        "heat_hours": HEAT_HOURS,
        "recommended_index": order[0],
        "recommendation": explain([out[i] for i in order]),
        "warnings": warnings,
        "routes": out,
    }
