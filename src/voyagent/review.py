"""Itinerary check: read any trip plan and test it against the real world.

The plan can come from anywhere: ChatGPT, Gemini, a blog, a friend, or
TripCorrect's own planner. One small model call lists the places it names, day by
day. Everything after that is looked up, not generated:

1. every place is searched on OpenStreetMap, near the town the plan puts it in;
2. a place found far from that town, and not on that day's road, is flagged
   (wrong place, or a long detour);
3. sights get their weekly closing days (OpenStreetMap, or published hours
   found by search), and a visit on a closed weekday is flagged;
4. the driving a day needs and the number of sights in it are measured against
   what a day can hold.

A finished report can be checked again (:func:`recheck`) with new dates or
closer to departure, without reading the itinerary a second time.

The result says what was checked and what was not, in counts, so the page
never claims more than the check did.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, fields
from datetime import date, timedelta
from difflib import SequenceMatcher
from itertools import combinations
from textwrap import dedent
from typing import Callable

from voyagent import config, holidays, hours, report_text, routes, storage
from voyagent.llm import complete, complete_json
from voyagent.places import CONNECTORS, DESCRIBING_WORDS, NEAR_KM, Place, find_town
from voyagent.places import fold as _fold
from voyagent.places import geocode, verify_place
from voyagent.plan_text import split_days
from voyagent.serper import SearchError, search
from voyagent.travel_info import parse_date_range, ramadan_days

log = logging.getLogger(__name__)

MAX_TEXT_CHARS = 14000
MAX_STOPS = 28
MAX_STOPS_PER_DAY = 8
MAX_DAYS = 21
#: Sights whose closing days are searched for (each may cost a search credit).
#: Those already known, from our list or from the map, don't count.
MAX_HOURS_LOOKUPS = 8
#: Places missing from the map that are then looked for on the web (one
#: search each), to tell "real but unmapped" from "no trace anywhere".
MAX_WEB_LOOKUPS = 8
#: A place this far from the day's town is a detour or the wrong place,
#: unless it is on the road to or from the towns of the nights around it.
FAR_KM = NEAR_KM
#: How much longer than the direct road the way through a place may be, as a
#: share of that road, for the place to count as "on the way".
ON_THE_WAY_SHARE = 0.75
#: A stop further than this from everything else in its day says the map found
#: another place of that name, so no driving time is built on it.
OUTLIER_KM = 200
#: Days whose stops are at least this far apart get a real driving time.
ROUTE_FROM_KM = 30
#: Minutes of driving in one day before the day is "long".
LONG_DRIVE_MINUTES = 120
#: The same for a day that ends in another town, where a few hours on the road
#: are the point. 4 h 30 is what EU rules let a professional driver do without
#: a break; Tunis to Kairouan by way of Dougga, a classic tour day, is under it.
LONG_TRANSFER_MINUTES = 270
#: A town this close to the first or last stop adds nothing to the day's route.
SAME_TOWN_KM = 15
#: Sights in one day before the day is "packed".
PACKED_SIGHTS = 6

_KINDS = {"sight", "food", "area", "stay"}
_MOSQUE = re.compile(r"mosque|mosquée|mosquee|masjid|camii|جامع|مسجد", re.IGNORECASE)
#: The sights that close one day a week more often than not: searched first.
_MUSEUM = re.compile(r"mus[eé]e|museum|museo|palace|palais|palazzo|galler|galerie|متحف|قصر", re.IGNORECASE)
#: Streets of shops, which never close as a whole.
_SHOP_STREETS = re.compile(r"\b(?:medina|souks?|old (?:town|city)|vieille ville|quarter|quartier|district)\b")
#: What has no opening days: dunes, lakes, villages, streets.
_ALWAYS_OPEN = {"natural", "place", "waterway", "highway", "landuse"}
#: Countries where Ramadan changes opening hours and daytime dining.
_RAMADAN_COUNTRIES = {
    "ma", "dz", "tn", "ly", "eg", "sd", "mr", "sa", "ae", "qa", "kw", "bh", "om", "ye",
    "jo", "ps", "sy", "iq", "ir", "tr", "az", "uz", "tm", "tj", "kg", "kz", "af", "pk",
    "bd", "mv", "id", "my", "bn", "sn", "ml", "ne", "gm", "gn", "so", "dj", "km", "lb",
}
# What a restaurant or a sight can't be: a "Dar Zarrouk" that turns out to be
# a wine shop is a different business with the same name.
_NOT_FOOD = {"highway", "boundary", "place", "natural", "waterway", "landuse", "railway", "office"}
_FOOD_SHOPS = {"bakery", "pastry", "confectionery", "coffee", "tea", "deli", "ice_cream"}
_NOT_SIGHT = {"shop", "office", "craft"}
_NOT_STAY = {"highway", "boundary", "waterway", "railway"}

# With the describing words, what is left of a phrase that names nothing: "a
# typical restaurant", "4-star hotel", "sand dunes". There is nothing to look up.
_NAMELESS = DESCRIBING_WORDS | CONNECTORS | {
    "restaurant", "restaurants", "cafe", "cafes", "hotel", "hotels", "camp", "campsite", "campement",
    "bivouac", "auberge", "lunch", "dinner", "star", "stars", "etoile", "etoiles", "luxe", "luxury", "hot", "spring",
    "springs", "source", "sources", "chaude", "chaudes", "thermale", "thermales", "sand", "salt",
    "sel", "spice", "spices", "epices", "crafts", "artisanat", "artisanal", "centre", "center", "downtown", "beachfront",
    "seafood", "poisson", "poissons", "fish",
}
_NO_TOWN = {"various", "multiple", "several", "en route", "on the road", "divers", "plusieurs", "none", "n a"}
_DAY_HEADING = re.compile(r"\b(?:day|jour|j|tag|d[ií]a|giorno)\s*0?(\d{1,2})\b", re.IGNORECASE)

# Sights known for timed tickets that sell out: a visit planned without a
# booking often doesn't happen. Matched on accent-free lower-case names. Kept
# short on purpose: only places where "book ahead" is long-standing advice.
_BOOK_AHEAD = (
    "alhambra", "nasrid", "sagrada familia", "park guell", "casa batllo", "last supper",
    "cenacolo", "santa maria delle grazie", "anne frank", "vatican museums", "sistine chapel",
    "colosseum", "colosseo", "uffizi", "accademia gallery", "galleria dell accademia",
    "eiffel tower", "tour eiffel", "louvre", "neuschwanstein", "machu picchu", "burj khalifa",
    "ghibli museum", "teamlab", "statue of liberty", "jardin majorelle", "majorelle garden",
    "van gogh museum", "borghese",
)

# Progress callback: (done, total, label of the place being checked).
Progress = Callable[[int, int, str], None]


class ReviewError(RuntimeError):
    """The text couldn't be read as an itinerary; the message is for the user."""


