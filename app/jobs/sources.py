"""Adding, changing, pausing and removing the sources job adverts are collected from."""
from __future__ import annotations

import re

from sqlalchemy.exc import IntegrityError

from app import db
from app.jobs.service import JobError, _text, _url
from app.models.job_source import SOURCE_KINDS, SOURCE_STATUS, JobSource

# A source that has failed this many runs in a row is shown as failing.
FAILING_AFTER = 3

_BOARD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _address(kind: str, value) -> str:
    if kind in ("careers_page", "feed"):
        label = "Careers page address" if kind == "careers_page" else "Feed address"
        address = _url(label)(value)
        if not address:
            raise JobError(f"{label} is required")
        return address
    value = _text("Address", 1024, required=True)(value)
    if kind == "reliefweb":
        if not re.fullmatch(r"[A-Za-z]{3}", value):
            raise JobError("For ReliefWeb, give a three-letter country code, such as ken")
        return value.lower()
    if not _BOARD.match(value):
        raise JobError(f"Give the board's name as it appears in its address on {SOURCE_KINDS[kind].split()[0]}, "
                       "such as oneacrefund")
    return value


def _options(value) -> dict:
    value = value or {}
    if not isinstance(value, dict):
        raise JobError("Options must be an object")
    unknown = set(value) - {"link_pattern", "kenya_only"}
    if unknown:
        raise JobError(f"Unknown option: {', '.join(sorted(unknown))}")
    options = {}
    pattern = _text("Link pattern", 200)(value.get("link_pattern"))
    if pattern:
        options["link_pattern"] = pattern
    kenya_only = value.get("kenya_only", False)
    if not isinstance(kenya_only, bool):
        raise JobError("kenya_only must be true or false")
    if kenya_only:
        options["kenya_only"] = True
    return options


def _save(source: JobSource) -> JobSource:
    try:
        source.save()
    except IntegrityError:
        db.session.rollback()
        raise JobError("Another source already has that name", 409)
    return source


def add_source(data: dict, added_by: str | None = None) -> JobSource:
    kind = data.get("kind")
    if kind not in SOURCE_KINDS:
        raise JobError(f"kind must be one of {', '.join(SOURCE_KINDS)}")
    values = {
        "name": _text("Name", 64, required=True)(data.get("name")),
        "kind": kind,
        "address": _address(kind, data.get("address")),
        "employer": _text("Employer", 128)(data.get("employer")),
        "options": _options(data.get("options")),
        "status": SOURCE_STATUS["ACTIVE"],
        "added_by": added_by,
    }
    if db.session.query(JobSource).filter_by(name=values["name"]).first():
        raise JobError("Another source already has that name", 409)
    return _save(JobSource(**values))


def get_source(source_id: str) -> JobSource:
    source = db.session.get(JobSource, source_id)
    if not source:
        raise JobError("Source not found", 404)
    return source


def edit_source(source_id: str, data: dict) -> JobSource:
    """Change a source's name, address, employer, options or status (active or paused). Its kind stays."""
    source = get_source(source_id)
    if "name" in data:
        name = _text("Name", 64, required=True)(data["name"])
        if db.session.query(JobSource).filter(JobSource.name == name, JobSource.id != source.id).first():
            raise JobError("Another source already has that name", 409)
        source.name = name
    if "address" in data:
        source.address = _address(source.kind, data["address"])
    if "employer" in data:
        source.employer = _text("Employer", 128)(data["employer"])
    if "options" in data:
        source.options = _options(data["options"])
    if "status" in data:
        if data["status"] not in SOURCE_STATUS.values():
            raise JobError("status must be active or paused")
        source.status = data["status"]
    return _save(source)


def remove_source(source_id: str) -> None:
    """Remove a source. Listings it found stay, and still say where they came from."""
    from app.models.job_source import CollectedAdvert
    source = get_source(source_id)
    # The database does this too; doing it here keeps every database alike.
    db.session.query(CollectedAdvert).filter_by(source_id=source.id).update(
        {"source_id": None}, synchronize_session=False)
    db.session.delete(source)
    db.session.commit()


