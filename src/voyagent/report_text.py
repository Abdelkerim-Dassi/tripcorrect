"""The words of an itinerary report, in English and French.

``finding(language, key, **values)`` returns a finding's title and detail. Adding a
language means adding one entry to each table here and one in
``web/static/report.js``. Weekdays are stored in English everywhere and only
turned into the reader's language when they are written out.
"""

from __future__ import annotations

import re
from datetime import date

LANGUAGES = ("en", "fr")

_WEEKDAYS_FR = {
    "Monday": "lundi", "Tuesday": "mardi", "Wednesday": "mercredi", "Thursday": "jeudi",
    "Friday": "vendredi", "Saturday": "samedi", "Sunday": "dimanche",
}
_MONTHS_FR = (
    "janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
    "octobre", "novembre", "décembre",
)

# key -> (title, detail). "_one" and "_many" pairs are picked by the caller.
_FINDINGS = {
    "en": {
        "moved": ("{name} was moved to Day {day}",
                  "It was on Day {before}, when it is closed ({closed})."),
        "closed": ("{name} is closed on {weekday}s",
                   "The plan puts it on Day {day}, a {weekday}.{hours} Move it to another day."),
        "maybe_closed": ("{name} may be closed on {weekday}s",
                         "A page we found says so. The plan puts it on Day {day}, a {weekday}: check before you go."),
        "shops_closed": ("{name}: many shops may be shut on {weekday}s",
                         "The plan puts it on Day {day}, a {weekday}. The streets stay open; go on another day for the shops."),
        "other_day": ("{name}: mainly on {open}",
                      "The plan puts it on Day {day}, a {weekday}. Expect little or nothing that day, or move it."),
        "main_day": ("{name}: mainly on {open}",
                     "It is on Day {day}. Add your first day above and we'll check the weekday for you."),
        "closing_day": ("{name} is closed on {closed}",
                        "It is on Day {day}. Add your first day above and we'll check the weekday for you."),
        "far_service": ("{name} is about {km} km from {city}",
                        "{where}A meal or a bed that far away usually means the plan named the wrong place."),
        "far_sight": ("{name} is about {km} km from {city}",
                      "{where}Either the plan means a different place, or this is a long detour for Day {day}."),
        "no_trace": ("No trace of {name}",
                     "It is not on the map near {city} and a web search for the exact name found nothing. "
                     "AI planners do invent places: confirm it exists before Day {day} depends on it."),
        "web_only_one": ("1 place found online but not on the map",
                         "{names}. Probably real, but we couldn't check where it is, so distances for it "
                         "aren't counted."),
        "web_only_many": ("{count} places found online but not on the map",
                          "{names}. Probably real, but we couldn't check where they are, so distances for them "
                          "aren't counted."),
        "not_found_one": ("1 place couldn't be found on the map",
                          "{names}. The name may be misspelled or translated, or the place may not exist. "
                          "Search for each before you count on it."),
        "not_found_many": ("{count} places couldn't be found on the map",
                           "{names}. The name may be misspelled or translated, or the place may not exist. "
                           "Search for each before you count on it."),
        "long_day": ("Day {day} is about {time} of driving",
                     "{route}: about {km} km by road, before any return trip, stops or traffic. "
                     "Drop a stop or split the day."),
        "long_day_estimated": ("Day {day} is about {time} of driving",
                               "{route}: about {km} km by road (our estimate), before any return trip, stops or "
                               "traffic. Drop a stop or split the day."),
        "packed": ("Day {day} lists {count} sights",
                   "Three or four is what fits in a day once travel, queues and meals are counted."),
        "book_ahead_one": ("Book ahead: {names}",
                           "This usually needs a timed ticket bought in advance, and popular slots sell out days "
                           "or weeks before. Buy on the official site before you fix the rest of the day around it."),
        "book_ahead_many": ("Book ahead: {names}",
                            "These usually need a timed ticket bought in advance, and popular slots sell out days "
                            "or weeks before. Buy on the official site before you fix the rest of the day around it."),
        "holiday": ("Day {day} is a public holiday: {name}",
                    "Museums, shops and public transport often close or keep reduced hours. Check each sight's "
                    "opening times for that date."),
        "friday_mosque": ("Day {day} is a Friday",
                          "{names}: mosques usually close to visitors around the midday prayer on Fridays. "
                          "Go early or late."),
        "friday": ("Day {day} is a Friday",
                   "Keep about 12:00 to 14:00 free for the Friday prayer, and expect some shops and sites to "
                   "pause around it."),
        "ramadan": ("This trip falls in Ramadan",
                    "{first} to {last} (calculated; the local start can differ by a day). Many restaurants close "
                    "in daylight and sites keep shorter hours, so confirm each day's opening times."),
        "no_dates": ("Closing days weren't matched to weekdays",
                     "Add the first day of your trip and run the check again to see which visits fall on a day "
                     "the place is closed."),
    },
    "fr": {
        "moved": ("{name} : déplacé au jour {day}",
                  "La visite était prévue le jour {before}, un jour de fermeture ({closed})."),
        "closed": ("Fermé le {weekday} : {name}",
                   "Le programme le place au jour {day}, un {weekday}.{hours} À déplacer à un autre jour."),
        "maybe_closed": ("Peut-être fermé le {weekday} : {name}",
                         "C'est ce qu'indique une page que nous avons trouvée. Le programme le place au jour {day}, "
                         "un {weekday} : à vérifier avant d'y aller."),
        "shops_closed": ("Beaucoup de boutiques peut-être fermées le {weekday} : {name}",
                         "Le programme le place au jour {day}, un {weekday}. Les rues restent ouvertes ; pour les "
                         "boutiques, mieux vaut un autre jour."),
        "other_day": ("Surtout {open} : {name}",
                      "Le programme le place au jour {day}, un {weekday}. Il y aura peu ou rien à voir ce "
                      "jour-là : à déplacer si possible."),
        "main_day": ("Surtout {open} : {name}",
                     "Prévu au jour {day}. Indiquez la date de départ pour que nous vérifiions le jour de "
                     "la semaine."),
        "closing_day": ("Fermé {closed} : {name}",
                        "Prévu au jour {day}. Indiquez la date de départ pour que nous vérifiions le jour de "
                        "la semaine."),
        "far_service": ("{name} est à environ {km} km de {city}",
                        "{where}Un repas ou une nuit aussi loin signifie souvent que le programme se trompe "
                        "d'adresse."),
        "far_sight": ("{name} est à environ {km} km de {city}",
                      "{where}Soit le programme parle d'un autre lieu, soit c'est un long détour pour le "
                      "jour {day}."),
        "no_trace": ("Aucune trace de {name}",
                     "Ce lieu n'est pas sur la carte près de {city} et une recherche web du nom exact n'a rien "
                     "donné. Les IA inventent parfois des lieux : vérifiez qu'il existe avant d'organiser le "
                     "jour {day} autour."),
        "web_only_one": ("1 lieu trouvé en ligne mais pas sur la carte",
                         "{names}. Il existe probablement, mais nous n'avons pas pu vérifier où il se trouve ; "
                         "il n'entre donc pas dans le calcul des distances."),
        "web_only_many": ("{count} lieux trouvés en ligne mais pas sur la carte",
                          "{names}. Ils existent probablement, mais nous n'avons pas pu vérifier où ils se "
                          "trouvent ; ils n'entrent donc pas dans le calcul des distances."),
        "not_found_one": ("1 lieu introuvable sur la carte",
                          "{names}. Le nom est peut-être mal écrit ou traduit, ou le lieu n'existe pas. "
                          "À rechercher avant de compter dessus."),
        "not_found_many": ("{count} lieux introuvables sur la carte",
                           "{names}. Les noms sont peut-être mal écrits ou traduits, ou les lieux n'existent "
                           "pas. À rechercher avant de compter dessus."),
        "long_day": ("Jour {day} : environ {time} de route",
                     "{route} : environ {km} km par la route, sans compter le retour, les pauses et la "
                     "circulation. Retirez une étape ou répartissez-la sur deux jours."),
        "long_day_estimated": ("Jour {day} : environ {time} de route",
                               "{route} : environ {km} km par la route (notre estimation), sans compter le "
                               "retour, les pauses et la circulation. Retirez une étape ou répartissez-la sur "
                               "deux jours."),
        "packed": ("Jour {day} : {count} visites prévues",
                   "Avec les trajets, les files d'attente et les repas, trois ou quatre visites tiennent dans "
                   "une journée."),
        "book_ahead_one": ("À réserver à l'avance : {names}",
                           "Ce lieu demande en général un billet horodaté, et les créneaux les plus demandés "
                           "partent des jours ou des semaines avant. Réservez sur le site officiel avant de "
                           "fixer le reste de la journée."),
        "book_ahead_many": ("À réserver à l'avance : {names}",
                            "Ces lieux demandent en général un billet horodaté, et les créneaux les plus "
                            "demandés partent des jours ou des semaines avant. Réservez sur les sites officiels "
                            "avant de fixer le reste de la journée."),
        "holiday": ("Jour {day} férié : {name}",
                    "Musées, commerces et transports sont souvent fermés ou en horaires réduits. Vérifiez les "
                    "horaires de chaque visite à cette date."),
        "friday_mosque": ("Le jour {day} est un vendredi",
                          "{names} : les mosquées ferment en général aux visiteurs autour de la prière de la "
                          "mi-journée. Allez-y tôt ou en fin d'après-midi."),
        "friday": ("Le jour {day} est un vendredi",
                   "Gardez le créneau de 12 h à 14 h environ pour la prière du vendredi ; certains commerces "
                   "et sites font une pause à ce moment-là."),
        "ramadan": ("Ce voyage tombe pendant le ramadan",
                    "Du {first} au {last} (dates calculées ; le début local peut varier d'un jour). Beaucoup de "
                    "restaurants ferment en journée et les sites ont des horaires réduits : confirmez les "
                    "horaires de chaque jour."),
        "no_dates": ("Les jours de fermeture n'ont pas été comparés à vos dates",
                     "Indiquez le premier jour du voyage et relancez la vérification pour voir quelles visites "
                     "tombent un jour de fermeture."),
    },
}

