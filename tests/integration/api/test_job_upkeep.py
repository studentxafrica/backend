"""Closing listings that are no longer open: adverts taken down, deadlines, listings without one, and apply links."""
from __future__ import annotations

from datetime import timedelta

import pytest
import requests

from app.jobs import service
from app.jobs.collect import upkeep
from app.jobs.collect.fetch import Fetcher
from app.jobs.service import today, utcnow
from tests.integration.api.test_jobs import ADMIN, JOBS, as_admin, details  # noqa: F401  (as_admin is a fixture)
from tests.integration.test_job_collection import GH, PAGE, collected, gh_job, listings, run, source, web  # noqa: F401

pytestmark = pytest.mark.integration

APPLY = "https://careers.example.co.ke/jobs/1"


def board(*numbers):
    return (200, {"jobs": [gh_job(n) for n in numbers]})


def advert(n):
    return gh_job(n)["absolute_url"]


def approve(listing_id):
    return service.approve(listing_id, "admin:tim")


@pytest.fixture
def next_day(monkeypatch):
    """Moves collection on a day each call, as the daily run does."""
    days = iter(range(1, 100))
    def _next_day():
        day = today() + timedelta(days=next(days))
        monkeypatch.setattr("app.jobs.collect.today", lambda: day)
    return _next_day


def reload(listing_id):
    from app import db
    from app.models import JobListing
    db.session.expire_all()
    return db.session.get(JobListing, listing_id)


# Adverts taken down -------------------------------------------------------

def test_a_live_listing_closes_once_its_advert_is_missing_on_two_days(web, run, source, client, next_day):
    source()
    web.pages[GH] = board(1, 2)
    run()
    job = listings()[advert(1)]
    service.edit_listing(job.id, {"summary": "Build things", "type": "internship"})
    approve(job.id)
    client.post(f"{JOBS}/{job.id}/reports", json={"reason": "closed"})

    web.pages[GH] = board(2)
    assert run()["Acme"].taken_down == 0
    assert reload(job.id).status == "live"  # once could be the page leaving it out
    assert run()["Acme"].taken_down == 0  # nor does reading it again the same day
    assert reload(job.id).status == "live"

    next_day()
    result = run()["Acme"]
    assert (result.taken_down, result.listings_closed, result.listings_rejected) == (1, 1, 0)
    job = reload(job.id)
    assert (job.status, job.closed_by, job.closed_reason) == ("closed", "automatic", "The employer took the advert down.")
    assert client.get(f"{JOBS}/{job.id}").status_code == 410
    from app import db
    from app.models.job_activity import JobListingReport
    assert db.session.query(JobListingReport).filter_by(listing_id=job.id, resolved_at=None).count() == 0


def test_seeing_the_advert_again_starts_the_count_over(web, run, source, next_day):
    source()
    web.pages[GH] = board(1)
    run()
    job = listings()[advert(1)]
    service.edit_listing(job.id, {"summary": "Build things", "type": "internship"})
    approve(job.id)
    for page in (board(), board(1), board(), board(1)):
        next_day()
        web.pages[GH] = page
        run()
    assert reload(job.id).status == "live"


def test_seeing_the_advert_later_the_same_day_starts_the_count_over(web, run, source, next_day):
    source()
    web.pages[GH] = board(1)
    run()
    web.pages[GH] = board()
    run()
    web.pages[GH] = board(1)
    run()
    next_day()
    web.pages[GH] = board()
    run()
    assert collected()[advert(1)].missed_days == 1


def test_a_listing_waiting_for_review_is_rejected_when_its_advert_is_taken_down(web, run, source, next_day):
    source()
    web.pages[GH] = board(1)
    run()
    web.pages[GH] = board()  # an employer can close every job they had
    run()
    next_day()
    result = run()["Acme"]
    assert (result.taken_down, result.listings_closed, result.listings_rejected) == (1, 0, 1)
    job = listings()[advert(1)]
    assert (job.status, job.rejected_by, job.rejection_reason) == (
        "rejected", "automatic", "The employer took the advert down before it was reviewed.")


def test_an_advert_waiting_for_the_ai_check_is_dropped_when_taken_down_and_checked_again_if_it_returns(
        web, run, source, monkeypatch, next_day):
    monkeypatch.setattr("app.jobs.collect.ai_check_enabled", lambda: True)
    source()
    web.pages[GH] = board(1)
    run()
    from app import db
    from app.models import CollectedAdvert
    db.session.query(CollectedAdvert).update({"check_batch_id": "batch-1"})
    db.session.commit()

    web.pages[GH] = board()
    run()
    next_day()
    result = run()["Acme"]
    assert (result.taken_down, result.listings_closed, result.listings_rejected) == (1, 0, 0)
    record = collected()[advert(1)]
    assert (record.outcome, record.drop_reason, record.check_batch_id) == (
        "dropped", "Taken down before it was checked", None)

    web.pages[GH] = board(1)
    result = run()["Acme"]
    assert (result.passed_on, result.waiting_for_check) == (1, 1)
    assert collected()[advert(1)].outcome == "waiting"


