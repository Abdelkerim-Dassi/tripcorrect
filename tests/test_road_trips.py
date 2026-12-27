"""Offline tests for tours that change town: what must not raise an alarm, and
what still must. The cases come from programmes Tunisian agencies publish."""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402

from voyagent import hours, places, review, storage  # noqa: E402
from voyagent.places import Place, fold  # noqa: E402


read_snippets = hours._from_snippets  # the real one: ``check`` replaces it


def place(name, lat, lon, kind="tourism", category="tourism", osm_type="attraction", country="tn"):
    return Place(name=name, display_name=f"{name}, Tunisia", lat=lat, lon=lon, country_code=country, kind=kind,
                 osm_url="https://www.openstreetmap.org/node/1", category=category, osm_type=osm_type, locality=name)


def town(name, lat, lon, kind="town"):
    return place(name, lat, lon, kind=kind, category="place", osm_type=kind)


TOWNS = {fold(p.name): p for p in (
    town("Tunis", 36.80, 10.18, "city"), town("Kairouan", 35.67, 10.10, "city"), town("Tozeur", 33.92, 8.14),
    town("Douz", 33.46, 9.02), town("Tataouine", 32.93, 10.45), town("Djerba", 33.77, 10.89, "island"),
    town("Chenini", 32.91, 10.26, "village"), town("Chebika", 34.32, 7.94, "village"),
    town("Testour", 36.55, 9.44), town("Matmata", 33.55, 9.97), town("Gafsa", 34.42, 8.78),
)}
SPOTS = {fold(p.name): p for p in (
    place("Tunisia", 34.0, 9.0, kind="country", category="boundary"),
    place("Dougga", 36.42, 9.22), place("Hôtel Thugga", 36.46, 9.26, osm_type="hotel"),
    place("Dar Zarrouk", 36.87, 10.35, category="amenity", osm_type="restaurant"),
    place("Great Mosque of Kairouan", 35.68, 10.10), place("Bardo Museum", 36.81, 10.13),
    place("Chott el Jerid", 33.72, 8.37), place("El Jem Amphitheatre", 35.30, 10.71),
    place("Ksar Ouled Soltane", 32.79, 10.52),
    # The map's answers to phrases that name nothing.
    place("Dunes de sable", 28.64, -9.91), place("source chaude", 35.59, 9.63),
)}


def day(number, city, *stops, night=""):
    return {"day": number, "city": city, "night": night, "stops": [
        {"name": s[0], "kind": s[1], "map": s[2] if len(s) > 2 else "", "town": s[3] if len(s) > 3 else ""}
        for s in stops]}


@pytest.fixture
def check(monkeypatch, tmp_path):
    """Check a list of days without a model, a map server or a web search."""
    known = {**SPOTS, **TOWNS}
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(review, "geocode", lambda query, *a, **k: known.get(fold(query)))
    monkeypatch.setattr(review, "find_town", lambda name, *a, **k: TOWNS.get(fold(name)))
    monkeypatch.setattr(review, "verify_place", lambda name, near="", **k: known.get(fold(name)))
    monkeypatch.setattr(hours, "verify_place", lambda name, near="", **k: known.get(fold(name)))
    monkeypatch.setattr(hours, "_from_snippets", lambda pending, city, model=None: set())
    monkeypatch.setattr(review, "search", lambda query: [])
    monkeypatch.setattr(review.routes, "ROUTING_URL", "")
    monkeypatch.setattr(review.holidays, "public_holidays", lambda country, year, language="en": {})

    def run(*days, text="", **options):
        monkeypatch.setattr(review, "_extract", lambda *a: {"destination": "Tunisia", "days": list(days)})
        text = text or ". ".join(
            f"Day {d['day']}: {d['city']}, " + ", ".join(f"{s['name']} {s['town']}" for s in d["stops"])
            + f", night in {d['night']}" for d in days)
        return review.run(text.ljust(60, "."), start=date(2026, 12, 15), **options)
    return run


def alarms(report):
    return [(i["kind"], i["day"], i["stop"]) for i in report["issues"] if i["level"] != "note"]


