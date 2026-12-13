"""Views and Apply clicks on job listings, reports, and what administrators see of them."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.jobs.service import today
from tests.integration.api.test_jobs import (  # noqa: F401  (fixtures)
    ADMIN, JOBS, act, add, as_admin, expire, publish)
from tests.support import bearer

pytestmark = pytest.mark.integration


def admin_view(client, headers, listing):
    response = client.get(f"{ADMIN}/{listing['id']}", headers=headers)
    assert response.status_code == 200
    return response.json["data"]


# Counting ---------------------------------------------------------------

def test_views_and_apply_clicks_are_counted(client, as_admin, publish):
    job = publish()
    for _ in range(2):
        assert client.post(f"{JOBS}/{job['id']}/views").status_code == 204
    assert client.post(f"{JOBS}/{job['id']}/apply-clicks").status_code == 204

    seen = admin_view(client, as_admin, job)
    assert (seen["views"], seen["applyClicks"]) == (2, 1)


def test_signed_in_students_are_counted_too(client, consumer_token, as_admin, publish):
    job = publish()
    assert client.post(f"{JOBS}/{job['id']}/views", headers=bearer(consumer_token)).status_code == 204
    assert admin_view(client, as_admin, job)["views"] == 1


def test_a_new_listing_starts_at_zero(client, as_admin, add):
    seen = admin_view(client, as_admin, add())
    assert (seen["views"], seen["applyClicks"], seen["openReports"]) == (0, 0, 0)


@pytest.mark.parametrize("what", ["views", "apply-clicks"])
def test_only_open_jobs_are_counted(client, as_admin, add, publish, act, what):
    waiting = add(1)
    assert client.post(f"{JOBS}/{waiting['id']}/{what}").status_code == 404
    assert client.post(f"{JOBS}/no-such-job/{what}").status_code == 404

    closed = publish(2)
    act(closed, "close")
    assert client.post(f"{JOBS}/{closed['id']}/{what}").status_code == 410

    past = publish(3)
    expire(past)
    assert client.post(f"{JOBS}/{past['id']}/{what}").status_code == 410

    for listing in (waiting, closed, past):
        seen = admin_view(client, as_admin, listing)
        assert (seen["views"], seen["applyClicks"]) == (0, 0)


def test_totals_keep_nothing_about_the_visitor():
    from app.models import JobListingDailyCount, JobListingReport
    assert set(JobListingDailyCount.__table__.columns.keys()) == {"listing_id", "day", "views", "apply_clicks"}
    assert set(JobListingReport.__table__.columns.keys()) == {
        "id", "created_at", "updated_at", "listing_id", "reason", "details", "resolved_at", "resolved_by"}


def test_a_day_that_already_has_a_total_is_added_to(client, as_admin, publish):
    """The second count of the day updates the row the first one made."""
    from app import db
    from app.models import JobListingDailyCount
    job = publish()
    client.post(f"{JOBS}/{job['id']}/views")
    client.post(f"{JOBS}/{job['id']}/apply-clicks")
    client.post(f"{JOBS}/{job['id']}/views")
    rows = db.session.query(JobListingDailyCount).filter_by(listing_id=job["id"]).all()
    assert [(r.day, r.views, r.apply_clicks) for r in rows] == [(today(), 2, 1)]


# Reports ----------------------------------------------------------------

def test_anyone_can_report_an_open_job(client, as_admin, publish):
    job = publish()
    client.delete_cookie("access_token")
    response = client.post(f"{JOBS}/{job['id']}/reports", json={"reason": "fee", "details": "  Wants KSh 500  "})
    assert response.status_code == 201

    assert admin_view(client, as_admin, job)["openReports"] == 1
    reports = client.get(f"{ADMIN}/{job['id']}/reports", headers=as_admin).json["data"]
    assert [(r["reason"], r["reasonLabel"], r["details"], r["resolvedAt"]) for r in reports] == [
        ("fee", "It asks for money", "Wants KSh 500", None)]
    assert reports[0]["reportedAt"]


@pytest.mark.parametrize("body, problem", [
    ({"reason": "boring"}, "reason must be one of"),
    ({}, "reason must be one of"),
    ({"reason": "other"}, "Say what's wrong"),
    ({"reason": "wrong_details", "details": "   "}, "Say what's wrong"),
    ({"reason": "fee", "details": "x" * 1001}, "at most 1000"),
    ({"reason": "fee", "details": 5}, "must be text"),
])
def test_a_report_must_say_what_is_wrong(client, publish, body, problem):
    job = publish()
    response = client.post(f"{JOBS}/{job['id']}/reports", json=body)
    assert response.status_code == 400
    assert problem in response.json["message"]


def test_only_open_jobs_can_be_reported(client, add, publish, act):
    assert client.post(f"{JOBS}/{add(1)['id']}/reports", json={"reason": "fake"}).status_code == 404
    closed = publish(2)
    act(closed, "close")
    assert client.post(f"{JOBS}/{closed['id']}/reports", json={"reason": "fake"}).status_code == 410


def test_reported_listings_are_easy_to_find(client, as_admin, publish):
    reported, fine = publish(1), publish(2)
    client.post(f"{JOBS}/{reported['id']}/reports", json={"reason": "closed"})
    client.post(f"{JOBS}/{reported['id']}/reports", json={"reason": "broken_link"})

    page = client.get(f"{ADMIN}?reported=true", headers=as_admin).json["data"]
    assert [row["id"] for row in page["listings"]] == [reported["id"]]
    assert page["listings"][0]["openReports"] == 2
    assert page["counts"]["reported"] == 1
    everything = client.get(ADMIN, headers=as_admin).json["data"]["listings"]
    assert {row["id"]: row["openReports"] for row in everything} == {reported["id"]: 2, fine["id"]: 0}


def test_reports_can_be_marked_as_dealt_with(client, as_admin, publish):
    job = publish()
    client.post(f"{JOBS}/{job['id']}/reports", json={"reason": "closed"})
    response = client.post(f"{ADMIN}/{job['id']}/reports/resolve", headers=as_admin)
    assert response.status_code == 200 and response.json["data"]["resolved"] == 1
    client.post(f"{JOBS}/{job['id']}/reports", json={"reason": "fake"})

    reports = client.get(f"{ADMIN}/{job['id']}/reports", headers=as_admin).json["data"]
    # The one nobody has dealt with comes first.
    assert [(r["reason"], r["resolvedBy"]) for r in reports] == [("fake", None), ("closed", "admin:ops-admin")]
    assert admin_view(client, as_admin, job)["openReports"] == 1
    assert client.get(f"{ADMIN}?reported=true", headers=as_admin).json["data"]["counts"]["reported"] == 1


def test_closing_a_listing_deals_with_its_reports(client, as_admin, publish, act):
    job = publish()
    client.post(f"{JOBS}/{job['id']}/reports", json={"reason": "closed"})
    assert act(job, "close").status_code == 200
    assert admin_view(client, as_admin, job)["openReports"] == 0
    [report] = client.get(f"{ADMIN}/{job['id']}/reports", headers=as_admin).json["data"]
    assert report["resolvedBy"] == "admin:ops-admin"


@pytest.mark.parametrize("method, path", [
    ("get", "/{id}/reports"), ("post", "/{id}/reports/resolve"), ("get", "/../activity"),
])
def test_reports_and_totals_are_for_administrators_only(client, consumer_token, publish, method, path):
    job = publish()
    url = f"{ADMIN}{path.format(id=job['id'])}".replace("/listings/../", "/")
    client.delete_cookie("access_token")
    assert getattr(client, method)(url).status_code == 401
    assert getattr(client, method)(url, headers=bearer(consumer_token)).status_code in (401, 403)


# Totals over time -------------------------------------------------------

def test_weekly_totals(client, as_admin, publish, act):
    from app import db
    from app.models import JobListing, JobListingDailyCount
    this_week = today() - timedelta(days=today().weekday())

    current, ended, old = publish(1), publish(2), publish(3)
    # `ended` was live from three weeks ago until its deadline last week.
    row = db.session.get(JobListing, ended["id"])
    row.approved_at -= timedelta(weeks=3)
    row.deadline = this_week - timedelta(days=3)
    # `old` was closed before the weeks asked about.
    row = db.session.get(JobListing, old["id"])
    row.approved_at -= timedelta(weeks=10)
    row.status, row.closed_at = "closed", row.approved_at + timedelta(days=7)
    db.session.add(JobListingDailyCount(listing_id=ended["id"], day=this_week - timedelta(days=4), views=5, apply_clicks=2))
    db.session.add(JobListingDailyCount(listing_id=current["id"], day=this_week, views=3, apply_clicks=1))
    db.session.commit()
    client.post(f"{JOBS}/{current['id']}/views")

    response = client.get("/api/v1/jobs/admin/activity?weeks=4", headers=as_admin)
    assert response.status_code == 200
    weeks = response.json["data"]["weeks"]
    assert [w["weekStart"] for w in weeks] == [(this_week - timedelta(weeks=n)).isoformat() for n in (3, 2, 1, 0)]
    assert [(w["views"], w["applyClicks"]) for w in weeks] == [(0, 0), (0, 0), (5, 2), (4, 1)]
    assert [w["liveListings"] for w in weeks] == [1, 1, 1, 1]  # `ended` for three weeks, then `current`


def test_weekly_totals_default_to_twelve_weeks_and_cap_at_a_year(client, as_admin):
    assert len(client.get("/api/v1/jobs/admin/activity", headers=as_admin).json["data"]["weeks"]) == 12
    assert len(client.get("/api/v1/jobs/admin/activity?weeks=500", headers=as_admin).json["data"]["weeks"]) == 52
