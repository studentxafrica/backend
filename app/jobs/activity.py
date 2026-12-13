"""
Counting views and Apply clicks on job listings, and handling reports.

Counts are totals per listing per day and never say who viewed or clicked.
Reports keep the reason and any details, not who sent them.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, or_
from sqlalchemy.exc import OperationalError

from app import db
from app.jobs.service import JobError, _text, is_open, today, utcnow, was_published
from app.models.job_activity import REPORT_REASONS, JobListingDailyCount, JobListingReport
from app.models.job_listing import JOB_STATUS, JobListing

COUNTED = ("views", "apply_clicks")


def _open_listing(listing_id: str) -> JobListing:
    listing = db.session.get(JobListing, listing_id)
    if not listing or not was_published(listing):
        raise JobError("Job not found", 404)
    if not is_open(listing):
        raise JobError("This job has closed", 410)
    return listing


def _add_one(listing_id: str, day: date, what: str):
    """One statement that starts the day's total or adds to it, so simultaneous counts can't collide."""
    table = JobListingDailyCount.__table__
    values = {"listing_id": listing_id, "day": day, "views": 0, "apply_clicks": 0, what: 1}
    dialect = db.engine.dialect.name
    if dialect in ("mysql", "mariadb"):
        from sqlalchemy.dialects.mysql import insert
        return insert(table).values(**values).on_duplicate_key_update({what: table.c[what] + 1})
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert = sqlite_insert if dialect == "sqlite" else pg_insert
    return insert(table).values(**values).on_conflict_do_update(
        index_elements=["listing_id", "day"], set_={what: table.c[what] + 1})


def record(listing_id: str, what: str) -> None:
    """Add one view or Apply click to today's total for an open listing."""
    assert what in COUNTED
    listing = _open_listing(listing_id)
    statement = _add_one(listing.id, today(), what)
    for attempt in range(3):
        try:
            db.session.execute(statement)
            db.session.commit()
            return
        except OperationalError:
            # MariaDB can still pick one of several simultaneous counts to undo; try it again.
            db.session.rollback()
            if attempt == 2:
                raise
            listing = _open_listing(listing_id)


def report(listing_id: str, data: dict) -> JobListingReport:
    reason = data.get("reason")
    if reason not in REPORT_REASONS:
        raise JobError(f"reason must be one of {', '.join(REPORT_REASONS)}")
    details = _text("Details", 1000)(data.get("details"))
    if reason in ("other", "wrong_details") and not details:
        raise JobError("Say what's wrong")
    listing = _open_listing(listing_id)
    entry = JobListingReport(listing_id=listing.id, reason=reason, details=details)
    entry.save()
    return entry


def reports_for(listing_id: str) -> list[JobListingReport]:
    """A listing's reports, unresolved first, then newest first."""
    return (db.session.query(JobListingReport)
            .filter_by(listing_id=listing_id)
            .order_by(JobListingReport.resolved_at.isnot(None), JobListingReport.created_at.desc())
            .all())


def resolve_reports(listing_id: str, resolved_by: str) -> int:
    """Mark a listing's open reports as dealt with. Returns how many there were."""
    if not db.session.get(JobListing, listing_id):
        raise JobError("Listing not found", 404)
    resolved = (db.session.query(JobListingReport)
                .filter_by(listing_id=listing_id, resolved_at=None)
                .update({"resolved_at": utcnow(), "resolved_by": resolved_by}, synchronize_session=False))
    db.session.commit()
    return resolved


def open_report_counts(listing_ids: list[str]) -> dict[str, int]:
    if not listing_ids:
        return {}
    rows = (db.session.query(JobListingReport.listing_id, func.count(JobListingReport.id))
            .filter(JobListingReport.listing_id.in_(listing_ids), JobListingReport.resolved_at.is_(None))
            .group_by(JobListingReport.listing_id))
    return dict(rows.all())


def totals_for(listing_ids: list[str]) -> dict[str, tuple[int, int]]:
    """Views and Apply clicks so far, for each listing."""
    if not listing_ids:
        return {}
    rows = (db.session.query(JobListingDailyCount.listing_id,
                             func.sum(JobListingDailyCount.views), func.sum(JobListingDailyCount.apply_clicks))
            .filter(JobListingDailyCount.listing_id.in_(listing_ids))
            .group_by(JobListingDailyCount.listing_id))
    return {listing_id: (int(views or 0), int(clicks or 0)) for listing_id, views, clicks in rows.all()}


def week_start(day: date) -> date:
    """The Monday of day's week."""
    return day - timedelta(days=day.weekday())


def weekly(weeks: int) -> list[dict]:
    """
    For each of the last `weeks` weeks (Monday to Sunday, Kenya time), oldest
    first: views, Apply clicks, and how many listings were live at some point.
    The current week is included, up to today.
    """
    first = week_start(today()) - timedelta(weeks=weeks - 1)
    counts = dict.fromkeys((first + timedelta(weeks=i) for i in range(weeks)), (0, 0))
    rows = (db.session.query(JobListingDailyCount.day, JobListingDailyCount.views, JobListingDailyCount.apply_clicks)
            .filter(JobListingDailyCount.day >= first))
    for day, views, clicks in rows:
        key = week_start(day)
        counts[key] = (counts[key][0] + views, counts[key][1] + clicks)

    # Listings ever approved, with when they stopped being open, if they have.
    published = (db.session.query(JobListing.approved_at, JobListing.closed_at, JobListing.deadline)
                 .filter(JobListing.approved_at.isnot(None),
                         JobListing.status.in_((JOB_STATUS["LIVE"], JOB_STATUS["CLOSED"])),
                         or_(JobListing.deadline.is_(None), JobListing.deadline >= first))
                 .all())
    result = []
    for start, (views, clicks) in counts.items():
        end = start + timedelta(days=6)
        live = 0
        for approved_at, closed_at, deadline in published:
            opened = (approved_at + timedelta(hours=3)).date()  # stored in UTC
            ends = [d for d in ((closed_at + timedelta(hours=3)).date() if closed_at else None, deadline) if d]
            stopped = min(ends) if ends else None
            if opened <= end and (stopped is None or stopped >= start):
                live += 1
        result.append({"weekStart": start.isoformat(), "views": views, "applyClicks": clicks, "liveListings": live})
    return result