def status(report):
    return {s["name"]: s["status"] for s in report["stops"]}


def test_places_on_the_road_between_two_nights_are_not_far(check):
    report = check(
        day(1, "Tunis", ("Bardo Museum", "sight"), night="Tunis"),
        # Lunch near Dougga, 116 km from Kairouan, on the way there.
        day(2, "Kairouan", ("Testour", "area"), ("Dougga", "sight"), ("Hôtel Thugga", "food"),
            ("Great Mosque of Kairouan", "sight"), night="Kairouan"),
        day(3, "Tozeur", night="Tozeur"),
        # The salt lake is 67 km from Douz, on the road from Tozeur.
        day(4, "Douz", ("Chebika", "area"), ("Chott el Jerid", "sight"), night="Douz"),
    )
    assert set(status(report).values()) == {"found"}
    # Kairouan to Tozeur is a long drive, and the only thing to say.
    assert alarms(report) == [("long_day", 3, "")]


def test_a_meal_in_the_wrong_town_is_still_a_problem_on_the_road(check):
    report = check(
        day(1, "Tunis", ("Bardo Museum", "sight"), night="Tunis"),
        # Between two visits around Kairouan, lunch can't be back near Tunis.
        day(2, "Kairouan", ("Great Mosque of Kairouan", "sight"), ("Dar Zarrouk", "food", "Dar Zarrouk", "Kairouan"),
            ("El Jem Amphitheatre", "sight"), night="Kairouan"),
    )
    assert ("far", 2, "Dar Zarrouk") in alarms(report)
    assert next(i for i in report["issues"] if i["stop"] == "Dar Zarrouk")["level"] == "problem"


def test_a_meal_the_plan_puts_in_a_town_is_held_to_it(check):
    # First thing on the way out of Tunis, lunch in Tunis would be fine; but
    # the plan says Kairouan.
    before = day(1, "Tunis", ("Bardo Museum", "sight"), night="Tunis")
    lunch = ("Dar Zarrouk", "food", "Dar Zarrouk")
    report = check(before, day(2, "Kairouan", (*lunch, "Kairouan"), ("Great Mosque of Kairouan", "sight"), night="Kairouan"))
    assert alarms(report) == [("far", 2, "Dar Zarrouk")]
    report = check(before, day(2, "Kairouan", (*lunch, ""), ("Great Mosque of Kairouan", "sight"), night="Kairouan"))
    assert not alarms(report)


def test_a_sight_at_the_other_end_of_the_country_is_one_warning_not_two(check):
    report = check(day(1, "Tunis", ("Bardo Museum", "sight"), ("Ksar Ouled Soltane", "sight"), night="Tunis"))
    assert alarms(report) == [("far", 1, "Ksar Ouled Soltane")]
    assert report["days"][0]["drive_minutes"] is None  # no driving time built on it


def test_described_places_are_looked_up_by_their_name(check):
    report = check(day(1, "Tataouine", ("village berbère de Chenini", "area", "Chenini", "Chenini"), night="Tataouine"))
    assert status(report) == {"village berbère de Chenini": "found"} and not alarms(report)


def test_phrases_that_name_nothing_are_listed_as_not_checked(check):
    report = check(
        day(1, "Matmata", ("Dunes de sable", "area"), ("source chaude", "sight"), ("Hôtel 4 étoiles", "stay"),
            ("Restaurant typique de Matmata", "food"), ("Matmata el Kdima", "area"), night="Matmata"),
    )
    assert list(status(report)) == ["Matmata el Kdima"]  # a name, so it is still checked
    note = next(n for n in report["notes"] if "Dunes de sable" in n)
    assert all(name in note for name in ("source chaude", "Hôtel 4 étoiles", "Restaurant typique de Matmata"))
    with pytest.raises(review.ReviewError):
        check(day(1, "Matmata", ("Hôtel 4 étoiles", "stay")))


