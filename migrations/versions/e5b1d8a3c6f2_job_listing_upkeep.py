"""Close listings that are no longer open, and check apply links

Revision ID: e5b1d8a3c6f2
Revises: d7e2b9c4a1f3
Create Date: 2026-12-22 12:00:00

Listings record why they closed by themselves or went back for review, and
how the daily check of their apply link is going; collected adverts count
the readings of their source that no longer had them. See
app/jobs/collect/upkeep.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5b1d8a3c6f2'
down_revision: Union[str, None] = 'd7e2b9c4a1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('job_listings', sa.Column('closed_reason', sa.String(length=200), nullable=True))
    op.add_column('job_listings', sa.Column('returned_at', sa.DateTime(), nullable=True))
    op.add_column('job_listings', sa.Column('return_reason', sa.String(length=300), nullable=True))
    op.add_column('job_listings', sa.Column('link_checked_on', sa.Date(), nullable=True))
    op.add_column('job_listings', sa.Column('link_failures', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('job_listings', sa.Column('link_failing_since', sa.Date(), nullable=True))
    op.add_column('job_listings', sa.Column('link_problem', sa.String(length=200), nullable=True))
    op.add_column('collected_adverts', sa.Column('missed_runs', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('collected_adverts', 'missed_runs')
    op.drop_column('job_listings', 'link_problem')
    op.drop_column('job_listings', 'link_failing_since')
    op.drop_column('job_listings', 'link_failures')
    op.drop_column('job_listings', 'link_checked_on')
    op.drop_column('job_listings', 'return_reason')
    op.drop_column('job_listings', 'returned_at')
    op.drop_column('job_listings', 'closed_reason')
