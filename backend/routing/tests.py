import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase

from . import analysis, providers
from .risk import HIGH, LOW, MODERATE, NO_TRAVEL, SEVERE, assess

DEP = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


class RiskRuleTests(SimpleTestCase):
    def lvl(self, wind=0, rain=0, snow=0, load=10_000):
        return assess(wind, rain, snow, load).level

    def test_wind_bands(self):
        self.assertEqual([self.lvl(w) for w in (24.9, 25, 34.9, 35, 44.9, 45, 54.9)],
                         [LOW, MODERATE, MODERATE, HIGH, HIGH, SEVERE, SEVERE])
        self.assertEqual(self.lvl(55), NO_TRAVEL)

    def test_rain_boundaries(self):
        got = [self.lvl(rain=r) for r in (0.09, 0.10, 0.25, 0.26, 0.50, 0.51, 1.00, 1.01)]
        self.assertEqual(got, [LOW, MODERATE, MODERATE, HIGH, HIGH, SEVERE, SEVERE, NO_TRAVEL])

    def test_snow_boundaries(self):
        got = [self.lvl(snow=s) for s in (0.49, 0.5, 1.0, 1.01, 2.0, 2.01, 3.0, 3.01)]
        self.assertEqual(got, [LOW, MODERATE, MODERATE, HIGH, HIGH, SEVERE, SEVERE, NO_TRAVEL])

    def test_load_rule_45_to_54_mph(self):
        self.assertEqual(self.lvl(wind=50, load=30_000), SEVERE)  # not "> 30,000"
        a = assess(50, 0, 0, 30_001)
        self.assertEqual((a.level, a.load_rule), (NO_TRAVEL, True))

    def test_load_rule_35_to_44_mph(self):
        self.assertEqual(self.lvl(wind=40, load=40_000), HIGH)
        self.assertEqual(self.lvl(wind=40, load=40_001), SEVERE)

    def test_55_mph_is_no_travel_for_any_load(self):
        self.assertEqual(self.lvl(wind=56, load=0), NO_TRAVEL)

    def test_overall_is_worst_condition(self):
        self.assertEqual(self.lvl(wind=30, rain=0.6), SEVERE)


class CheckpointTests(SimpleTestCase):
    def test_miles(self):
        self.assertEqual(analysis.checkpoint_miles(100, 25), [0, 25, 50, 75, 100])
        self.assertEqual(analysis.checkpoint_miles(110, 25), [0, 25, 50, 75, 100, 110])
        self.assertEqual(analysis.checkpoint_miles(100.4, 25)[-2:], [75, 100.4])

    def test_spans_cover_the_whole_trip(self):
        miles = analysis.checkpoint_miles(137, 10)
        self.assertAlmostEqual(sum(analysis.segment_spans(miles)), 137)


def series(start, wind=10.0, rain=0.0, snow=0.0, hours=120):
    return providers.WeatherSeries(start, [wind] * hours, [rain] * hours, [snow] * hours)


def make_routes():
    miles = lambda mi: mi * 1609.344  # noqa: E731
    return [
        {"distance_m": miles(69), "duration_s": 7200, "coords": [(0, 0), (0, 0.5), (0, 1)]},  # fastest, straight
        {"distance_m": miles(98), "duration_s": 9000, "coords": [(0, 0), (0.5, 0.5), (0, 1)]},  # north detour
        {"distance_m": miles(98), "duration_s": 9500, "coords": [(0, 0), (-0.5, 0.5), (0, 1)]},  # south detour
    ]


def fake_weather(storm):
    def fetch(points, start, end):
        base = DEP.replace(hour=0)
        return {providers.weather_key(*p): series(base, wind=50 if storm(*p) else 10) for p in points}
    return fetch


