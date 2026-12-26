"""Road distance and driving time between a day's stops.

A straight line says little about a day on the road: Tunis, Kairouan, El Jem
and Sousse are about 130 km apart as the crow flies and more than two hours
of driving. By default the time is estimated from the straight-line distance
of each leg (roads are about 30% longer, and short legs are slower). An
estimate is always marked as one.

For measured times, point ``VOYAGENT_ROUTING_URL`` at an OSRM server you are
allowed to use. The public demo server (router.project-osrm.org) is for
non-commercial use only, so it must not be used once the site earns money.
Every measured answer is cached, at most one request is made per day of an
itinerary, and a failure falls back to the estimate.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import threading

import requests

from voyagent import storage
from voyagent.places import USER_AGENT

log = logging.getLogger(__name__)

ROUTING_URL = os.environ.get("VOYAGENT_ROUTING_URL", "").strip().rstrip("/")
REQUEST_TIMEOUT_SECONDS = 8
CACHE_TTL_SECONDS = 180 * 24 * 3600
#: OSRM accepts long routes, but a day never needs more than this.
MAX_POINTS = 12
#: Road length over straight-line length, a usual ratio between towns.
ROAD_FACTOR = 1.3
#: (legs up to this many road km, average speed in km/h)
_SPEEDS = ((10, 25), (40, 50), (math.inf, 75))

_memory: dict[str, dict] = {}
_lock = threading.Lock()


def leg_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def estimate(points: list[tuple[float, float]]) -> dict:
    """``{"km", "minutes", "estimated": True}`` worked out from straight lines."""
    km = minutes = 0.0
    for a, b in zip(points, points[1:]):
        road = leg_km(a, b) * ROAD_FACTOR
        km += road
        minutes += 60 * road / next(speed for limit, speed in _SPEEDS if road <= limit)
    # Rounded to five minutes: more precision would be made up.
    return {"km": round(km), "minutes": 5 * round(minutes / 5), "estimated": True}


def drive(points: list[tuple[float, float]]) -> dict | None:
    """Road ``{"km", "minutes"}`` through ``points`` (lat, lon) in order, with
    ``"estimated": True`` when it wasn't measured by a routing server.

    ``None`` when there are fewer than two points.
    """
    points = points[:MAX_POINTS]
    if len(points) < 2:
        return None
    if not ROUTING_URL:
        return estimate(points)
    path = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in points)
    key = hashlib.sha1(path.encode()).hexdigest()[:32]
    with _lock:
        if key in _memory:
            return _memory[key]
    cached = storage.load("route", key)
    if cached and "km" in cached:
        with _lock:
            _memory[key] = cached
        return cached
    try:
        response = requests.get(
            f"{ROUTING_URL}/route/v1/driving/{path}",
            params={"overview": "false"},
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        route = response.json()["routes"][0]
        result = {"km": round(route["distance"] / 1000), "minutes": round(route["duration"] / 60)}
    except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
        log.info("Routing unavailable: %s", type(exc).__name__)
        return estimate(points)  # not cached: the server may answer next time
    with _lock:
        _memory[key] = result
    storage.save("route", key, result, CACHE_TTL_SECONDS)
    return result


def hours_minutes(minutes: int) -> str:
    """75 -> "1 h 15 min"; 40 -> "40 min"."""
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest:02d} min" if rest else f"{hours} h"