@dataclass
class Stop:
    day: int
    name: str
    kind: str = "sight"
    city: str = ""  # the town the plan puts it in: the day's, unless the text says another
    # found: on the map near the day's town   far: on the map, far from it
    # web: not on the map, but the web knows it   no_trace: neither
    # not_found: not on the map (web not searched)
    status: str = "unchecked"
    web_source: str = ""  # a page that mentions it, when status is "web"
    lat: float | None = None
    lon: float | None = None
    osm_url: str = ""
    where: str = ""  # the town the map puts it in
    distance_km: int | None = None  # from the day's town
    hours: str = ""
    closed_days: list[str] = field(default_factory=list)
    hours_source: str = ""
    hours_status: str = ""  # ok | unverified | "" (not looked up)
    local_name: str = ""  # the name used locally, tried when the first isn't found
    moved_from: int | None = None  # the day it was on before a closed-day fix
    map_name: str = ""  # the bare name, tried first: "Chenini" for "the Berber village of Chenini"
    standalone: bool = False  # a town or site of its own, not a stop inside the day's town
    town_said: bool = False  # the plan itself names the town in ``city`` for this stop


@dataclass
class Issue:
    level: str  # problem | warning | note
    kind: str
    title: str
    detail: str = ""
    day: int | None = None
    stop: str = ""
    source: str = ""


# --- Reading the itinerary -------------------------------------------------------


def _extract(text: str, destination: str) -> dict:
    hint = f"The trip is to {destination}." if destination else ""
    prompt = dedent(
        f"""
        Below is a trip itinerary. {hint} List the specific, named places it
        sends the traveller to, day by day, in the order they are visited.

        Rules:
        - "name": copy each place name EXACTLY as written (keep its language).
        - "map": the name to type into a map to find it: the proper name alone,
          in its usual spelling, without describing words. "the Berber village
          of Chenini" -> "Chenini"; "Roman site of Dougga" -> "Dougga"; "the
          pretty village of Sidi Bousaid" -> "Sidi Bou Said". Keep words that
          are part of the name ("Bardo Museum", "Great Mosque of Kairouan").
          Never swap it for a different place.
        - "local": another name a map may have the same place under, if you know
          one: its name in the local language, or in the language of the signs
          there (e.g. "Bassins des Aghlabides" for "Aghlabid Basins", "Musée
          archéologique de Sousse" for "Sousse Archaeological Museum");
          otherwise "".
        - "town": the town the ITINERARY puts this place in, even if you think
          that is wrong. On a day that goes through several towns it is the
          town of that stop, not where the day ends. "" if it isn't said.
        - Only specific named places: a museum, monument, site, market, park,
          neighbourhood, town, restaurant, café, hotel. Skip anything without a
          name of its own ("a local café", "a typical restaurant", "4-star
          hotel", "the camp", "the beach", "sand dunes", "the hot spring") and
          skip airports, stations and transport.
        - Skip places mentioned only as an alternative, a Plan B, or as closed.
          When a day offers a choice ("Option 1 ... Option 2 ...", "or"), list
          the places of the first choice only.
        - "kind": "sight" (museum, monument, site, market, garden, attraction,
          a mosque or church that is visited), "food" (restaurant, café, bar),
          "area" (neighbourhood, street, square, beach, oasis, or a whole town
          or village), or "stay" (hotel, riad, hostel, camp).
        - "city": the ONE town or city where that day mostly takes place. For a
          day trip, the town visited. Always a single real town, never
          "various" or two names.
        - "night": the town where the traveller sleeps at the end of that day,
          if the itinerary says or clearly implies it; otherwise "".
        - At most {MAX_STOPS_PER_DAY} places per day, the most important first
          but kept in visiting order. If the text has no days, use day 1.
        - "destination": the main city or region of the whole trip, with its
          country, e.g. "Tunis, Tunisia".
        - "start_date": the first day as YYYY-MM-DD only if the text states the
          dates with a year; otherwise "".

        Return JSON only:
        {{"destination": "...", "start_date": "", "days": [
          {{"day": 1, "city": "...", "night": "", "stops": [
            {{"name": "...", "map": "...", "local": "", "town": "", "kind": "sight"}}]}}]}}

        Itinerary:
        {text[:MAX_TEXT_CHARS]}
        """
    ).strip()
    # The fast main model first: a traveller is waiting on this call.
    return complete_json(prompt, model=config.discovery_model(), max_tokens=6000)


def _one_town(value) -> str:
    """A single town name: "Kairouan / Tozeur" is where the day ends, Tozeur."""
    town = re.split(r"\s*(?:/|→|->|>)\s*|\s+[–—-]\s+", str(value or "").strip())[-1].strip()
    return "" if _fold(town) in _NO_TOWN else town


def _day_texts(text: str) -> dict[int, str]:
    """The itinerary's text for each day, folded; empty when it has no day headings."""
    marks = list(_DAY_HEADING.finditer(text))
    found: dict[int, str] = {}
    for mark, following in zip(marks, marks[1:] + [None]):
        part = text[mark.start():following.start() if following else len(text)]
        number = int(mark.group(1))
        found[number] = f"{found.get(number, '')} {_fold(part)}"
    return found


def _says(text: str, name: str) -> bool:
    return f" {_fold(name)} " in f" {text} "


def _words(*names: str) -> set[str]:
    return {w for name in names for w in _fold(name).split()}


def _own_words(name: str, *towns: str) -> set[str]:
    """What is left of a name without describing words and the towns around it."""
    return {w for w in _words(name) - _NAMELESS - _words(*towns) if not w.isdigit()}


def _map_name(name: str, proposed: str, *towns: str) -> str:
    """The model's shorter name for a place, when it is still the same place.

    "Blue Palace of Kairouan" must not be confirmed by finding Kairouan, so
    unless the original was no more than a description of the town, the
    proposed name has to say more than the town.
    """
    if not proposed or _fold(proposed) == _fold(name):
        return ""
    return proposed if _own_words(proposed, *towns) or not _own_words(name, *towns) else ""


