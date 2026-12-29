"""Collecting job adverts from job feeds (RSS or Atom), such as a job board publishes."""
from __future__ import annotations

import pytest

from tests.integration.api.test_job_upkeep import next_day  # noqa: F401  (fixture)
from tests.integration.test_job_collection import collected, day, listings, run, source, web  # noqa: F401

pytestmark = pytest.mark.integration

FEED = "https://jobs.example.co.ke/feed.xml"


def rss_item(n, title="Finance Intern", company="Declares Kenya", location="Nairobi", expiry="Fri, 8 Jan 2027 00:00:00",
             experience="0 - 1 years"):
    return f"""<item><id><![CDATA[{n}]]></id>
        <link><![CDATA[https://jobs.example.co.ke/a_fields.php?id={n}]]></link>
        <title><![CDATA[{title} at {company}]]></title><position><![CDATA[{title}]]></position>
        <company><![CDATA[{company}]]></company><experience><![CDATA[{experience}]]></experience>
        <description><![CDATA[<p>Support the finance team.</p><ul><li>Six months</li></ul>]]></description>
        <location><![CDATA[{location}]]></location><region><![CDATA[{location}]]></region>
        <pubDate><![CDATA[Tue, 29 Dec 2026 09:14:34]]></pubDate><expiryDate><![CDATA[{expiry}]]></expiryDate>
        <contact_name><![CDATA[Jane Recruiter]]></contact_name><contact_email><![CDATA[jane@example.com]]></contact_email>
        </item>"""


def rss(*items):
    return (200, '<?xml version="1.0" encoding="iso-8859-1"?><rss version="2.0"><channel>' + "".join(items)
            + "</channel></rss>")


@pytest.fixture
def feed(web, source):
    web.pages["https://jobs.example.co.ke/robots.txt"] = (404, "")

    def _feed(**options):
        return source(name="Jobs board", kind="feed", address=FEED, employer=None, options=options)
    return _feed


def test_a_job_board_feed(web, run, feed):
    feed()
    web.pages[FEED] = rss(rss_item(1))
    result = run()["Jobs board"]
    assert (result.found, result.passed_on, result.error) == (1, 1, None)
    job = listings()["https://jobs.example.co.ke/a_fields.php?id=1"]
    assert (job.employer, job.title, job.job_type, job.location, job.deadline.isoformat(), job.source) == (
        "Declares Kenya", "Finance Intern", "internship", "Nairobi", "2027-01-08", "Jobs board")
    record = collected()[job.source_url]
    assert record.description.startswith("Support the finance team.") and "Six months" in record.description
    assert "jane" not in str(record.details or "") + (record.description or "")


def test_an_atom_feed(web, run, feed):
    feed(kenya_only=True)
    web.pages[FEED] = (200, f"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom"><title>Jobs</title>
        <entry><title>Graduate Trainee</title><link rel="alternate" href="https://jobs.example.co.ke/jobs/7"/>
        <summary type="html">&lt;p&gt;Two years of rotations&lt;/p&gt;</summary></entry></feed>""")
    run()
    job = listings()["https://jobs.example.co.ke/jobs/7"]
    assert (job.title, job.job_type, job.employer) == ("Graduate Trainee", "graduate_programme", "Jobs board")
    assert collected()[job.source_url].description == "Two years of rotations"


def test_a_feed_without_a_place_is_dropped_unless_it_is_marked_kenya_only(web, run, feed):
    """A Kenyan board may say "All" for anywhere in the country; elsewhere that says nothing."""
    feed()
    web.pages[FEED] = rss(rss_item(1, location="All"), rss_item(2, location="Lagos"))
    run()
    assert {r.url[-1]: r.drop_reason for r in collected().values()} == {"1": "Not in Kenya", "2": "Not in Kenya"}


def test_a_kenya_only_feed_keeps_adverts_without_a_place(web, run, feed):
    feed(kenya_only=True)
    web.pages[FEED] = rss(rss_item(1, location="All"))
    run()
    job = listings()["https://jobs.example.co.ke/a_fields.php?id=1"]
    assert job.location is None


@pytest.mark.parametrize("experience, kept", [("0 - 1 years", True), ("2 -  years", True), ("-  years", True),
                                              ("3 - 5 years", False), ("10 -  years", False)])
def test_adverts_asking_for_years_of_experience_are_dropped(web, run, feed, experience, kept):
    feed()
    web.pages[FEED] = rss(rss_item(1, title="Accounts Assistant", experience=experience))
    run()
    record = collected()["https://jobs.example.co.ke/a_fields.php?id=1"]
    assert (record.drop_reason is None) == kept
    if not kept:
        assert record.drop_reason == "Asks for 3 or more years' experience"


def test_adverts_dropping_out_of_a_feed_are_not_taken_down(web, run, feed, next_day):
    """A feed holds only its newest adverts, so older ones drop out while still open."""
    feed()
    web.pages[FEED] = rss(rss_item(1))
    run()
    web.pages[FEED] = rss(rss_item(2))
    for _ in range(3):
        next_day()
        run()
    assert collected()["https://jobs.example.co.ke/a_fields.php?id=1"].missed_days == 0
    assert listings()["https://jobs.example.co.ke/a_fields.php?id=1"].status == "pending"


@pytest.mark.parametrize("body, problem", [
    ("<html><body>Jobs</body></html", "readable RSS or Atom feed"),
    ("<html><body><p>Jobs</p></body></html>", "doesn't give an RSS or Atom feed"),
    ('<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel></channel></rss>', "document type"),
])
def test_an_address_that_is_not_a_feed_says_so(web, run, feed, body, problem):
    feed()
    web.pages[FEED] = (200, body)
    assert problem in run()["Jobs board"].error


def test_feeds_can_be_read_on_their_own(app, web, feed, source, monkeypatch):
    from app.jobs.collect.fetch import Fetcher
    monkeypatch.setattr("app.jobs.cli.Fetcher", lambda: Fetcher(delay=0, session=web, sleep=lambda s: None))
    feed()
    source()  # a Greenhouse board, left alone
    web.pages[FEED] = rss(rss_item(1))
    output = app.test_cli_runner().invoke(args=["jobs", "collect", "--kind", "feed"]).output
    assert "Jobs board: 1 advert, 1 new or changed passed on" in output
    assert "Acme" not in output and "apply link" not in output
    assert not any("greenhouse" in call[1] for call in web.calls)
