"""
Job listings: adding, editing, reviewing and publishing them.

Only approve() makes a listing live, and it is only called for an
administrator. The daily collection adds listings with add_listing(), like the
admin portal does, so everything goes through the same review.
"""
import hashlib
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.job_listing import JOB_STATUS, JOB_TYPES, JobListing

KENYA = timezone(timedelta(hours=3))

MAX_YEAR = 7
MAX_COURSES = 50

# Added to an advert's address to track where a click came from.
TRACKING_PARAMS = {"gclid", "fbclid", "msclkid", "gh_src", "lever-source"}

# Recorded as who closed or rejected a listing when no person did: the daily
# run, because the deadline passed or the advert was taken down.
AUTOMATIC = "automatic"


class JobError(Exception):
    """A request that can't be carried out, with what to tell the caller."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


class DuplicateListing(JobError):
    def __init__(self, existing: JobListing):
        super().__init__("This advert has already been added", 409)
        self.existing_id = existing.id


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today() -> date:
    """Today's date in Kenya, which deadlines are measured against."""
    return datetime.now(KENYA).date()


# Adverts ----------------------------------------------------------------

def advert_key(url: str) -> str:
    """
    Identifies an advert by its address, ignoring differences that don't lead
    to a different page: http or https, "www.", a trailing slash, the order of
    the query and tracking tags. Anything after "#" counts, since some careers
    sites use it to tell jobs apart.
    """
    parts = urlsplit(url)
    host = parts.hostname.removeprefix("www.")
    if parts.port not in (None, 80, 443):
        host = f"{host}:{parts.port}"
    query = sorted((name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True)
                   if name.lower() not in TRACKING_PARAMS and not name.lower().startswith("utm_"))
    address = f"{host}{parts.path.rstrip('/')}?{urlencode(query)}#{parts.fragment}"
    return hashlib.sha256(address.encode()).hexdigest()


def _listing_for_advert(key: str) -> JobListing | None:
    return db.session.query(JobListing).filter_by(advert_key=key).first()


# Reading what was submitted ---------------------------------------------

def _text(label: str, limit: int, required: bool = False):
    def read(value):
        if value is not None and not isinstance(value, str):
            raise JobError(f"{label} must be text")
        value = (value or "").strip()
        if required and not value:
            raise JobError(f"{label} is required")
        if len(value) > limit:
            raise JobError(f"{label} must be at most {limit} characters")
        return value or None
    return read


def _url(label: str):
    def read(value):
        value = _text(label, 1024)(value)
        if value is None:
            return None
        problem = JobError(f"{label} must be a full web address, starting with https://")
        if any(c.isspace() or not c.isprintable() for c in value):
            raise problem
        try:
            parts = urlsplit(value)
            parts.port  # raises ValueError if it isn't a number
        except ValueError:
            raise problem
        # A username in the address can disguise where a link really goes.
        if parts.scheme not in ("http", "https") or "." not in (parts.hostname or "") or "@" in parts.netloc:
            raise problem
        return value
    return read


def _job_type(value):
    if value in (None, ""):
        return None
    if value not in JOB_TYPES.values():
        raise JobError(f"Type must be one of {', '.join(JOB_TYPES.values())}")
    return value


def _remote(value):
    if not isinstance(value, bool):
        raise JobError("Remote must be true or false")
    return value


def _paid(value):
    if value is not None and not isinstance(value, bool):
        raise JobError("Paid must be true or false, or empty if the advert doesn't say")
    return value


def read_date(label: str, value) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise JobError(f"{label} must be a date, such as 2027-01-31")


def _courses(value):
    if not isinstance(value or [], list) or not all(isinstance(c, str) for c in value or []):
        raise JobError("Courses must be a list of course names")
    courses = list(dict.fromkeys(c.strip() for c in value or [] if c.strip()))
    if len(courses) > MAX_COURSES or any(len(c) > 128 for c in courses):
        raise JobError(f"List up to {MAX_COURSES} courses, each at most 128 characters")
    return courses


