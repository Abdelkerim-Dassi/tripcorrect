"""Offline tests for agency pages: accounts, allowance, client requests, access."""

import base64
import io
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from voyagent import agencies, limits, review, stats, storage  # noqa: E402
from voyagent.jobs import CheckJob  # noqa: E402
from voyagent.web import agency_routes  # noqa: E402
from voyagent.web import app as web  # noqa: E402

TEXT = "Day 1: Bardo National Museum, then lunch at Dar El Jeld in the Medina of Tunis."


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(stats, "_memory", {})
    monkeypatch.setattr(limits, "_counts", {})
    monkeypatch.setattr(web, "_require_config", lambda: None)
    monkeypatch.setattr(web, "_checks", {})
    monkeypatch.setattr(web, "_saved", set())
    monkeypatch.setattr(agency_routes, "SIGNUPS_PER_IP", 50)
    monkeypatch.setattr(agency_routes, "ADMIN_KEY", "operator-key")

    def run(text, start=None, halal=False, destination="", on_progress=None, max_stops=28, lang="en"):
        report = web._example_check()["report"]
        return review.recheck({**report, "language": lang}, start)

    monkeypatch.setattr(review, "run", run)
    # Nothing here may reach the network: looking hours up again costs searches.
    monkeypatch.setattr(review, "_refresh_hours", lambda *a: pytest.fail("went online"))

    def start(self):  # run now, in this thread
        self.run()
        return self

    monkeypatch.setattr(CheckJob, "start", start)
    return TestClient(web.app)


def open_page(client, name="Atlas Voyages", **extra):
    body = {"name": name, "email": "hello@atlas.example", "whatsapp": "+216 20 123 456", "accept": True, **extra}
    made = client.post("/api/agencies", json=body)
    assert made.status_code == 201, made.text
    return made.json()["slug"], {"X-Agency-Key": made.json()["key"]}


def test_sign_up_needs_real_details_and_consent(client):
    good = {"name": "Atlas Voyages", "email": "hello@atlas.example", "accept": True}
    for wrong in ({"accept": False}, {"email": "nope"}, {"name": " "}, {"whatsapp": "123"}, {"website": "javascript:alert(1)"}):
        assert client.post("/api/agencies", json={**good, **wrong}).status_code == 422, wrong
    first, second = open_page(client)[0], open_page(client)[0]
    assert first == "atlas-voyages" and second.startswith("atlas-voyages-") and first != second


def test_sign_up_is_closed_where_accounts_would_be_lost(client, monkeypatch):
    monkeypatch.setenv("RENDER", "true")  # a host without a disk, and no Upstash
    body = {"name": "Atlas", "email": "hello@atlas.example", "accept": True}
    assert client.post("/api/agencies", json=body).status_code == 503
    assert "aren't open yet" in client.get("/agencies").text.replace("&#39;", "'")


def test_client_checks_a_trip_and_the_agency_gets_the_request(client):
    slug, key = open_page(client, language="fr")
    page = client.get(f"/a/{slug}")
    assert "Atlas Voyages" in page.text and '<html lang="fr">' in page.text and "noindex" in page.text
    job = client.post(f"/api/a/{slug}/checks", json={"text": TEXT, "start": "2026-12-14", "label": "sneaky"}).json()
    shared = client.get(f"/c/{job['id']}")
    assert "Atlas Voyages" in shared.text and "14 décembre 2026" in shared.text
    findings = client.get(f"/api/checks/{job['id']}").json()["report"]["issues"]
    assert findings[0]["title"].startswith("Fermé le lundi")
    assert "For travel agencies" not in shared.text  # none of our own promotion to its clients
    assert 'data-tickets="' not in shared.text

    request = {"check_id": job["id"], "name": "Nadia", "contact": "+33 6 12 34 56 78", "itinerary": TEXT, "consent": True}
    assert client.post(f"/api/a/{slug}/requests", json={**request, "consent": False}).status_code == 422
    assert client.post(f"/api/a/{slug}/requests", json={**request, "contact": ""}).status_code == 422
    assert client.post(f"/api/a/{slug}/requests", json=request).status_code == 201

    desk = client.get("/api/agency", headers=key).json()
    assert desk["requests"][0]["name"] == "Nadia" and desk["requests"][0]["problems"] >= 1
    assert desk["requests"][0]["itinerary"] == TEXT and desk["requests"][0]["start_date"] == "2026-12-14"
    # Listed under the name the client gave, not a label slipped into the check.
    assert desk["reports"][0]["source"] == "client" and desk["reports"][0]["label"] == "Nadia"
    assert desk["allowance"]["used"] == 1
    # The itinerary is in the request only, never in the public report.
    assert TEXT not in shared.text and TEXT not in client.get(f"/api/checks/{job['id']}").text
    client.delete(f"/api/agency/requests/{desk['requests'][0]['id']}", headers=key)
    assert client.get("/api/agency", headers=key).json()["requests"] == []


