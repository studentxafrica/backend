"""
The page a shared job link opens, at /share/jobs/<id>, and the same preview
as JSON at /share/jobs/<id>.json for the web app's host to put in its own page.

The student web app is built in the browser, so the apps that show a link's
preview (WhatsApp, X, Facebook, LinkedIn) only ever see its general page.
This page carries the job's own title, employer and closing date for them,
and sends people straight on to the job in the web app.
"""
from flask import Blueprint, current_app, jsonify, render_template

from app import db
from app.jobs import service
from app.models.job_listing import JOB_TYPES, JobListing

share = Blueprint('share', __name__)

TYPE_LABELS = {
    JOB_TYPES["INTERNSHIP"]: "Internship",
    JOB_TYPES["ATTACHMENT"]: "Attachment",
    JOB_TYPES["GRADUATE_PROGRAMME"]: "Graduate programme",
    JOB_TYPES["ENTRY_LEVEL"]: "Entry-level job",
}


def _site() -> str:
    return current_app.config["FRONTEND_URL"].rstrip("/")


def _description(listing: JobListing) -> str:
    where = "Remote" if listing.remote and not listing.location else listing.location
    if listing.remote and listing.location:
        where = f"{listing.location} or remote"
    when = (f"Apply by {listing.deadline.day} {listing.deadline:%B %Y}" if listing.deadline
            else "No closing date given")
    return " · ".join(part for part in (TYPE_LABELS.get(listing.job_type), where, when) if part)


def _preview(job_id: str) -> tuple[int, dict]:
    """The preview's title, description and where it leads, and 404 for a listing never published."""
    listing = db.session.get(JobListing, job_id)
    if not listing or not service.was_published(listing):
        return 404, {"title": "Jobs on StudentX",
                     "description": "Internships, attachments and first jobs for students in Kenya.",
                     "go_to": f"{_site()}/jobs", "share_url": None, "closed": None}
    closed = not service.is_open(listing)
    return 200, {
        "title": f"{listing.title} at {listing.employer}" + (" (closed)" if closed else ""),
        "description": ("This job has closed. See the jobs still open on StudentX." if closed
                        else _description(listing)),
        "go_to": f"{_site()}/jobs/{listing.id}",
        "share_url": f"{current_app.config['BACKEND_URL'].rstrip('/')}/share/jobs/{listing.id}",
        "closed": closed,
    }


def _cached(response, status: int):
    # Previews are fetched once and kept by each app; a short time keeps a closed job's page current.
    response.headers["Cache-Control"] = "public, max-age=600"
    response.status_code = status
    return response


@share.get('/jobs/<job_id>.json')
def shared_job_preview(job_id):
    """
    For the web app's host: the job's title, description, image and address,
    to put in the job page it serves. 404 for a listing never published.
    """
    status, values = _preview(job_id)
    return _cached(jsonify({"title": values["title"], "description": values["description"],
                            "image": f"{_site()}/logo.png", "url": values["go_to"],
                            "closed": values["closed"]}), status)


@share.get('/jobs/<job_id>')
def shared_job(job_id):
    status, values = _preview(job_id)
    return _cached(current_app.make_response(render_template("job_share.html", site=_site(), **values)), status)
