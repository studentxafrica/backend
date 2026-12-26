"""The presentation set for staging: `flask jobs demo`."""
from __future__ import annotations

import pytest

from app.jobs import demo
from tests.integration.api.test_jobs import JOBS, as_admin  # noqa: F401
from tests.support import access_token_from, bearer

pytestmark = pytest.mark.integration

ADMIN = f"{JOBS}/admin/listings"


@pytest.fixture
def staging(app, monkeypatch):
    monkeypatch.setitem(app.config, "ENVIRONMENT", "staging")


def run(app, *args, password=None):
    return app.test_cli_runner().invoke(
        args=["jobs", "demo", *args], input=f"{password}\n{password}\n" if password else None)


def test_it_adds_listings_in_every_state(app, client, staging, as_admin):
    result = run(app)
    assert result.exit_code == 0, result.output
    assert "Added sample listings (11 live, 6 pending, 1 rejected, 3 closed)" in result.output

    counts = client.get(ADMIN, headers=as_admin).json["data"]["counts"]
    assert counts == {"pending": 6, "live": 11, "rejected": 1, "closed": 3, "reported": 1}

    public = client.get(JOBS, query_string={"per_page": 100}).json["data"]
    assert public["pagination"]["total"] == 11
    assert {job["type"] for job in public["jobs"]} == {
        "internship", "attachment", "graduate_programme", "entry_level"}

    waiting = client.get(ADMIN, query_string={"status": "pending"}, headers=as_admin).json["data"]["listings"]
    by_title = {listing["title"]: listing for listing in waiting}
    assert by_title["Hotel Management Trainee"]["asksForPayment"] is True
    assert by_title["Business Analyst Intern"]["draftedAutomatically"] is True
    assert "since" in by_title["Water Engineering Intern"]["returnReason"]


def test_it_adds_activity_reports_and_adverts_left_out(app, client, staging, as_admin):
    run(app)

    reported = client.get(ADMIN, query_string={"reported": "true"}, headers=as_admin).json["data"]
    assert [listing["title"] for listing in reported["listings"]] == ["Sales Intern"]

    left_out = client.get(f"{JOBS}/admin/dropped-adverts", headers=as_admin).json["data"]["adverts"]
    assert {advert["droppedBy"] for advert in left_out} == {"ai", "other"}
    assert len(left_out) == len(demo.LEFT_OUT)

    sources = client.get(f"{JOBS}/admin/sources", headers=as_admin).json["data"]
    sources = sources["sources"] if isinstance(sources, dict) else sources
    samples = [s for s in sources if s["name"].startswith("Sample: ")]
    assert len(samples) == 3 and all(s["status"] == "paused" for s in samples)

    from app import db
    from app.models import JobListingDailyCount
    assert db.session.query(JobListingDailyCount).count() > 20


def test_running_it_again_replaces_the_set(app, client, staging, as_admin):
    run(app)
    result = run(app)

    assert result.exit_code == 0, result.output
    assert client.get(ADMIN, headers=as_admin).json["data"]["pagination"]["total"] == len(demo.LISTINGS)


def test_remove_takes_out_only_the_set(app, client, staging, as_admin):
    own = client.post(ADMIN, json={"employer": "Safaricom", "title": "Real listing",
                                   "applyUrl": "https://careers.example.co.ke/real"}, headers=as_admin)
    assert own.status_code == 201
    run(app, "--students", password="sample-pass-1")

    result = run(app, "--remove")

    assert "Removed 21 sample listings, 3 sample sources and 5 sample students" in result.output
    titles = [listing["title"] for listing in client.get(ADMIN, headers=as_admin).json["data"]["listings"]]
    assert titles == ["Real listing"]


def test_sample_students_can_sign_in_and_see_their_matches(app, client, staging, db_session):
    result = run(app, "--students", password="sample-pass-1")
    assert result.exit_code == 0, result.output
    assert "wanjiru.kamau@example.com" in result.output

    response = client.post("/api/v1/auth/user/login",
                           json={"email": "wanjiru.kamau@example.com", "password": "sample-pass-1"})
    assert response.status_code == 200
    app.config["JOBS_MATCHING"] = True
    try:
        jobs = client.get(JOBS, headers=bearer(access_token_from(response))).json["data"]
    finally:
        app.config["JOBS_MATCHING"] = False
    assert jobs["sort"] == "best"
    assert jobs["jobs"][0]["title"] == "Software Engineering Intern"


def test_without_students_none_are_added(app, staging, db_session):
    from app import db
    from app.models import Consumer
    run(app)
    assert db.session.query(Consumer).filter(Consumer.email.like("%@example.com")).count() == 0


def test_it_is_refused_in_production(app, client, monkeypatch, as_admin):
    monkeypatch.setitem(app.config, "ENVIRONMENT", "production")

    result = run(app)

    assert result.exit_code != 0
    assert "production" in result.output
    assert client.get(ADMIN, headers=as_admin).json["data"]["pagination"]["total"] == 0

