"""
Jobs API: the listings students see, and the admin portal's review screen.

Public responses only ever include listings an administrator has made live,
and never who reviewed them or where they were collected from.
"""
from flask import g, jsonify, request
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from sqlalchemy import case, func, or_

from app import db, limiter
from app.jobs import activity, matching, service
from app.jobs.service import DuplicateListing, JobError
from app.models.job_activity import REPORT_REASONS, JobListingReport
from app.models.consumer import Consumer
from app.models.job_listing import JOB_STATUS, JOB_TYPES, JobListing
from app.utils import roles_required

from . import jobs

MAX_PAGE = 10_000


@jobs.errorhandler(JobError)
def _job_error(err: JobError):
    db.session.rollback()
    body = {"message": err.message}
    if isinstance(err, DuplicateListing):
        body["existingId"] = err.existing_id
    return jsonify(body), err.status


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


def _utc_iso(dt):
    """For the columns every model has, which read back with or without a timezone."""
    return _iso(dt.replace(tzinfo=None)) if dt else None


def _public(listing: JobListing) -> dict:
    return {
        "id": listing.id,
        "employer": listing.employer,
        "title": listing.title,
        "type": listing.job_type,
        "location": listing.location,
        "remote": listing.remote,
        "paid": listing.paid,
        "deadline": listing.deadline.isoformat() if listing.deadline else None,
        "summary": listing.summary,
        "courses": listing.courses,
        "years": listing.years,
        "applyUrl": listing.apply_url,
        "publishedAt": _iso(listing.approved_at),
    }


def _for_admin(listing: JobListing) -> dict:
    return {
        **_public(listing),
        "status": listing.status,
        "source": listing.source,
        "sourceUrl": listing.source_url,
        "addedAt": _utc_iso(listing.created_at),
        "addedBy": listing.added_by,
        "approvedAt": _iso(listing.approved_at),
        "approvedBy": listing.approved_by,
        "rejectedAt": _iso(listing.rejected_at),
        "rejectedBy": listing.rejected_by,
        "rejectionReason": listing.rejection_reason,
        "closedAt": _iso(listing.closed_at),
        "closedBy": listing.closed_by,
        "closedReason": listing.closed_reason,
        "returnedAt": _iso(listing.returned_at),
        "returnReason": listing.return_reason,
        # Set while the daily check finds the apply link not working.
        "applyLinkProblem": ({"since": listing.link_failing_since.isoformat(), "problem": listing.link_problem,
                              "days": listing.link_failures}
                             if listing.link_failures and listing.link_failing_since else None),
        "asksForPayment": listing.asks_for_payment,
        "draftedAutomatically": listing.drafted_by is not None,
    }


def _for_admin_all(listings: list[JobListing]) -> list[dict]:
    """Admin view of listings, with their totals and open reports, in one query each."""
    ids = [listing.id for listing in listings]
    totals = activity.totals_for(ids)
    reports = activity.open_report_counts(ids)
    return [{**_for_admin(listing),
             "views": totals.get(listing.id, (0, 0))[0],
             "applyClicks": totals.get(listing.id, (0, 0))[1],
             "openReports": reports.get(listing.id, 0)} for listing in listings]


def _admin_view(listing: JobListing) -> dict:
    return _for_admin_all([listing])[0]


def _page_args():
    page = min(max(request.args.get('page', 1, type=int) or 1, 1), MAX_PAGE)
    per_page = min(max(request.args.get('per_page', 20, type=int) or 20, 1), 100)
    return page, per_page


