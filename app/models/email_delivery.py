from __future__ import annotations

from sqlalchemy import Boolean, Index, String
from sqlalchemy.orm import mapped_column

from app import db
from app.models.base_model import BaseModel


class EmailDelivery(BaseModel, db.Model):
    """
    One row per email the backend tried to send: which provider sent it,
    whether it had to fall back from the first provider, and why any
    provider failed. Written by app.email, outside the request's session.
    """
    __tablename__ = 'email_deliveries'
    template = mapped_column(String(128), nullable=False)
    subject = mapped_column(String(255), nullable=False)
    recipients = mapped_column(String(1024), nullable=False)
    # 'sent' or 'failed'
    status = mapped_column(String(16), nullable=False)
    # Provider that accepted the email; empty when every provider failed
    provider = mapped_column(String(16), nullable=True)
    provider_message_id = mapped_column(String(255), nullable=True)
    # True when the first provider in EMAIL_PROVIDERS didn't send it
    fell_back = mapped_column(Boolean, nullable=False, default=False)
    # What went wrong with each provider tried, in order
    error = mapped_column(String(1024), nullable=True)

    __table_args__ = (
        Index('ix_email_deliveries_created_at', 'created_at'),
    )
