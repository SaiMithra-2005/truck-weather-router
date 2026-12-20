"""Third-party data providers (all free, no API key):

  * Geocoding : OpenStreetMap Nominatim
  * Routing   : OSRM (public demo server; point OSRM_URL at your own instance for production)
  * Weather   : Open-Meteo hourly forecast (wind, rain, snowfall)

Everything else in the app talks to these four functions only, so swapping a provider
(Mapbox, OpenRouteService, NWS ...) means editing this file.
"""
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone

import requests
from django.core.cache import cache

from .geo import cumulative, haversine, point_at

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
HEADERS = {"User-Agent": "weather-aware-truck-routing/1.0 (take-home assessment)"}
TIMEOUT = 30
WEATHER_CHUNK = 50  # locations per Open-Meteo request
WEATHER_TTL = 30 * 60


class ProviderError(Exception):
    """An upstream service failed or returned something unusable."""


def _get_json(url, **params):
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise ProviderError(f"Could not reach {url.split('/')[2]}: {exc}") from exc
    if resp.status_code >= 400:
        reason = data.get("reason") or data.get("message") if isinstance(data, dict) else None
        raise ProviderError(f"{url.split('/')[2]} returned {resp.status_code}: {reason or 'error'}")
    return data


# ---------------------------------------------------------------- geocoding
_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def geocode(query: str) -> dict:
    query = query.strip()
    m = _LATLON.match(query)
    if m:
        return {"label": query, "lat": float(m.group(1)), "lon": float(m.group(2))}
    key = f"geo:{query.lower()}"
    hit = cache.get(key)
    if hit:
        return hit
    data = _get_json(NOMINATIM_URL, q=query, format="jsonv2", limit=1)
    if not data:
        raise ProviderError(f'Could not find a location for "{query}".')
    place = {"label": query, "lat": float(data[0]["lat"]), "lon": float(data[0]["lon"])}
    cache.set(key, place, 24 * 3600)
    return place


# ------------------------------------------------------------------ routing
def _osrm(waypoints, alternatives):
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
    data = _get_json(
        f"{OSRM_URL}/route/v1/driving/{path}",
        overview="full",
        geometries="geojson",
        alternatives="3" if alternatives else "false",
    )
    if data.get("code") != "Ok":
        raise ProviderError(f"Routing failed: {data.get('message') or data.get('code')}")
    return [
        {
            "distance_m": r["distance"],
            "duration_s": r["duration"],
            "coords": [(lat, lon) for lon, lat in r["geometry"]["coordinates"]],
        }
        for r in data["routes"]
    ]


def _at_fraction(route, f):
    cum = cumulative(route["coords"])
    return point_at(route["coords"], cum, cum[-1] * f)


def _is_distinct(a, b, min_miles=3.0):
    return any(haversine(_at_fraction(a, f), _at_fraction(b, f)) > min_miles for f in (0.25, 0.5, 0.75))


def _detour_points(o, d):
    """Via-points offset sideways from the midpoint, used only if OSRM returns < 3 routes."""
    mid = ((o[0] + d[0]) / 2, (o[1] + d[1]) / 2)
    k = max(math.cos(math.radians(mid[0])), 0.01)
    east, north = (d[1] - o[1]) * k, d[0] - o[0]
    length = math.hypot(east, north) or 1.0
    pe, pn = -north / length, east / length  # unit vector perpendicular to the trip
    return [
        (mid[0] + pn * sign * frac * length, mid[1] + pe * sign * frac * length / k)
        for frac in (0.15, 0.3)
        for sign in (1, -1)
    ]


def get_route_options(origin: dict, destination: dict, count: int = 3) -> list:
    o, d = (origin["lat"], origin["lon"]), (destination["lat"], destination["lon"])
    routes = _osrm([o, d], alternatives=True)
    if len(routes) < count:  # OSRM often finds fewer alternatives than requested
        for via in _detour_points(o, d):
            if len(routes) >= count:
                break
            try:
                cand = _osrm([o, via, d], alternatives=False)[0]
            except ProviderError:
                continue
            if cand["distance_m"] <= routes[0]["distance_m"] * 1.6 and all(_is_distinct(cand, r) for r in routes):
                routes.append(cand)
    return routes[:count]


# ------------------------------------------------------------------ weather
@dataclass
class WeatherSeries:
    """Hourly forecast for one location. Index 0 is `start` (00:00 UTC of the first day)."""

    start: datetime
    wind: list  # mph
    rain: list  # in/hr
    snow: list  # in/hr

    def at(self, when: datetime):
        """(wind, rain, snow) for the hour closest to `when`; clamps to the forecast window."""
        i = round((when - self.start).total_seconds() / 3600)
        i = max(0, min(len(self.wind) - 1, i))
        return self.wind[i], self.rain[i], self.snow[i]


def weather_key(lat: float, lon: float):
    return (round(lat, 2), round(lon, 2))  # ~0.7 mi; finer than the weather model grid


def _fetch_chunk(keys, start_date: date, end_date: date):
    data = _get_json(
        OPEN_METEO_URL,
        latitude=",".join(str(k[0]) for k in keys),
        longitude=",".join(str(k[1]) for k in keys),
        hourly="wind_speed_10m,rain,showers,snowfall",
        wind_speed_unit="mph",
        precipitation_unit="inch",
        timezone="GMT",
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
    )
    items = data if isinstance(data, list) else [data]
    if len(items) != len(keys):
        raise ProviderError("Weather service returned an unexpected number of locations.")
    out = []
    for item in items:
        h = item["hourly"]
        start = datetime.fromisoformat(h["time"][0]).replace(tzinfo=timezone.utc)
        z = lambda xs: [x or 0.0 for x in xs]  # noqa: E731  (null -> 0)
        rain = [r + s for r, s in zip(z(h["rain"]), z(h["showers"]))]
        out.append(WeatherSeries(start, z(h["wind_speed_10m"]), rain, z(h["snowfall"])))
    return out


def fetch_weather(points, start_date: date, end_date: date) -> dict:
    """Hourly weather for every (lat, lon) in `points`, batched, de-duplicated and cached."""
    keys = list(dict.fromkeys(weather_key(*p) for p in points))
    result, missing = {}, []
    for k in keys:
        hit = cache.get(f"wx:{k[0]}:{k[1]}:{start_date}:{end_date}")
        (result.__setitem__(k, hit) if hit else missing.append(k))
    chunks = [missing[i : i + WEATHER_CHUNK] for i in range(0, len(missing), WEATHER_CHUNK)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(lambda c: _fetch_chunk(c, start_date, end_date), chunks))
    for chunk, series in zip(chunks, fetched):
        for k, s in zip(chunk, series):
            result[k] = s
            cache.set(f"wx:{k[0]}:{k[1]}:{start_date}:{end_date}", s, WEATHER_TTL)
    return result
