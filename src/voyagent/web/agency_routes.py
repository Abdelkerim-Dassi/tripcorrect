"""Pages and API for travel agencies (see ``voyagent.agencies``).

- ``/agencies``            what the plan offers, and sign-up (``/agences`` in French)
- ``/a/{slug}``            an agency's public page: its clients check a trip here
- ``/agency``              the private dashboard. The key sits after ``#`` in the
                           address, so it never reaches server logs; the page
                           sends it in the ``X-Agency-Key`` header
- ``/admin``               the operator's list (needs ``VOYAGENT_ADMIN_KEY``)
"""

from __future__ import annotations

import hmac
import os
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Callable

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from voyagent import agencies, limits, report_text, review, stats
from voyagent.agencies import AgencyError
from voyagent.jobs import CheckJob
from voyagent.web.wording import AGENCY_PAGE, PITCH

ADMIN_KEY = os.environ.get("VOYAGENT_ADMIN_KEY", "")
#: Shown on /agencies. The checkout link is where a subscription is bought
#: (Polar or another merchant of record); until it is set the page says that
#: the plan is free while it is being tried out.
PRICE = os.environ.get("VOYAGENT_AGENCY_PRICE", "$19")  # for one month
# "$19" reads "19 $" in French.
PRICES = {"en": PRICE, "fr": re.sub(r"^([$€£])(.+)$", "\\2\u00a0\\1", PRICE)}
CHECKOUT_URL = os.environ.get("VOYAGENT_AGENCY_CHECKOUT_URL", "")
SIGNUPS_PER_IP = 3
#: The made-up agency behind /agencies/example.
EXAMPLE_AGENCY = {"slug": "example", "colour": "#1f6f78"}
EXAMPLE_NAME = {"en": "Your Agency", "fr": "Votre agence"}
REQUESTS_PER_IP = 5
DASHBOARD_CALLS_PER_IP = 2000


@dataclass
class Site:
    """What these routes need from the main app."""

    page: Callable[..., HTMLResponse]
    limit: Callable[[str, Request, int], None]
    start: Callable[[CheckJob], dict]
    finished_check: Callable[[str], dict]
    itinerary_text: Callable[[str], str]
    require_config: Callable[[], None]


