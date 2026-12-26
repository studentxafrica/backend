"""Let students turn off having their best job matches shown first

Revision ID: b7e4d2a9c1f3
Revises: f3a9c2e7b5d1
Create Date: 2026-12-26 12:00:00

On for everyone until they turn it off. Matching itself stays off until
JOBS_MATCHING is set (see app/jobs/matching.py).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7e4d2a9c1f3'
down_revision: Union[str, None] = 'f3a9c2e7b5d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('consumers', sa.Column('job_matching', sa.Boolean(), nullable=False,
                                         server_default=sa.true()))


def downgrade() -> None:
    op.drop_column('consumers', 'job_matching')
