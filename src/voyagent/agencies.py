"""Travel agencies: a branded check page, client requests and an allowance.

An agency gets a public page (``/a/<slug>``) where its clients paste the trip
an AI planned for them. The report carries the agency's name, logo and colour,
and ends with "ask us to fix it", which lands in the agency's private
dashboard as a request with the client's plan and contact details.

There are no passwords: a private key opens the dashboard. Only a hash of it
is stored, so it can be replaced but not read back.

Records (see ``storage``):

- ``agency/<slug>``          the profile and the date it is paid until
- ``agencykey/<hash>``       which agency a key opens
- ``agencylog/<slug>``       checks used, reports made, client requests
- ``agencylogo/<slug>``      the logo, re-encoded as PNG
- ``agencylist/all``         every slug, for the operator's page
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import os
import re
import secrets
import threading
import time
import unicodedata
import uuid
from datetime import date, datetime, timezone

from voyagent import report_text, storage


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


#: Checks an agency can make before it has to pay, in total.
TRIAL_CHECKS = _env_int("VOYAGENT_AGENCY_TRIAL_CHECKS", 10)
#: Checks per calendar month once it pays. A real number, not "unlimited":
#: every check spends searches and model calls.
MONTHLY_CHECKS = _env_int("VOYAGENT_AGENCY_MONTHLY_CHECKS", 100)
#: Client requests hold personal details, so they are not kept for ever.
REQUEST_DAYS = 180
MAX_REQUESTS = 200
MAX_REPORTS = 100
DEFAULT_COLOUR = "#1f6f78"
MAX_LOGO_BYTES = 2_000_000
_LOGO_BOX = (480, 160)

#: Every read-change-write goes through this lock: the app is one process.
_lock = threading.RLock()


class AgencyError(ValueError):
    """Something the person filling in the form can fix; the message is for them."""


# --- Cleaning what people type ---------------------------------------------------


def _line(value: str, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _email(value: str) -> str:
    value = _line(value, 120)
    if value and not re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']{2,}", value):
        raise AgencyError("That email address doesn't look right.")
    return value


def _phone(value: str) -> str:
    """Digits with the country code, as WhatsApp links need them."""
    digits = re.sub(r"\D", "", str(value or ""))
    digits = digits[2:] if digits.startswith("00") else digits
    if digits and not 8 <= len(digits) <= 15:
        raise AgencyError("Write the WhatsApp number with its country code, like +216 20 123 456.")
    return digits


def _website(value: str) -> str:
    value = _line(value, 200)
    if value and "://" not in value:
        value = f"https://{value}"
    if value and not re.fullmatch(r"https?://[^\s\"'<>]+\.[^\s\"'<>]+", value):
        raise AgencyError("That website address doesn't look right.")
    return value


def _colour(value: str) -> str:
    value = str(value or "").strip().lower()
    return value if re.fullmatch(r"#[0-9a-f]{6}", value) else DEFAULT_COLOUR


_CLEAN = {
    "name": lambda v: _line(v, 60),
    "email": _email,
    "whatsapp": _phone,
    "website": _website,
    "colour": _colour,
    "intro": lambda v: _line(v, 240),
    "language": report_text.language,
}


def _slugify(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40].strip("-") or "agency"


def ink_on(colour: str) -> str:
    """The readable text colour on ``colour``: white, or near-black on light ones."""
    channels = [int(_colour(colour)[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    # The colour with the higher contrast ratio against the background.
    return "#ffffff" if 1.05 / (luminance + 0.05) >= (luminance + 0.05) / 0.058 else "#1d1a20"


# --- Accounts ----------------------------------------------------------------------


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:48]


def lasting_storage() -> bool:
    """Whether a new account would survive a restart. On a host without a disk
    (Render's free plan) that needs Upstash."""
    return storage.is_remote() or not os.environ.get("RENDER")


def create(name: str, email: str, whatsapp: str = "", website: str = "",
           language: str = "en") -> tuple[dict, str]:
    """Open an account. Returns the profile and its private key, shown once."""
    profile = {
        "name": _CLEAN["name"](name), "email": _email(email), "whatsapp": _phone(whatsapp),
        "website": _website(website), "language": report_text.language(language),
        "colour": DEFAULT_COLOUR, "intro": "", "logo": 0, "paid_until": "", "created": time.time(),
    }
    if len(profile["name"]) < 2:
        raise AgencyError("Tell us your agency's name.")
    if not profile["email"]:
        raise AgencyError("We need an email address to reach you about your page.")
    key = secrets.token_urlsafe(24)
    with _lock:
        slug = _slugify(profile["name"])
        while storage.load("agency", slug):
            slug = f"{_slugify(profile['name'])}-{secrets.token_hex(2)}"
        profile.update(slug=slug, key_hash=_hash(key))
        stored = storage.save("agency", slug, profile) and storage.save(
            "agencykey", profile["key_hash"], {"slug": slug})
        if not stored:
            storage.delete("agency", slug)
            raise RuntimeError("The account couldn't be saved. Please try again in a minute.")
        everyone = (storage.load("agencylist", "all") or {}).get("slugs", [])
        storage.save("agencylist", "all", {"slugs": [*everyone, slug]})
    return profile, key


def get(slug: str) -> dict | None:
    return storage.load("agency", slug) if re.fullmatch(r"[a-z0-9-]{1,60}", slug or "") else None


def by_key(key: str) -> dict | None:
    """The agency a private key opens, or ``None``."""
    if not key or len(key) > 100:
        return None
    record = storage.load("agencykey", _hash(key))
    agency = get(record.get("slug", "")) if record else None
    return agency if agency and agency.get("key_hash") == _hash(key) else None


def update(slug: str, changes: dict) -> dict:
    """Change profile fields; unknown fields are ignored."""
    clean = {k: _CLEAN[k](v) for k, v in changes.items() if k in _CLEAN and v is not None}
    if len(clean.get("name", "ok")) < 2:
        raise AgencyError("Tell us your agency's name.")
    if clean.get("email") == "":
        raise AgencyError("We need an email address to reach you about your page.")
    return _change(slug, clean)


def _change(slug: str, values: dict) -> dict:
    with _lock:
        profile = get(slug)
        if profile is None:
            raise AgencyError("This agency doesn't exist any more.")
        profile.update(values)
        if not storage.save("agency", slug, profile):
            raise RuntimeError("That couldn't be saved. Please try again in a minute.")
    return profile


def set_paid_until(slug: str, until: date | None) -> dict:
    return _change(slug, {"paid_until": until.isoformat() if until else ""})


def new_key(slug: str) -> str:
    """Replace the private key; the old one stops working."""
    key = secrets.token_urlsafe(24)
    with _lock:
        old = (get(slug) or {}).get("key_hash", "")
        storage.save("agencykey", _hash(key), {"slug": slug})
        _change(slug, {"key_hash": _hash(key)})
        if old:
            storage.delete("agencykey", old)
    return key


def remove(slug: str) -> None:
    """Delete the account, its client requests and its logo."""
    with _lock:
        profile = get(slug) or {}
        if profile.get("key_hash"):
            storage.delete("agencykey", profile["key_hash"])
        for kind in ("agency", "agencylog", "agencylogo"):
            storage.delete(kind, slug)
        everyone = (storage.load("agencylist", "all") or {}).get("slugs", [])
        storage.save("agencylist", "all", {"slugs": [s for s in everyone if s != slug]})


def everyone() -> list[dict]:
    """Every agency with its usage, newest first, for the operator."""
    slugs = (storage.load("agencylist", "all") or {}).get("slugs", [])
    found = []
    for slug in slugs:
        profile = get(slug)
        if profile:
            found.append({
                **{k: profile.get(k) for k in ("slug", "name", "email", "whatsapp", "website", "paid_until", "created")},
                "allowance": allowance(profile), "requests": len(_log(slug)["requests"]),
            })
    return sorted(found, key=lambda a: -(a["created"] or 0))


def public(profile: dict) -> dict:
    """What clients may see of an agency."""
    return {
        **{k: profile.get(k, "") for k in ("slug", "name", "email", "whatsapp", "website", "colour", "intro", "language")},
        "ink": ink_on(profile.get("colour", "")),
        "logo_url": f"/a/{profile['slug']}/logo.png?v={profile['logo']}" if profile.get("logo") else "",
    }


# --- Logo ------------------------------------------------------------------------------


def set_logo(slug: str, data_url: str) -> dict:
    """Store a logo from a ``data:image/...;base64,`` string ("" removes it).

    The picture is decoded and drawn again as a small PNG, so nothing but
    pixels from the uploaded file is ever served.
    """
    from PIL import Image, UnidentifiedImageError

    if not data_url:
        storage.delete("agencylogo", slug)
        return _change(slug, {"logo": 0})
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        if len(raw) > MAX_LOGO_BYTES:
            raise AgencyError("That logo is too large. Use a file under 2 MB.")
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as picture:
            if picture.width * picture.height > 25_000_000:
                raise AgencyError("That logo has too many pixels. Use a smaller version.")
            small = picture.convert("RGBA")
            small.thumbnail(_LOGO_BOX)
    except (IndexError, binascii.Error, UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise AgencyError("We couldn't read that image. Use a PNG, JPG or WebP file.") from exc
    out = io.BytesIO()
    small.save(out, "PNG", optimize=True)
    if not storage.save("agencylogo", slug, {"png": base64.b64encode(out.getvalue()).decode()}):
        raise RuntimeError("The logo couldn't be saved. Please try again in a minute.")
    return _change(slug, {"logo": int(time.time())})


def logo(slug: str) -> bytes | None:
    record = storage.load("agencylogo", slug) if get(slug) else None
    return base64.b64decode(record["png"]) if record else None


# --- Allowance --------------------------------------------------------------------------


def _log(slug: str) -> dict:
    log = storage.load("agencylog", slug) or {}
    log.setdefault("trial", 0)
    log.setdefault("months", {})
    log.setdefault("reports", [])
    oldest = time.time() - REQUEST_DAYS * 86400
    log["requests"] = [r for r in log.get("requests", []) if r.get("created", 0) >= oldest]
    return log


def _month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _paid(profile: dict) -> bool:
    return bool(profile.get("paid_until")) and profile["paid_until"] >= datetime.now(timezone.utc).date().isoformat()


def allowance(profile: dict) -> dict:
    """``{"plan", "used", "limit", "left", "paid_until"}`` right now."""
    log, paid = _log(profile["slug"]), _paid(profile)
    used = log["months"].get(_month(), 0) if paid else log["trial"]
    limit = MONTHLY_CHECKS if paid else TRIAL_CHECKS
    return {
        "plan": "pro" if paid else "trial", "used": used, "limit": limit,
        "left": max(0, limit - used), "paid_until": profile.get("paid_until", ""),
    }


def use_check(profile: dict) -> str:
    """Take one check from the allowance. Returns what it was taken from (give
    it to :func:`give_back` if the check fails), or "" when none is left."""
    with _lock:
        if not allowance(profile)["left"]:
            return ""
        log = _log(profile["slug"])
        source = _month() if _paid(profile) else "trial"
        if source == "trial":
            log["trial"] += 1
        else:
            log["months"] = {source: log["months"].get(source, 0) + 1}
        storage.save("agencylog", profile["slug"], log)
    return source


def give_back(slug: str, source: str) -> None:
    """Return a check that failed: nobody pays for an error."""
    with _lock:
        log = _log(slug)
        if source == "trial":
            log["trial"] = max(0, log["trial"] - 1)
        elif log["months"].get(source):
            log["months"][source] -= 1
        storage.save("agencylog", slug, log)


# --- Reports and client requests ------------------------------------------------------------


def add_report(slug: str, check: dict, label: str = "", source: str = "", replaces: str = "") -> None:
    """Remember a finished check so it can be found, and checked again before departure."""
    with _lock:
        if get(slug) is None:
            return
        log = _log(slug)
        _list_report(log, check, label, source, replaces)
        storage.save("agencylog", slug, log)


def _list_report(log: dict, check: dict, label: str, source: str, replaces: str) -> None:
    """Put a check at the top of ``log``, in place of the one it ``replaces``."""
    report = check.get("report") or {}
    entry = {
        "id": check["id"], "created": check.get("created") or time.time(),
        "label": _line(label, 80), "source": source,
        "destination": report.get("destination", ""), "start_date": report.get("start_date", ""),
        "problems": report.get("summary", {}).get("problems", 0),
        "warnings": report.get("summary", {}).get("warnings", 0),
    }
    same = {check["id"], replaces}
    previous = next((r for r in log["reports"] if r["id"] in same), None)
    if previous:
        entry["label"], entry["source"] = previous["label"] or entry["label"], previous["source"]
    log["reports"] = [entry, *(r for r in log["reports"] if r["id"] not in same)][:MAX_REPORTS]


def add_request(slug: str, name: str, contact: str, message: str = "", travellers: str = "",
                itinerary: str = "", check: dict | None = None) -> dict:
    """A client asking the agency to take over. Raises when it can't be stored."""
    report = (check or {}).get("report") or {}
    entry = {
        "id": uuid.uuid4().hex[:12], "created": time.time(),
        "name": _line(name, 80), "contact": _line(contact, 120), "travellers": _line(travellers, 40),
        "message": str(message or "").strip()[:1000], "itinerary": str(itinerary or "").strip()[:20000],
        "check_id": (check or {}).get("id", ""), "destination": report.get("destination", ""),
        "start_date": report.get("start_date", ""), "problems": report.get("summary", {}).get("problems", 0),
    }
    if len(entry["name"]) < 2 or len(entry["contact"]) < 5:
        raise AgencyError("Add your name and a phone number or email so the agency can reply.")
    with _lock:
        log = _log(slug)
        log["requests"] = [entry, *log["requests"]][:MAX_REQUESTS]
        if check:  # the version the client sent, which may have newer dates than the first
            _list_report(log, check, entry["name"], "client", check.get("replaces", ""))
        if not storage.save("agencylog", slug, log):
            raise RuntimeError("Your request couldn't be sent. Please contact the agency directly.")
    return entry


def drop(slug: str, kind: str, entry_id: str) -> None:
    """Remove one client request or one report from the dashboard."""
    with _lock:
        log = _log(slug)
        log[kind] = [r for r in log[kind] if r["id"] != entry_id]
        storage.save("agencylog", slug, log)


def activity(slug: str) -> dict:
    log = _log(slug)
    return {"requests": log["requests"], "reports": log["reports"]}