def test_a_listing_closed_because_its_advert_was_taken_down_goes_back_for_review_if_it_returns(
        web, run, source, next_day):
    source()
    web.pages[GH] = board(1, 2)
    run()
    taken_down, closed_by_hand = listings()[advert(1)], listings()[advert(2)]
    for job in (taken_down, closed_by_hand):
        service.edit_listing(job.id, {"summary": "Build things", "type": "internship"})
        approve(job.id)
    service.close(closed_by_hand.id, "admin:tim")
    web.pages[GH] = board()
    run()
    next_day()
    run()

    web.pages[GH] = board(1, 2)
    run()
    back = reload(taken_down.id)
    assert (back.status, back.closed_at, back.return_reason) == (
        "pending", None, "The advert is back on the employer's site after being taken down. Check it's still open.")
    assert reload(closed_by_hand.id).status == "closed"  # a person's decision stands


def test_only_readings_that_show_everything_count(web, run, source, app, monkeypatch, next_day):
    """A failed reading, ReliefWeb's newest hundred of more, or a careers page with nothing on it."""
    monkeypatch.setitem(app.config, "RELIEFWEB_APPNAME", "studentx-test")
    source()
    source(name="ReliefWeb Kenya", kind="reliefweb", address="KEN", employer=None)
    source(name="Bank", kind="careers_page", address=PAGE)
    api = "https://api.reliefweb.int/v2/jobs?appname=studentx-test"
    rw_job = {"fields": {"title": "Programme Intern", "url_alias": "https://reliefweb.int/job/1", "source": [{"name": "UNICEF"}],
                         "city": [{"name": "Nairobi"}]}}
    web.pages[GH] = board(1)
    web.pages[api] = (200, {"totalCount": 1, "data": [rw_job]})
    web.pages[PAGE] = (200, '<a href="/jobs/graduate-trainee">Graduate Trainee - Finance</a>')
    run()
    assert len(collected()) == 3

    web.pages[GH] = (500, "")
    web.pages[api] = (200, {"totalCount": 250, "data": []})
    web.pages[PAGE] = (200, "<p>Careers</p>")
    run()
    next_day()
    run()
    assert {record.missed_days for record in collected().values()} == {0}

    web.pages[api] = (200, {"totalCount": 0, "data": []})
    run()
    assert collected()["https://reliefweb.int/job/1"].missed_days == 1


# The daily tidy-up --------------------------------------------------------

@pytest.fixture
def live(db_session):
    def _live(n=1, **changes):
        job = service.add_listing(details(n, **changes))
        return approve(job.id).id
    return _live


@pytest.fixture
def sites(monkeypatch):
    """
    The web as the link check sees it: address -> (status, body), or an
    exception. sites.check(on=n) runs the tidy-up as if n days from today.
    """
    from tests.unittest.test_job_collect_fetch import FakeWeb
    web = FakeWeb({"https://careers.example.co.ke/robots.txt": (404, "")})

    def check(on=None):
        if on is not None:
            monkeypatch.setattr(upkeep, "today", lambda: today() + timedelta(days=on))
        return upkeep.upkeep(Fetcher(delay=0, session=web, sleep=lambda s: None))
    web.check = check
    return web


def _set(listing_id, **values):
    from app import db
    from app.models import JobListing
    row = db.session.get(JobListing, listing_id)
    for name, value in values.items():
        setattr(row, name, value)
    db.session.commit()


def test_listings_past_their_deadline_close(live, sites):
    passed, open_ = live(1), live(2)
    _set(passed, deadline=today() - timedelta(days=1))
    sites.pages.update({f"https://careers.example.co.ke/jobs/{n}": (200, "") for n in (1, 2)})
    assert sites.check().past_deadline == 1
    job = reload(passed)
    assert (job.status, job.closed_by, job.closed_reason) == ("closed", "automatic", "The deadline passed.")
    assert reload(open_).status == "live"


def test_listings_live_for_30_days_without_a_deadline_go_back_for_review(live, sites, client, as_admin):
    old, recent, dated = live(1, deadline=None), live(2, deadline=None), live(3)
    _set(old, approved_at=utcnow() - timedelta(days=31))
    _set(dated, approved_at=utcnow() - timedelta(days=31))
    sites.pages.update({f"https://careers.example.co.ke/jobs/{n}": (200, "") for n in (1, 2, 3)})
    assert sites.check().undated_sent_back == 1
    job = reload(old)
    assert (job.status, job.return_reason) == (
        "pending", "It has been live for 30 days without a deadline. Check it's still open.")
    assert {reload(recent).status, reload(dated).status} == {"live"}
    # Students who had the link are told it isn't open, rather than that it never existed.
    assert client.get(f"{JOBS}/{old}").status_code == 410

    shown = client.get(f"{ADMIN}/{old}", headers=as_admin).json["data"]
    assert (shown["status"], shown["returnReason"]) == ("pending", job.return_reason)
    approve(old)
    job = reload(old)
    assert (job.status, job.return_reason, job.returned_at) == ("live", None, None)