class PlanTripTests(SimpleTestCase):
    def plan(self, storm, load=42_000):
        with patch.object(providers, "get_route_options", return_value=make_routes()), \
             patch.object(providers, "fetch_weather", fake_weather(storm)):
            return analysis.plan_trip({"lat": 0, "lon": 0}, {"lat": 0, "lon": 1}, DEP, load, 10)

    def test_recommends_route_that_avoids_the_storm(self):
        # 50 mph wind over the straight road and the southern detour: only the north route is clear.
        res = self.plan(lambda lat, lon: lat < 0.1 and 0.2 < lon < 0.8)
        self.assertEqual(res["recommended_index"], 1)
        a, b = res["routes"][0], res["routes"][1]
        self.assertGreater(a["metrics"]["no_travel_miles"], 20)  # 50 mph + 42,000 lb -> No Travel
        self.assertEqual(b["metrics"]["no_travel_miles"], 0)
        self.assertIn("No Travel miles", res["recommendation"])

    def test_same_wind_is_only_severe_for_a_light_load(self):
        res = self.plan(lambda lat, lon: True, load=20_000)  # 50 mph everywhere, 20,000 lb
        self.assertEqual(res["routes"][0]["metrics"]["no_travel_miles"], 0)
        self.assertGreater(res["routes"][0]["metrics"]["severe_miles"], 60)

    def test_clear_weather_falls_back_to_fastest(self):
        res = self.plan(lambda lat, lon: False)
        self.assertEqual(res["recommended_index"], 0)
        self.assertIn("travel time", res["recommendation"])

    def test_payload_shape(self):
        res = self.plan(lambda lat, lon: False)
        r = res["routes"][0]
        self.assertEqual(len(r["checkpoints"][0]["heat"]), analysis.HEAT_HOURS + 1)
        self.assertAlmostEqual(sum(r["metrics"]["miles_by_level"].values()), r["distance_miles"], delta=0.5)
        self.assertEqual(r["checkpoints"][0]["mile"], 0)
        self.assertAlmostEqual(r["checkpoints"][-1]["mile"], r["distance_miles"], delta=0.1)
        etas = [c["eta"] for c in r["checkpoints"]]
        self.assertEqual(etas, sorted(etas))


class ViewTests(SimpleTestCase):
    def post(self, **over):
        body = {"origin": "A", "destination": "B", "departure": DEP.isoformat(), "load_lbs": 40000,
                "interval_miles": 25} | over
        with patch.object(providers, "geocode", side_effect=lambda q: {"label": q, "lat": 0, "lon": 1 if q == "B" else 0}), \
             patch.object(providers, "get_route_options", return_value=make_routes()), \
             patch.object(providers, "fetch_weather", fake_weather(lambda *_: False)):
            return self.client.post("/api/analyze/", json.dumps(body), content_type="application/json")

    def test_ok(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["routes"]), 3)

    def test_validation(self):
        self.assertEqual(self.post(load_lbs="abc").status_code, 400)
        self.assertEqual(self.post(load_lbs=999_999).status_code, 400)
        self.assertEqual(self.post(interval_miles=7).status_code, 400)
        self.assertEqual(self.post(origin="").status_code, 400)
        far = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        self.assertEqual(self.post(departure=far).status_code, 400)

    def test_provider_failure_is_502(self):
        with patch.object(providers, "geocode", side_effect=providers.ProviderError("nope")):
            resp = self.client.post("/api/analyze/", json.dumps(
                {"origin": "x", "destination": "y", "departure": DEP.isoformat(), "load_lbs": 1}),
                content_type="application/json")
        self.assertEqual(resp.status_code, 502)


class WeatherApiParsingTests(SimpleTestCase):
    def test_snow_is_converted_and_not_double_counted_as_rain(self):
        hour = lambda e, snow, precip: {"time_epoch": e, "wind_mph": 12, "snow_cm": snow, "precip_in": precip}  # noqa: E731
        payload = {"forecast": {"forecastday": [{"hour": [hour(1_800_000_000, 5.08, 0.4), hour(1_800_003_600, 0, 0.3)]}]}}
        with patch.object(providers, "_get_json", return_value=payload), patch.dict("os.environ", {"WEATHERAPI_KEY": "x"}):
            s = providers._fetch_weatherapi((1.0, 2.0))
        self.assertEqual(s.snow[0], 2.0)   # 5.08 cm = 2.0 in/hr
        self.assertEqual(s.rain[0], 0.0)   # snowing: not counted as rain
        self.assertEqual(s.rain[1], 0.3)
        self.assertEqual(s.wind, [12, 12])


class GeocodeFallbackTests(SimpleTestCase):
    def test_falls_back_when_first_service_returns_html(self):
        def fake(url, **params):
            if "nominatim" in url:
                raise providers.ProviderError("nominatim sent an unreadable reply")
            return {"features": [{"geometry": {"coordinates": [-87.63, 41.88]}}]}
        with patch.object(providers, "_get_json", side_effect=fake):
            place = providers.geocode("Chicago fallback test")
        self.assertEqual((place["lat"], place["lon"]), (41.88, -87.63))

    def test_lat_lon_needs_no_service(self):
        self.assertEqual(providers.geocode("41.8781,-87.6298")["lat"], 41.8781)
