"""Place verification with OpenStreetMap's Nominatim geocoder (free, no key).

Every place TripCorrect shows on a map or passes to the agents is checked here
first, so invented or wrong-country places are dropped instead of shown.

Nominatim's usage policy asks for at most one request per second, an
identifying User-Agent, and caching — all three are enforced below.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass, fields

import requests

from voyagent import storage

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = os.environ.get(
    "VOYAGENT_USER_AGENT", "TripCorrect/0.3 (open-source AI trip planner)"
)
#: Language for returned names/addresses (Nominatim otherwise uses local script).
LANGUAGE = os.environ.get("VOYAGENT_LANGUAGE", "en")
REQUEST_TIMEOUT_SECONDS = 15
_MIN_INTERVAL_SECONDS = 1.1

# Address types that describe a city-sized place, where "distance from the
# destination" is meaningful. For a country or region it is not.
_CITY_TYPES = {"city", "town", "village", "municipality", "suburb", "hamlet"}

# Landform words travellers add to names that OSM usually leaves out.
_GENERIC_WORDS = {
    "oasis", "rocks", "rock", "beach", "beaches", "village", "island", "lake",
    "canyon", "gorge", "waterfall", "waterfalls", "dunes", "ruins", "viewpoint",
}
#: Words that describe a place without naming it, accent-free: "the Berber
#: village of Chenini" is on the map as "Chenini". Never a word for something
#: a town has one of (museum, mosque, theatre): "the museum of Tamerza" is a
#: claim about a museum, not another way to say Tamerza.
DESCRIBING_WORDS = _GENERIC_WORDS | {
    "villages", "town", "city", "medina", "souk", "souks", "market", "markets", "quarter", "mountain",
    "mountains", "coastal", "desert", "dune", "cave", "caves", "dwellings", "homes", "houses", "troglodyte",
    "troglodytes", "berber", "traditional", "typical", "local", "old", "ancient", "historic", "historical",
    "archaeological", "roman", "site", "sites", "great", "big", "small", "beautiful", "famous", "falls",
    "ville", "marche", "marches", "quartier", "montagne", "montagnes", "cotier", "cotiere", "sable",
    "grotte", "grottes", "habitations", "habitation", "maisons", "maison", "troglodytique", "troglodytiques",
    "berbere", "berberes", "traditionnel", "traditionnelle", "traditionnels", "traditionnelles", "typique",
    "typiques", "locaux", "vieux", "vieille", "ancien", "ancienne", "anciens", "anciennes", "historique",
    "historiques", "archeologique", "archeologiques", "romain", "romaine", "romaines", "romains",
    "souterraine", "souterraines", "grand", "grande", "grands", "grandes", "petit", "petite", "beau", "belle",
    "celebre", "celebres", "plage", "plages", "lac", "canyons", "gorges", "cascade", "cascades", "chute",
    "chutes", "ruines", "palmeraie", "palmeraies", "ile", "desertique",
}
#: Joining words, dropped with the describing words around them.
CONNECTORS = {"de", "du", "des", "d", "l", "la", "le", "les", "a", "au", "aux", "en", "et", "of", "the", "in",
              "at", "and", "with", "near"}
#: The first or last word of a street's name.
_STREET_WORDS = {"avenue", "av", "ave", "rue", "boulevard", "bd", "street", "road", "via", "calle", "corso", "شارع", "نهج"}
# Region-level results a shortened name must not resolve to.
_ADMIN_KINDS = {"state", "state_district", "county", "region", "province", "country"}
#: How far from the destination city a shortened-name match may be.
_FALLBACK_MAX_KM = 150
#: A match this close to the destination city counts as "in or around it".
NEAR_KM = 60
_IN_TOWN_KM = 15
#: Half-width, in degrees, of the box around a city in which matches are preferred.
_BIAS_DEGREES = 0.5
#: A "not found" answer is asked again after a week: the map gets updated.
_NOT_FOUND_TTL_SECONDS = 7 * 24 * 3600
_FOUND_TTL_SECONDS = 90 * 24 * 3600

#: Importance (0 to 1, the map's own score) of a town most people would mean.
_WELL_KNOWN = 0.4

_lock = threading.Lock()
_last_request = 0.0


def fold(text: str) -> str:
    """Lower-case, accent-free, single-spaced: "Café des Délices" -> "cafe des delices"."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^\w]+", " ", text).strip()


