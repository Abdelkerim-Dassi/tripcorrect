"""Public holidays for a country, computed offline by the ``holidays`` package.

Sights and shops often close or keep short hours on a public holiday, and a
trip plan rarely knows the day is one. The package (MIT licence, no network)
covers holidays with fixed or computed dates and also Eid and other holidays
of the Islamic calendar, which it marks "(estimated)" where the real date
depends on moon sighting.

It replaced the Nager.Date API, whose terms ask commercial users for a
sponsorship.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import holidays as calendars

log = logging.getLogger(__name__)


@lru_cache(maxsize=256)
def public_holidays(country_code: str, year: int, language: str = "en") -> dict[str, str]:
    """``{"2026-12-25": "Christmas Day", ...}`` for nationwide holidays.

    Names are in ``language`` when the package has them, otherwise in English.
    Empty when the country isn't covered.
    """
    country = (country_code or "").upper()
    if len(country) != 2 or not country.isalpha():
        return {}
    try:
        spoken = getattr(calendars, country, None)
        offered = getattr(spoken, "supported_languages", None) or ()
        wanted = next((o for o in offered if o.split("_")[0] == language), None)
        if wanted is None and "en_US" in offered:
            wanted = "en_US"
        found = calendars.country_holidays(country, years=int(year), language=wanted)
    except (NotImplementedError, ValueError, OverflowError) as exc:
        log.info("No holiday calendar for %s %s: %s", country, year, type(exc).__name__)
        return {}
    return {day.isoformat(): name for day, name in sorted(found.items())}