class SignUp(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(max_length=200)
    whatsapp: str = Field("", max_length=60)
    website: str = Field("", max_length=300)
    language: str = "en"
    accept: bool = Field(False, description="Agrees to the terms and the privacy page")


class Profile(BaseModel):
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    whatsapp: str | None = Field(None, max_length=60)
    website: str | None = Field(None, max_length=300)
    colour: str | None = Field(None, max_length=20)
    intro: str | None = Field(None, max_length=1000)
    language: str | None = Field(None, max_length=10)


class Logo(BaseModel):
    data: str = Field("", max_length=3_000_000, description="data:image/png;base64,... or empty to remove")


class ClientCheck(BaseModel):
    text: str
    start: date | None = None
    halal: bool = False
    label: str = Field("", max_length=200, description="Dashboard only: the client's name or a file number")


class ClientRequest(BaseModel):
    check_id: str = Field("", max_length=20)
    name: str = Field(max_length=200)
    contact: str = Field(max_length=200)
    travellers: str = Field("", max_length=100)
    message: str = Field("", max_length=2000)
    itinerary: str = Field("", max_length=20000)
    consent: bool = False


class Recheck(BaseModel):
    start: date | None = None


class Operator(BaseModel):
    paid_until: date | None = None
    new_key: bool = False


def _answer(action: Callable, *args, **kwargs):
    """Run an agencies call, turning its errors into HTTP ones."""
    try:
        return action(*args, **kwargs)
    except AgencyError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


def _record(job: CheckJob, source: str, label: str = "", replaces: str = "", taken: str = "") -> None:
    """After an agency's check: keep it on the dashboard, or give the check back."""
    if job.status == "done":
        agencies.add_report(job.agency, job.to_dict(), label, source, replaces)
    elif taken:
        agencies.give_back(job.agency, taken)


def _example_in(lang: str, check: dict) -> dict:
    """The example report with its findings written in ``lang``. Offline: the
    places and hours are the ones already in the report."""
    report = review.recheck({**check["report"], "language": lang})
    return {**check, "report": {**report, "changes": None, "notes": []}}


def build(site: Site) -> APIRouter:
    router = APIRouter()

    def agency_or_404(slug: str) -> dict:
        profile = agencies.get(slug)
        if profile is None:
            raise HTTPException(404, "This page doesn't exist.")
        return profile

    def signed_in(request: Request, key: str) -> dict:
        site.limit("agencyapi", request, DASHBOARD_CALLS_PER_IP)
        profile = agencies.by_key(key)
        if profile is None:
            raise HTTPException(401, "This dashboard link isn't valid. It may have been replaced.")
        return profile

    def operator(request: Request, key: str) -> None:
        site.limit("adminapi", request, DASHBOARD_CALLS_PER_IP)
        if not ADMIN_KEY or not hmac.compare_digest(key.encode(), ADMIN_KEY.encode()):
            raise HTTPException(404, "Not found.")

    def start_check(profile: dict, req: ClientCheck, source: str) -> dict:
        site.require_config()
        text = site.itinerary_text(req.text)
        taken = agencies.use_check(profile)
        if not taken:
            raise HTTPException(402, "no_checks_left")
        job = CheckJob(
            text, req.start, req.halal, prepared_by=profile["name"], agency=profile["slug"],
            language=profile["language"],
            on_finish=lambda j: _record(j, source, req.label, taken=taken),
        )
        try:
            answer = site.start(job)
        except HTTPException:  # too many checks running
            agencies.give_back(profile["slug"], taken)
            raise
        stats.hit("agency_check")
        return answer

    # --- Sign-up -----------------------------------------------------------------

    @router.get("/agencies", response_class=HTMLResponse)
    @router.get("/agences", response_class=HTMLResponse)
    def pitch(request: Request):
        lang = "fr" if request.url.path == "/agences" else "en"
        return site.page(
            request, "agencies.html", lang=lang, p=PITCH[lang], price=PRICES[lang], checkout_url=CHECKOUT_URL,
            trial=agencies.TRIAL_CHECKS, monthly=agencies.MONTHLY_CHECKS,
            is_open=agencies.lasting_storage(),
        )

    @router.get("/agencies/example", response_class=HTMLResponse)
    def example(request: Request, lang: str = "en"):
        lang = report_text.language(lang)
        check = _example_in(lang, site.finished_check("example"))
        report = check["report"]
        return site.page(
            request, "agency_report.html", check=check, report=report, t=AGENCY_PAGE[lang], lang=lang,
            agency=agencies.public({**EXAMPLE_AGENCY, "name": EXAMPLE_NAME[lang], "language": lang}),
            checked_on=report_text.day_month(lang, date.fromtimestamp(check["created"]), year=True),
            starts_on=report_text.day_month(lang, date.fromisoformat(report["start_date"]), year=True),
            is_example=True,
        )

    @router.post("/api/agencies", status_code=201)
    def sign_up(req: SignUp, request: Request) -> dict:
        if not agencies.lasting_storage():
            raise HTTPException(503, "Agency pages aren't open yet. Please come back soon.")
        if not req.accept:
            raise HTTPException(422, "Please accept the terms to open your page.")
        site.limit("agencysignup", request, SIGNUPS_PER_IP)
        profile, key = _answer(
            agencies.create, req.name, req.email, req.whatsapp, req.website, req.language)
        stats.hit("agency_signup")
        return {"slug": profile["slug"], "key": key}

    # --- The agency's public page ----------------------------------------------------

    @router.get("/a/{slug}", response_class=HTMLResponse)
    def client_page(request: Request, slug: str):
        profile = agency_or_404(slug)
        return site.page(
            request, "agency_page.html", agency=agencies.public(profile),
            t=AGENCY_PAGE[profile["language"]], can_check=agencies.allowance(profile)["left"] > 0,
        )

    @router.get("/a/{slug}/logo.png")
    def logo(slug: str) -> Response:
        picture = agencies.logo(slug)
        if picture is None:
            raise HTTPException(404, "No logo.")
        return Response(picture, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    @router.post("/api/a/{slug}/checks", status_code=202)
    def client_check(slug: str, req: ClientCheck, request: Request) -> dict:
        profile = agency_or_404(slug)
        site.limit("check", request, limits.CHECKS_PER_IP)
        req.label = ""  # labels are the agency's own notes
        return start_check(profile, req, "client")

    @router.post("/api/a/{slug}/requests", status_code=201)
    def client_request(slug: str, req: ClientRequest, request: Request) -> dict:
        profile = agency_or_404(slug)
        if not req.consent:
            raise HTTPException(422, "Please agree to send your details to the agency.")
        check = None
        if req.check_id:
            check = site.finished_check(req.check_id)
            if check.get("agency") != slug:
                raise HTTPException(422, "This report belongs to another page.")
        site.limit("agencyrequest", request, REQUESTS_PER_IP)
        _answer(agencies.add_request, profile["slug"], req.name, req.contact, req.message,
                req.travellers, req.itinerary, check)
        stats.hit("agency_request")
        return {"ok": True}

    # --- Dashboard ------------------------------------------------------------------------

    @router.get("/agency", response_class=HTMLResponse)
    def dashboard(request: Request):
        return site.page(request, "agency_dashboard.html", price=PRICE, checkout_url=CHECKOUT_URL)

    @router.get("/api/agency")
    def overview(request: Request, x_agency_key: str = Header("")) -> dict:
        profile = signed_in(request, x_agency_key)
        return {
            "profile": agencies.public(profile), "allowance": agencies.allowance(profile),
            **agencies.activity(profile["slug"]),
        }

    @router.patch("/api/agency")
    def save_profile(req: Profile, request: Request, x_agency_key: str = Header("")) -> dict:
        profile = signed_in(request, x_agency_key)
        return agencies.public(_answer(agencies.update, profile["slug"], req.model_dump(exclude_none=True)))

    @router.put("/api/agency/logo")
    def save_logo(req: Logo, request: Request, x_agency_key: str = Header("")) -> dict:
        profile = signed_in(request, x_agency_key)
        return agencies.public(_answer(agencies.set_logo, profile["slug"], req.data))

    @router.post("/api/agency/checks", status_code=202)
    def own_check(req: ClientCheck, request: Request, x_agency_key: str = Header("")) -> dict:
        return start_check(signed_in(request, x_agency_key), req, "agency")

    @router.post("/api/agency/reports/{check_id}/recheck", status_code=202)
    def recheck(check_id: str, req: Recheck, request: Request, x_agency_key: str = Header("")) -> dict:
        profile = signed_in(request, x_agency_key)
        check = site.finished_check(check_id)
        if check.get("agency") != profile["slug"]:
            raise HTTPException(404, "This report isn't one of yours.")
        # Counted per agency, not per visitor: its colleagues share the number.
        if not limits.spend(f"agencyrecheck:{profile['slug']}", limits.AGENCY_RECHECKS):
            raise HTTPException(429, "That's enough second checks for today. It resets at midnight UTC.")
        stats.hit("recheck_started")
        return site.start(CheckJob(
            "", req.start, prepared_by=profile["name"], agency=profile["slug"],
            language=profile["language"], recheck_of=check,
            on_finish=lambda j: _record(j, "agency", replaces=check_id),
        ))

    @router.delete("/api/agency/{kind}/{entry_id}", status_code=204)
    def forget(kind: str, entry_id: str, request: Request, x_agency_key: str = Header("")) -> None:
        profile = signed_in(request, x_agency_key)
        if kind not in ("requests", "reports"):
            raise HTTPException(404, "Not found.")
        agencies.drop(profile["slug"], kind, entry_id)

    @router.delete("/api/agency", status_code=204)
    def close(request: Request, x_agency_key: str = Header("")) -> None:
        agencies.remove(signed_in(request, x_agency_key)["slug"])

    # --- Operator ------------------------------------------------------------------------------

    @router.get("/admin", response_class=HTMLResponse)
    def admin(request: Request):
        if not ADMIN_KEY:
            raise HTTPException(404, "Not found.")
        return site.page(request, "admin.html")

    @router.get("/api/admin/agencies")
    def admin_list(request: Request, x_admin_key: str = Header("")) -> dict:
        operator(request, x_admin_key)
        return {"agencies": agencies.everyone(), "now": time.time()}

    @router.post("/api/admin/agencies/{slug}")
    def admin_change(slug: str, req: Operator, request: Request, x_admin_key: str = Header("")) -> dict:
        operator(request, x_admin_key)
        agency_or_404(slug)
        if req.new_key:
            return {"key": agencies.new_key(slug)}
        return {"paid_until": _answer(agencies.set_paid_until, slug, req.paid_until)["paid_until"]}

    @router.delete("/api/admin/agencies/{slug}", status_code=204)
    def admin_remove(slug: str, request: Request, x_admin_key: str = Header("")) -> None:
        operator(request, x_admin_key)
        agency_or_404(slug)
        agencies.remove(slug)

    return router