def _years(value):
    value = value or []
    if not isinstance(value, list) or not all(type(y) is int and 1 <= y <= MAX_YEAR for y in value):
        raise JobError(f"Years of study must be a list of numbers from 1 to {MAX_YEAR}")
    return sorted(set(value))


# Submitted name -> (column, reader)
FIELDS = {
    "employer": ("employer", _text("Employer", 128, required=True)),
    "title": ("title", _text("Title", 200, required=True)),
    "type": ("job_type", _job_type),
    "location": ("location", _text("Location", 128)),
    "remote": ("remote", _remote),
    "paid": ("paid", _paid),
    "deadline": ("deadline", lambda value: read_date("Deadline", value)),
    "summary": ("summary", _text("Summary", 5000)),
    "courses": ("courses", _courses),
    "years": ("years", _years),
    "applyUrl": ("apply_url", _url("Apply link")),
    "source": ("source", _text("Source", 64, required=True)),
    "sourceUrl": ("source_url", _url("Original advert")),
}


def _read(data: dict) -> dict:
    return {column: read(data[name]) for name, (column, read) in FIELDS.items() if name in data}


def _missing_for_students(listing: JobListing) -> list[str]:
    """What the listing still needs before students can be shown it."""
    missing = []
    if not listing.job_type:
        missing.append("type")
    if not listing.location and not listing.remote:
        missing.append("location (or remote)")
    if not listing.summary:
        missing.append("summary")
    if not listing.apply_url:
        missing.append("apply link")
    return missing


def _require_complete(listing: JobListing) -> None:
    missing = _missing_for_students(listing)
    if missing:
        raise JobError(f"Students can't be shown this listing without: {', '.join(missing)}")


# Adding and editing -----------------------------------------------------

def add_listing(data: dict, added_by: str | None = None) -> JobListing:
    """
    Add a listing for review. Raises DuplicateListing if its advert has been
    added before, whatever was decided about it, so a rejected or closed advert
    doesn't come back.
    """
    values = _read({"employer": None, "title": None, "source": "manual", **data})
    values["source_url"] = values.get("source_url") or values.get("apply_url")
    if not values["source_url"]:
        raise JobError("The apply link or the original advert's address is required")
    values["advert_key"] = advert_key(values["source_url"])

    existing = _listing_for_advert(values["advert_key"])
    if existing:
        raise DuplicateListing(existing)
    listing = JobListing(**values, added_by=added_by)
    _save(listing)
    return listing


def edit_listing(listing_id: str, data: dict) -> JobListing:
    """Change a listing's details. Its status and review record stay as they are."""
    listing = _get_to_change(listing_id)
    values = _read(data)
    if "source_url" in values:
        if not values["source_url"]:
            raise JobError("The original advert's address is required")
        values["advert_key"] = advert_key(values["source_url"])
        existing = _listing_for_advert(values["advert_key"])
        if existing and existing.id != listing.id:
            raise DuplicateListing(existing)
    if "apply_url" in values and values["apply_url"] != listing.apply_url:
        _forget_link_checks(listing)
    for column, value in values.items():
        setattr(listing, column, value)
    if listing.status == JOB_STATUS["LIVE"]:
        _require_complete(listing)
    _save(listing)
    return listing


def _forget_link_checks(listing: JobListing) -> None:
    listing.link_checked_on = listing.link_failing_since = listing.link_problem = None
    listing.link_failures = 0


def _decided(listing: JobListing) -> None:
    """A reviewer has decided on it, so why it came back no longer applies."""
    listing.returned_at = listing.return_reason = None


def _save(listing: JobListing) -> None:
    key = listing.advert_key
    try:
        listing.save()
    except IntegrityError:
        # Someone else added the same advert at the same moment.
        db.session.rollback()
        existing = _listing_for_advert(key)
        if not existing:
            raise
        raise DuplicateListing(existing)


# Reviewing --------------------------------------------------------------

def _get_to_change(listing_id: str) -> JobListing:
    """The listing, locked so that two reviewers can't decide on it at once."""
    listing = db.session.get(JobListing, listing_id, with_for_update=True)
    if not listing:
        raise JobError("Listing not found", 404)
    return listing