def test_an_invented_sight_is_not_confirmed_by_the_town_in_its_name(check):
    # The model shortens it to the town, which of course is on the map.
    for name in ("Crystal Palace of Kairouan", "Musée de Kairouan"):
        report = check(day(1, "Kairouan", (name, "sight", "Kairouan", "Kairouan"), night="Kairouan"))
        assert status(report) == {name: "no_trace"} and alarms(report) == [("no_trace", 1, name)]
    # Nor is a hotel, by finding the town it is in.
    report = check(day(1, "Kairouan", ("Hôtel Sirocco", "stay", "Kairouan", "Kairouan"), night="Kairouan"))
    assert status(report) == {"Hôtel Sirocco": "no_trace"}


def test_a_day_that_starts_in_another_town_counts_the_whole_drive(check):
    days = (day(1, "Douz", ("Douz", "area"), night="Douz"), day(2, "Tunis", ("Bardo Museum", "sight"), night="Tunis"))
    report = check(*days)
    assert alarms(report) == [("long_day", 2, "")]
    long_day = next(i for i in report["issues"] if i["kind"] == "long_day")
    assert "Douz → Bardo Museum:" in long_day["detail"]  # Tunis itself adds nothing
    assert report["days"][1]["drive_minutes"] > 360 and report["days"][1]["drive_long"]
    # A second check keeps it, without looking anything up.
    assert alarms(review.recheck(report)) == alarms(report)
    # The last day of a trip has no night: it still starts where they slept.
    report = check(days[0], day(2, "Tunis", ("Bardo Museum", "sight")))
    assert alarms(report) == [("long_day", 2, "")] and report["days"][1]["drive_minutes"] > 360
    # Two hours between towns is an ordinary day on a tour.
    report = check(day(1, "Tunis", ("Bardo Museum", "sight"), night="Tunis"),
                   day(2, "Kairouan", ("Great Mosque of Kairouan", "sight"), night="Kairouan"))
    assert not alarms(report) and report["days"][1]["drive_minutes"] >= 120 and not report["days"][1]["drive_long"]


def test_a_night_the_map_cannot_place_adds_no_drive_back(check):
    tunis = day(1, "Tunis", ("Bardo Museum", "sight"), night="Kairouan")
    south = [("Matmata", "area", "Matmata", "Matmata"), ("Ksar Ouled Soltane", "sight")]
    there = check(tunis, day(2, "Matmata", *south, night="southern Tunisia"))
    and_back = check(tunis, day(2, "Matmata", *south, night="Matmata"))
    assert 240 < there["days"][1]["drive_minutes"] < and_back["days"][1]["drive_minutes"] - 60


def test_an_unknown_night_adds_no_drive_back(check):
    kairouan = day(1, "Kairouan", ("Great Mosque of Kairouan", "sight"), night="Kairouan")
    north = day(2, "Dougga", ("Dougga", "sight"), ("Bardo Museum", "sight"))  # no night given
    last = day(3, "Tunis", ("Dar Zarrouk", "food"))
    there = check(kairouan, north, last)["days"][1]
    and_back = check(kairouan, {**north, "night": "Testour"}, last)["days"][1]
    assert not there["drive_long"] and there["drive_minutes"] < and_back["drive_minutes"] - 45


def test_a_day_without_a_town_is_set_in_the_first_village_it_visits(check, monkeypatch):
    far_namesake = place("Chenini", 33.87, 10.07, kind="village", category="place", osm_type="village")
    asked = {}

    def verify(name, near="", **k):
        asked[name] = near
        if fold(name) == "chenini":
            return TOWNS["chenini"] if near == "Tataouine" else far_namesake
        return TOWNS.get(fold(name))

    monkeypatch.setattr(review, "verify_place", verify)
    south = day(2, "", ("Tataouine", "area"), ("Chenini", "area"))
    report = check(day(1, "Tunis", night="Tunis"), south, day(3, "Tunis"))
    assert report["days"][1]["city"] == "Tataouine" and asked["Chenini"] == "Tataouine"
    assert next(s for s in report["stops"] if s["name"] == "Chenini")["lat"] == 32.91


