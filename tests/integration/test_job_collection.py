"""Collecting job adverts from sources: reading each kind, the keyword check, and passing on only what's new."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.jobs.collect import collect
from app.jobs.collect.fetch import Fetcher
from app.jobs.service import today
from tests.unittest.test_job_collect_fetch import FakeWeb

pytestmark = pytest.mark.integration

GH = "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
LEVER = "https://api.lever.co/v0/postings/acme?mode=json"
WORKABLE = "https://apply.workable.com/api/v1/widget/accounts/acme?details=true"
PAGE = "https://bank.example/careers"


def day(n):
    return (today() + timedelta(days=n)).isoformat()


def gh_job(n, title="Software Engineering Intern", place="Nairobi, Kenya", content="&lt;p&gt;Build things&lt;/p&gt;"):
    return {"id": n, "title": title, "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{n}",
            "location": {"name": place}, "content": content}


@pytest.fixture
def web():
    return FakeWeb({"https://boards-api.greenhouse.io/robots.txt": (404, ""), "https://api.lever.co/robots.txt": (404, ""),
                    "https://apply.workable.com/robots.txt": (404, ""), "https://bank.example/robots.txt": (404, "")})


@pytest.fixture
def run(web):
    def _run(*names):
        return {r.source: r for r in collect(list(names) or None, fetch=Fetcher(delay=0, session=web, sleep=lambda s: None))}
    return _run


@pytest.fixture
def source(db_session):
    from app.jobs.sources import add_source

    def _source(name="Acme", kind="greenhouse", address="acme", **extra):
        return add_source({"name": name, "kind": kind, "address": address, "employer": "Acme Ltd", **extra})
    return _source


def listings():
    from app import db
    from app.models import JobListing
    return {row.source_url: row for row in db.session.query(JobListing).all()}


def collected():
    from app import db
    from app.models import CollectedAdvert
    return {row.url: row for row in db.session.query(CollectedAdvert).all()}


# Reading each kind of source -----------------------------------------------

def test_a_greenhouse_board(web, run, source):
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})
    result = run()["Acme"]
    assert (result.found, result.passed_on, result.error) == (1, 1, None)
    job = listings()["https://boards.greenhouse.io/acme/jobs/1"]
    assert (job.employer, job.title, job.job_type, job.location, job.status, job.source, job.apply_url) == (
        "Acme Ltd", "Software Engineering Intern", "internship", "Nairobi, Kenya", "pending", "Acme",
        "https://boards.greenhouse.io/acme/jobs/1")
    assert job.summary is None  # written by a person, or the summary step, before it goes live
    assert collected()[job.source_url].description == "Build things"


def test_a_lever_board(web, run, source):
    source(kind="lever")
    web.pages[LEVER] = (200, [{"text": "Graduate Trainee", "hostedUrl": "https://jobs.lever.co/acme/1",
                               "applyUrl": "https://jobs.lever.co/acme/1/apply", "workplaceType": "remote",
                               "categories": {"location": "Remote - Africa"}, "descriptionPlain": "Two years",
                               "lists": [{"text": "You'll need", "content": "<li>A degree</li>"}]}])
    run()
    job = listings()["https://jobs.lever.co/acme/1"]
    assert (job.job_type, job.remote, job.apply_url) == ("graduate_programme", True, "https://jobs.lever.co/acme/1/apply")
    assert collected()[job.source_url].description == "Two years\n\nYou'll need\nA degree"


def test_a_workable_board(web, run, source):
    source(kind="workable")
    web.pages[WORKABLE] = (200, {"jobs": [{"title": "Data Attachment", "url": "https://apply.workable.com/acme/j/1/",
                                           "application_url": "https://apply.workable.com/acme/j/1/apply",
                                           "city": "Mombasa", "country": "Kenya", "telecommuting": False,
                                           "description": "<p>Six months</p>"}]})
    run()
    job = listings()["https://apply.workable.com/acme/j/1/"]
    assert (job.job_type, job.location) == ("attachment", "Mombasa, Kenya")


def test_reliefweb_uses_its_api_with_the_approved_app_name(app, web, run, source, monkeypatch):
    monkeypatch.setitem(app.config, "RELIEFWEB_APPNAME", "studentx-test")
    source(name="ReliefWeb Kenya", kind="reliefweb", address="KEN", employer=None)
    api = "https://api.reliefweb.int/v2/jobs?appname=studentx-test"
    web.pages[api] = (200, {"data": [{"id": 1, "fields": {
        "title": "Programme Assistant (Young Professional)", "url_alias": "https://reliefweb.int/job/1/programme-assistant",
        "source": [{"name": "UNICEF"}], "city": [{"name": "Kakuma"}], "date": {"closing": day(10) + "T00:00:00+00:00"},
        "body": "Support the team", "how_to_apply": "Apply online"}}]})
    run()
    job = listings()["https://reliefweb.int/job/1/programme-assistant"]
    assert (job.employer, job.location, job.deadline.isoformat(), job.job_type) == ("UNICEF", "Kakuma", day(10), "graduate_programme")
    method, url, _, kwargs = web.calls[-1]
    assert (method, url) == ("POST", api)
    assert {"field": "country.iso3", "value": "ken"} in kwargs["json"]["filter"]["conditions"]
    assert not any("reliefweb.int/robots.txt" in call[1] for call in web.calls)


def test_reliefweb_without_an_app_name_says_what_is_missing(run, source):
    source(name="ReliefWeb Kenya", kind="reliefweb", address="ken")
    assert "RELIEFWEB_APPNAME" in run()["ReliefWeb Kenya"].error


def test_a_careers_page_with_structured_job_data(web, run, source):
    source(name="Bank", kind="careers_page", address=PAGE)
    web.pages[PAGE] = (200, """<html><script type="application/ld+json">
        {"@context": "https://schema.org", "@graph": [{"@type": "Organization", "name": "Bank"},
         {"@type": "JobPosting", "title": "Graduate Trainee Programme", "url": "/jobs/42",
          "validThrough": "%s", "hiringOrganization": {"name": "Bank PLC"},
          "jobLocation": {"address": {"addressLocality": "Nairobi", "addressCountry": "KE"}},
          "description": "&lt;p&gt;Rotations&lt;/p&gt;"}]}</script>
        <a href="/jobs/internships">Internships</a></html>""" % day(20))
    run()
    job = listings()["https://bank.example/jobs/42"]
    assert (job.title, job.employer, job.location, job.deadline.isoformat()) == (
        "Graduate Trainee Programme", "Bank PLC", "Nairobi, KE", day(20))
    assert len(listings()) == 1  # structured data, when there is some, is used instead of links


def test_a_careers_page_without_structured_data_gives_its_student_role_links(web, run, source):
    source(name="Bank", kind="careers_page", address=PAGE)
    web.pages[PAGE] = (200, """<nav><a href="/">Home</a><a href="/careers">Careers</a><a href="#top">Graduate</a></nav>
        <a href="/careers/graduate-programme-2027">Graduate Management Trainee Programme 2027</a>
        <a href="https://bank.example/careers/attachment">Industrial attachment for students</a>
        <a href="/careers/graduate-programme-2027">Graduate Management Trainee Programme 2027</a>
        <a href="mailto:jobs@bank.example">Email our internship team</a>
        <a href="/careers/credit-officer">Credit Officer</a>
        <a href="/careers/graduate-faqs">Graduate FAQs</a>
        <a href="/stories/intern-day">A day in the life: stories from our interns</a>
        <a href="/careers/internships"><span class="sr-only">Link to</span>Summer internships <span>page</span></a>""")
    result = run()["Bank"]
    assert sorted(listings()) == ["https://bank.example/careers/attachment",
                                  "https://bank.example/careers/graduate-programme-2027",
                                  "https://bank.example/careers/internships"]
    assert listings()["https://bank.example/careers/internships"].title == "Summer internships"
    assert result.found == 3


def test_links_that_only_name_a_kind_of_opening_are_sections_not_adverts(web, run, source):
    source(name="Brewer", kind="careers_page", address=PAGE)
    web.pages[PAGE] = (200, """
        <a href="/careers/early-careers">Early careers</a>
        <a href="/careers/early-careers/internships">Internships</a>
        <a href="/careers/early-careers/graduate-programmes">Graduate programmes</a>
        <a href="/careers/early-careers/apprenticeships/apprenticeship-programmes">Apprenticeship programmes</a>
        <a href="/careers/students">Our internship &amp; attachment opportunities</a>
        <a href="/careers/brewer-early-careers">Brewer early career opportunities</a>
        <a href="/careers/finance-graduate-programme">Finance graduate programme</a>
        <a href="/careers/gmt-2027">Graduate Trainee Programme 2027</a>
        <a href="/careers/gmt">Graduate Trainee Programme</a>
        <a href="/careers/internship">Internship</a>""")
    run()
    assert sorted(listings()) == ["https://bank.example/careers/finance-graduate-programme",
                                  "https://bank.example/careers/gmt", "https://bank.example/careers/gmt-2027",
                                  "https://bank.example/careers/internship"]


def test_a_link_pattern_picks_out_adverts_a_careers_page_names_plainly(web, run, source):
    source(name="Bank", kind="careers_page", address=PAGE, options={"link_pattern": "/vacancy/"})
    web.pages[PAGE] = (200, '<a href="/vacancy/88">Customer Service Assistant</a><a href="/about-us/history">Our history</a>')
    run()
    assert list(listings()) == ["https://bank.example/vacancy/88"]


# The keyword check ----------------------------------------------------------

@pytest.mark.parametrize("job, reason", [
    (gh_job(1, title="Senior Software Engineer"), "Senior role"),
    (gh_job(2, title="Engineering Manager, Payments"), "Senior role"),
    (gh_job(3, title="Head of Growth"), "Senior role"),
    (gh_job(4, title="Data Analyst (5+ years)"), "Senior role"),
    (gh_job(5, place="Lagos, Nigeria"), "Not in Kenya"),
    (gh_job(6, place="Remote - United States"), "Not in Kenya"),
])
def test_clearly_unsuitable_adverts_are_dropped(web, run, source, job, reason):
    source()
    web.pages[GH] = (200, {"jobs": [job]})
    assert run()["Acme"].passed_on == 0
    assert listings() == {}
    assert collected()[job["absolute_url"]].drop_reason == reason


@pytest.mark.parametrize("place", ["Nairobi", "Remote - Africa", "Remote", "Kisumu, KE", "Hybrid (Nairobi)"])
def test_kenyan_and_remote_roles_are_kept(web, run, source, place):
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1, title="Customer Success Associate", place=place)]})
    assert run()["Acme"].passed_on == 1


def test_a_passed_deadline_is_dropped(web, run, source, monkeypatch):
    source(kind="lever")
    web.pages[LEVER] = (200, [])
    from app.jobs.collect import readers
    from app.jobs.collect.readers import Advert
    monkeypatch.setitem(readers.READERS, "lever", lambda s, f: [Advert(
        title="Intern", url="https://jobs.lever.co/acme/9", location="Nairobi", deadline=today() - timedelta(days=1))])
    monkeypatch.setattr("app.jobs.collect.READERS", readers.READERS)
    run()
    assert collected()["https://jobs.lever.co/acme/9"].drop_reason == "Deadline has passed"


# Passing on only new or changed adverts --------------------------------------

def test_the_same_adverts_are_passed_on_once(web, run, source):
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1), gh_job(2, title="Senior Engineer")]})
    assert run()["Acme"].passed_on == 1
    second = run()["Acme"]
    assert (second.found, second.passed_on) == (2, 0)
    assert len(listings()) == 1


def test_a_changed_advert_fills_in_what_its_waiting_listing_lacks(web, run, source):
    source(kind="careers_page", address=PAGE, name="Bank")
    web.pages[PAGE] = (200, '<script type="application/ld+json">{"@type": "JobPosting", "title": "Graduate Trainee", "url": "/g"}</script>')
    run()
    web.pages[PAGE] = (200, '<script type="application/ld+json">{"@type": "JobPosting", "title": "Graduate Trainee", "url": "/g",'
                            ' "validThrough": "%s", "jobLocation": {"address": {"addressLocality": "Nakuru"}}}</script>' % day(9))
    assert run()["Bank"].passed_on == 1
    job = listings()["https://bank.example/g"]
    assert (job.deadline.isoformat(), job.location) == (day(9), "Nakuru")
    assert collected()["https://bank.example/g"].changed_at is not None


def test_a_change_never_touches_a_listing_already_decided_on(web, run, source, app):
    from app.jobs import service
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})
    run()
    job = listings()[gh_job(1)["absolute_url"]]
    service.reject(job.id, "Not suitable", "admin:ops")
    web.pages[GH] = (200, {"jobs": [gh_job(1, place="Nairobi or Remote")]})
    run()
    job = listings()[gh_job(1)["absolute_url"]]
    assert (job.status, job.location) == ("rejected", "Nairobi, Kenya")


def test_an_advert_dropped_before_is_checked_again_when_it_changes(web, run, source):
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1, title="Senior Intern Coordinator")]})
    run()
    web.pages[GH] = (200, {"jobs": [gh_job(1, title="Intern Coordinator")]})
    assert run()["Acme"].passed_on == 1
    assert collected()[gh_job(1)["absolute_url"]].outcome == "listed"


def test_an_advert_already_added_by_hand_is_not_added_again(web, run, source):
    from app.jobs import service
    service.add_listing({"employer": "Acme", "title": "Intern", "sourceUrl": "https://boards.greenhouse.io/acme/jobs/1?utm_source=x"})
    source()
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})
    assert run()["Acme"].passed_on == 0
    assert len(listings()) == 1
    assert collected()[gh_job(1)["absolute_url"]].outcome == "already_listed"


# Failures -----------------------------------------------------------------

def test_one_failing_source_does_not_stop_the_others(web, run, source):
    from app import db
    from app.jobs.sources import health
    from app.models import JobSource
    source(name="Broken", address="broken")
    source(name="Acme")
    web.pages["https://boards-api.greenhouse.io/v1/boards/broken/jobs?content=true"] = (503, "")
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})

    results = run()
    assert results["Broken"].error == "boards-api.greenhouse.io answered 503"
    assert results["Acme"].passed_on == 1
    broken = db.session.query(JobSource).filter_by(name="Broken").one()
    assert (broken.failures, health(broken)) == (1, "last_failed")

    run(); run()
    broken = db.session.query(JobSource).filter_by(name="Broken").one()
    assert (broken.failures, health(broken), broken.last_success_at) == (3, "failing", None)

    web.pages["https://boards-api.greenhouse.io/v1/boards/broken/jobs?content=true"] = (200, {"jobs": []})
    run()
    broken = db.session.query(JobSource).filter_by(name="Broken").one()
    assert (broken.failures, broken.last_error, health(broken), broken.last_found) == (0, None, "working", 0)


def test_something_unexpected_in_one_source_is_recorded_and_the_rest_carry_on(web, run, source):
    source(name="Garbled", address="garbled")
    source(name="Acme")
    web.pages["https://boards-api.greenhouse.io/v1/boards/garbled/jobs?content=true"] = (200, "<html>not json")
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})
    results = run()
    assert results["Garbled"].error.startswith("Unexpected problem")
    assert results["Acme"].passed_on == 1


def test_a_site_whose_robots_rules_say_no_is_reported(web, run, source):
    source(name="Bank", kind="careers_page", address=PAGE)
    web.pages["https://bank.example/robots.txt"] = (200, "User-agent: *\nDisallow: /careers\n")
    assert run()["Bank"].error == "bank.example's robots rules don't allow collecting /careers"
    assert not any(call[1] == PAGE for call in web.calls)


def test_paused_sources_are_skipped_unless_named(web, run, source):
    from app.jobs.sources import edit_source
    edit_source(source().id, {"status": "paused"})
    web.pages[GH] = (200, {"jobs": [gh_job(1)]})
    assert run() == {}
    assert run("Acme")["Acme"].passed_on == 1