def _parse_days(data: dict, destination: str, max_stops: int,
                text: str = "") -> tuple[list[dict], list[Stop], bool]:
    """Normalise the model's answer into day records and stops.

    ``text`` is the itinerary: a town the model gives for a stop or a night is
    kept only when the itinerary names it too, for that day.
    """
    whole, day_texts = _fold(text), _day_texts(text)
    days: list[dict] = []
    stops: list[Stop] = []
    raw_days = [d for d in data.get("days") or [] if isinstance(d, dict)][:MAX_DAYS]
    per_day_stops: list[list[Stop]] = []
    trimmed = False
    for index, raw in enumerate(raw_days, 1):
        try:
            number = int(raw.get("day") or index)
        except (TypeError, ValueError):
            number = index
        city = _one_town(raw.get("city"))
        night = _one_town(raw.get("night"))
        if whole and night and _fold(night) != _fold(city) and not _says(whole, night):
            night = ""
        days.append({"number": number, "city": city, "night": night})
        said = day_texts.get(number, whole)
        seen: set[str] = set()
        kept: list[Stop] = []
        for entry in raw.get("stops") or []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            key = name.lower()
            if not name or key in seen or key == destination.lower():
                continue
            if key == city.lower() and str(entry.get("kind") or "").lower() != "sight":
                continue  # the day's town, not a stop in it; a site ("Dougga") is both
            seen.add(key)
            if len(kept) >= MAX_STOPS_PER_DAY:
                trimmed = True
                continue
            kind = str(entry.get("kind") or "sight").lower()
            local = str(entry.get("local") or "").strip()
            town = _one_town(entry.get("town"))
            town_said = bool(town) and (not said or _says(said, town))
            if not town_said:
                town = city
            standalone = _fold(town) in (_fold(name), _fold(str(entry.get("map") or ""))) and town != city
            if standalone:
                town = city  # it is its own town: near the day's is where to look for it
            kept.append(Stop(
                day=number, name=name[:120], kind=kind if kind in _KINDS else "sight", city=town,
                local_name=local[:120] if local.lower() != key else "",
                map_name=_map_name(name, str(entry.get("map") or "").strip()[:120], town, city),
                standalone=standalone, town_said=town_said and not standalone,
            ))
        per_day_stops.append(kept)
    # Over budget: drop the last place of the fullest day until it fits, so a
    # long trip is still checked from its first day to its last.
    while sum(len(d) for d in per_day_stops) > max_stops:
        max(per_day_stops, key=len).pop()
        trimmed = True
    stops = [stop for day_stops in per_day_stops for stop in day_stops]
    return days, stops, trimmed


# --- Checking against the map ------------------------------------------------------


def _plausible(kind: str, place: Place) -> bool:
    if kind == "food":
        if place.category == "shop":
            return place.osm_type in _FOOD_SHOPS
        return place.category not in _NOT_FOOD
    if kind == "sight":
        return place.category not in _NOT_SIGHT
    if kind == "stay":  # finding the town doesn't confirm the hotel
        return place.category not in _NOT_STAY and not place.is_city and place.is_spot
    return True


Point = tuple[float, float]


def _point(place: Place | None) -> Point | None:
    return (round(place.lat, 2), round(place.lon, 2)) if place is not None and place.is_spot else None


class _Towns:
    """The towns of one trip, each looked up once, in the trip's own country."""

    def __init__(self, destination: str):
        self.home = geocode(destination) if destination else None
        self.country = self.home.country_code if self.home else ""
        self._known: dict[str, Place | None] = {}

    def find(self, name: str, along: tuple[Point, ...] = ()) -> Place | None:
        key = _fold(name)
        if not key:
            return None
        if key not in self._known:
            self._known[key] = find_town(name, self.country, along)
        return self._known[key]


def _set_missing_town(day: dict, stops: list[Stop], towns: _Towns, along: tuple[Point, ...]) -> None:
    """Set a day that names no town in the first town or village it visits, so
    that the others are looked for around it: there are two villages called
    Chenini, and the one meant is the one near Douiret."""
    today = [s for s in stops if s.day == day["number"]]
    for stop in today:
        if stop.kind == "area" and _point(towns.find(stop.name, along)):
            day["city"] = stop.name
            for other in today:
                other.city = other.city or stop.name
            return


def _route(days: list[dict], stops: list[Stop], towns: _Towns) -> list[tuple[Point, ...]]:
    """For each day, the towns it starts from, is set in and ends in.

    Also gives the day records their positions, which a later recheck reuses.
    """
    routes_by_day = []
    before: Point | None = None
    for day in days:
        along = (before,) if before else ()
        if not day["city"]:
            _set_missing_town(day, stops, towns, along)
        town = towns.find(day["city"], along)
        if _point(town):
            day["lat"], day["lon"] = town.lat, town.lon
            along += (_point(town),)
        night = towns.find(day.get("night", ""), along)
        if _point(night):
            day["night_lat"], day["night_lon"] = night.lat, night.lon
        points = [p for p in (before, _point(town), _point(night)) if p]
        routes_by_day.append(tuple(dict.fromkeys(points)))
        before = _point(night) or _point(town) or before
    return routes_by_day


def _names(stop: Stop) -> list[str]:
    """What to look a stop up as, the likeliest name first."""
    order = [stop.map_name, stop.name, stop.local_name]
    town = _words(stop.city)
    if town & _words(stop.local_name) and not town & _words(stop.name):
        # "Musée archéologique de Sousse" says which "Archaeological Museum".
        order = [stop.map_name, stop.local_name, stop.name]
    names: dict[str, str] = {}
    for name in order:
        if name:
            names.setdefault(_fold(name), name)
    return list(names.values())


def _locate(stop: Stop, destination: str, towns: _Towns, along: tuple[Point, ...] = (),
            day_city: str = "") -> Place | None:
    """Find a stop on the map; whether it is too far is :func:`_mark_far`'s call."""
    near = stop.city or destination
    anchor = towns.find(stop.city, along)
    if anchor is None and day_city:
        near, anchor = day_city, towns.find(day_city, along)
    if anchor is None:
        near, anchor = destination or near, towns.home
    points = tuple(p for p in (_point(anchor), *along) if p)
    best: Place | None = None
    for name in _names(stop):
        place = verify_place(name, near, anchor=anchor, along=along)
        if place is not None and not _plausible(stop.kind, place):
            # Same name, different business: look again without the local preference.
            wider = geocode(name, anchor.country_code if anchor else "")
            place = wider if wider is not None and _plausible(stop.kind, wider) else None
        if place is None:
            continue
        best = best or place
        if not points or _on_the_way((place.lat, place.lon), points):
            best = place
            break  # it fits the day: no need for the other names
    if best is None:
        stop.status = "not_found"
        return None
    stop.lat, stop.lon, stop.osm_url = best.lat, best.lon, best.osm_url
    stop.where = best.locality
    stop.status = "found"
    stop.standalone = stop.standalone or (best.is_city and _fold(best.name) in map(_fold, _names(stop)))
    return best