def test_a_town_the_itinerary_does_not_mention_is_not_believed():
    text = "Day 1: Tunis, the Bardo. Day 2: Kairouan, lunch at Dar Zarrouk."
    data = {"days": [
        {"day": 1, "city": "Tunis", "night": "Hammamet", "stops": [{"name": "Bardo", "town": "Tunis"}]},
        # The model knows better than the plan: the plan's mistake must survive.
        {"day": 2, "city": "Tunis / Kairouan", "stops": [{"name": "Dar Zarrouk", "town": "Sidi Bou Said"}]},
        {"day": 3, "city": "various", "stops": []},
    ]}
    days, stops, _ = review._parse_days(data, "Tunisia", 28, text)
    assert [d["city"] for d in days] == ["Tunis", "Kairouan", ""] and days[0]["night"] == ""
    assert stops[1].city == "Kairouan"


def test_a_site_that_is_also_the_days_town_is_still_checked(check):
    report = check(day(1, "Dougga", ("Dougga", "sight"), night="Tunis"), day(2, "Tunis", ("Tunis", "area"), night="Tunis"),
                   day(3, "Tunis", ("Bardo Museum", "sight"), night="Tunis"))
    assert list(status(report)) == ["Dougga", "Bardo Museum"]


def test_a_drive_through_towns_on_the_first_day_is_only_a_long_drive(check):
    # Nothing says where the group left from that morning.
    report = check(day(1, "Tozeur", ("Kairouan", "area", "Kairouan", "Kairouan"),
                       ("Gafsa", "area", "Gafsa", "Gafsa"), ("Tozeur", "area"), night="Tozeur"))
    assert alarms(report) == [("long_day", 1, "")]
    assert set(status(report).values()) == {"found"}


def test_a_typo_in_the_plan_is_not_an_invented_place(check, monkeypatch):
    def page(title, snippet):
        return {"title": title, "snippet": snippet, "link": "https://example.com"}

    pages = [page("Chak Wak Park", "A museum in the oasis of Tozeur"), page("CHAK WAK, Tozeur", "Opening hours"),
             page("Hotels in Tozeur", "Where to stay")]
    monkeypatch.setattr(review, "search", lambda query: pages)
    plan = day(1, "Tozeur", ("complexe culturel «Chak Wek»", "sight", "Chak Wek", "Tozeur"),
               ("Crystal Palace", "sight"), night="Tozeur")
    assert status(check(plan)) == {"complexe culturel «Chak Wek»": "web", "Crystal Palace": "no_trace"}
    # The same words about another town prove nothing.
    monkeypatch.setattr(review, "search", lambda query: [page("Chak Wak Bar", "Bangkok")] * 3)
    assert ("no_trace", 1, "complexe culturel «Chak Wek»") in alarms(check(plan))


def test_the_name_that_says_the_town_is_tried_first():
    stop = review.Stop(day=3, name="Archaeological Museum", kind="sight", city="Sousse",
                       map_name="Sousse Archaeological Museum", local_name="Musée archéologique de Sousse")
    assert review._names(stop) == [stop.map_name, stop.local_name, stop.name]
    stop.local_name = "المتحف الأثري"
    assert review._names(stop) == [stop.map_name, stop.name, stop.local_name]


def test_a_museum_known_only_online_still_gets_its_closing_day(check, monkeypatch):
    name = "Archaeological Museum of Sousse"
    page = {"title": name, "snippet": "Closed on Mondays", "link": "https://example.com/museum"}
    monkeypatch.setattr(review, "search", lambda query: [page, page])

    def read(pending, city, model=None):
        for museum in pending:
            museum.closed_days, museum.status, museum.source = ["Monday"], "ok", page["link"]
        return {c.name for c in pending}

    monkeypatch.setattr(hours, "_from_snippets", read)
    monkeypatch.setattr(hours, "verify_place", lambda *a, **k: pytest.fail("looked for on the map twice"))
    report = check(day(7, "Kairouan", (name, "sight"), night="Kairouan"))  # a Monday
    assert status(report) == {name: "web"} and ("closed", 7, name) in alarms(report)


