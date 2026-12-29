"""Admin endpoints for the sources job adverts are collected from."""
from flask import jsonify, request

from app.api.jobs.views import _body, _iso, _paged, _reviewer, _utc_iso
from app.jobs import sources as service
from app.jobs.collect import collect_source
from app.jobs.collect.fetch import Fetcher
from app.models.job_source import SOURCE_KINDS
from app.utils import roles_required

from . import jobs


def _view(source) -> dict:
    return {
        "id": source.id,
        "name": source.name,
        "kind": source.kind,
        "kindLabel": SOURCE_KINDS[source.kind],
        "address": source.address,
        "employer": source.employer,
        "options": source.options or {},
        "status": source.status,
        "health": service.health(source),
        "addedAt": _utc_iso(source.created_at),
        "addedBy": source.added_by,
        "lastRunAt": _iso(source.last_run_at),
        "lastSuccessAt": _iso(source.last_success_at),
        "failures": source.failures,
        "lastError": source.last_error,
        "lastFound": source.last_found,
        "lastNew": source.last_new,
    }


@jobs.get('/admin/sources')
@roles_required('admin')
def admin_sources():
    """Every source, failing ones first, with how many are failing."""
    from app import db
    from app.models.job_source import JobSource
    rows = db.session.query(JobSource).order_by(JobSource.name).all()
    order = {"failing": 0, "last_failed": 1, "not_run": 2, "working": 3, "paused": 4}
    rows.sort(key=lambda s: order[service.health(s)])
    return jsonify({"data": {
        "sources": [_view(s) for s in rows],
        "failing": sum(1 for s in rows if service.health(s) == "failing"),
        "kinds": [{"value": k, "label": v} for k, v in SOURCE_KINDS.items()],
    }}), 200


@jobs.post('/admin/sources')
@roles_required('admin')
def admin_add_source():
    """Takes name, kind, address, and optionally employer and options ({"link_pattern": ...}, {"kenya_only": true})."""
    source = service.add_source(_body(), added_by=_reviewer())
    return jsonify({"message": "Source added", "data": _view(source)}), 201


@jobs.put('/admin/sources/<source_id>')
@roles_required('admin')
def admin_edit_source(source_id):
    """Change name, address, employer, options, or status ("active" or "paused")."""
    source = service.edit_source(source_id, _body())
    return jsonify({"message": "Source updated", "data": _view(source)}), 200


@jobs.delete('/admin/sources/<source_id>')
@roles_required('admin')
def admin_remove_source(source_id):
    service.remove_source(source_id)
    return jsonify({"message": "Source removed"}), 200


@jobs.post('/admin/sources/<source_id>/run')
@roles_required('admin')
def admin_run_source(source_id):
    """
    Read one source now, to try a new or changed one. Takes a few seconds, as
    requests to a site are spaced out.
    """
    source = service.get_source(source_id)
    result = collect_source(source, Fetcher())
    source = service.get_source(source_id)
    return jsonify({"data": {"source": _view(source), "found": result.found, "passedOn": result.passed_on,
                             "waitingForCheck": result.waiting_for_check,
                             "takenDown": result.taken_down,
                             "listingsClosed": result.listings_closed, "listingsRejected": result.listings_rejected,
                             "error": result.error}}), 200


def _dropped_view(record, source_name) -> dict:
    reason = record.drop_reason or ""
    by_ai = reason.startswith(service.AI_CHECK)
    return {
        "id": record.id,
        "title": record.title,
        "url": record.url,
        "source": source_name,
        "droppedBy": "ai" if by_ai else "other",
        "reason": reason[len(service.AI_CHECK):] if by_ai else reason or None,
        "foundAt": _utc_iso(record.created_at),
    }


@jobs.get('/admin/dropped-adverts')
@roles_required('admin')
def admin_dropped_adverts():
    """
    Adverts found unsuitable, newest first, with why. Filter by source (its
    id) and dropped_by ("ai" or "other"); paged like the listings.
    """
    query = service.dropped_adverts(request.args.get('source') or None, request.args.get('dropped_by') or None)
    rows, pagination = _paged(query)
    return jsonify({"data": {"adverts": [_dropped_view(record, name) for record, name in rows],
                             "pagination": pagination}}), 200


@jobs.post('/admin/dropped-adverts/<advert_id>/review')
@roles_required('admin')
def admin_review_dropped_advert(advert_id):
    """List a dropped advert for review after all. 409 with existingId if it's already listed."""
    listing = service.send_for_review(advert_id, _reviewer())
    return jsonify({"message": "Sent for review", "data": {"listingId": listing.id}}), 201
