"""
How students use job listings: daily view and Apply-click totals, and reports.

Nothing here records who viewed, clicked or reported. Totals are counted per
listing per day, so they can't be traced back to a visitor.
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app import db
from app.models.base_model import BaseModel

REPORT_REASONS = {
    "closed": "It's no longer open",
    "fee": "It asks for money",
    "fake": "It doesn't look genuine",
    "broken_link": "The apply link doesn't work",
    "wrong_details": "Some details are wrong",
    "other": "Something else",
}


class JobListingDailyCount(db.Model):
    """Views and Apply clicks for one listing on one day (Kenya time)."""
    __tablename__ = "job_listing_daily_counts"

    listing_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("job_listings.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    apply_clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class JobListingReport(BaseModel, db.Model):
    """A visitor saying something is wrong with a listing."""
    __tablename__ = "job_listing_reports"

    listing_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("job_listings.id", ondelete="CASCADE"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Set once an administrator has dealt with it, or closed the listing.
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