def test_closing_days_are_looked_up_by_the_full_name(check, monkeypatch):
    name, full = "Archaeological Museum", "Kairouan Archaeological Museum"
    monkeypatch.setitem(SPOTS, fold(full), place(full, 35.68, 10.09))
    monkeypatch.setattr(review, "verify_place", lambda name, near="", **k: SPOTS.get(fold(name)))
    page = {"title": full, "snippet": "Closed on Mondays.", "link": "https://example.com/museum"}
    prompts = []

    def model(prompt, **options):
        prompts.append(prompt)
        return {"places": [{"id": 0, "status": "known", "closed_days": ["Monday"], "source": page["link"]}]}

    monkeypatch.setattr(hours, "_from_snippets", read_snippets)
    monkeypatch.setattr(hours, "search", lambda query: [page])
    monkeypatch.setattr(hours, "complete_json", model)
    report = check(day(7, "Kairouan", (name, "sight", full, "Kairouan"), night="Kairouan"))  # a Monday
    assert ("closed", 7, name) in alarms(report)
    assert f"[0] {full}" in prompts[0] and f"{full}: Closed on Mondays." in prompts[0]


def test_a_site_is_not_looked_up_by_its_towns_name():
    def asked(name, map_name):
        return review._hours_name(review.Stop(day=1, name=name, kind="sight", map_name=map_name))

    assert asked("site archéologique de Carthage", "Carthage") == "site archéologique de Carthage"
    assert asked("Archaeological Museum", "Sousse Archaeological Museum") == "Sousse Archaeological Museum"
    assert asked("Musée du Bardo", "") == "Musée du Bardo"


def test_one_empty_search_is_not_proof_of_an_invented_place(check, monkeypatch):
    asked = []

    def flaky(query):
        asked.append(query)
        if query.startswith('"'):
            return []  # the provider has nothing this time
        return [{"title": f"Dinner with GDA El Ferech, {town}", "snippet": "", "link": "https://example.com"}] * 2

    monkeypatch.setattr(review, "search", flaky)
    plan = day(5, "Tataouine", ("GDA El Ferech", "sight"), night="Tataouine")
    town = "Tataouine"
    assert status(check(plan)) == {"GDA El Ferech": "web"}
    assert '"' not in asked[-1]
    town = "Bangkok"  # the same name somewhere else says nothing about this one
    assert status(check(plan)) == {"GDA El Ferech": "no_trace"}


def test_only_a_solid_closing_day_is_called_a_mistake(check, monkeypatch):
    spots = [place(n, 36.80, 10.17) for n in ("Medina of Tunis", "Carthage Ruins", "Dar Ben Abdallah Museum")]
    known = {fold(p.name): p for p in spots}
    monkeypatch.setattr(review, "verify_place", lambda name, near="", **k: known.get(fold(name)))

    def read(pending, city, model=None):
        for found in pending:
            found.status, found.closed_days, found.source = "ok", ["Sunday"], "https://example.com"
        return {c.name for c in pending}

    monkeypatch.setattr(hours, "_from_snippets", read)
    plan = day(6, "Tunis", *[(p.name, "sight") for p in spots], night="Tunis")  # a Sunday
    levels = {i["stop"]: (i["level"], i["title"]) for i in check(plan)["issues"] if i["kind"] == "closed"}
    assert levels["Medina of Tunis"] == ("warning", "Medina of Tunis: many shops may be shut on Sundays")
    assert levels["Carthage Ruins"] == ("warning", "Carthage Ruins may be closed on Sundays")
    assert levels["Dar Ben Abdallah Museum"][0] == "problem"
    french = [i["title"] for i in check(plan, lang="fr")["issues"] if i["kind"] == "closed"]
    assert "Peut-être fermé le dimanche : Carthage Ruins" in french