def _pagination(page, per_page, total):
    return {"page": page, "perPage": per_page, "total": total,
            "pages": max((total + per_page - 1) // per_page, 1)}


def _paged(query):
    """One page of a query, and the paging details to go with it."""
    page, per_page = _page_args()
    total = query.order_by(None).count()
    rows = query.offset((page - 1) * per_page).limit(per_page).all()
    return rows, _pagination(page, per_page, total)


def _paged_list(rows: list):
    """One page of rows already in order."""
    page, per_page = _page_args()
    start = (page - 1) * per_page
    return rows[start:start + per_page], _pagination(page, per_page, len(rows))


def _viewer() -> Consumer | None:
    """The signed-in student, if any. The jobs list is public."""
    try:
        verify_jwt_in_request(optional=True, locations=["cookies", "headers"])
        identity = get_jwt_identity()
    except Exception:
        return None
    return db.session.get(Consumer, identity) if identity else None


# Public -----------------------------------------------------------------

@jobs.get('')
def list_jobs():
    """
    Open jobs. Filters: type (may be repeated), location, remote=true,
    deadline_from and deadline_to. sort is best, newest or deadline.

    best puts the jobs that fit the signed-in student's profile first (see
    app/jobs/matching.py). It's the default when it can be used: matching is
    switched on, and the student is signed in, hasn't turned it off and has a
    complete enough profile. Otherwise newest is used instead. The response
    says which order was used, and, when matching is switched on, why it
    wasn't used (matching.status) and what the profile lacks (matching.missing).
    """
    query = service.open_listings()

    types = [t for t in request.args.getlist('type') if t]
    if any(t not in JOB_TYPES.values() for t in types):
        raise JobError(f"type must be one of {', '.join(JOB_TYPES.values())}")
    if types:
        query = query.filter(JobListing.job_type.in_(types))

    location = request.args.get('location', '').strip()
    if location:
        query = query.filter(JobListing.location.icontains(location, autoescape=True))
    if request.args.get('remote') == 'true':
        query = query.filter(JobListing.remote.is_(True))

    deadline_from = service.read_date("deadline_from", request.args.get('deadline_from'))
    deadline_to = service.read_date("deadline_to", request.args.get('deadline_to'))
    if deadline_from:
        query = query.filter(JobListing.deadline >= deadline_from)
    if deadline_to:
        query = query.filter(JobListing.deadline <= deadline_to)

    status, profile, matching_view = None, None, None
    if matching.switched_on():
        status, profile = matching.state_for(_viewer(), service.today())
        matching_view = {"status": status, "missing": list(profile.missing) if profile else []}

    newest = (JobListing.approved_at.desc(), JobListing.id)
    sort = request.args.get('sort') or ('best' if status == matching.ON else 'newest')
    if sort not in ('best', 'newest', 'deadline'):
        raise JobError("sort must be best, newest or deadline")
    if sort == 'best' and status != matching.ON:
        sort = 'newest'

    if sort == 'best':
        rows, pagination = _paged_list(matching.best_first(query.order_by(*newest).all(), profile))
    else:
        if sort == 'deadline':
            # Soonest first, then those without a deadline.
            query = query.order_by(JobListing.deadline.is_(None), JobListing.deadline, *newest)
        else:
            query = query.order_by(*newest)
        rows, pagination = _paged(query)

    return jsonify({"data": {"jobs": [_public(row) for row in rows], "pagination": pagination,
                             "sort": sort, "matching": matching_view}}), 200


@jobs.get('/<job_id>')
def get_job(job_id):
    listing = db.session.get(JobListing, job_id)
    if not listing or not service.was_published(listing):
        raise JobError("Job not found", 404)
    if not service.is_open(listing):
        raise JobError("This job has closed", 410)
    return jsonify({"data": _public(listing)}), 200


@jobs.post('/<job_id>/views')
@limiter.limit("60 per minute")
def count_view(job_id):
    """Counts a view of an open job. Nothing about the visitor is kept."""
    activity.record(job_id, "views")
    return "", 204


@jobs.post('/<job_id>/apply-clicks')
@limiter.limit("60 per minute")
def count_apply_click(job_id):
    """Counts a click on "Apply on company site". Nothing about the visitor is kept."""
    activity.record(job_id, "apply_clicks")
    return "", 204


@jobs.post('/<job_id>/reports')
@limiter.limit("3 per minute;20 per hour")
def report_job(job_id):
    """
    Anyone can report an open job: `reason` (one of REPORT_REASONS) and
    `details`, which "other" and "wrong_details" need. Who reported isn't kept.
    """
    activity.report(job_id, _body())
    return jsonify({"message": "Thanks. The StudentX team will look at it."}), 201


# Admin ------------------------------------------------------------------

def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise JobError("Send the listing's details as JSON")
    return data


def _reviewer() -> str:
    return f"admin:{g.user.username}"


@jobs.get('/admin/listings')
@roles_required('admin')
def admin_list():
    """
    Every listing: those waiting for review first, oldest first, then the rest
    by latest change. Filters: status, reported=true (has reports nobody has
    dealt with), and search in the title and employer.
    """
    query = db.session.query(JobListing)
    search = request.args.get('search', '').strip()
    if search:
        query = query.filter(or_(JobListing.title.icontains(search, autoescape=True),
                                 JobListing.employer.icontains(search, autoescape=True)))

    counts = dict.fromkeys(JOB_STATUS.values(), 0)
    counts.update(query.with_entities(JobListing.status, func.count(JobListing.id))
                  .group_by(JobListing.status).all())

    open_reports = (db.session.query(JobListingReport.listing_id)
                    .filter(JobListingReport.resolved_at.is_(None)).distinct())
    reported = JobListing.id.in_(open_reports)
    counts["reported"] = query.filter(reported).count()
    if request.args.get('reported') == 'true':
        query = query.filter(reported)

    status = request.args.get('status')
    if status:
        if status not in JOB_STATUS.values():
            raise JobError(f"status must be one of {', '.join(JOB_STATUS.values())}")
        query = query.filter(JobListing.status == status)

    waiting = JobListing.status == JOB_STATUS["PENDING"]
    query = query.order_by(case((waiting, 0), else_=1), case((waiting, JobListing.created_at)),
                           JobListing.updated_at.desc(), JobListing.id)
    rows, pagination = _paged(query)
    return jsonify({"data": {"listings": _for_admin_all(rows), "counts": counts,
                             "pagination": pagination}}), 200


@jobs.get('/admin/listings/<listing_id>')
@roles_required('admin')
def admin_get(listing_id):
    listing = db.session.get(JobListing, listing_id)
    if not listing:
        raise JobError("Listing not found", 404)
    return jsonify({"data": _admin_view(listing)}), 200


@jobs.post('/admin/listings')
@roles_required('admin')
def admin_add():
    listing = service.add_listing(_body(), added_by=_reviewer())
    return jsonify({"message": "Listing added for review", "data": _admin_view(listing)}), 201


@jobs.put('/admin/listings/<listing_id>')
@roles_required('admin')
def admin_edit(listing_id):
    listing = service.edit_listing(listing_id, _body())
    return jsonify({"message": "Listing updated", "data": _admin_view(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/approve')
@roles_required('admin')
def admin_approve(listing_id):
    listing = service.approve(listing_id, approved_by=_reviewer())
    return jsonify({"message": "Listing is live", "data": _admin_view(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/reject')
@roles_required('admin')
def admin_reject(listing_id):
    """Takes a `reason`."""
    listing = service.reject(listing_id, _body().get("reason"), rejected_by=_reviewer())
    return jsonify({"message": "Listing rejected", "data": _admin_view(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/close')
@roles_required('admin')
def admin_close(listing_id):
    listing = service.close(listing_id, closed_by=_reviewer())
    return jsonify({"message": "Listing closed", "data": _admin_view(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/reopen')
@roles_required('admin')
def admin_reopen(listing_id):
    listing = service.reopen(listing_id)
    return jsonify({"message": "Listing sent back for review", "data": _admin_view(listing)}), 200


@jobs.get('/admin/listings/<listing_id>/reports')
@roles_required('admin')
def admin_reports(listing_id):
    if not db.session.get(JobListing, listing_id):
        raise JobError("Listing not found", 404)
    return jsonify({"data": [{
        "id": entry.id,
        "reason": entry.reason,
        "reasonLabel": REPORT_REASONS[entry.reason],
        "details": entry.details,
        "reportedAt": _utc_iso(entry.created_at),
        "resolvedAt": _iso(entry.resolved_at),
        "resolvedBy": entry.resolved_by,
    } for entry in activity.reports_for(listing_id)]}), 200


@jobs.post('/admin/listings/<listing_id>/reports/resolve')
@roles_required('admin')
def admin_resolve_reports(listing_id):
    """Marks the listing's open reports as dealt with, for when it is fine as it is."""
    resolved = activity.resolve_reports(listing_id, resolved_by=_reviewer())
    return jsonify({"message": "Reports marked as dealt with", "data": {"resolved": resolved}}), 200


@jobs.get('/admin/activity')
@roles_required('admin')
def admin_activity():
    """Views, Apply clicks and live listings for each of the last `weeks` weeks (default 12, at most 52)."""
    weeks = min(max(request.args.get('weeks', 12, type=int) or 12, 1), 52)
    return jsonify({"data": {"weeks": activity.weekly(weeks)}}), 200
