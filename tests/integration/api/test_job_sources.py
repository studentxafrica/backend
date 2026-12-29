"""Administrators adding, pausing and removing job sources, and the `flask jobs` commands."""
from __future__ import annotations

import pytest

from app.jobs.collect.fetch import Fetcher
from tests.integration.api.test_jobs import as_admin  # noqa: F401  (fixture)
from tests.support import bearer
from tests.unittest.test_job_collect_fetch import FakeWeb

pytestmark = pytest.mark.integration

SOURCES = "/api/v1/jobs/admin/sources"
GH = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"


@pytest.fixture
def add(client, as_admin):
    def _add(**body):
        response = client.post(SOURCES, json={"name": "Acme", "kind": "greenhouse", "address": "acme",
                                              "employer": "Acme Ltd", **body}, headers=as_admin)
        assert response.status_code == 201, response.json
        return response.json["data"]
    return _add


@pytest.fixture
def fake_web(monkeypatch):
    web = FakeWeb({"https://boards-api.greenhouse.io/robots.txt": (404, "")})
    monkeypatch.setattr("app.api.jobs.sources.Fetcher", lambda: Fetcher(delay=0, session=web, sleep=lambda s: None))
    return web


def test_adding_a_source(client, as_admin, add):
    source = add(options={"link_pattern": " /jobs/ "})
    assert {k: source[k] for k in ("name", "kind", "kindLabel", "address", "employer", "status", "health", "addedBy")} == {
        "name": "Acme", "kind": "greenhouse", "kindLabel": "Greenhouse job board", "address": "acme",
        "employer": "Acme Ltd", "status": "active", "health": "not_run", "addedBy": "admin:ops-admin"}
    assert source["options"] == {"link_pattern": "/jobs/"}


@pytest.mark.parametrize("body, problem", [
    ({"kind": "linkedin"}, "kind must be one of"),
    ({"address": "acme/jobs?x=1"}, "board's name as it appears in its address on Greenhouse"),
    ({"kind": "careers_page", "address": "bank.example/careers"}, "full web address"),
    ({"kind": "careers_page", "address": None}, "Careers page address is required"),
    ({"kind": "reliefweb", "address": "Kenya"}, "three-letter country code"),
    ({"kind": "feed", "address": "jobs.example/feed.xml"}, "full web address"),
    ({"kind": "feed", "address": ""}, "Feed address is required"),
    ({"options": {"kenya_only": "yes"}}, "kenya_only must be true or false"),
    ({"name": ""}, "Name is required"),
    ({"options": {"depth": 3}}, "Unknown option: depth"),
])
def test_a_source_must_make_sense(client, as_admin, body, problem):
    response = client.post(SOURCES, json={"name": "Acme", "kind": "greenhouse", "address": "acme", **body}, headers=as_admin)
    assert response.status_code == 400
    assert problem in response.json["message"]


def test_names_are_unique(client, as_admin, add):
    add()
    response = client.post(SOURCES, json={"name": "Acme", "kind": "lever", "address": "acme"}, headers=as_admin)
    assert response.status_code == 409
    other = add(name="Other", address="other")
    assert client.put(f"{SOURCES}/{other['id']}", json={"name": "Acme"}, headers=as_admin).status_code == 409


def test_pausing_editing_and_resuming(client, as_admin, add):
    source = add()
    response = client.put(f"{SOURCES}/{source['id']}", json={"status": "paused", "address": "acme-ke"}, headers=as_admin)
    assert response.status_code == 200
    assert (response.json["data"]["status"], response.json["data"]["health"], response.json["data"]["address"]) == (
        "paused", "paused", "acme-ke")
    assert client.put(f"{SOURCES}/{source['id']}", json={"status": "gone"}, headers=as_admin).status_code == 400
    assert client.put(f"{SOURCES}/{source['id']}", json={"kind": "lever"}, headers=as_admin).json["data"]["kind"] == "greenhouse"