def test_a_weekly_market_on_another_day_is_something_to_check(check, monkeypatch):
    monkeypatch.setitem(SPOTS, "douz market", place("Douz Market", 33.46, 9.02, osm_type="marketplace"))
    monkeypatch.setattr(review, "verify_place", lambda name, near="", **k: SPOTS.get(fold(name)))

    def read(pending, city, model=None):
        for market in pending:
            market.status, market.closed_days = "ok", [d for d in hours.WEEKDAYS if d != "Thursday"]
        return {c.name for c in pending}

    monkeypatch.setattr(hours, "_from_snippets", read)
    for number, expected in ((4, [("closed", 4, "Douz Market")]), (3, [])):  # a Friday, a Thursday
        report = check(day(number, "Douz", ("Douz Market", "sight"), night="Douz"))
        assert alarms(report) == expected
    report = check(day(4, "Douz", ("Douz Market", "sight"), night="Douz"), lang="fr")
    issue = next(i for i in report["issues"] if i["kind"] == "closed")
    assert issue["level"] == "warning" and issue["title"] == "Surtout le jeudi : Douz Market"


def test_a_long_tour_still_checks_the_museum_on_its_last_day(check, monkeypatch):
    asked = []
    monkeypatch.setattr(hours, "_from_snippets",
                        lambda pending, city, model=None: asked.extend(c.name for c in pending) or set())
    for n in range(12):
        SITES = place(f"Site {n}", 36.80, 10.18)
        monkeypatch.setitem(SPOTS, fold(SITES.name), SITES)
    monkeypatch.setitem(SPOTS, "musee dar cherait", place("Musée Dar Cherait", 33.91, 8.12))
    known = {**SPOTS, **TOWNS}
    monkeypatch.setattr(review, "verify_place", lambda name, near="", **k: known.get(fold(name)))
    report = check(
        day(1, "Tunis", *[(f"Site {n}", "sight") for n in range(6)], night="Tunis"),
        day(2, "Tunis", *[(f"Site {n}", "sight") for n in range(6, 12)], night="Tunis"),
        day(3, "Tozeur", ("Musée Dar Cherait", "sight"), night="Tozeur"),
        day(7, "Tunis", ("Bardo Museum", "sight"), night="Tunis"),  # a Monday
    )
    assert ("closed", 7, "Bardo Museum") in alarms(report)  # known, so it costs no search
    assert "Musée Dar Cherait" in asked and len(asked) == review.MAX_HOURS_LOOKUPS


def hit(name, lat, lon, kind, importance, category="place", country="tn"):
    return {"name": name, "lat": str(lat), "lon": str(lon), "addresstype": kind, "type": kind, "category": category,
            "importance": importance, "osm_type": "node", "osm_id": 1, "display_name": name,
            "address": {"country_code": country}}


@pytest.fixture
def nominatim(monkeypatch, tmp_path):
    """Map answers by (query, country)."""
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(places, "_memory", {})
    answers = {}
    monkeypatch.setattr(places, "_throttled_get",
                        lambda params: answers.get((params["q"], params.get("countrycodes", "")), []))
    return answers


def test_towns_are_looked_for_in_the_trips_country(nominatim):
    nominatim[("Matmata", "tn")] = [hit("Matmata", 33.55, 9.97, "town", 0.5)]
    nominatim[("Matmata", "")] = [hit("Matmata", 34.10, -4.55, "town", 0.5, country="ma")]
    assert places.find_town("Matmata", "tn").country_code == "tn"
    # The governorate shares the town's name; its centre is in the desert.
    nominatim[("Tataouine", "tn")] = [hit("Tataouine", 31.73, 9.77, "state", 0.51, "boundary"),
                                      hit("Tataouine", 32.93, 10.45, "town", 0.51)]
    assert places.find_town("Tataouine", "tn").kind == "town"
    # A trip that crosses a border: Portugal's Porto, not a Spanish hamlet.
    nominatim[("Porto", "es")] = [hit("Porto", 42.1, -7.0, "hamlet", 0.2, country="es")]
    nominatim[("Porto", "")] = [hit("Porto", 41.15, -8.61, "city", 0.75, country="pt")]
    assert places.find_town("Porto", "es").country_code == "pt"
    # A region is not a town, even when a hamlet has its name.
    nominatim[("Tuscany", "it")] = [hit("Tuscany", 43.4, 11.1, "state", 0.8, "boundary", "it"),
                                    hit("Toscana", 45.0, 9.0, "hamlet", 0.1, country="it")]
    assert not places.find_town("Tuscany", "it").is_spot
    assert places.find_town("Various", "tn") is None


