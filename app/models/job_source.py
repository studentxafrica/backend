"""
Where job adverts are collected from, and what has been collected.

A source is an employer's job board on Greenhouse, Lever or Workable, the
ReliefWeb jobs API, an employer's careers page, or a job feed (RSS or Atom)
such as a job board publishes. Administrators add, pause
and remove sources; `flask jobs collect` reads the active ones daily. See
app/jobs/collect/.
"""
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app import db
from app.models.base_model import BaseModel

SOURCE_KINDS = {
    "greenhouse": "Greenhouse job board",
    "lever": "Lever job board",
    "workable": "Workable job board",
    "reliefweb": "ReliefWeb jobs",
    "careers_page": "Careers page",
    "feed": "Job feed (RSS or Atom)",
}
SOURCE_STATUS = {"ACTIVE": "active", "PAUSED": "paused"}

# What happened to a collected advert.
ADVERT_OUTCOMES = {
    "WAITING": "waiting",          # passed the keyword check; waiting for the AI check
    "LISTED": "listed",            # added to the review queue
    "ALREADY_LISTED": "already_listed",  # someone had added the same advert by hand
    "DROPPED": "dropped",          # the keyword or AI check found it unsuitable
}


class JobSource(BaseModel, db.Model):
    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("name", name="uq_job_source_name"),)

    # Shown on listings as where they came from, so short and recognisable.
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # The board's name on Greenhouse, Lever or Workable; the careers page's or
    # feed's address; or, for ReliefWeb, the country code (e.g. "ken").
    address: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The employer named on listings from this source. Boards and pages belong
    # to one employer; ReliefWeb and feed adverts usually name their own.
    employer: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Per-source settings: {"link_pattern": "/vacancies/"} for a careers page;
    # {"kenya_only": true} for a feed whose adverts are all in Kenya.
    options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SOURCE_STATUS["ACTIVE"])
    added_by: Mapped[str | None] = mapped_column(String(128), nullable=True)

    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Runs that have failed in a row, and why the last one did.
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Adverts the last successful run found, and how many of them were new or changed.
    last_found: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_new: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CollectedAdvert(BaseModel, db.Model):
    """An advert seen during collection, so the next run passes on only new or changed ones."""
    __tablename__ = "collected_adverts"
    __table_args__ = (UniqueConstraint("advert_key", name="uq_collected_advert_key"),)

    # Same key as JobListing.advert_key: the advert's address, normalised and hashed.
    advert_key: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("job_sources.id", ondelete="SET NULL"), nullable=True, index=True)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # The advert's text as collected, for the summary step that follows.
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A hash of the advert's details; a different one next time means it changed.
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    drop_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    listing_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("job_listings.id", ondelete="SET NULL"), nullable=True)
    # While waiting for the AI check: the listing details collected so far, the
    # batch the advert was sent in, failed checks so far, and when its own page
    # was read for the text (for adverts collected without one).
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    check_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    check_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    page_read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Days with a full reading of its source that didn't have it, since it was
    # last seen, and the latest of them. At GONE_AFTER
    # (app/jobs/collect/__init__.py) the advert counts as taken down.
    missed_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_missed_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class JobAiRun(BaseModel, db.Model):
    """
    A request to the AI service: a batch of adverts sent for checking, or a
    trial of models. Kept to hold monthly spending under the limit.
    """
    __tablename__ = "job_ai_runs"

    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # "batch" or "trial"
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # "anthropic" or "openai"
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    adverts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # The most it could cost, counted against the limit until the real cost is known.
    estimated_cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cost_usd: Mapped[float | None] = mapped_column(Numeric(10, 6), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
