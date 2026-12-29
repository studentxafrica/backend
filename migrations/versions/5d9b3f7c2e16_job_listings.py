"""Add job listings

Revision ID: 5d9b3f7c2e16
Revises: 7e2c9a4d1f58
Create Date: 2026-12-09 10:00:00

Jobs, internships and attachments for students. See app/models/job_listing.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '5d9b3f7c2e16'
down_revision: Union[str, None] = '7e2c9a4d1f58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'job_listings',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('employer', sa.String(length=128), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('job_type', sa.String(length=32), nullable=True),
        sa.Column('location', sa.String(length=128), nullable=True),
        sa.Column('remote', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('paid', sa.Boolean(), nullable=True),
        sa.Column('deadline', sa.Date(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('courses', sa.JSON(), nullable=False),
        sa.Column('years', sa.JSON(), nullable=False),
        sa.Column('apply_url', sa.String(length=1024), nullable=True),
        sa.Column('source', sa.String(length=64), nullable=False),
        sa.Column('source_url', sa.String(length=1024), nullable=False),
        sa.Column('advert_key', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('added_by', sa.String(length=128), nullable=True),
        sa.Column('approved_at', sa.DateTime(), nullable=True),
        sa.Column('approved_by', sa.String(length=128), nullable=True),
        sa.Column('rejected_at', sa.DateTime(), nullable=True),
        sa.Column('rejected_by', sa.String(length=128), nullable=True),
        sa.Column('rejection_reason', sa.String(length=500), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('closed_by', sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('advert_key', name='uq_job_listing_advert'),
    )
    op.create_index('ix_job_listings_status', 'job_listings', ['status'])


def downgrade() -> None:
    op.drop_index('ix_job_listings_status', table_name='job_listings')
    op.drop_table('job_listings')