def test_an_apply_link_that_fails_three_days_in_a_row_sends_its_listing_back_for_review(live, sites, client, as_admin):
    job = live(1)
    sites.pages[APPLY] = (404, "")
    for day in (0, 1):
        summary = sites.check(on=day)
        assert (summary.links_checked, summary.links_failing, summary.links_sent_back) == (1, 1, 0)
    shown = client.get(f"{ADMIN}/{job}", headers=as_admin).json["data"]
    assert shown["status"] == "live"
    assert shown["applyLinkProblem"] == {"since": today().isoformat(), "problem": "the page wasn't found", "days": 2}

    assert sites.check(on=2).links_sent_back == 1
    listing = reload(job)
    assert listing.status == "pending"
    assert listing.return_reason == f"The apply link hasn't worked since {today().day} {today():%b} (the page wasn't found)."
    assert client.get(f"{JOBS}?per_page=50").json["data"]["jobs"] == []


def test_a_day_or_two_of_trouble_does_not_take_a_listing_down(live, sites):
    job = live(1)
    for day, answer in enumerate([(503, ""), requests.ConnectionError("down"), (200, ""), (404, ""), (404, "")]):
        sites.pages[APPLY] = answer
        sites.check(on=day)
    listing = reload(job)
    assert (listing.status, listing.link_failures, listing.link_failing_since) == ("live", 2, today() + timedelta(days=3))


@pytest.mark.parametrize("answer", [(403, ""), (429, ""), (401, "")])
def test_a_site_that_turns_the_check_away_says_nothing_about_the_job(live, sites, answer):
    job = live(1)
    sites.pages[APPLY] = answer
    for day in range(4):
        sites.check(on=day)
    listing = reload(job)
    assert (listing.status, listing.link_failures) == ("live", 0)


def test_links_the_site_asks_not_to_be_visited_are_left_alone(live, sites):
    job = live(1)
    sites.pages["https://careers.example.co.ke/robots.txt"] = (200, "User-agent: *\nDisallow: /jobs/\n")
    sites.pages[APPLY] = (404, "")
    for day in range(4):
        sites.check(on=day)
    assert reload(job).status == "live"
    assert APPLY not in [url for _, url, _, _ in sites.calls]


def test_each_link_is_checked_once_a_day(live, sites):
    live(1)
    sites.pages[APPLY] = (404, "")
    sites.check(on=0)
    assert sites.check(on=0).links_checked == 0
    assert sum(1 for _, url, _, _ in sites.calls if url == APPLY) == 1


def test_a_new_apply_link_starts_its_checks_afresh(live, sites):
    job = live(1)
    sites.pages[APPLY] = (404, "")
    sites.check(on=0), sites.check(on=1)
    service.edit_listing(job, {"applyUrl": "https://careers.example.co.ke/jobs/1-new"})
    listing = reload(job)
    assert (listing.link_failures, listing.link_problem, listing.link_checked_on) == (0, None, None)


def test_the_daily_command_tidies_up_after_reading_the_sources(app, live, monkeypatch):
    from tests.unittest.test_job_collect_fetch import FakeWeb
    web = FakeWeb({"https://careers.example.co.ke/robots.txt": (404, ""), APPLY: (404, "")})
    monkeypatch.setattr("app.jobs.cli.Fetcher", lambda: Fetcher(delay=0, session=web, sleep=lambda s: None))
    live(1)
    output = app.test_cli_runner().invoke(args=["jobs", "collect"]).output
    assert "Closed 0 past their deadline. Sent 0 back for review after 30 days without a deadline." in output
    assert "Checked 1 apply link: 1 not working, 0 sent back for review after 3 days." in output

    named = app.test_cli_runner().invoke(args=["jobs", "collect", "--source", "Nothing"]).output
    assert "No source has that name." in named and "apply link" not in named


def test_the_daily_command_says_what_was_taken_down_and_what_waits_for_the_ai_check(
        app, web, run, source, monkeypatch, next_day):
    monkeypatch.setattr("app.jobs.cli.Fetcher", lambda: Fetcher(delay=0, session=web, sleep=lambda s: None))
    source()
    web.pages[GH] = board(1, 2)
    run()
    approve_ready = listings()[advert(1)]
    service.edit_listing(approve_ready.id, {"summary": "Build things", "type": "internship"})
    approve(approve_ready.id)
    web.pages[GH] = board()
    run()
    next_day()
    monkeypatch.setattr("app.jobs.collect.ai_check_enabled", lambda: True)
    web.pages[GH] = board(3)
    output = app.test_cli_runner().invoke(args=["jobs", "collect", "--source", "Acme"]).output
    assert ("Acme: 1 advert, 1 new or changed passed on (1 to the AI check first), "
            "2 taken down (1 listing closed, 1 rejected before review)") in output