def health(source: JobSource) -> str:
    """paused, not_run, failing (several runs in a row), last_failed, or working."""
    if source.status == SOURCE_STATUS["PAUSED"]:
        return "paused"
    if source.last_run_at is None:
        return "not_run"
    if source.failures >= FAILING_AFTER:
        return "failing"
    return "last_failed" if source.failures else "working"


# Dropped adverts --------------------------------------------------------------

# What the AI check writes before its reason (app/jobs/collect/check.py).
AI_CHECK = "AI check: "
DROPPED_BY = ("ai", "other")


def dropped_adverts(source_id: str | None = None, dropped_by: str | None = None):
    """
    A query for adverts found unsuitable that are still up, newest first. Ones
    the employer has taken down are left out, as there is nothing to apply to.
    """
    from app.jobs.collect import GONE_AFTER, TAKEN_DOWN_BEFORE_CHECK
    from app.models.job_source import ADVERT_OUTCOMES, CollectedAdvert
    if dropped_by is not None and dropped_by not in DROPPED_BY:
        raise JobError("dropped_by must be ai or other")
    query = db.session.query(CollectedAdvert, JobSource.name).outerjoin(
        JobSource, JobSource.id == CollectedAdvert.source_id).filter(
        CollectedAdvert.outcome == ADVERT_OUTCOMES["DROPPED"],
        CollectedAdvert.missed_days < GONE_AFTER,
        (CollectedAdvert.drop_reason.is_(None)) | (CollectedAdvert.drop_reason != TAKEN_DOWN_BEFORE_CHECK))
    if source_id:
        query = query.filter(CollectedAdvert.source_id == source_id)
    if dropped_by == "ai":
        query = query.filter(CollectedAdvert.drop_reason.like(AI_CHECK + "%"))
    elif dropped_by == "other":
        query = query.filter(CollectedAdvert.drop_reason.is_(None) | CollectedAdvert.drop_reason.notlike(AI_CHECK + "%"))
    return query.order_by(CollectedAdvert.created_at.desc(), CollectedAdvert.id)


def send_for_review(advert_id: str, reviewer: str):
    """
    List a dropped advert for review after all. Returns the listing. If the
    advert is already listed, raises DuplicateListing with that listing.
    """
    from app.jobs.service import DuplicateListing, add_listing
    from app.models.job_source import ADVERT_OUTCOMES, CollectedAdvert
    record = db.session.get(CollectedAdvert, advert_id)
    if not record:
        raise JobError("Advert not found", 404)
    if record.outcome != ADVERT_OUTCOMES["DROPPED"]:
        raise JobError("Only a dropped advert can be sent for review", 409)
    source = db.session.get(JobSource, record.source_id) if record.source_id else None
    # Adverts the AI check dropped keep what was collected; others have only their title and address.
    details = dict(record.details or {}) or {
        "employer": source.employer or source.name if source else None,
        "title": record.title,
        "applyUrl": record.url,
        "sourceUrl": record.url,
        "source": source.name if source else None,
    }
    if not details.get("employer") or not details.get("source"):
        raise JobError("Its source has been removed, so add it as a listing by hand", 409)
    try:
        listing = add_listing(details, added_by=reviewer)
    except DuplicateListing as duplicate:
        record = db.session.get(CollectedAdvert, advert_id)
        record.outcome, record.listing_id, record.drop_reason = (
            ADVERT_OUTCOMES["ALREADY_LISTED"], duplicate.existing_id, None)
        db.session.commit()
        raise
    record = db.session.get(CollectedAdvert, advert_id)  # adding a listing commits
    record.outcome, record.listing_id, record.drop_reason = ADVERT_OUTCOMES["LISTED"], listing.id, None
    db.session.commit()
    return listing