def test_removing_a_source_keeps_what_it_found(client, as_admin, add, fake_web):
    from app import db
    from app.models import CollectedAdvert, JobListing
    source = add()
    fake_web.pages[GH] = (200, {"jobs": [{"title": "Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                                          "location": {"name": "Nairobi"}}]})
    client.post(f"{SOURCES}/{source['id']}/run", headers=as_admin)
    assert client.delete(f"{SOURCES}/{source['id']}", headers=as_admin).status_code == 200
    assert client.get(SOURCES, headers=as_admin).json["data"]["sources"] == []
    [listing] = db.session.query(JobListing).all()
    assert listing.source == "Acme"
    assert db.session.query(CollectedAdvert).one().source_id is None
    assert client.delete(f"{SOURCES}/{source['id']}", headers=as_admin).status_code == 404


def test_running_one_source_now(client, as_admin, add, fake_web):
    source = add()
    fake_web.pages[GH] = (200, {"jobs": [{"title": "Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                                          "location": {"name": "Nairobi"}}]})
    response = client.post(f"{SOURCES}/{source['id']}/run", headers=as_admin)
    assert response.status_code == 200
    data = response.json["data"]
    assert (data["found"], data["passedOn"], data["waitingForCheck"], data["error"]) == (1, 1, 0, None)
    assert (data["source"]["health"], data["source"]["lastFound"], data["source"]["lastNew"]) == ("working", 1, 1)


def test_running_a_source_says_what_happened_to_listings_whose_adverts_were_taken_down(
        client, as_admin, add, fake_web, monkeypatch):
    from datetime import timedelta
    from app.jobs.service import today
    source = add()
    fake_web.pages[GH] = (200, {"jobs": [{"title": "Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                                          "location": {"name": "Nairobi"}}]})
    client.post(f"{SOURCES}/{source['id']}/run", headers=as_admin)
    fake_web.pages[GH] = (200, {"jobs": []})
    client.post(f"{SOURCES}/{source['id']}/run", headers=as_admin)
    tomorrow = today() + timedelta(days=1)
    monkeypatch.setattr("app.jobs.collect.today", lambda: tomorrow)
    data = client.post(f"{SOURCES}/{source['id']}/run", headers=as_admin).json["data"]
    assert (data["takenDown"], data["listingsClosed"], data["listingsRejected"]) == (1, 0, 1)


def test_failing_sources_come_first_and_are_counted(client, as_admin, add, fake_web):
    good, bad = add(name="Good", address="good"), add(name="Bad", address="bad")
    fake_web.pages["https://boards-api.greenhouse.io/v1/boards/good/jobs?content=true"] = (200, {"jobs": []})
    client.post(f"{SOURCES}/{good['id']}/run", headers=as_admin)
    for _ in range(3):
        client.post(f"{SOURCES}/{bad['id']}/run", headers=as_admin)
    data = client.get(SOURCES, headers=as_admin).json["data"]
    assert [(s["name"], s["health"]) for s in data["sources"]] == [("Bad", "failing"), ("Good", "working")]
    assert data["failing"] == 1
    assert data["sources"][0]["lastError"].startswith("Nothing at https://boards-api.greenhouse.io/v1/boards/bad/jobs")
    assert {k["value"] for k in data["kinds"]} == {"greenhouse", "lever", "workable", "reliefweb", "careers_page", "feed"}


@pytest.mark.parametrize("method, path", [("get", ""), ("post", ""), ("put", "/x"), ("delete", "/x"), ("post", "/x/run")])
def test_sources_are_for_administrators_only(client, consumer_token, method, path):
    client.delete_cookie("access_token")
    assert getattr(client, method)(SOURCES + path, json={}).status_code == 401
    assert getattr(client, method)(SOURCES + path, json={}, headers=bearer(consumer_token)).status_code in (401, 403)


# Commands -------------------------------------------------------------------

def test_sample_sources_can_be_added_outside_production(app, db_session):
    from app import db
    from app.jobs.samples import SAMPLE_SOURCES
    from app.models import JobSource
    runner = app.test_cli_runner()
    result = runner.invoke(args=["jobs", "add-sample-sources"])
    assert result.exit_code == 0, result.output
    assert f"Added {len(SAMPLE_SOURCES)} sample sources." in result.output
    assert db.session.query(JobSource).filter_by(name="ReliefWeb Kenya").one().status == "paused"
    assert db.session.query(JobSource).filter_by(status="active").count() == len(SAMPLE_SOURCES) - 1

    again = runner.invoke(args=["jobs", "add-sample-sources"])
    assert "Added 0 sample sources." in again.output and "skipped (Another source already has that name)" in again.output


def test_sample_sources_are_refused_in_production_but_allowed_on_staging(app, db_session, monkeypatch):
    monkeypatch.setitem(app.config, "ENVIRONMENT", "production")
    result = app.test_cli_runner().invoke(args=["jobs", "add-sample-sources"])
    assert result.exit_code != 0 and "This is production" in result.output

    monkeypatch.setitem(app.config, "ENVIRONMENT", "staging")
    assert app.test_cli_runner().invoke(args=["jobs", "add-sample-sources"]).exit_code == 0


def test_the_collect_command_reports_each_source(app, client, as_admin, add, monkeypatch):
    web = FakeWeb({"https://boards-api.greenhouse.io/robots.txt": (404, ""),
                   GH: (200, {"jobs": [{"title": "Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                                        "location": {"name": "Nairobi"}}]})})
    monkeypatch.setattr("app.jobs.cli.Fetcher", lambda: Fetcher(delay=0, session=web, sleep=lambda s: None))
    add()
    add(name="Gone", address="gone")
    result = app.test_cli_runner().invoke(args=["jobs", "collect"])
    assert result.exit_code == 0, result.output
    assert "Acme: 1 advert, 1 new or changed passed on" in result.output
    assert "Gone: failed. Nothing at" in result.output
    assert "1 of 2 sources read." in result.output

    listing = app.test_cli_runner().invoke(args=["jobs", "sources"])
    assert "Acme [greenhouse] working" in listing.output and "Gone [greenhouse] last failed" in listing.output


# Dropped adverts --------------------------------------------------------------

DROPPED = "/api/v1/jobs/admin/dropped-adverts"


def _seen(source_id, n, outcome="dropped", reason=None, details=None, missed_days=0):
    from datetime import timedelta
    from app import db
    from app.jobs.service import advert_key, utcnow
    from app.models import CollectedAdvert
    url = f"https://boards.greenhouse.io/acme/jobs/{n}"
    record = CollectedAdvert(advert_key=advert_key(url), source_id=source_id, url=url, title=f"Role {n}",
                             fingerprint=str(n), outcome=outcome, drop_reason=reason, details=details,
                             missed_days=missed_days, last_seen_at=utcnow())
    record.created_at += timedelta(seconds=n)  # found in this order
    db.session.add(record)
    db.session.commit()
    return record.id


def test_dropped_adverts_are_listed_with_why(client, as_admin, add):
    source = add()
    _seen(source["id"], 1, reason="Senior role")
    _seen(source["id"], 2, reason="AI check: Requires 5 years' experience.")
    _seen(source["id"], 3, outcome="listed")
    _seen(source["id"], 4, reason="Taken down before it was checked")
    _seen(source["id"], 5, reason="AI check: Based in Brazil.", missed_days=2)  # since taken down
    data = client.get(DROPPED, headers=as_admin).json["data"]
    assert {(a["title"], a["source"], a["droppedBy"], a["reason"]) for a in data["adverts"]} == {
        ("Role 1", "Acme", "other", "Senior role"),
        ("Role 2", "Acme", "ai", "Requires 5 years' experience.")}
    assert data["pagination"]["total"] == 2
    assert data["adverts"][0]["url"] == "https://boards.greenhouse.io/acme/jobs/2"  # newest first

    only_ai = client.get(f"{DROPPED}?dropped_by=ai", headers=as_admin).json["data"]["adverts"]
    assert [a["title"] for a in only_ai] == ["Role 2"]
    other = add(name="Other", address="other")
    assert client.get(f"{DROPPED}?source={other['id']}", headers=as_admin).json["data"]["adverts"] == []
    assert client.get(f"{DROPPED}?dropped_by=keyword", headers=as_admin).status_code == 400


def test_a_dropped_advert_can_be_sent_for_review(client, as_admin, add):
    from app import db
    from app.models import CollectedAdvert, JobListing
    source = add()
    details = {"employer": "Acme Ltd", "title": "Graduate Trainee", "type": "graduate_programme",
               "location": "Nairobi", "remote": False, "deadline": None,
               "applyUrl": "https://acme.example/apply/2", "sourceUrl": "https://boards.greenhouse.io/acme/jobs/2",
               "source": "Acme"}
    by_ai = _seen(source["id"], 2, reason="AI check: Not entry-level.", details=details)
    by_title = _seen(source["id"], 1, reason="Senior role")

    response = client.post(f"{DROPPED}/{by_ai}/review", headers=as_admin)
    assert response.status_code == 201, response.json
    listing = db.session.get(JobListing, response.json["data"]["listingId"])
    assert (listing.status, listing.title, listing.location, listing.apply_url, listing.added_by) == (
        "pending", "Graduate Trainee", "Nairobi", "https://acme.example/apply/2", "admin:ops-admin")
    record = db.session.get(CollectedAdvert, by_ai)
    assert (record.outcome, record.listing_id, record.drop_reason) == ("listed", listing.id, None)

    # Dropped before the AI check, it has only what the source gave.
    listing = db.session.get(JobListing, client.post(f"{DROPPED}/{by_title}/review", headers=as_admin)
                             .json["data"]["listingId"])
    assert (listing.employer, listing.title, listing.source, listing.source_url) == (
        "Acme Ltd", "Role 1", "Acme", "https://boards.greenhouse.io/acme/jobs/1")
    assert client.get(DROPPED, headers=as_admin).json["data"]["adverts"] == []

    again = client.post(f"{DROPPED}/{by_title}/review", headers=as_admin)
    assert again.status_code == 409 and "Only a dropped advert" in again.json["message"]
    assert client.post(f"{DROPPED}/nope/review", headers=as_admin).status_code == 404


def test_a_dropped_advert_already_added_by_hand_is_linked_to_that_listing(client, as_admin, add):
    from app import db
    from app.models import CollectedAdvert
    source = add()
    advert = _seen(source["id"], 1, reason="Senior role")
    by_hand = client.post("/api/v1/jobs/admin/listings", headers=as_admin, json={
        "employer": "Acme Ltd", "title": "Role 1", "sourceUrl": "https://boards.greenhouse.io/acme/jobs/1"})
    assert by_hand.status_code == 201, by_hand.json
    response = client.post(f"{DROPPED}/{advert}/review", headers=as_admin)
    assert response.status_code == 409 and response.json["existingId"] == by_hand.json["data"]["id"]
    record = db.session.get(CollectedAdvert, advert)
    assert (record.outcome, record.listing_id) == ("already_listed", by_hand.json["data"]["id"])


def test_a_dropped_advert_whose_source_was_removed_is_added_by_hand(client, as_admin, add):
    source = add()
    advert = _seen(source["id"], 1, reason="Senior role")
    client.delete(f"{SOURCES}/{source['id']}", headers=as_admin)
    response = client.post(f"{DROPPED}/{advert}/review", headers=as_admin)
    assert response.status_code == 409 and "add it as a listing by hand" in response.json["message"]


@pytest.mark.parametrize("method, path", [("get", ""), ("post", "/x/review")])
def test_dropped_adverts_are_for_administrators_only(client, consumer_token, method, path):
    client.delete_cookie("access_token")
    assert getattr(client, method)(DROPPED + path, json={}).status_code == 401
    assert getattr(client, method)(DROPPED + path, json={}, headers=bearer(consumer_token)).status_code in (401, 403)
