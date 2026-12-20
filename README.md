# Weather-aware truck routing

React + Django app that compares three driving routes by the weather a truck will meet,
using its **estimated arrival time at each checkpoint**, the **load weight**, and travel time.

## How it works

1. **Input**: origin, destination, departure date/time, load weight (lb), checkpoint spacing (10 / 25 / 50 mi).
2. **Routes**: OSRM returns up to 3 alternatives. If it returns fewer, sideways via-points generate extra distinct routes.
3. **Checkpoints**: every N miles along each route's geometry, plus the destination.
   ETA = departure + route duration x (miles so far / total miles). Durations are stretched by 10% (`TRUCK_SPEED_FACTOR`) because OSRM models cars.
4. **Weather**: Open-Meteo hourly wind (mph), rain (in/hr) and snowfall (in/hr). One batched, cached request covers all routes. The forecast hour nearest each ETA is used.
5. **Risk** (`backend/routing/risk.py`): each condition is classified with the brief's thresholds; the checkpoint level is the worst of the three, after the load rules:
   - wind >= 55 mph: No Travel for any load
   - 45-54 mph and > 30,000 lb: No Travel
   - 35-44 mph and > 40,000 lb: Severe
6. **Route metrics**: each checkpoint covers the road halfway to its neighbours, so miles per level add up to the route length. Average risk is mile-weighted (Low=0 ... No Travel=4).
7. **Recommendation** (`rank_key`): fewest Severe miles, then fewest High miles, then lowest average risk, then shortest time.
   Two deliberate choices: No Travel miles are compared first (a road you can't drive is worse than Severe), and mile counts are bucketed to 5 mi / average risk to 0.1 so trivial differences don't make travel time irrelevant.
8. **Heatmap**: every checkpoint also carries its risk for each hour 0-48 after departure. The slider recolours a band along each route (green to dark red, blended between levels) without any network call.

Boundary rules: wind is lower-bound inclusive (35 mph is High). Rain and snow are upper-bound inclusive (0.25 in/hr rain is Moderate, 1.00 is Severe, above 1.00 is No Travel), matching the brief's "> x" wording.

## API

`POST /api/analyze/`

```json
{ "origin": "Chicago, IL", "destination": "Denver, CO", "departure": "2026-12-21T14:00:00Z",
  "load_lbs": 42000, "interval_miles": 25 }
```

Returns `routes[]` (geometry, checkpoints with ETA / weather / level / 49-hour `heat`, metrics, summary, rank),
`recommended_index`, a plain-English `recommendation`, and `warnings`. Errors are `{ "error": "..." }` with 400 (bad input) or 502 (provider failure).

## Run locally

```bash
# backend
cd backend && pip install -r requirements.txt && python manage.py runserver

# frontend (new terminal) - proxies /api to :8000
cd frontend && npm install && npm run dev
```

Tests: `cd backend && python manage.py test` (risk boundaries, load rules, checkpoints, ranking, API validation; providers are mocked).

## Deploy (single service)

The `Dockerfile` builds the React app and serves it plus the API from Django/WhiteNoise.
On Render / Railway / Fly: create a Web Service from this repo using the Dockerfile and set
`DJANGO_SECRET_KEY` and `DJANGO_ALLOWED_HOSTS` (see `.env.example`).

## Known limits

- OSRM's public demo server is for light use; set `OSRM_URL` to your own instance or swap the provider in `providers.py`.
- Nominatim geocoding is called on submit only (its policy forbids autocomplete). Use a commercial geocoder for type-ahead.
- ETAs ignore traffic, stops and hours-of-service breaks.
- Forecast covers about 14 days; departures outside that are rejected.
