"""
Collecting job adverts from the sources administrators have set up.

    from app.jobs.collect import collect
    collect()          # every active source; what `flask jobs collect` runs daily

For each source, its adverts are read (app/jobs/collect/readers.py) and
compared with what was collected before. New adverts that pass a keyword
check wait for the AI check (app/jobs/collect/check.py), which drops the
unsuitable ones and lists the rest for review with a drafted summary; without
the AI service set up, they are listed for review straight away. Changed
adverts fill in what their listing still lacks. An advert missing from the
source's readings on two different days, and not seen in between, counts as
taken down: its listing closes, or is rejected if it was still waiting for
review. Each source is read on its own,
so one that fails doesn't stop the others, and its failures are recorded for
administrators to see.

After the sources, the daily run tidies up the live listings: see upkeep.py.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app import db
from app.jobs import service
from app.jobs.collect.fetch import Blocked, Fetcher, SourceError
from app.jobs.collect.readers import READERS, Advert
from app.jobs.service import AUTOMATIC, DuplicateListing, JobError, advert_key, today, utcnow
from app.models.job_listing import JOB_STATUS, JobListing
from app.models.job_source import ADVERT_OUTCOMES, SOURCE_STATUS, CollectedAdvert, JobSource

log = logging.getLogger(__name__)

# Titles that are clearly not for students or recent graduates.
UNSUITABLE_TITLE = re.compile(
    r"\b(senior|sr\.?|manager|director|head of|lead|principal|chief|vice president|vp|"
    r"executive|partner|specialist ii+|[5-9]\+? years|1\d\+? years)\b", re.I)
# Adverts asking for this many years' experience or more aren't for recent graduates.
TOO_EXPERIENCED = 3
KENYA = re.compile(
    r"\b(kenya|kenyan|nairobi|mombasa|kisumu|nakuru|eldoret|thika|machakos|kakamega|nyeri|meru|"
    r"garissa|kitale|malindi|naivasha|kericho|kiambu|kilifi|lodwar|kakuma|dadaab|turkana|marsabit|isiolo)\b", re.I)
ANYWHERE = re.compile(r"\b(africa|anywhere|worldwide|global|emea)\b", re.I)

# Days with a full reading of the source that didn't have an advert, and none
# that did, before it counts as taken down. Two, so a page that leaves
# something out for a while doesn't close it; readings later the same day
# don't add to the count, as a glitch is likely still there.
GONE_AFTER = 2
TAKEN_DOWN = "The employer took the advert down."
TAKEN_DOWN_BEFORE_REVIEW = "The employer took the advert down before it was reviewed."
TAKEN_DOWN_BEFORE_CHECK = "Taken down before it was checked"
BACK_AGAIN = "The advert is back on the employer's site after being taken down. Check it's still open."


def unsuitable(advert: Advert, source: JobSource) -> str | None:
    """Why an advert is clearly unsuitable, or None if it should be reviewed."""
    if not advert.title or not advert.url:
        return "No title or address"
    if UNSUITABLE_TITLE.search(advert.title):
        return "Senior role"
    if advert.deadline and advert.deadline < today():
        return "Deadline has passed"
    if (advert.extra.get("years_needed") or 0) >= TOO_EXPERIENCED:
        return f"Asks for {TOO_EXPERIENCED} or more years' experience"
    # Careers pages are Kenyan employers' own, as are feeds marked Kenya only;
    # boards, ReliefWeb and other feeds can be anywhere.
    if source.kind != "careers_page" and not (source.options or {}).get("kenya_only"):
        place = advert.location or ""
        in_kenya = bool(KENYA.search(place))
        # "Remote" on its own, or remote within Africa or anywhere, can be done from Kenya.
        only_remote = not re.sub(r"\bremote\b|[^a-z]", "", place.lower())
        remote_here = advert.remote and (only_remote or ANYWHERE.search(place) or in_kenya)
        if not (in_kenya or remote_here):
            return "Not in Kenya"
    return None


def guess_type(title: str) -> str | None:
    if re.search(r"\bintern(ship)?s?\b", title, re.I):
        return "internship"
    if re.search(r"\battach(ment|ee)s?\b", title, re.I):
        return "attachment"
    if re.search(r"\b(graduate|trainee|young professional)s?\b", title, re.I):
        return "graduate_programme"
    return None


def _fingerprint(advert: Advert) -> str:
    details = [advert.title, advert.employer, advert.apply_url, advert.location, advert.remote,
               advert.deadline.isoformat() if advert.deadline else None, advert.description]
    return hashlib.sha256(json.dumps(details, ensure_ascii=False).encode()).hexdigest()


def _clip(text: str | None, limit: int) -> str | None:
    text = (text or "").strip()
    return (text[:limit - 1] + "…" if len(text) > limit else text) or None


def _listing_details(advert: Advert, source: JobSource) -> dict:
    return {
        "employer": _clip(advert.employer or source.employer or source.name, 128),
        "title": _clip(advert.title, 200),
        "type": guess_type(advert.title),
        "location": _clip(advert.location, 128),
        "remote": advert.remote,
        "deadline": advert.deadline.isoformat() if advert.deadline else None,
        "applyUrl": advert.apply_url or advert.url,
        "sourceUrl": advert.url,
        "source": source.name,
    }


def ai_check_enabled() -> bool:
    from app.jobs.collect.ai import usable_models
    return bool(usable_models())


def list_advert(details: dict) -> tuple[str, str | None, str | None]:
    """Add an advert to the review queue. Returns its outcome, listing and why it was dropped."""
    try:
        listing = service.add_listing(details, added_by=None)
    except DuplicateListing as duplicate:
        return ADVERT_OUTCOMES["ALREADY_LISTED"], duplicate.existing_id, None
    except JobError as problem:
        return ADVERT_OUTCOMES["DROPPED"], None, _clip(str(problem), 200)
    return ADVERT_OUTCOMES["LISTED"], listing.id, None


def _fill_in(listing: JobListing, advert: Advert) -> None:
    """A changed advert fills in what its listing, still waiting for review, lacks."""
    if listing.status != JOB_STATUS["PENDING"]:
        return
    if advert.deadline and listing.deadline != advert.deadline and advert.deadline >= today():
        listing.deadline = advert.deadline
    if not listing.location and advert.location:
        listing.location = _clip(advert.location, 128)
    if advert.remote and not listing.remote:
        listing.remote = True


def _gone(record: CollectedAdvert) -> str | None:
    """
    The advert has been taken down: its listing closes, or is rejected if
    nobody had reviewed it yet. Returns "closed" or "rejected" for what
    happened to its listing, or None if it had no listing open.
    """
    if record.outcome == ADVERT_OUTCOMES["WAITING"]:
        # Not worth checking. An answer to a batch it's in is ignored without the batch id.
        record.outcome, record.drop_reason, record.check_batch_id = (
            ADVERT_OUTCOMES["DROPPED"], TAKEN_DOWN_BEFORE_CHECK, None)
        return None
    listing = db.session.get(JobListing, record.listing_id) if record.listing_id else None
    if listing and listing.status == JOB_STATUS["LIVE"]:
        service.close(listing.id, AUTOMATIC, reason=TAKEN_DOWN)
        log.info("Closed %s (%s): the advert was taken down", listing.id, listing.title)
        return "closed"
    if listing and listing.status == JOB_STATUS["PENDING"]:
        service.reject(listing.id, TAKEN_DOWN_BEFORE_REVIEW, AUTOMATIC)
        return "rejected"
    return None


def _back_again(record: CollectedAdvert) -> None:
    """A taken-down advert is back: a listing ended because it had gone goes back for review."""
    listing = db.session.get(JobListing, record.listing_id) if record.listing_id else None
    ended_here = listing is not None and (
        (listing.status == JOB_STATUS["CLOSED"] and listing.closed_by == AUTOMATIC
         and listing.closed_reason == TAKEN_DOWN)
        or (listing.status == JOB_STATUS["REJECTED"] and listing.rejected_by == AUTOMATIC
            and listing.rejection_reason == TAKEN_DOWN_BEFORE_REVIEW))
    if ended_here:
        service.reopen(listing.id, reason=BACK_AGAIN)


def _handle(advert: Advert, source: JobSource) -> str | None:
    """
    Record one advert. If it was new or changed and passed on, returns its
    outcome: listed for review, or waiting for the AI check. Otherwise None.
    """
    try:
        key = advert_key(advert.url)
    except JobError:
        return False
    fingerprint = _fingerprint(advert)
    record = db.session.query(CollectedAdvert).filter_by(advert_key=key).one_or_none()
    now = utcnow()

    if record and record.missed_days:
        if record.missed_days >= GONE_AFTER:
            record_id = record.id
            _back_again(record)
            record = db.session.get(CollectedAdvert, record_id)  # reopening commits
        record.missed_days, record.last_missed_on = 0, None

    # Dropped as taken down, it's checked again like a new advert.
    if record and record.fingerprint == fingerprint and record.drop_reason != TAKEN_DOWN_BEFORE_CHECK:
        record.last_seen_at = now
        return None

    details = None
    if record and record.listing_id:
        # Already in the review queue or decided on: fill in what's missing, nothing more.
        listing = db.session.get(JobListing, record.listing_id)
        if listing:
            _fill_in(listing, advert)
        outcome, listing_id, reason = record.outcome, record.listing_id, None
        passed_on = True
    else:
        # New, or seen before and dropped: check it (again) and list it if it passes.
        reason, listing_id = unsuitable(advert, source), None
        if reason:
            outcome = ADVERT_OUTCOMES["DROPPED"]
        elif ai_check_enabled():
            outcome, details = ADVERT_OUTCOMES["WAITING"], _listing_details(advert, source)
        else:
            outcome, listing_id, reason = list_advert(_listing_details(advert, source))
        passed_on = outcome in (ADVERT_OUTCOMES["LISTED"], ADVERT_OUTCOMES["WAITING"])

    # Written after any listing is made, as adding a listing commits or rolls back.
    if record is None:
        record = CollectedAdvert(advert_key=key, source_id=source.id, url=advert.url[:1024],
                                 title="", fingerprint="", outcome=outcome, last_seen_at=now)
    else:
        record = db.session.get(CollectedAdvert, record.id)
        record.changed_at = now
    record.title = _clip(advert.title, 200) or "(no title)"
    record.fingerprint, record.last_seen_at, record.description = fingerprint, now, advert.description
    record.missed_days, record.last_missed_on = 0, None
    record.outcome, record.listing_id, record.drop_reason = outcome, listing_id, reason
    record.details = details
    if outcome == ADVERT_OUTCOMES["WAITING"]:
        # Checked afresh, as the text has changed.
        record.check_attempts, record.page_read_at, record.check_batch_id = 0, None, None
    return outcome if passed_on else None


def _notice_missing(source: JobSource, keys: set[str], result: Result) -> None:
    """
    Count today as a day the source didn't have some of its adverts, unless
    an earlier reading today already did, and act on those now missing on
    GONE_AFTER days. Adds them, and what happened to their listings, to result.
    """
    day = today()
    missing = db.session.query(CollectedAdvert.id).filter(
        CollectedAdvert.source_id == source.id, CollectedAdvert.missed_days < GONE_AFTER,
        CollectedAdvert.advert_key.notin_(keys),
        or_(CollectedAdvert.last_missed_on.is_(None), CollectedAdvert.last_missed_on < day)).all()
    for (record_id,) in missing:
        record = db.session.get(CollectedAdvert, record_id)
        record.missed_days, record.last_missed_on = record.missed_days + 1, day
        db.session.commit()
        if record.missed_days == GONE_AFTER:
            try:
                ended = _gone(record)
                db.session.commit()
            except JobError:
                # Someone decided on the listing at the same moment; theirs stands.
                db.session.rollback()
                continue
            result.taken_down += 1
            result.listings_closed += ended == "closed"
            result.listings_rejected += ended == "rejected"


def _trusted(source: JobSource, adverts) -> bool:
    """
    Whether a reading shows everything the source has, so an advert missing
    from it may have been taken down. Not when the source sent only some, nor
    when a careers page had none at all: more likely the page changed.
    """
    if not getattr(adverts, "complete", True):
        return False
    return bool(adverts) or source.kind != "careers_page"


@dataclass
class Result:
    source: str
    found: int = 0
    passed_on: int = 0
    waiting_for_check: int = 0  # of those passed on, the ones the AI check sees before review
    taken_down: int = 0  # adverts, whether or not they had a listing
    listings_closed: int = 0
    listings_rejected: int = 0
    error: str | None = None


def collect_source(source: JobSource, fetch: Fetcher) -> Result:
    """Read one source and record what it had. Never raises."""
    result = Result(source=source.name)
    source.last_run_at = utcnow()
    try:
        adverts = READERS[source.kind](source, fetch)
    except Exception as error:  # noqa: BLE001 - one source must not stop the others
        db.session.rollback()
        source = db.session.get(JobSource, source.id)
        message = str(error) if isinstance(error, (SourceError, Blocked)) else f"Unexpected problem: {type(error).__name__}"
        if not isinstance(error, SourceError):
            log.exception("Collecting from %s failed", source.name)
        source.last_run_at, source.failures, source.last_error = utcnow(), source.failures + 1, message[:500]
        db.session.commit()
        result.error = message
        return result

    seen, keys = set(), set()
    for advert in adverts:
        if advert.url in seen:
            continue
        seen.add(advert.url)
        try:
            keys.add(advert_key(advert.url))
        except JobError:
            pass
        try:
            outcome = _handle(advert, source)
            db.session.commit()
            result.passed_on += outcome is not None
            result.waiting_for_check += outcome == ADVERT_OUTCOMES["WAITING"]
        except IntegrityError:
            # Collected at the same moment by another run; it will be compared next time.
            db.session.rollback()
    result.found = len(seen)
    source = db.session.get(JobSource, source.id)
    if _trusted(source, adverts):
        _notice_missing(source, keys, result)
        source = db.session.get(JobSource, source.id)
    source.last_success_at, source.failures, source.last_error = utcnow(), 0, None
    source.last_found, source.last_new = result.found, result.passed_on
    db.session.commit()
    return result


def collect(names: list[str] | None = None, fetch: Fetcher | None = None,
            kinds: list[str] | None = None) -> list[Result]:
    """Read every active source (or those named, even if paused, or the active ones of the kinds given)."""
    fetch = fetch or Fetcher()
    query = db.session.query(JobSource).order_by(JobSource.name)
    if names:
        query = query.filter(JobSource.name.in_(names))
    else:
        query = query.filter(JobSource.status == SOURCE_STATUS["ACTIVE"])
    if kinds:
        query = query.filter(JobSource.kind.in_(kinds))
    return [collect_source(source, fetch) for source in query.all()]
