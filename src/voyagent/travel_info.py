"""Small grounded lookups a trip planner needs: typical weather for a month,
daily prayer times, and how to get between two places.

All sources are free and need no API key except transfers, which reuse the
Serper search key. Each function returns plain dicts so the web API and the
MCP server can hand them straight to clients.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from functools import lru_cache
from statistics import mean

import requests
from hijridate import Gregorian

from voyagent.places import distance_km, geocode
from voyagent.serper import SearchError, search

REQUEST_TIMEOUT_SECONDS = 20
NASA_POWER_DAILY = "https://power.larc.nasa.gov/api/temporal/daily/point"
ALADHAN_TIMINGS = "https://api.aladhan.com/v1/timings/{day}"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
#: Date formats accepted for a "start - end" travel date range.
_DATE_FORMATS = ("%d %B %Y", "%d %b %Y", "%Y-%m-%d", "%B %d, %Y", "%d/%m/%Y")
#: Longest trip for which a day-by-day calendar is generated.
_MAX_CALENDAR_DAYS = 31
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})


class LookupError_(RuntimeError):
    """A lookup failed in a way worth telling the traveller about."""


def _month_number(month: str | int) -> int:
    if isinstance(month, int) or str(month).isdigit():
        number = int(month)
    else:
        number = _MONTHS.get(str(month).strip().lower(), 0)
    if not 1 <= number <= 12:
        raise LookupError_(f"Unknown month: {month!r}. Use a name like 'December'.")
    return number


def _place(name: str):
    place = geocode(name)
    if place is None:
        raise LookupError_(f"Couldn't find {name!r} on OpenStreetMap.")
    return place


@lru_cache(maxsize=256)
def typical_weather(place: str, month: str) -> dict:
    """Typical conditions for ``month`` at ``place``, from last year's records.

    Uses the most recent complete occurrence of that month in NASA's POWER
    records (open data, no key), which is far more honest than a model
    guessing. The grid is about 50 km wide, so treat it as the area's weather.
    """
    number = _month_number(month)
    loc = _place(place)
    today = date.today()
    year = today.year if number < today.month else today.year - 1
    if number == (today.replace(day=1) - timedelta(days=1)).month:
        year -= 1  # NASA's records run a few days behind: last month may be incomplete
    last_day = calendar.monthrange(year, number)[1]
    try:
        response = requests.get(
            NASA_POWER_DAILY,
            params={
                "latitude": loc.lat,
                "longitude": loc.lon,
                "start": f"{year}{number:02d}01",
                "end": f"{year}{number:02d}{last_day}",
                "parameters": "T2M_MAX,T2M_MIN,PRECTOTCORR",
                "community": "RE",
                "format": "JSON",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        daily = response.json()["properties"]["parameter"]
        # NASA marks a missing day with -999.
        highs, lows, rain = (
            [v for v in daily[name].values() if v is not None and v > -900]
            for name in ("T2M_MAX", "T2M_MIN", "PRECTOTCORR")
        )
    except (requests.RequestException, ValueError, KeyError) as exc:
        raise LookupError_(f"Weather lookup failed: {exc}") from exc
    if not (highs and lows and rain):
        raise LookupError_("Weather lookup failed: no records for that month.")
    return {
        "place": loc.display_name,
        "month": calendar.month_name[number],
        "based_on_year": year,
        "avg_high_c": round(mean(highs), 1),
        "avg_low_c": round(mean(lows), 1),
        "coldest_night_c": round(min(lows), 1),
        "hottest_day_c": round(max(highs), 1),
        "rainy_days": sum(1 for r in rain if r >= 1.0),
        "total_rain_mm": round(sum(rain), 1),
        "source": "NASA POWER daily records (power.larc.nasa.gov)",
    }


@lru_cache(maxsize=512)
def prayer_times(place: str, day: str = "") -> dict:
    """Islamic prayer times at ``place`` on ``day`` (YYYY-MM-DD, default today).

    AlAdhan picks the calculation method used locally for those coordinates.
    """
    loc = _place(place)
    when = date.fromisoformat(day) if day else date.today()
    try:
        response = requests.get(
            ALADHAN_TIMINGS.format(day=when.strftime("%d-%m-%Y")),
            params={"latitude": loc.lat, "longitude": loc.lon},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        data = response.json()["data"]
    except (requests.RequestException, ValueError, KeyError) as exc:
        raise LookupError_(f"Prayer-time lookup failed: {exc}") from exc

    keep = ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")
    return {
        "place": loc.display_name,
        "date": when.isoformat(),
        "times": {k: data["timings"][k] for k in keep},
        "hijri_date": data["date"]["hijri"]["date"],
        "method": data["meta"]["method"]["name"],
        "source": "AlAdhan prayer times API (aladhan.com)",
    }


@lru_cache(maxsize=256)
def halal_places(place: str, radius_m: int = 4000, limit: int = 10) -> dict:
    """Restaurants and cafés tagged halal on OpenStreetMap around ``place``.

    Coverage varies: in Muslim-majority countries most food is halal and few
    places carry the tag, so an empty list doesn't mean there is none.
    """
    from voyagent import storage
    from voyagent.places import USER_AGENT

    loc = _place(place)
    cache_key = f"{round(loc.lat, 2)}_{round(loc.lon, 2)}_{int(radius_m)}".replace(".", "p").replace("-", "m")
    cached = storage.load("halal", cache_key)
    if cached:
        return cached
    query = (
        "[out:json][timeout:20];"
        f'nwr["diet:halal"~"^(yes|only)$"]["amenity"~"^(restaurant|cafe|fast_food)$"]'
        f"(around:{int(radius_m)},{loc.lat},{loc.lon});out center {int(limit)};"
    )
    try:
        response = requests.post(
            OVERPASS_URL,
            data={"data": query},
            headers={"User-Agent": USER_AGENT},
            timeout=30,  # public Overpass servers are often slow
        )
        response.raise_for_status()
        elements = response.json().get("elements", [])
    except (requests.RequestException, ValueError) as exc:
        raise LookupError_(f"Halal lookup failed: {exc}") from exc
    places = []
    for e in elements:
        tags = e.get("tags") or {}
        name = tags.get("name:en") or tags.get("name")
        if name:
            places.append({"name": name, "kind": tags.get("amenity", ""), "cuisine": tags.get("cuisine", "")})
    result = {
        "place": loc.display_name,
        "halal_places": places[:limit],
        "source": "OpenStreetMap diet:halal tags (overpass-api.de)",
    }
    storage.save("halal", cache_key, result, 30 * 24 * 3600)
    return result


def transfer_options(origin: str, destination: str) -> dict:
    """How travellers get from ``origin`` to ``destination``.

    Returns the straight-line distance plus the top web results about trains,
    buses, shared taxis and flights, so the caller can summarise real options
    with their sources rather than inventing schedules.
    """
    a, b = _place(origin), _place(destination)
    try:
        results = search(f"{origin} to {destination} train bus louage taxi how to get duration price")
    except SearchError as exc:
        raise LookupError_(str(exc)) from exc
    return {
        "origin": a.display_name,
        "destination": b.display_name,
        "straight_line_km": round(distance_km(a, b)),
        "sources": [
            {"title": r.get("title", ""), "link": r.get("link", ""), "snippet": r.get("snippet", "")}
            for r in results[:5]
        ],
        "note": "Road distance is usually 20-40% longer than the straight line.",
    }


def parse_date_range(travel_dates: str) -> tuple[date, date] | None:
    """Parse "10 December 2026 - 14 December 2026" (and similar) into dates.

    Returns ``None`` for free-form ranges like "15 June - 22 June", where the
    agents fall back to search instead of a computed calendar.
    """
    parts = [p.strip() for p in travel_dates.replace("–", "-").split(" - ")]
    if len(parts) != 2:
        return None
    for fmt in _DATE_FORMATS:
        try:
            start, end = (datetime.strptime(p, fmt).date() for p in parts)
        except ValueError:
            continue
        return (start, end) if start <= end else None
    return None


def trip_calendar(start: date, end: date) -> str:
    """One line per trip day with its weekday, e.g. "Day 1: Thursday 10 December 2026".

    Models often get weekdays wrong, and weekly closing days depend on them.
    """
    days = min((end - start).days + 1, _MAX_CALENDAR_DAYS)
    return "\n".join(
        f"Day {i + 1}: {start + timedelta(days=i):%A %d %B %Y}" for i in range(days)
    )


def ramadan_days(start: date, end: date) -> list[date]:
    """The trip days that fall in Ramadan (the calculated Umm al-Qura calendar).

    Local start dates can differ by a day where the month begins on moon sighting.
    """
    days, current = [], start
    while current <= end:
        if Gregorian(current.year, current.month, current.day).to_hijri().month == 9:
            days.append(current)
        current += timedelta(days=1)
    return days


def calendar_facts(travel_dates: str) -> str:
    """Computed facts about the trip dates for the agents: weekdays and Ramadan.

    Returns "" when the dates can't be parsed; lookup failures degrade to a note
    asking the agent to verify with search instead.
    """
    parsed = parse_date_range(travel_dates)
    if parsed is None:
        return ""
    start, end = parsed
    lines = ["Trip calendar (computed, trust these weekdays):", trip_calendar(start, end)]
    try:
        ramadan = ramadan_days(start, end)
    except (ValueError, OverflowError):  # a date outside the calendar's range
        lines.append("Ramadan: could not be checked; verify with search if relevant.")
    else:
        if ramadan:
            lines.append(
                f"Ramadan: the trip overlaps Ramadan on {len(ramadan)} day(s), "
                f"{ramadan[0]:%d %B} to {ramadan[-1]:%d %B %Y} "
                "(calculated; local start may differ by a day)."
            )
        else:
            lines.append("Ramadan: the trip does not fall in Ramadan.")
    return "\n".join(lines)