def _on_the_way(point: Point, road: tuple[Point, ...]) -> bool:
    """Whether a place is near one of the day's towns, or not far off the road
    between two of them."""
    if any(routes.leg_km(p, point) <= FAR_KM for p in road):
        return True
    for start, end in combinations(road, 2):
        direct = routes.leg_km(start, end)
        detour = routes.leg_km(start, point) + routes.leg_km(point, end) - direct
        if direct > FAR_KM and detour <= max(FAR_KM, ON_THE_WAY_SHARE * direct):
            return True
    return False


def _mark_far(days: list[dict], stops: list[Stop], towns: _Towns) -> None:
    """Flag places that are neither in the town the plan says nor on the day's road.

    A meal or a bed is held to the visits just before and after it: on a drive
    from Tunis to Kairouan, lunch between two visits in Kairouan can't be in
    Tunis, though Tunis is where the day began. With no visit on one side, the
    day's start or end stands in, unless the plan says which town it is in.
    """
    before: Point | None = None
    for day in days:
        town = _point(towns.find(day["city"]))
        night = _point(towns.find(day.get("night", "")))
        start, end = before or town, night or town
        before = night or town or before
        today = [s for s in stops if s.day == day["number"]]
        for index, stop in enumerate(today):
            if stop.lat is None:
                continue
            here, limit = (stop.lat, stop.lon), FAR_KM
            own = _point(towns.find(stop.city))
            if own is None:
                own = town
                if _fold(stop.city) != _fold(day["city"]):
                    # The plan puts it in a place the map doesn't know, so it
                    # does say it is out of town: only a big gap is an error.
                    limit = 2 * FAR_KM
            if own is None:
                continue
            km = routes.leg_km(own, here)
            stop.distance_km = round(km)
            if own is town:
                stop.city = day["city"]  # the town the distance is from
            if km <= limit:
                continue
            if stop.kind in ("food", "stay"):
                visits = [(i, (s.lat, s.lon)) for i, s in enumerate(today)
                          if s.lat is not None and s.kind not in ("food", "stay")]
                last = next((p for i, p in reversed(visits) if i < index), None if stop.town_said else start)
                following = next((p for i, p in visits if i > index), None if stop.town_said else end)
                fits = any(p and routes.leg_km(p, here) <= FAR_KM for p in (last, following))
            else:
                road = tuple(p for p in (start, town, end) if p)
                fits = _on_the_way(here, road)
                if not fits and stop.standalone:
                    # The plan goes to that town or site on purpose; how long
                    # the road is, is the driving time's to say. Unless nothing
                    # else is even near: then it's another place of that name.
                    others = [(s.lat, s.lon) for s in today if s.lat is not None and s is not stop]
                    fits = any(routes.leg_km(p, here) <= OUTLIER_KM for p in (*road, *others))
            if not fits:
                stop.status = "far"


def _nameless(stop: Stop, day_city: str, destination: str) -> bool:
    """Whether the plan describes a place without naming one ("4-star hotel")."""
    towns = (stop.city, day_city, destination)
    return bool(_words(stop.name) - _words(*towns)) and not _own_words(stop.name, *towns)


def _web_query(stop: Stop, destination: str) -> str:
    return f'"{stop.map_name or stop.name}" {stop.city or destination}'.strip()


def _warm(query: str) -> None:
    """Run a search now so its answer is cached when it is needed."""
    try:
        search(query)
    except SearchError:
        pass


def _near_spelling(name: str, page: str) -> bool:
    """Whether a page has ``name`` with a letter or so changed: "Chak Wek" for
    "Chak Wak". Both are accent-free lower case."""
    words, size = page.split(), len(name.split())
    return len(name) >= 6 and any(
        SequenceMatcher(None, name, " ".join(words[i:i + size])).ratio() >= 0.85
        for i in range(len(words) - size + 1)
    )


def _pages_naming(stop: Stop, query: str, destination: str, *, in_place: bool = False) -> list[dict]:
    """The results of a web search that name ``stop``; with ``in_place``, only
    those that also name its town or the trip's destination."""
    town = _fold(stop.city or destination)
    around = [town, _fold(destination or stop.city)]
    wanted = [w for w in map(_fold, _names(stop)) if w]
    pages = [(r, _fold(f"{r.get('title', '')} {r.get('snippet', '')}")) for r in search(query)]
    hits = [r for r, page in pages if any(w in page for w in wanted) and (not in_place or any(a in page for a in around))]
    if len(hits) < 2:
        # A typo in the plan is not an invented place, if the pages that
        # spell it differently are about the same town.
        hits = [r for r, page in pages if town in page and any(_near_spelling(w, page) for w in wanted)]
    return hits


def _web_trace(stops: list[Stop], destination: str) -> None:
    """Look on the web for places the map doesn't have.

    OpenStreetMap misses real places (and has them under local names), so
    "not on the map" alone proves little. A place that neither the map nor a
    web search knows is the one worth a strong warning. Sights first: they
    are what a day is built around.
    """
    missing = [s for s in stops if s.status == "not_found"]
    missing.sort(key=lambda s: 0 if s.kind in ("sight", "area") else 1)
    for stop in missing[:MAX_WEB_LOOKUPS]:
        try:
            hits = _pages_naming(stop, _web_query(stop, destination), destination)
            if len(hits) < 2:
                # The search now and then returns nothing for a place it knows.
                # Ask again in other words before saying there is no trace.
                again = " ".join(dict.fromkeys(filter(None, (stop.name, stop.city, destination))))
                hits = _pages_naming(stop, again, destination, in_place=True)
        except SearchError:
            return  # search is down or out of budget: leave them "not found"
        if len(hits) >= 2:
            stop.status, stop.web_source = "web", hits[0].get("link", "")
        else:
            stop.status = "no_trace"


def _hours_name(stop: Stop) -> str:
    """The name to look closing days up by, the fuller of the two we have.

    "Sousse Archaeological Museum" rather than "Archaeological Museum", but
    "site archéologique de Carthage" rather than "Carthage", which would give
    the site the closing day of Carthage's museum.
    """
    return stop.map_name if _words(stop.map_name) > _words(stop.name) else stop.name


def _hours_known(stop: Stop, place: Place | None, city: str) -> bool:
    """Whether a sight's closing days are at hand, without a web search."""
    return (
        hours.closed_days.lookup(_hours_name(stop), place.country_code if place else "") is not None
        or (place is not None and hours.osm_closed_days(place.opening_hours) is not None)
        or bool(storage.load("hours", hours._cache_key(_hours_name(stop), city)))
    )


