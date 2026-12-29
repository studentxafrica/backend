"""
Jobs, internships and attachments that students can apply for.

A listing points to an employer's own advert. It waits for review when it is
added, whether by a person or by the daily collection, and students see it
only once an administrator has approved it. See app/jobs/service.py.
"""
from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, Date, DateTime, Integer, String, Text,
                        UniqueConstraint, false)
from sqlalchemy.orm import Mapped, mapped_column

from app import db
from app.models.base_model import BaseModel

JOB_TYPES = {"INTERNSHIP": "internship", "ATTACHMENT": "attachment",
             "GRADUATE_PROGRAMME": "graduate_programme", "ENTRY_LEVEL": "entry_level"}
JOB_STATUS = {"PENDING": "pending", "LIVE": "live", "REJECTED": "rejected", "CLOSED": "closed"}


class JobListing(BaseModel, db.Model):
    __tablename__ = "job_listings"
    __table_args__ = (UniqueConstraint("advert_key", name="uq_job_listing_advert"),)

    employer: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Type, summary and apply link may be blank until the listing is approved.
    job_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    remote: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # None when the advert doesn't say.
    paid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Last day to apply, in Kenya. None when the advert doesn't give one.
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Courses (names) and years of study (numbers) that can apply. Empty means any.
    courses: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    years: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    apply_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # The advert asks applicants to pay something, a common sign of a scam.
    asks_for_payment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # The AI model that drafted the details and summary, for reviewers to check them against
    # the advert. None for listings added by a person.
    drafted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Where the listing came from: "manual", or the name of a collection source.
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    # The original advert, and a hash of its address that stops it being added twice.
    source_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    advert_key: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default=JOB_STATUS["PENDING"], index=True)
    # People are recorded as "admin:<username>".
    added_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Why it closed, when it closed by itself (closed_by "automatic"): its deadline
    # passed, or the employer took the advert down. See app/jobs/collect/upkeep.py.
    closed_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # When and why a live listing went back for review by itself (its apply link
    # stopped working, say). Cleared once a reviewer decides on it.
    returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    return_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

    # The daily check of a live listing's apply link: the day (in Kenya) it was
    # last checked, how many of those checks in a row it failed, the day the
    # failures began, and what went wrong.
    link_checked_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    link_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    link_failing_since: Mapped[date | None] = mapped_column(Date, nullable=True)
    link_problem: Mapped[str | None] = mapped_column(String(200), nullable=True)
