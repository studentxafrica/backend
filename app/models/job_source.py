"""
Where job adverts are collected from, and what has been collected.

A source is an employer's job board on Greenhouse, Lever or Workable, the
ReliefWeb jobs API, or an employer's careers page. Administrators add, pause
and remove sources; `flask jobs collect` reads the active ones daily. See
app/jobs/collect/.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app import db
from app.models.base_model import BaseModel

SOURCE_KINDS = {
    "greenhouse": "Greenhouse job board",
    "lever": "Lever job board",
    "workable": "Workable job board",
    "reliefweb": "ReliefWeb jobs",
    "careers_page": "Careers page",
}
SOURCE_STATUS = {"ACTIVE": "active", "PAUSED": "paused"}

# What happened to a collected advert.
ADVERT_OUTCOMES = {
    "LISTED": "listed",            # added to the review queue
    "ALREADY_LISTED": "already_listed",  # someone had added the same advert by hand
    "DROPPED": "dropped",          # the keyword check found it clearly unsuitable
}


class JobSource(BaseModel, db.Model):
    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("name", name="uq_job_source_name"),)

    # Shown on listings as where they came from, so short and recognisable.
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # The board's name on Greenhouse, Lever or Workable; the careers page's
    # address; or, for ReliefWeb, the country code (e.g. "ken").
    address: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The employer named on listings from this source. Boards and pages belong
    # to one employer; ReliefWeb adverts name their own.
    employer: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Per-source settings, e.g. {"link_pattern": "/vacancies/"} for a careers page.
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
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