def _check_hours(stops: list[Stop], located: dict[str, Place], destination: str) -> None:
    """Weekly closing days for the sights that were found, on the map or on
    the web: a museum closes on Mondays whether or not it is mapped."""
    located = {**{s.name: None for s in stops if s.status == "web"}, **located}
    by_city: dict[str, list[hours.PlaceCheck]] = {}
    chosen: dict[str, hours.PlaceCheck] = {}
    searches = 0
    # Museums first: on a long tour the limit must not fall on the one that
    # closes on Mondays because it comes last.
    for stop in sorted(stops, key=lambda s: not _MUSEUM.search(s.name)):
        if stop.kind != "sight" or stop.name not in located or stop.name in chosen:
            continue
        place = located[stop.name]
        if not _hours_known(stop, place, stop.city or destination):
            if (place is not None and place.category in _ALWAYS_OPEN) or searches >= MAX_HOURS_LOOKUPS:
                continue
            searches += 1
        check = hours.PlaceCheck(name=_hours_name(stop), days=[stop.day], on_map=place is not None,
                                 osm_url=stop.osm_url, lat=stop.lat, lon=stop.lon)
        chosen[stop.name] = check
        by_city.setdefault(stop.city or destination, []).append(check)

    by_name = {check.name: located[name] for name, check in chosen.items()}

    def look_up(city: str) -> None:
        try:
            # The main model: closing days are the finding people act on,
            # and the small fast model reads fewer of them out of the snippets.
            hours._lookup(by_city[city], city, by_name, config.litellm_model())
        except Exception as exc:  # hours are a bonus; the map check still stands
            log.warning("Hours lookup failed for %s: %s", city, exc)

    # A tour goes through several towns, each its own model call.
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(look_up, by_city))
    for stop in stops:
        check = chosen.get(stop.name)
        if check is None or stop.kind != "sight":
            continue
        stop.hours, stop.closed_days = check.hours, list(check.closed_days)
        stop.hours_source = check.source
        stop.hours_status = "ok" if check.status == "ok" else "unverified"


# --- Turning what was found into findings --------------------------------------------


def _day_dates(days: list[dict], start: date | None) -> None:
    for day in days:
        when = start + timedelta(days=day["number"] - 1) if start else None
        day["date"] = when.isoformat() if when else ""
        day["weekday"] = f"{when:%A}" if when else ""


def _day_road(days: list[dict], index: int, stops: list[Stop]) -> tuple[list[Point], list[str], bool]:
    """The points a day's driving goes through, their names, and whether the
    day ends in another town than it starts from.

    The last day of a trip has no night: it ends in the town it is set in. Any
    other day whose night is unknown, or is one the map can't place ("in the
    south"), ends at its last stop: a drive back would be a guess.
    """
    day = days[index]
    before = days[index - 1] if index and days[index - 1]["number"] == day["number"] - 1 else {}

    def spot(record: dict, kind: str = "") -> Point | None:
        lat, lon = record.get(f"{kind}lat"), record.get(f"{kind}lon")
        return (lat, lon) if lat is not None and lon is not None else None

    town, slept, sleeps = spot(day), spot(before, "night_"), spot(day, "night_")
    path = [
        s for s in stops
        if s.day == day["number"] and s.lat is not None
        and not (s.status == "far" and s.kind in ("food", "stay"))
    ]
    # A lone place at the other end of the country is already reported as far;
    # it is more likely another place of that name than a drive to make.
    around = [p for p in (town, slept, sleeps) if p]
    path = [
        s for s in path
        if s.status != "far" or any(
            routes.leg_km(p, (s.lat, s.lon)) <= OUTLIER_KM
            for p in around + [(o.lat, o.lon) for o in path if o is not s]
        )
    ]
    points = [(s.lat, s.lon) for s in path]
    names = [s.name for s in path]
    is_last = index == len(days) - 1
    ends = sleeps or (points[-1] if points and (day.get("night") or not is_last) else town)
    transfer = bool(slept and ends and routes.leg_km(slept, ends) >= ROUTE_FROM_KM)
    if transfer:
        if not points or routes.leg_km(slept, points[0]) > SAME_TOWN_KM:
            points.insert(0, slept)
            names.insert(0, before["night"])
        if routes.leg_km(ends, points[-1]) > SAME_TOWN_KM:
            points.append(ends)
            names.append(day["night"] if sleeps else day["city"])
    elif points and town and all(s.status == "far" for s in path):
        # Everything found that day is far from its town, which is on the
        # road too: count it once, at the nearer end of the route.
        at_start = routes.leg_km(town, points[0]) < routes.leg_km(town, points[-1])
        points.insert(0 if at_start else len(points), town)
        names.insert(0 if at_start else len(names), day["city"])
    return points, names, transfer


def _main_days(stop: Stop) -> list[str]:
    """The one or two days a weekly market is held, when that is what its
    closing days amount to."""
    return [d for d in hours.WEEKDAYS if d not in stop.closed_days] if len(stop.closed_days) >= 5 else []


def _closing_day_is_sure(stop: Stop, country: str) -> bool:
    """Whether a closing day is solid enough to call the visit a mistake.

    It is when it comes from our sourced list or the map, or when the place is
    of the kind that closes one day a week. For a ruin or a garden, one web
    page may be talking about the museum next door.
    """
    return bool(
        _MUSEUM.search(f"{stop.name} {stop.map_name}")
        or stop.hours_source == "OpenStreetMap"
        or hours.closed_days.lookup(stop.name, country)
    )