def test_a_shared_name_is_settled_by_the_days_other_towns(nominatim):
    nominatim[("Chebika", "tn")] = [hit("Chebika", 35.62, 9.93, "village", 0.15),
                                    hit("Chebika du Jerid", 34.32, 7.94, "village", 0.25)]
    douz, tozeur = (33.46, 9.02), (33.92, 8.14)
    assert places.geocode("Chebika", "tn", douz).lat == 35.62  # nothing near: the top match
    assert places.geocode("Chebika", "tn", douz, (tozeur,)).lat == 34.32


def test_a_street_named_after_a_place_is_not_the_place(nominatim):
    kairouan = place("Kairouan", 35.67, 10.10, kind="city", category="place")
    nominatim[("Dougga", "tn")] = [hit("Dougga", 36.42, 9.22, "park", 0.08, "leisure"),
                                   hit("Rue de Dougga", 36.13, 10.09, "road", 0.05, "highway")]
    assert places.verify_place("Dougga", "Kairouan", anchor=kairouan).lat == 36.42
    # A town on the road is not swapped for something of that name in the next one.
    tozeur = place("Tozeur", 33.92, 8.14, kind="town", category="place")
    nominatim[("Kairouan", "tn")] = [hit("Kairouan", 35.67, 10.10, "city", 0.6)]
    nominatim[("Kairouan, Tozeur", "tn")] = [hit("Kairouan", 33.92, 8.12, "road", 0.05, "highway")]
    assert places.verify_place("Kairouan", "Tozeur", anchor=tozeur).lat == 35.67
    # When a street is what was asked for, it is still found.
    nominatim[("Rue El Kasbah", "tn")] = [hit("Rue El Kasbah", 35.68, 10.10, "road", 0.05, "highway")]
    assert places.verify_place("Rue El Kasbah", "Kairouan", anchor=kairouan) is not None


def test_an_avenue_is_the_one_in_the_middle_of_town(nominatim):
    tunis = place("Tunis", 36.80, 10.18, kind="city", category="place")
    name = "Avenue Habib Bourguiba"
    nominatim[(name, "tn")] = [hit(name, 36.77, 10.04, "road", 0.05, "highway")]
    nominatim[(f"{name}, Tunis", "tn")] = [hit(name, 36.87, 10.34, "road", 0.05, "highway"),
                                           hit(name, 36.80, 10.184, "road", 0.05, "highway")]
    assert places.verify_place(name, "Tunis", anchor=tunis).lon == 10.184


def test_describing_words_are_dropped_in_french_and_english(nominatim):
    for name, core in {
        "village berbère de Chenini": "Chenini", "grande cascade de Tamerza": "Tamerza",
        "site archéologique de Dougga": "Dougga", "the old medina of Tozeur": "Tozeur",
        "Oasis de montagne de Midès": "Midès", "l'oasis d'El Guettar": "El Guettar",
        "Chebika Oasis": "Chebika", "Old Medina": "", "Bardo Museum": "",
    }.items():
        assert places._core_name(name) == core, name
    anchor = place("Tataouine", 32.93, 10.45, kind="town", category="place")
    nominatim[("Chenini", "tn")] = [hit("Chenini", 32.91, 10.26, "village", 0.4)]
    assert places.verify_place("village berbère de Chenini", "Tataouine", anchor=anchor).name == "Chenini"
    # What comes back must carry the name that was asked for.
    nominatim[("Midès", "tn")] = [hit("Rue des Oliviers", 32.92, 10.30, "road", 0.1, "highway")]
    assert places.verify_place("Oasis de Midès", "Tataouine", anchor=anchor) is None