def approve(listing_id: str, approved_by: str) -> JobListing:
    """
    Make a listing live. Only from waiting for review, so a reviewer whose
    screen is out of date can't undo someone else's decision.
    """
    listing = _get_to_change(listing_id)
    if listing.status != JOB_STATUS["PENDING"]:
        raise JobError("Only a listing waiting for review can be approved", 409)
    _require_complete(listing)
    if listing.deadline and listing.deadline < today():
        raise JobError("The deadline has passed")
    listing.status = JOB_STATUS["LIVE"]
    listing.approved_at, listing.approved_by = utcnow(), approved_by
    _decided(listing)
    # The reviewer has looked at the apply link, so its checks start afresh.
    _forget_link_checks(listing)
    listing.save()
    return listing


def reject(listing_id: str, reason, rejected_by: str) -> JobListing:
    reason = _text("Reason", 500, required=True)(reason)
    listing = _get_to_change(listing_id)
    if listing.status != JOB_STATUS["PENDING"]:
        raise JobError("Only a listing waiting for review can be rejected", 409)
    listing.status = JOB_STATUS["REJECTED"]
    listing.rejected_at, listing.rejected_by = utcnow(), rejected_by
    listing.rejection_reason = reason
    _decided(listing)
    listing.save()
    return listing


def close(listing_id: str, closed_by: str, reason: str | None = None) -> JobListing:
    """Take a live listing down. reason says why, when it closes by itself (closed_by AUTOMATIC)."""
    listing = _get_to_change(listing_id)
    if listing.status != JOB_STATUS["LIVE"]:
        raise JobError("Only a live listing can be closed", 409)
    listing.status = JOB_STATUS["CLOSED"]
    listing.closed_at, listing.closed_by, listing.closed_reason = utcnow(), closed_by, reason
    # Closing deals with whatever students reported about it.
    from app.models.job_activity import JobListingReport
    db.session.query(JobListingReport).filter_by(listing_id=listing.id, resolved_at=None).update(
        {"resolved_at": listing.closed_at, "resolved_by": closed_by}, synchronize_session=False)
    listing.save()
    return listing


def reopen(listing_id: str, reason: str | None = None) -> JobListing:
    """
    Send a rejected or closed listing back for review, with a clean record.
    Its advert can't be added again, so this is the only way to bring it back.
    reason says why, when it comes back by itself.
    """
    listing = _get_to_change(listing_id)
    if listing.status not in (JOB_STATUS["REJECTED"], JOB_STATUS["CLOSED"]):
        raise JobError("Only a rejected or closed listing can be sent back for review", 409)
    listing.status = JOB_STATUS["PENDING"]
    listing.approved_at = listing.approved_by = None
    listing.rejected_at = listing.rejected_by = listing.rejection_reason = None
    listing.closed_at = listing.closed_by = listing.closed_reason = None
    listing.returned_at, listing.return_reason = (utcnow(), reason) if reason else (None, None)
    listing.save()
    return listing


def send_back(listing_id: str, reason: str) -> JobListing:
    """
    Take a live listing off the Jobs tab and put it back in the review queue,
    saying why: something about it needs a person to look again.
    """
    listing = _get_to_change(listing_id)
    if listing.status != JOB_STATUS["LIVE"]:
        raise JobError("Only a live listing can be sent back for review", 409)
    listing.status = JOB_STATUS["PENDING"]
    listing.returned_at, listing.return_reason = utcnow(), reason
    listing.save()
    return listing


# What students can see --------------------------------------------------

def open_listings():
    """Query for the listings students can apply to: live, and not past the deadline."""
    return db.session.query(JobListing).filter(
        JobListing.status == JOB_STATUS["LIVE"],
        or_(JobListing.deadline.is_(None), JobListing.deadline >= today()))


def is_open(listing: JobListing) -> bool:
    return listing.status == JOB_STATUS["LIVE"] and (listing.deadline is None or listing.deadline >= today())


def was_published(listing: JobListing) -> bool:
    """Live or closed, or live before it went back for review, so students may have seen it."""
    return listing.status in (JOB_STATUS["LIVE"], JOB_STATUS["CLOSED"]) or listing.approved_at is not None