def test_one_agency_cannot_reach_another(client):
    slug_a, key_a = open_page(client, "Atlas")
    slug_b, key_b = open_page(client, "Borealis")
    job = client.post("/api/agency/checks", json={"text": TEXT, "label": "File 12"}, headers=key_a).json()
    assert client.get("/api/agency").status_code == 401
    assert client.get("/api/agency", headers={"X-Agency-Key": "guess"}).status_code == 401
    assert client.get("/api/agency", headers=key_b).json()["reports"] == []
    assert client.post(f"/api/agency/reports/{job['id']}/recheck", json={}, headers=key_b).status_code == 404
    stolen = {"check_id": job["id"], "name": "Nadia", "contact": "nadia@x.example", "consent": True}
    assert client.post(f"/api/a/{slug_b}/requests", json=stolen).status_code == 422
    # The agency's private note never shows on the public report or API.
    assert "File 12" not in client.get(f"/c/{job['id']}").text + client.get(f"/api/checks/{job['id']}").text
    page = client.get(f"/a/{slug_a}").text
    assert key_a["X-Agency-Key"] not in page and "key_hash" not in page


def test_trial_runs_out_then_a_paid_month_opens(client, monkeypatch):
    monkeypatch.setattr(agencies, "TRIAL_CHECKS", 2)
    monkeypatch.setattr(agencies, "MONTHLY_CHECKS", 3)
    slug, key = open_page(client)
    codes = [client.post(f"/api/a/{slug}/checks", json={"text": TEXT}).status_code for _ in range(3)]
    assert codes == [202, 202, 402]
    # Clients can still write to the agency, and are never told about its plan.
    page = client.get(f"/a/{slug}").text
    assert "Online checks are paused" in page and "trial" not in page.lower()
    plain = {"name": "Nadia", "contact": "nadia@x.example", "itinerary": TEXT, "consent": True}
    assert client.post(f"/api/a/{slug}/requests", json=plain).status_code == 201

    until = (date.today() + timedelta(days=31)).isoformat()
    path = f"/api/admin/agencies/{slug}"
    assert client.post(path, json={"paid_until": until}).status_code == 404  # no operator key
    assert client.post(path, json={"paid_until": until}, headers={"X-Admin-Key": "operator-key"}).status_code == 200
    allowance = client.get("/api/agency", headers=key).json()["allowance"]
    assert allowance["plan"] == "pro" and allowance["left"] == 3
    assert client.post(f"/api/a/{slug}/checks", json={"text": TEXT}).status_code == 202
    yesterday = (date.today() - timedelta(days=2)).isoformat()
    client.post(path, json={"paid_until": yesterday}, headers={"X-Admin-Key": "operator-key"})
    assert client.get("/api/agency", headers=key).json()["allowance"]["left"] == 0


def test_a_failed_check_is_given_back(client, monkeypatch):
    _, key = open_page(client)

    def broken(*args, **kwargs):
        raise review.ReviewError("no places")

    monkeypatch.setattr(review, "run", broken)
    job = client.post("/api/agency/checks", json={"text": TEXT}, headers=key).json()
    assert job["status"] == "error"
    desk = client.get("/api/agency", headers=key).json()
    assert desk["allowance"]["used"] == 0 and desk["reports"] == []


def test_recheck_replaces_the_report_and_is_free(client):
    _, key = open_page(client)
    job = client.post("/api/agency/checks", json={"text": TEXT, "start": "2026-12-14", "label": "Ben Ali family"}, headers=key).json()
    again = client.post(f"/api/agency/reports/{job['id']}/recheck", json={"start": "2026-12-15"}, headers=key).json()
    desk = client.get("/api/agency", headers=key).json()
    assert [r["id"] for r in desk["reports"]] == [again["id"]]
    assert desk["reports"][0]["label"] == "Ben Ali family" and desk["reports"][0]["start_date"] == "2026-12-15"
    assert desk["allowance"]["used"] == 1
    assert client.get(f"/c/{job['id']}").status_code == 200  # the link the client has still works
    public = client.post("/api/checks/example/recheck", json={"start": "2026-12-15"})
    assert public.status_code == 202 and public.json()["report"]["changes"]["gone"]


