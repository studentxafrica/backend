"""
Jobs API: the listings students see, and the admin portal's review screen.

Public responses only ever include listings an administrator has made live,
and never who reviewed them or where they were collected from.
"""
from flask import g, jsonify, request
from sqlalchemy import case, func, or_

from app import db
from app.jobs import service
from app.jobs.service import DuplicateListing, JobError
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
    }


def _paged(query):
    """One page of a query, and the paging details to go with it."""
    page = min(max(request.args.get('page', 1, type=int) or 1, 1), MAX_PAGE)
    per_page = min(max(request.args.get('per_page', 20, type=int) or 20, 1), 100)
    total = query.order_by(None).count()
    rows = query.offset((page - 1) * per_page).limit(per_page).all()
    return rows, {"page": page, "perPage": per_page, "total": total,
                  "pages": max((total + per_page - 1) // per_page, 1)}


# Public -----------------------------------------------------------------

@jobs.get('')
def list_jobs():
    """
    Open jobs. Filters: type (may be repeated), location, remote=true,
    deadline_from and deadline_to. sort is newest (default) or deadline.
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

    newest = (JobListing.approved_at.desc(), JobListing.id)
    sort = request.args.get('sort') or 'newest'
    if sort == 'deadline':
        # Soonest first, then those without a deadline.
        query = query.order_by(JobListing.deadline.is_(None), JobListing.deadline, *newest)
    elif sort == 'newest':
        query = query.order_by(*newest)
    else:
        raise JobError("sort must be newest or deadline")

    rows, pagination = _paged(query)
    return jsonify({"data": {"jobs": [_public(row) for row in rows], "pagination": pagination}}), 200


@jobs.get('/<job_id>')
def get_job(job_id):
    listing = db.session.get(JobListing, job_id)
    if not listing or not service.was_published(listing):
        raise JobError("Job not found", 404)
    if not service.is_open(listing):
        raise JobError("This job has closed", 410)
    return jsonify({"data": _public(listing)}), 200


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
    by latest change. Filters: status, and search in the title and employer.
    """
    query = db.session.query(JobListing)
    search = request.args.get('search', '').strip()
    if search:
        query = query.filter(or_(JobListing.title.icontains(search, autoescape=True),
                                 JobListing.employer.icontains(search, autoescape=True)))

    counts = dict.fromkeys(JOB_STATUS.values(), 0)
    counts.update(query.with_entities(JobListing.status, func.count(JobListing.id))
                  .group_by(JobListing.status).all())

    status = request.args.get('status')
    if status:
        if status not in JOB_STATUS.values():
            raise JobError(f"status must be one of {', '.join(JOB_STATUS.values())}")
        query = query.filter(JobListing.status == status)

    waiting = JobListing.status == JOB_STATUS["PENDING"]
    query = query.order_by(case((waiting, 0), else_=1), case((waiting, JobListing.created_at)),
                           JobListing.updated_at.desc(), JobListing.id)
    rows, pagination = _paged(query)
    return jsonify({"data": {"listings": [_for_admin(row) for row in rows], "counts": counts,
                             "pagination": pagination}}), 200


@jobs.get('/admin/listings/<listing_id>')
@roles_required('admin')
def admin_get(listing_id):
    listing = db.session.get(JobListing, listing_id)
    if not listing:
        raise JobError("Listing not found", 404)
    return jsonify({"data": _for_admin(listing)}), 200


@jobs.post('/admin/listings')
@roles_required('admin')
def admin_add():
    listing = service.add_listing(_body(), added_by=_reviewer())
    return jsonify({"message": "Listing added for review", "data": _for_admin(listing)}), 201


@jobs.put('/admin/listings/<listing_id>')
@roles_required('admin')
def admin_edit(listing_id):
    listing = service.edit_listing(listing_id, _body())
    return jsonify({"message": "Listing updated", "data": _for_admin(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/approve')
@roles_required('admin')
def admin_approve(listing_id):
    listing = service.approve(listing_id, approved_by=_reviewer())
    return jsonify({"message": "Listing is live", "data": _for_admin(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/reject')
@roles_required('admin')
def admin_reject(listing_id):
    """Takes a `reason`."""
    listing = service.reject(listing_id, _body().get("reason"), rejected_by=_reviewer())
    return jsonify({"message": "Listing rejected", "data": _for_admin(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/close')
@roles_required('admin')
def admin_close(listing_id):
    listing = service.close(listing_id, closed_by=_reviewer())
    return jsonify({"message": "Listing closed", "data": _for_admin(listing)}), 200


@jobs.post('/admin/listings/<listing_id>/reopen')
@roles_required('admin')
def admin_reopen(listing_id):
    listing = service.reopen(listing_id)
    return jsonify({"message": "Listing sent back for review", "data": _for_admin(listing)}), 200
