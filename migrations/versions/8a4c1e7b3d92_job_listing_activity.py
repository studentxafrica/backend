"""Add job listing view and Apply-click totals, and reports

Revision ID: 8a4c1e7b3d92
Revises: 5d9b3f7c2e16
Create Date: 2026-12-09 16:00:00

Totals are per listing per day and reports keep no reporter, so neither says
who viewed, clicked or reported. See app/models/job_activity.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '8a4c1e7b3d92'
down_revision: Union[str, None] = '5d9b3f7c2e16'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'job_listing_daily_counts',
        sa.Column('listing_id', sa.String(length=64), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('views', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('apply_clicks', sa.Integer(), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['listing_id'], ['job_listings.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('listing_id', 'day'),
    )
    op.create_table(
        'job_listing_reports',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('listing_id', sa.String(length=64), nullable=False),
        sa.Column('reason', sa.String(length=32), nullable=False),
        sa.Column('details', sa.String(length=1000), nullable=True),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_by', sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(['listing_id'], ['job_listings.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_job_listing_reports_listing_id', 'job_listing_reports', ['listing_id'])


def downgrade() -> None:
    # Dropping the table drops its index; MariaDB won't drop it first, as the foreign key uses it.
    op.drop_table('job_listing_reports')
    op.drop_table('job_listing_daily_counts')