@dataclass(frozen=True)
class Place:
    name: str
    display_name: str
    lat: float
    lon: float
    country_code: str
    kind: str  # Nominatim addresstype, e.g. "city", "country", "attraction"
    osm_url: str
    category: str = ""  # OSM key, e.g. "place", "natural", "tourism", "amenity"
    osm_type: str = ""  # OSM value, e.g. "town", "beach", "hotel", "museum"
    opening_hours: str = ""  # OSM opening_hours tag, when mapped
    locality: str = ""  # the town or city it is in, e.g. "Sidi Bou Said"

    @property
    def is_city(self) -> bool:
        return self.kind in _CITY_TYPES

    @property
    def is_spot(self) -> bool:
        """Small enough to measure a distance from: a town, an island, an
        archaeological site, but not a region, whose centre says little."""
        return self.kind not in _ADMIN_KINDS

    def to_dict(self) -> dict:
        return asdict(self)


def _throttled_get(params: dict) -> list[dict] | None:
    """GET Nominatim, spacing requests at least ~1s apart across all threads.

    Returns ``None`` when the request itself failed, so callers don't mistake
    an outage for "this place doesn't exist".
    """
    global _last_request
    with _lock:
        wait = _MIN_INTERVAL_SECONDS - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            response = requests.get(
                NOMINATIM_URL,
                params={
                    "format": "jsonv2",
                    "addressdetails": 1,
                    "extratags": 1,
                    "limit": 1,
                    "accept-language": LANGUAGE,
                    **params,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            return None
        finally:
            _last_request = time.monotonic()


def _locality(address: dict) -> str:
    """The town a place is in. Small towns often have no name in the requested
    language; a larger area that does ("Mahdia") reads better than Arabic
    script in an English report."""
    names = [
        address[key]
        for key in ("city", "town", "village", "municipality", "suburb", "county",
                    "state_district", "state")
        if address.get(key)
    ]
    if LANGUAGE not in ("ar", "fa", "he"):
        readable = [n for n in names if sum(c.isascii() for c in n) >= len(n) * 0.6]
        if readable:
            return readable[0]
    return names[0] if names else ""


def _to_place(hit: dict, query: str) -> Place:
    address = hit.get("address") or {}
    return Place(
        name=hit.get("name") or query,
        display_name=hit.get("display_name", query),
        lat=float(hit["lat"]),
        lon=float(hit["lon"]),
        country_code=address.get("country_code", ""),
        kind=hit.get("addresstype") or hit.get("type", ""),
        osm_url=f"https://www.openstreetmap.org/{hit.get('osm_type')}/{hit.get('osm_id')}",
        category=hit.get("category", ""),
        osm_type=hit.get("type", ""),
        opening_hours=(hit.get("extratags") or {}).get("opening_hours", ""),
        locality=_locality(address),
    )


_PLACE_FIELDS = {f.name for f in fields(Place)}
_memory: dict[str, Place | None] = {}
_memory_lock = threading.Lock()


def _cache_key(query: str, country_code: str, near: tuple[float, float] | None,
               along: tuple = (), kind: str = "") -> str:
    # The 2 is the version of the choice made among the map's answers: raise
    # it when that changes, or old choices are served for another three months.
    raw = f"2|{query.strip().lower()}|{country_code.lower()}|{near or ''}|{LANGUAGE}"
    if along or kind:
        raw += f"|{kind}|{along}"
    return hashlib.sha1(raw.encode()).hexdigest()[:32]


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _cached(key: str) -> tuple[bool, Place | None]:
    """(whether the answer is known, the answer)"""
    with _memory_lock:
        if key in _memory:
            return True, _memory[key]
    cached = storage.load("geo", key)
    if cached:
        data = cached.get("place")
        fresh = time.time() - cached.get("t", 0) < _NOT_FOUND_TTL_SECONDS
        if data or fresh:
            place = Place(**{k: v for k, v in data.items() if k in _PLACE_FIELDS}) if data else None
            with _memory_lock:
                _memory[key] = place
            return True, place
    return False, None


def _remember(key: str, place: Place | None) -> None:
    with _memory_lock:
        _memory[key] = place
    storage.save(
        "geo",
        key,
        {"t": time.time(), "place": place.to_dict() if place else None},
        _FOUND_TTL_SECONDS if place else _NOT_FOUND_TTL_SECONDS,
    )


def _viewbox(points: list[tuple[float, float]]) -> str:
    """The box around ``points`` in which matches are preferred."""
    d = _BIAS_DEGREES
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return f"{min(lons) - d},{max(lats) + d},{max(lons) + d},{min(lats) - d}"


def _hit_km(hit: dict, points) -> float:
    """Distance from a map answer to the nearest of ``points``."""
    return min(_haversine(lat, lon, float(hit["lat"]), float(hit["lon"])) for lat, lon in points)


def geocode(
    query: str, country_code: str = "", near: tuple[float, float] | None = None,
    along: tuple[tuple[float, float], ...] = (),
) -> Place | None:
    """Find ``query`` on OpenStreetMap, optionally restricted to one country.

    ``near`` is a (lat, lon) to prefer: "Medina" near Tunis should be the
    Medina of Tunis, not the first "Medina" in the country. The best match
    within :data:`NEAR_KM` wins; then one that close to a point of ``along``
    (the other towns of that day of the trip); failing that, the top match.

    Returns ``None`` when nothing matches — callers treat that as "unverified".
    Answers are cached in memory and in storage, so a popular place is looked
    up once, not once per visitor.
    """
    along = tuple(p for p in along if p != near)
    key = _cache_key(query, country_code, near, along)
    known, place = _cached(key)
    if known:
        return place

    params: dict = {"q": query}
    if country_code:
        params["countrycodes"] = country_code.lower()
    points = ([near] if near else []) + list(along)
    if points:
        params.update(viewbox=_viewbox(points), limit=10 if along else 5)
    results = _throttled_get(params)
    if results is None:
        return None  # request failed: say "unverified" now, ask again next time
    place = None
    if results:
        if results[0].get("category") != "highway":
            # Streets are named after famous places: the "Dougga" in the next
            # town is a road sign, the one two hours away is the Roman city.
            results = [r for r in results if r.get("category") != "highway"]
        # In the city itself first, then around it, then along the day's road,
        # then anywhere: a bare "Médina" near Tunis is Tunis's, not the next town's.
        wanted = [([near], _IN_TOWN_KM), ([near], NEAR_KM)] if near else []
        if along:
            wanted.append((along, NEAR_KM))
        hit = next(
            (r for where, limit in wanted for r in results if _hit_km(r, where) <= limit), results[0]
        )
        if near and hit.get("category") == "highway":
            # Every suburb has its Avenue Habib Bourguiba: the one meant is downtown.
            hit = min((r for r in results if r.get("category") == "highway"), key=lambda r: _hit_km(r, [near]))
        place = _to_place(hit, query)
    _remember(key, place)
    return place


def _importance(hit: dict) -> float:
    try:
        return float(hit.get("importance") or 0)
    except (TypeError, ValueError):
        return 0.0


def _pick_town(hits: list[dict], along) -> dict | None:
    """The town among map answers that also hold regions and street names."""
    if not hits:
        return None
    top = max(_importance(h) for h in hits)
    towns = [
        h for h in hits
        if (h.get("addresstype") or h.get("type")) in _CITY_TYPES | {"island"}
        # A hamlet that shares its name with a famous region isn't what was meant.
        and _importance(h) >= 0.5 * top
    ]
    if towns:
        best = max(towns, key=_importance)
        if along and _importance(best) < _WELL_KNOWN:
            best = min(towns, key=lambda h: _hit_km(h, along))
        return best
    # A day set at a site ("Dougga") or in a region ("Tuscany").
    sites = {"place", "boundary", "natural", "tourism", "historic", "leisure"}
    return hits[0] if hits[0].get("category") in sites else None


def find_town(name: str, country_code: str = "", along: tuple[tuple[float, float], ...] = ()) -> Place | None:
    """The town a day of a trip is set in.

    Looked for inside the trip's country first: "Matmata" on a trip to Tunisia
    is not the one in Morocco. A town abroad is taken only when it is clearly
    the better known one, for trips that cross a border. ``along`` holds the
    towns of the days around it, to choose between small places that share a
    name. A region is returned too, but it is not :attr:`Place.is_spot`.
    """
    key = _cache_key(name, country_code, None, along, "town")
    known, place = _cached(key)
    if known:
        return place
    params: dict = {"q": name, "limit": 10}
    if along:
        params["viewbox"] = _viewbox(list(along))
    hits = _throttled_get({**params, "countrycodes": country_code.lower()} if country_code else params)
    if hits is None:
        return None
    best = _pick_town(hits, along)
    if country_code and (best is None or _importance(best) < _WELL_KNOWN):
        abroad = _throttled_get({"q": name, "limit": 10})
        if abroad is None and best is None:
            return None
        other = _pick_town(abroad or [], ())
        if other and _importance(other) >= max(_WELL_KNOWN, (_importance(best) if best else 0) + 0.25):
            best = other
    place = _to_place(best, name) if best else None
    _remember(key, place)
    return place


def _core_name(name: str) -> str:
    """Drop describing words that OpenStreetMap names often omit.

    Travellers write "Chebika Oasis" or "the Berber village of Chenini"; OSM
    has "Chebika" and "Chenini". Returns "" when nothing specific would be left.
    """
    words = [re.sub(r"^[ldLD]['’]", "", w).strip(",.") for w in re.split(r"\s+", name.strip())]
    core = [w for w in words if w and fold(w) not in DESCRIBING_WORDS]
    if len(core) == len([w for w in words if w]):
        return ""  # nothing to drop
    while core and fold(core[0]) in CONNECTORS:
        core.pop(0)
    while core and fold(core[-1]) in CONNECTORS:
        core.pop()
    return " ".join(core)


def verify_place(name: str, near: str = "", anchor: Place | None = None,
                 along: tuple[tuple[float, float], ...] = ()) -> Place | None:
    """Check that ``name`` is a real place, inside ``near``'s country if given.

    When ``near`` is a city, matches in and around it are preferred, and a
    match far from it is retried as "name, near" (helps with generic names
    like "Old Medina"). Failing that, it retries without describing words such
    as "Oasis" or "village"; a shortened name is ambiguous ("Chebika" is also
    a district elsewhere), so those matches must not be administrative areas,
    must carry the shortened name and, near a city, must lie within
    ``_FALLBACK_MAX_KM`` of it.

    ``anchor`` is ``near``'s position when the caller already has it, and
    ``along`` the other towns of that day: a match close to one of them is as
    good as one close to ``near``.

    A place found far from ``near`` is still returned: the caller decides
    what the distance means (a day trip, or a place in the wrong city).
    """
    if anchor is not None:
        measurable = anchor.is_spot
    else:
        anchor = geocode(near) if near else None
        measurable = anchor is not None and anchor.is_city
    country = anchor.country_code if anchor else ""
    bias = (round(anchor.lat, 2), round(anchor.lon, 2)) if measurable else None
    points = ([bias] if bias else []) + list(along)

    def km(place: Place) -> float:
        return min(_haversine(*point, place.lat, place.lon) for point in points)

    place = None
    if near and _STREET_WORDS & {fold(name).split(" ")[0], fold(name).split(" ")[-1]}:
        place = geocode(f"{name}, {near}", country, bias, along)  # the town's own, not a suburb's
    place = place or geocode(name, country, bias, along)
    # A town is where it is: "Kairouan, Tozeur" would only find a street.
    a_town = place is not None and place.is_city and fold(place.name) == fold(name)
    if near and (place is None or (points and km(place) > NEAR_KM and not a_town)):
        closer = geocode(f"{name}, {near}", country, bias, along)
        if closer is not None and (place is None or (
            points and km(closer) <= NEAR_KM and (closer.category != "highway" or place.category == "highway")
        )):
            place = closer
    if place is not None:
        return place

    core = _core_name(name)
    if not core:
        return None
    for query in ([f"{core}, {near}"] if near and fold(core) != fold(near) else []) + [core]:
        place = geocode(query, country, bias, along)
        if place is None or place.kind in _ADMIN_KINDS:
            continue
        if fold(core) not in fold(f"{place.name} {place.display_name}"):
            continue
        if points and km(place) > _FALLBACK_MAX_KM:
            continue
        return place
    return None


def distance_km(a: Place, b: Place) -> float:
    """Great-circle distance between two places, in kilometres."""
    return _haversine(a.lat, a.lon, b.lat, b.lon)