def test_profile_logo_and_key_replacement(client):
    from PIL import Image

    slug, key = open_page(client)
    saved = client.patch("/api/agency", json={"colour": "#FFD400", "website": "atlas.example", "intro": "<b>Hi</b>", "paid_until": "2099-01-01"}, headers=key).json()
    assert saved["colour"] == "#ffd400" and saved["ink"] == "#1d1a20" and saved["website"] == "https://atlas.example"
    assert client.get("/api/agency", headers=key).json()["allowance"]["plan"] == "trial"  # can't pay itself
    assert "<b>Hi</b>" not in client.get(f"/a/{slug}").text
    assert client.patch("/api/agency", json={"colour": "red;}body{x:y"}, headers=key).json()["colour"] == agencies.DEFAULT_COLOUR
    picture = io.BytesIO()
    Image.new("RGB", (1200, 600), "navy").save(picture, "JPEG")
    data = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    assert client.put("/api/agency/logo", json={"data": data}, headers=key).json()["logo_url"]
    served = Image.open(io.BytesIO(client.get(f"/a/{slug}/logo.png").content))
    assert served.format == "PNG" and served.height <= 160
    svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload='alert(1)'/>").decode()
    assert client.put("/api/agency/logo", json={"data": svg}, headers=key).status_code == 422

    admin = {"X-Admin-Key": "operator-key"}
    new = client.post(f"/api/admin/agencies/{slug}", json={"new_key": True}, headers=admin).json()["key"]
    assert client.get("/api/agency", headers=key).status_code == 401
    assert client.get("/api/agency", headers={"X-Agency-Key": new}).status_code == 200
    assert [a["slug"] for a in client.get("/api/admin/agencies", headers=admin).json()["agencies"]] == [slug]
    assert client.delete("/api/agency", headers={"X-Agency-Key": new}).status_code == 204
    assert client.get(f"/a/{slug}").status_code == 404 and client.get("/api/admin/agencies", headers=admin).json()["agencies"] == []


def test_old_client_requests_expire(client, monkeypatch):
    slug, key = open_page(client)
    agencies.add_request(slug, "Nadia", "nadia@x.example")
    now = agencies.time.time()
    monkeypatch.setattr(agencies.time, "time", lambda: now + (agencies.REQUEST_DAYS + 1) * 86400)
    assert client.get("/api/agency", headers=key).json()["requests"] == []


def test_ticket_links_are_optional_and_only_on_our_own_pages(client, monkeypatch):
    slug, _ = open_page(client)
    assert 'data-tickets=""' in client.get("/").text
    monkeypatch.setattr(web, "TICKETS_URL", "https://tickets.example/?q={query}&pid=1")
    assert 'data-tickets="https://tickets.example/?q={query}&amp;pid=1"' in client.get("/c/example").text
    assert "tickets.example" not in client.get(f"/a/{slug}").text
    assert client.post("/api/ticket-click").status_code == 204


def test_admin_is_hidden_without_a_key(client, monkeypatch):
    assert client.get("/admin").status_code == 200
    monkeypatch.setattr(agency_routes, "ADMIN_KEY", "")
    assert client.get("/admin").status_code == 404
    assert client.get("/api/admin/agencies", headers={"X-Admin-Key": ""}).status_code == 404


def test_pages_show_words_not_python(client):
    slug, _ = open_page(client)
    for path in (f"/a/{slug}", "/agencies/example", "/agencies/example?lang=fr", "/agencies", "/agences"):
        page = client.get(path).text
        assert "built-in method" not in page and "object at 0x" not in page, path
    assert "19\u00a0$ par mois" in client.get("/agences").text


def test_a_request_lists_the_dates_the_client_sent(client):
    slug, key = open_page(client)
    first = client.post(f"/api/a/{slug}/checks", json={"text": TEXT, "start": "2026-12-14"}).json()["id"]
    client.get(f"/api/checks/{first}")
    # The client tries another date on the public report, then sends that one.
    second = client.post(f"/api/checks/{first}/recheck", json={"start": "2026-12-15"}).json()["id"]
    assert "replaces" not in client.get(f"/api/checks/{second}").json()
    sent = {"check_id": second, "name": "Nadia", "contact": "nadia@example.com", "consent": True}
    assert client.post(f"/api/a/{slug}/requests", json=sent).status_code == 201
    reports = client.get("/api/agency", headers=key).json()["reports"]
    assert [(r["id"], r["start_date"], r["label"]) for r in reports] == [(second, "2026-12-15", "Nadia")]