def _issues(days: list[dict], stops: list[Stop], start: date | None, halal: bool,
            country: str, lang: str = "en") -> list[Issue]:
    found: list[Issue] = []
    by_day = {d["number"]: d for d in days}

    def add(level: str, kind: str, key: str, day: int | None = None, stop: str = "",
            source: str = "", **values) -> None:
        title, detail = report_text.finding(lang, key, day=day, **values)
        found.append(Issue(level, kind, title, detail, day, stop, source))

    def counted(key: str, names: list[str]) -> str:
        return f"{key}_{'many' if len(names) > 1 else 'one'}"

    def join(names: list[str]) -> str:
        return report_text.join(lang, names)

    # Closed on the day it is scheduled (or, without dates, a day to watch).
    for stop in stops:
        day = by_day.get(stop.day, {})
        if stop.moved_from is not None:
            add("note", "moved", "moved", stop.day, stop.name, stop.hours_source, name=stop.name,
                before=stop.moved_from,
                closed=join([report_text.weekday(lang, d) for d in stop.closed_days]))
        elif _main_days(stop):
            # "Every Thursday" doesn't prove there is no smaller market on
            # Fridays: something to check, not a mistake.
            main = report_text.on_weekdays(lang, _main_days(stop))
            if day.get("weekday") in stop.closed_days:
                add("warning", "closed", "other_day", stop.day, stop.name, stop.hours_source, name=stop.name,
                    weekday=report_text.weekday(lang, day["weekday"]), open=main)
            elif not start:
                add("note", "closing_day", "main_day", stop.day, stop.name, stop.hours_source,
                    name=stop.name, open=main)
        elif stop.closed_days and day.get("weekday") in stop.closed_days and not _closing_day_is_sure(stop, country):
            streets = _SHOP_STREETS.search(_fold(stop.name))
            add("warning", "closed", "shops_closed" if streets else "maybe_closed", stop.day, stop.name,
                stop.hours_source, name=stop.name, weekday=report_text.weekday(lang, day["weekday"]))
        elif stop.closed_days and day.get("weekday") in stop.closed_days:
            add("problem", "closed", "closed", stop.day, stop.name, stop.hours_source, name=stop.name,
                weekday=report_text.weekday(lang, day["weekday"]),
                hours=report_text.phrase(lang, "usual_hours", hours=report_text.opening_hours(lang, stop.hours)) if stop.hours else "")
        elif stop.closed_days and not start:
            add("note", "closing_day", "closing_day", stop.day, stop.name, stop.hours_source,
                name=stop.name, closed=report_text.on_weekdays(lang, stop.closed_days))

    # Found, but far from where the day is set.
    for stop in stops:
        if stop.status != "far":
            continue
        service = stop.kind in ("food", "stay")
        add("problem" if service else "warning", "far", "far_service" if service else "far_sight",
            stop.day, stop.name, name=stop.name, km=stop.distance_km, city=stop.city,
            where=report_text.phrase(lang, "map_puts_it", where=stop.where) if stop.where else "")

    # Not on the map: no trace anywhere, seen on the web only, or not searched.
    for stop in stops:
        if stop.status == "no_trace":
            add("problem", "no_trace", "no_trace", stop.day, stop.name, name=stop.name,
                city=stop.city or report_text.phrase(lang, "the_destination"))
    for status, level, kind in (("web", "note", "web_only"), ("not_found", "warning", "not_found")):
        names = [s.name for s in stops if s.status == status]
        if names:
            add(level, kind, counted(kind, names), names=join(names), count=len(names))

    # Days that cover too much ground or hold too many sights.
    for index, day in enumerate(days):
        points, names, transfer = _day_road(days, index, stops)
        total = sum(routes.leg_km(a, b) for a, b in zip(points, points[1:]))
        road = routes.drive(points) if total >= ROUTE_FROM_KM else None
        day["drive_km"] = road["km"] if road else None
        day["drive_minutes"] = road["minutes"] if road else None
        day["drive_estimated"] = bool(road and road.get("estimated"))
        day["drive_long"] = bool(road) and (
            road["minutes"] > LONG_TRANSFER_MINUTES if transfer else road["minutes"] >= LONG_DRIVE_MINUTES
        )
        if day["drive_long"]:
            add("warning", "long_day", "long_day_estimated" if road.get("estimated") else "long_day",
                day["number"], time=routes.hours_minutes(road["minutes"]), km=road["km"],
                route=" → ".join(names))
        sights = [s for s in stops if s.day == day["number"] and s.kind == "sight"]
        if len(sights) >= PACKED_SIGHTS:
            add("warning", "packed", "packed", day["number"], count=len(sights))

    # Tickets that sell out, and public holidays.
    book = list(dict.fromkeys(s.name for s in stops if _needs_booking(s)))
    if book:
        add("note", "book_ahead", counted("book_ahead", book), names=join(book))
    for day in days:
        when = day.get("date") or ""
        name = holidays.public_holidays(country, int(when[:4]), lang).get(when) if when and country else None
        day["holiday"] = name or ""
        if name:
            add("note", "holiday", "holiday", day["number"], name=name)

    # Fridays and Ramadan.
    for day in days:
        if day.get("weekday") != "Friday":
            continue
        mosques = [s.name for s in stops if s.day == day["number"] and _MOSQUE.search(s.name)]
        if mosques:
            add("note", "friday", "friday_mosque", day["number"], names=join(mosques))
        elif halal:
            add("note", "friday", "friday", day["number"])
    if start and days and country in _RAMADAN_COUNTRIES:
        try:
            ramadan = ramadan_days(start, start + timedelta(days=max(d["number"] for d in days) - 1))
        except Exception:  # outside the calendar's range: say nothing rather than guess
            ramadan = []
        if ramadan:
            add("note", "ramadan", "ramadan", first=report_text.day_month(lang, ramadan[0]),
                last=report_text.day_month(lang, ramadan[-1], year=True))

    if not start and any(s.kind == "sight" for s in stops):
        add("note", "no_dates", "no_dates")
    order = {"problem": 0, "warning": 1, "note": 2}
    return sorted(found, key=lambda i: (order[i.level], i.day or 0))


def _needs_booking(stop: Stop) -> bool:
    return stop.kind == "sight" and any(
        key in _fold(f"{stop.name} {stop.local_name}") for key in _BOOK_AHEAD
    )


def _summary(stops: list[Stop], issues: list[Issue]) -> dict:
    sights = [s for s in stops if s.kind == "sight"]
    return {
        "places": len(stops),
        "confirmed": sum(s.status == "found" for s in stops),
        "far": sum(s.status == "far" for s in stops),
        "online_only": sum(s.status == "web" for s in stops),
        "not_found": sum(s.status in ("not_found", "no_trace") for s in stops),
        "no_trace": sum(s.status == "no_trace" for s in stops),
        "sights": len(sights),
        "hours_checked": sum(s.hours_status == "ok" for s in sights),
        "problems": sum(i.level == "problem" for i in issues),
        "warnings": sum(i.level == "warning" for i in issues),
        "notes": sum(i.level == "note" for i in issues),
    }


def _fix_prompt(issues: list[Issue], lang: str = "en") -> str:
    """A message to paste back into the assistant that wrote the plan."""
    lines = [
        f"{n}. {i.title}. {i.detail}".strip()
        for n, i in enumerate((i for i in issues if i.level != "note"), 1)
    ]
    if not lines:
        return ""
    return "\n\n".join((
        report_text.phrase(lang, "fix_intro"), "\n".join(lines), report_text.phrase(lang, "fix_outro"),
    ))


def _result(destination: str, start: date | None, halal: bool, days: list[dict],
            stops: list[Stop], country: str, notes: list[str], lang: str = "en") -> dict:
    _day_dates(days, start)
    issues = _issues(days, stops, start, halal, country, lang)
    return {
        "destination": destination,
        "country": country,
        "language": lang,
        "start_date": start.isoformat() if start else "",
        "halal": halal,
        "days": days,
        "stops": [{**asdict(s), "book_ahead": _needs_booking(s),
                   "hours_text": report_text.opening_hours(lang, s.hours)} for s in stops],
        "issues": [asdict(i) for i in issues],
        "summary": _summary(stops, issues),
        "fix_prompt": _fix_prompt(issues, lang),
        "notes": notes,
    }


