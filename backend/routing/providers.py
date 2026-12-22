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
from datetime import date, datetime, timedelta, timezone

import requests
from django.core.cache import cache

from .geo import cumulative, haversine, point_at

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHERAPI_URL = "https://api.weatherapi.com/v1/forecast.json"  # optional fallback (needs WEATHERAPI_KEY)
HEADERS = {"User-Agent": "weather-aware-truck-routing/1.0 (take-home assessment)"}
TIMEOUT = 30
WEATHER_CHUNK = 50  # locations per Open-Meteo request
WEATHER_TTL = 30 * 60


class ProviderError(Exception):
    """An upstream service failed or returned something unusable."""


def _get_json(url, **params):
    host = url.split("/")[2]
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise ProviderError(f"Could not reach {host} ({type(exc).__name__}).") from exc
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code >= 400:
        reason = (data.get("reason") or data.get("message")) if isinstance(data, dict) else None
        raise ProviderError(f"{host} returned {resp.status_code}: {reason or 'error'}")
    if data is None:
        raise ProviderError(f"{host} sent an unreadable reply (it may be blocking this server).")
    return data


# ---------------------------------------------------------------- geocoding
_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


PHOTON_URL = "https://photon.komoot.io/api/"
OPEN_METEO_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"


def _nominatim(q):
    data = _get_json(NOMINATIM_URL, q=q, format="jsonv2", limit=1)
    return (float(data[0]["lat"]), float(data[0]["lon"])) if data else None


def _photon(q):
    feats = _get_json(PHOTON_URL, q=q, limit=1).get("features") or []
    if not feats:
        return None
    lon, lat = feats[0]["geometry"]["coordinates"]
    return float(lat), float(lon)


def _open_meteo_geo(q):
    # This service searches by place name only, so "Chicago, IL" becomes "Chicago".
    res = _get_json(OPEN_METEO_GEO_URL, name=q.split(",")[0].strip(), count=1).get("results") or []
    return (float(res[0]["latitude"]), float(res[0]["longitude"])) if res else None


def geocode(query: str) -> dict:
    """Place name -> coordinates. Tries three free services in turn; accepts "lat,lon" directly."""
    query = query.strip()
    m = _LATLON.match(query)
    if m:
        return {"label": query, "lat": float(m.group(1)), "lon": float(m.group(2))}
    key = f"geo:{query.lower()}"
    hit = cache.get(key)
    if hit:
        return hit
    last_error = None
    for lookup in (_nominatim, _photon, _open_meteo_geo):
        try:
            found = lookup(query)
        except (ProviderError, KeyError, IndexError, ValueError) as exc:
            last_error = exc
            continue
        if found:
            place = {"label": query, "lat": found[0], "lon": found[1]}
            cache.set(key, place, 24 * 3600)
            return place
    if last_error:
        raise ProviderError(f'Could not look up "{query}" right now ({last_error}). Try "lat,lon" instead.')
    raise ProviderError(f'Could not find a location for "{query}".')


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
    return (round(lat, 1), round(lon, 1))  # ~7 mi grid: close to the weather models' own resolution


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


def _cached(keys, tag):
    out = {}
    for k in keys:
        hit = cache.get(f"wx:{tag}:{k[0]}:{k[1]}")
        if hit:
            out[k] = hit
    return out


def _open_meteo_all(keys, start_date, end_date):
    tag = f"om:{start_date}:{end_date}"
    out = _cached(keys, tag)
    missing = [k for k in keys if k not in out]
    chunks = [missing[i : i + WEATHER_CHUNK] for i in range(0, len(missing), WEATHER_CHUNK)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(lambda c: _fetch_chunk(c, start_date, end_date), chunks))
    for chunk, series in zip(chunks, fetched):
        for k, s in zip(chunk, series):
            out[k] = s
            cache.set(f"wx:{tag}:{k[0]}:{k[1]}", s, WEATHER_TTL)
    return out


def _fetch_weatherapi(key):
    """One location from WeatherAPI.com (3 days of hourly data on the free plan)."""
    data = _get_json(WEATHERAPI_URL, key=os.environ["WEATHERAPI_KEY"], q=f"{key[0]},{key[1]}",
                     days=3, aqi="no", alerts="no")
    hours = [h for day in data["forecast"]["forecastday"] for h in day["hour"]]
    start = datetime.fromtimestamp(hours[0]["time_epoch"], tz=timezone.utc)
    snow = [(h.get("snow_cm") or 0) / 2.54 for h in hours]  # cm -> inches
    # precip_in is total precipitation; while it is snowing treat it as snow, not rain.
    rain = [0.0 if sn > 0 else (h.get("precip_in") or 0) for h, sn in zip(hours, snow)]
    wind = [h.get("wind_mph") or 0 for h in hours]
    return WeatherSeries(start, wind, rain, snow)


def _weatherapi_all(keys, start_date):
    today = datetime.now(timezone.utc).date()
    if start_date > today + timedelta(days=2):
        raise ProviderError("The backup weather service only covers the next 3 days. Choose an earlier departure.")
    tag = f"wa:{today}"
    out = _cached(keys, tag)
    missing = [k for k in keys if k not in out]
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(_fetch_weatherapi, missing))
    for k, s in zip(missing, fetched):
        out[k] = s
        cache.set(f"wx:{tag}:{k[0]}:{k[1]}", s, WEATHER_TTL)
    return out


def fetch_weather(points, start_date: date, end_date: date) -> dict:
    """Hourly weather for every (lat, lon), batched, de-duplicated and cached.

    Open-Meteo is the default. Its free tier is limited per IP address, which shared
    hosting can exhaust, so if WEATHERAPI_KEY is set it is used as a fallback
    (or as the only source when WEATHER_PROVIDER=weatherapi).
    """
    keys = list(dict.fromkeys(weather_key(*p) for p in points))
    has_backup = bool(os.environ.get("WEATHERAPI_KEY"))
    if has_backup and os.environ.get("WEATHER_PROVIDER") == "weatherapi":
        return _weatherapi_all(keys, start_date)
    try:
        return _open_meteo_all(keys, start_date, end_date)
    except ProviderError:
        if not has_backup:
            raise
        return _weatherapi_all(keys, start_date)
