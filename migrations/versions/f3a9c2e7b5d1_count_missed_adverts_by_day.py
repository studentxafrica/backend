"""Count the days a collected advert has been missing, not the readings

Revision ID: f3a9c2e7b5d1
Revises: e5b1d8a3c6f2
Create Date: 2026-12-22 20:00:00

Readings of a source later the same day no longer add to the count, so
running collection twice in a row can't close a listing. See GONE_AFTER in
app/jobs/collect/__init__.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f3a9c2e7b5d1'
down_revision: Union[str, None] = 'e5b1d8a3c6f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('collected_adverts', 'missed_runs', new_column_name='missed_days',
                    existing_type=sa.Integer(), existing_nullable=False, existing_server_default='0')
    op.add_column('collected_adverts', sa.Column('last_missed_on', sa.Date(), nullable=True))
    # Adverts already missed once were missed today, so another reading today doesn't count.
    op.execute("UPDATE collected_adverts SET last_missed_on = CURRENT_DATE WHERE missed_days > 0")


def downgrade() -> None:
    op.drop_column('collected_adverts', 'last_missed_on')
    op.alter_column('collected_adverts', 'missed_days', new_column_name='missed_runs',
                    existing_type=sa.Integer(), existing_nullable=False, existing_server_default='0')