# --- Entry points ----------------------------------------------------------------------


def _run(text: str, start: date | None, halal: bool, destination: str,
         on_progress: Progress | None, max_stops: int, lang: str = "en"):
    text = (text or "").strip()
    if len(text) < 40:
        raise ReviewError(report_text.phrase(lang, "too_short"))
    notes = []
    if len(text) > MAX_TEXT_CHARS:
        notes.append(report_text.phrase(lang, "only_first_chars", count=f"{MAX_TEXT_CHARS:,}"))
    progress = on_progress or (lambda *_a: None)
    progress(0, 0, "Reading the itinerary")
    try:
        data = _extract(text, destination)
    except Exception as exc:
        raise ReviewError(report_text.phrase(lang, "busy")) from exc
    destination = destination.strip() or str(data.get("destination") or "").strip()
    days, stops, trimmed = _parse_days(data, destination, max_stops, text[:MAX_TEXT_CHARS])
    if not stops:
        raise ReviewError(report_text.phrase(lang, "no_places"))
    if trimmed:
        notes.append(report_text.phrase(lang, "trimmed", count=len(stops)))
    if start is None:
        try:
            start = date.fromisoformat(str(data.get("start_date") or ""))
        except ValueError:
            start = None

    # Map lookups are spaced a second apart, so the web searches that follow
    # (opening hours, places missing from the map) start meanwhile: by the
    # time the last place is located their answers are already cached.
    located: dict[str, Place] = {}
    searched, missing = 0, 0
    museums = sum(s.kind == "sight" and bool(_MUSEUM.search(s.name)) for s in stops)
    towns = _Towns(destination)
    along = {day["number"]: points for day, points in zip(days, _route(days, stops, towns))}
    cities = {day["number"]: day["city"] for day in days}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for index, stop in enumerate(stops):
            progress(index, len(stops), stop.name)
            place = _locate(stop, destination, towns, along.get(stop.day, ()), cities.get(stop.day, ""))
            city = stop.city or destination
            museum = stop.kind == "sight" and bool(_MUSEUM.search(stop.name))
            museums -= museum  # those still to come
            if place is None:
                if missing < MAX_WEB_LOOKUPS and not _nameless(stop, cities.get(stop.day, ""), destination):
                    missing += 1
                    pool.submit(_warm, _web_query(stop, destination))
                continue
            if (
                stop.kind == "sight" and stop.name not in located and place.category not in _ALWAYS_OPEN
                and searched < MAX_HOURS_LOOKUPS - (0 if museum else museums)
                and not _hours_known(stop, place, city)
            ):
                searched += 1
                pool.submit(_warm, hours.hours_query(_hours_name(stop), city))
            located[stop.name] = place
        progress(len(stops), len(stops), "Checking opening days")
    _mark_far(days, stops, towns)
    # "A typical restaurant" can't be found and isn't a mistake: say it wasn't
    # checked instead of warning that it is missing or far away.
    unnamed = [s for s in stops if s.status in ("not_found", "far")
               and _nameless(s, cities.get(s.day, ""), destination)]
    if unnamed:
        stops = [s for s in stops if not any(s is u for u in unnamed)]
        notes.append(report_text.phrase(
            lang, "unnamed", names=report_text.join(lang, list(dict.fromkeys(s.name for s in unnamed)))))
    if not stops:
        raise ReviewError(report_text.phrase(lang, "no_places"))
    _web_trace(stops, destination)
    _check_hours(stops, located, destination)
    country = towns.country or next((p.country_code for p in located.values()), "")
    return destination, start, days, stops, country, notes


def run(text: str, start: date | None = None, halal: bool = False, destination: str = "",
        on_progress: Progress | None = None, max_stops: int = MAX_STOPS, lang: str = "en") -> dict:
    """Check an itinerary; returns the report as a plain dict, written in ``lang``.

    Raises :class:`ReviewError` (with a message for the user) when the text
    can't be read as an itinerary.
    """
    lang = report_text.language(lang)
    destination, start, days, stops, country, notes = _run(
        text, start, halal, destination, on_progress, max_stops, lang
    )
    return _result(destination, start, halal, days, stops, country, notes, lang)


def recheck(report: dict, start: date | None = None, refresh_hours: bool = False,
            on_progress: Progress | None = None) -> dict:
    """Check a finished report again, for new dates or closer to departure.

    The itinerary is not read again (its text isn't kept) and the places keep
    their position. Closing days are matched to ``start`` (default: the same
    dates); with ``refresh_hours`` they are also looked up again. The result
    carries ``changes``: what is new and what is gone since the old report.
    """
    progress = on_progress or (lambda *_a: None)
    lang = report_text.language(report.get("language") or "en")
    known = {f.name for f in fields(Stop)}
    stops = [Stop(**{k: v for k, v in s.items() if k in known}) for s in report.get("stops", [])]
    for stop in stops:
        stop.moved_from = None  # a move belongs to the plan it was made in
    if not stops:
        raise ReviewError(report_text.phrase(lang, "no_places"))
    kept = ("lat", "lon", "night_lat", "night_lon")
    days = [{"number": d["number"], "city": d.get("city", ""), "night": d.get("night", ""),
             **{k: d.get(k) for k in kept}} for d in report.get("days", [])]
    destination = report.get("destination") or ""
    if start is None:
        try:
            start = date.fromisoformat(report.get("start_date") or "")
        except ValueError:
            start = None
    if refresh_hours:
        _refresh_hours(stops, destination, progress)
    country = report.get("country") or ""
    if not country and destination:  # reports made before the country was kept
        anchor = geocode(destination)
        country = anchor.country_code if anchor else ""
    fresh = _result(destination, start, bool(report.get("halal")), days, stops, country,
                    [report_text.phrase(lang, "recheck_note")], lang)
    fresh["changes"] = _changes(report.get("issues", []), fresh["issues"])
    return fresh