_PHRASES = {
    "en": {
        "usual_hours": " Usual hours: {hours}.",
        "map_puts_it": "The map puts it in {where}. ",
        "the_destination": "the destination",
        "only_first_chars": "Only the first {count} characters were read.",
        "trimmed": "Long itinerary: the first {count} places were checked, spread over every day.",
        "unnamed": "Not checked, because the plan gives no name to look up: {names}.",
        "too_short": "Paste the itinerary itself: the day-by-day plan with its places.",
        "no_places": "We couldn't find named places in this text. Paste a day-by-day plan that names the "
                     "sights, restaurants or towns.",
        "busy": "The AI step is busy right now. Please try again in a minute.",
        "fix_intro": "An independent check of this itinerary against OpenStreetMap and published opening "
                     "hours found these problems. Please fix them and keep everything else the same:",
        "fix_outro": "For each restaurant or hotel you keep, give its exact address so I can verify it.",
        "recheck_note": "Checked again from the earlier report: closing days, holidays and driving. The places "
                        "themselves were not looked up again.",
    },
    "fr": {
        "usual_hours": " Horaires habituels : {hours}.",
        "map_puts_it": "La carte le situe à {where}. ",
        "the_destination": "la destination",
        "only_first_chars": "Seuls les {count} premiers caractères ont été lus.",
        "trimmed": "Programme long : les {count} premiers lieux ont été vérifiés, répartis sur tous les jours.",
        "unnamed": "Non vérifié, car le programme ne donne pas de nom à chercher : {names}.",
        "too_short": "Collez le programme lui-même : le déroulé jour par jour avec les lieux.",
        "no_places": "Nous n'avons pas trouvé de lieux nommés dans ce texte. Collez un programme jour par jour "
                     "qui cite les sites, restaurants ou villes.",
        "busy": "L'étape d'IA est très demandée en ce moment. Réessayez dans une minute.",
        "fix_intro": "Une vérification indépendante de ce programme (OpenStreetMap et horaires publiés) a relevé "
                     "les problèmes suivants. Corrige-les sans changer le reste :",
        "fix_outro": "Pour chaque restaurant ou hôtel conservé, donne l'adresse exacte pour que je puisse la vérifier.",
        "recheck_note": "Nouvelle vérification à partir du rapport précédent : jours de fermeture, jours fériés et "
                        "trajets. Les lieux eux-mêmes n'ont pas été recherchés à nouveau.",
    },
}


