import json
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from . import analysis, providers

MAX_LOAD_LBS = 120_000


def _bad(message, status=400):
    return JsonResponse({"error": message}, status=status)


def _place(value, name):
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, dict) and "lat" in value and "lon" in value:
        return value
    raise analysis.InputError(f"Enter the {name}.")


def _departure(value):
    try:
        dep = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise analysis.InputError("Departure must be a valid date and time.")
    dep = dep.replace(tzinfo=timezone.utc) if dep.tzinfo is None else dep.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if not now - timedelta(hours=24) <= dep <= now + timedelta(days=13):
        raise analysis.InputError("Departure must be within the next 13 days (forecast range).")
    return dep


def _load(value):
    try:
        load = float(value)
    except (TypeError, ValueError):
        raise analysis.InputError("Load weight must be a number (lb).")
    if not 0 <= load <= MAX_LOAD_LBS:
        raise analysis.InputError(f"Load weight must be between 0 and {MAX_LOAD_LBS:,} lb.")
    return load


@require_POST
def analyze(request):
    try:
        body = json.loads(request.body or b"{}")
        interval = int(body.get("interval_miles", 25))
        if interval not in analysis.ALLOWED_INTERVALS:
            raise analysis.InputError("Sampling interval must be 10, 25 or 50 miles.")
        result = analysis.plan_trip(
            _place(body.get("origin"), "origin"),
            _place(body.get("destination"), "destination"),
            _departure(body.get("departure")),
            _load(body.get("load_lbs")),
            interval,
        )
    except (ValueError, TypeError) as exc:  # includes InputError and bad JSON
        return _bad(str(exc) if isinstance(exc, analysis.InputError) else "Invalid request body.")
    except providers.ProviderError as exc:
        return _bad(str(exc), 502)
    return JsonResponse(result)


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})
