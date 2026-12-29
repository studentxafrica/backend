"""
Keeping live listings open, which the daily run does after reading the sources:

- Listings past their deadline close. Students stop seeing them at midnight in
  Kenya anyway (service.open_listings), even if this doesn't run; closing them
  keeps the admin portal's Live list true and deals with any reports.
- Listings live for 30 days without a deadline go back for review, so a person
  checks they're still open.
- Each live listing's apply link is checked once a day. A link that fails on
  LINK_FAILURE_DAYS checks in a row sends its listing back for review, so a
  site that is down for a day doesn't take anything off the Jobs tab.

Listings whose advert is taken down close as the sources are read (see
app/jobs/collect/__init__.py).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from app import db
from app.jobs import service
from app.jobs.collect.fetch import Blocked, Fetcher, SourceError, Unreachable
from app.jobs.service import AUTOMATIC, JobError, today, utcnow
from app.models.job_listing import JOB_STATUS, JobListing

log = logging.getLogger(__name__)

UNDATED_REVIEW_AFTER = timedelta(days=30)
LINK_FAILURE_DAYS = 3

DEADLINE_PASSED = "The deadline passed."
UNDATED_FOR_30_DAYS = "It has been live for 30 days without a deadline. Check it's still open."


@dataclass
class Upkeep:
    past_deadline: int = 0
    undated_sent_back: int = 0
    links_checked: int = 0
    links_failing: int = 0
    links_sent_back: int = 0
    problems: list[str] = field(default_factory=list)


def _live():
    return db.session.query(JobListing).filter(JobListing.status == JOB_STATUS["LIVE"])


def _each(listing_ids, act, summary: Upkeep) -> int:
    """act on each listing on its own, so one that fails doesn't stop the rest. Returns how many it did."""
    done = 0
    for listing_id in listing_ids:
        try:
            act(listing_id)
            done += 1
        except JobError:
            db.session.rollback()  # someone decided on it at the same moment; theirs stands
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.exception("Upkeep of listing %s failed", listing_id)
            summary.problems.append(f"Listing {listing_id} couldn't be updated; see the log.")
    return done


def close_past_deadline(summary: Upkeep) -> None:
    ids = [i for (i,) in _live().with_entities(JobListing.id).filter(JobListing.deadline < today()).all()]
    summary.past_deadline = _each(ids, lambda i: service.close(i, AUTOMATIC, reason=DEADLINE_PASSED), summary)


def send_back_undated(summary: Upkeep) -> None:
    cutoff = utcnow() - UNDATED_REVIEW_AFTER
    ids = [i for (i,) in _live().with_entities(JobListing.id).filter(
        JobListing.deadline.is_(None), JobListing.approved_at <= cutoff).all()]
    summary.undated_sent_back = _each(ids, lambda i: service.send_back(i, UNDATED_FOR_30_DAYS), summary)


def link_state(fetch: Fetcher, url: str) -> tuple[bool | None, str | None]:
    """
    Whether an apply link works: (True, None), (False, what's wrong), or
    (None, None) when it can't be told, because the site turns automated
    visitors away or its robots rules ask not to be visited.
    """
    try:
        status = fetch.get(url, any_status=True).status_code
    except Blocked:
        return None, None
    except Unreachable:
        return False, "the employer's site couldn't be reached"
    except SourceError:
        return True, None  # it answered, just with more than the size limit
    if status < 400:
        return True, None
    if status == 404:
        return False, "the page wasn't found"
    if status == 410:
        return False, "the page has been removed"
    if status >= 500:
        return False, "the employer's site had an error"
    return None, None  # 401, 403, 429 and the like: turned away, which says nothing about the job


def _day(day: date) -> str:
    return f"{day.day} {day:%b}"


def check_links(fetch: Fetcher, summary: Upkeep) -> None:
    """Check the apply link of each open listing not yet checked today."""
    checked_today = today()
    urls = dict(service.open_listings().with_entities(JobListing.id, JobListing.apply_url).filter(
        JobListing.apply_url.is_not(None),
        (JobListing.link_checked_on.is_(None)) | (JobListing.link_checked_on < checked_today)).all())
    db.session.commit()  # no transaction held open while sites answer

    def check(listing_id):
        url = urls[listing_id]
        works, problem = link_state(fetch, url)
        listing = db.session.get(JobListing, listing_id)
        if listing is None or listing.status != JOB_STATUS["LIVE"] or listing.apply_url != url:
            db.session.rollback()
            return  # changed while the link was being checked
        listing.link_checked_on = checked_today
        if works:
            listing.link_failures, listing.link_failing_since, listing.link_problem = 0, None, None
        elif works is False:
            listing.link_failures += 1
            listing.link_failing_since = listing.link_failing_since or checked_today
            listing.link_problem = problem
            summary.links_failing += 1
        failures, since, problem = listing.link_failures, listing.link_failing_since, listing.link_problem
        db.session.commit()
        summary.links_checked += 1
        if failures >= LINK_FAILURE_DAYS:
            service.send_back(listing_id, f"The apply link hasn't worked since {_day(since)} ({problem}).")
            summary.links_sent_back += 1
            log.info("Sent %s back for review: its apply link has failed since %s", listing_id, since)

    _each(list(urls), check, summary)


def upkeep(fetch: Fetcher | None = None) -> Upkeep:
    summary = Upkeep()
    close_past_deadline(summary)
    send_back_undated(summary)
    check_links(fetch or Fetcher(), summary)
    return summary