def _refresh_hours(stops: list[Stop], destination: str, progress: Progress) -> None:
    """Look closing days up again. What was known stays when nothing newer is found."""
    before = {id(s): (s.hours, s.closed_days, s.hours_source, s.hours_status) for s in stops}
    sights = [s for s in stops if s.kind == "sight" and s.lat is not None][:MAX_HOURS_LOOKUPS]
    located: dict[str, Place] = {}
    for index, stop in enumerate(sights):
        progress(index, len(sights), stop.name)
        city = stop.city or destination
        storage.delete("hours", hours._cache_key(_hours_name(stop), city))
        place = verify_place(stop.map_name or stop.name, city)
        if place is not None:
            located[stop.name] = place
    progress(len(sights), len(sights), "Checking opening days")
    _check_hours(stops, located, destination)
    for stop in stops:
        if stop.hours_status != "ok" and before[id(stop)][3] == "ok":
            stop.hours, stop.closed_days, stop.hours_source, stop.hours_status = before[id(stop)]


def _changes(old: list[dict], new: list[dict]) -> dict:
    """What a second check found that the first didn't, and the other way round."""
    def keyed(issues: list[dict]) -> dict:
        return {(i["kind"], i.get("day"), i.get("stop")): i["title"] for i in issues
                if i["kind"] not in ("no_dates", "closing_day")}

    was, now = keyed(old), keyed(new)
    return {
        "new": [title for key, title in now.items() if key not in was],
        "gone": [title for key, title in was.items() if key not in now],
    }


def check_plan(plan: str, city: str, travel_dates: str, halal: bool = False,
               on_progress: Progress | None = None, lang: str = "en") -> tuple[str, dict | None]:
    """Check a plan TripCorrect just wrote, and move visits off closed days.

    Returns the (possibly corrected) plan and its report. Never raises: if the
    check fails the plan comes back unchanged with no report.
    """
    lang = report_text.language(lang)
    try:
        parsed = parse_date_range(travel_dates)
        destination, start, days, stops, country, notes = _run(
            plan, parsed[0] if parsed else None, halal, city, on_progress, max_stops=22, lang=lang
        )
        _day_dates(days, start)
        weekday = {d["number"]: d["weekday"] for d in days}
        closed = {s.name: s for s in stops if s.closed_days and weekday.get(s.day) in s.closed_days}
        if closed:
            sections = split_days(plan, travel_dates)
            checks = [
                hours.PlaceCheck(name=s.name, closed_days=s.closed_days, hours=s.hours, status="ok")
                for s in closed.values()
            ]
            conflicts = hours._conflicts(sections, checks)
            fixed = hours._fix(plan, conflicts, travel_dates) if conflicts else ""
            if fixed:
                plan, sections = fixed, split_days(fixed, travel_dates)
                still = {c.name for c, _ in hours._conflicts(sections, checks)}
                for name, stop in closed.items():
                    if name in still:
                        continue
                    now = [d.number for d in sections if hours._mentions(d, name)]
                    if now and now[0] != stop.day:
                        stop.moved_from, stop.day = stop.day, now[0]
                    elif not now:
                        # No open day fitted, so the edit swapped it for
                        # something else: the report must not list a visit
                        # the plan no longer has.
                        stops.remove(stop)
                        notes.append(
                            f"{name} is closed on {weekday[stop.day]}s, the day it was planned, "
                            "so it was replaced in the plan. The replacement was not checked."
                        )
            plan = hours._warn(plan, hours._conflicts(sections, checks))
        return plan, _result(destination, start, halal, days, stops, country, notes, lang)
    except Exception as exc:  # the check is a bonus, never a failure point
        log.warning("Plan check failed: %s", exc)
        return plan, None


def rewrite(text: str, report: dict) -> str:
    """Rewrite an itinerary so the problems a check found are fixed.

    One model call. The result is not trusted: the caller checks it again,
    and the second report says what is still wrong.
    """
    findings = "\n".join(
        f"- {i['title']}. {i['detail']}" for i in report.get("issues", []) if i["level"] != "note"
    )
    days = report.get("days") or []
    calendar = "\n".join(
        f"Day {d['number']}: {d['weekday']} {d['date']}" for d in days if d.get("weekday")
    )
    closing = "\n".join(
        f"- {s['name']}: closed {', '.join(s['closed_days'])}"
        for s in report.get("stops", []) if s.get("closed_days")
    )
    prompt = dedent(
        f"""
        Below is a trip itinerary and the problems an independent check found in
        it. Rewrite the itinerary so every problem is fixed.

        How to fix each kind of problem:
        - A visit on a day the place is closed: move it to a day of this trip
          when it is open, swapping it with something from that day.
        - A sight with no trace: remove it, or replace it with a major sight
          of that town that you are certain exists.
        - A restaurant, café or hotel with no trace, or far from the town its
          day is set in: do NOT name another business. Write the meal or night
          generically instead ("lunch in the medina of Kairouan, near the
          Great Mosque"), so the traveller picks a place on the day.
        - Never invent a name.
        - A day with too much driving or too many sights: drop or move stops so
          the day fits, and say which.
        Keep the same number of days, the same "Day N" headings, the same
        language as the itinerary, the traveller's interests, and every part
        that had no problem. Do not add new problems: keep closed days in mind
        for everything you move.

        {"Trip calendar:" if calendar else ""}
        {calendar}
        {"Known closing days:" if closing else ""}
        {closing}

        Problems found:
        {findings}

        Write the corrected itinerary only, then a last section headed
        "What changed" with one short bullet per change.

        Itinerary:
        {text[:MAX_TEXT_CHARS]}
        """
    ).strip()
    response = complete(
        model=config.litellm_model(),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=4000,
        num_retries=2,
    )
    fixed = (response.choices[0].message.content or "").strip()
    fixed = re.sub(r"^```(?:markdown)?\s*|\s*```$", "", fixed)
    fixed = fixed.translate({0x202F: " ", 0x00A0: " ", 0x2007: " ", 0x2011: "-"})
    if len(fixed) < 0.4 * len(text):
        raise ReviewError("The rewrite came back incomplete. Please try again in a minute.")
    return fixed


def legacy_checks(report: dict | None) -> list[dict]:
    """The report's sights in the older per-place shape (share images, captions)."""
    if not report:
        return []
    by_name = {}
    for stop in report["stops"]:
        if stop["kind"] != "sight" or stop["lat"] is None:
            continue
        conflict = any(
            i["kind"] == "closed" and i["stop"] == stop["name"] for i in report["issues"]
        )
        status = (
            "moved" if stop["moved_from"] is not None
            else "warning" if conflict
            else "ok" if stop["hours_status"] == "ok"
            else "unverified"
        )
        entry = by_name.setdefault(stop["name"], {
            "name": stop["name"], "days": [], "on_map": True, "osm_url": stop["osm_url"],
            "lat": stop["lat"], "lon": stop["lon"], "hours": stop["hours"],
            "closed_days": stop["closed_days"], "source": stop["hours_source"], "status": status,
        })
        entry["days"].append(stop["day"])
    return list(by_name.values())