def language(code: str) -> str:
    """``code`` when reports exist in it, else English."""
    return code if code in LANGUAGES else "en"


def finding(lang: str, key: str, **values) -> tuple[str, str]:
    """The title and detail of one finding."""
    title, detail = _FINDINGS[language(lang)][key]
    return title.format(**values), detail.format(**values)


def phrase(lang: str, key: str, **values) -> str:
    return _PHRASES[language(lang)][key].format(**values)


def join(lang: str, names: list[str]) -> str:
    """"A, B and C"."""
    word = " et " if language(lang) == "fr" else " and "
    return ", ".join(names[:-1]) + (word if len(names) > 1 else "") + names[-1]


def weekday(lang: str, name: str) -> str:
    return _WEEKDAYS_FR.get(name, name) if language(lang) == "fr" else name


def opening_hours(lang: str, text: str) -> str:
    """Published hours with their weekdays in ``lang``: "Tu-Su 09:30-16:30" is
    "mar.-dim. 09:30-16:30" in French."""
    if language(lang) != "fr":
        return text
    for english, french in _WEEKDAYS_FR.items():
        # Monday(s), Mon or Mo, with or without a full stop.
        text = re.sub(rf"\b{english}s?\b", french, text, flags=re.IGNORECASE)
        text = re.sub(rf"\b(?:{english[:3]}|{english[:2]})\b\.?", f"{french[:3]}.", text)
    return re.sub(r"\b(?:closed|off)\b", "fermé", text, flags=re.IGNORECASE)


def on_weekdays(lang: str, names: list[str]) -> str:
    """"Mondays and Tuesdays", "le lundi et le mardi"."""
    if language(lang) == "fr":
        return join(lang, [f"le {weekday(lang, n)}" for n in names])
    return join(lang, [f"{n}s" for n in names])


def day_month(lang: str, when: date, year: bool = False) -> str:
    if language(lang) == "fr":
        number = "1er" if when.day == 1 else str(when.day)
        return f"{number} {_MONTHS_FR[when.month - 1]}" + (f" {when.year}" if year else "")
    return f"{when:%d %B %Y}" if year else f"{when:%d %B}"
