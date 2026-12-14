"""Add the AI check of collected adverts

Revision ID: d7e2b9c4a1f3
Revises: c3f8a1d6e5b4
Create Date: 2026-12-14 10:00:00

Collected adverts can wait for the AI check, which lists them for review with
drafted details or drops them; listings record whether the advert asks
applicants to pay and which model drafted them; and requests to the AI service
are recorded to keep monthly spending under the limit. See
app/jobs/collect/check.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7e2b9c4a1f3'
down_revision: Union[str, None] = 'c3f8a1d6e5b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('collected_adverts', sa.Column('details', sa.JSON(), nullable=True))
    op.add_column('collected_adverts', sa.Column('check_batch_id', sa.String(length=64), nullable=True))
    op.add_column('collected_adverts', sa.Column('check_attempts', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('collected_adverts', sa.Column('page_read_at', sa.DateTime(), nullable=True))
    op.create_index('ix_collected_adverts_check_batch_id', 'collected_adverts', ['check_batch_id'])

    op.add_column('job_listings', sa.Column('asks_for_payment', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('job_listings', sa.Column('drafted_by', sa.String(length=64), nullable=True))

    op.create_table(
        'job_ai_runs',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('model', sa.String(length=64), nullable=False),
        sa.Column('batch_id', sa.String(length=128), nullable=True),
        sa.Column('adverts', sa.Integer(), nullable=False),
        sa.Column('estimated_cost_usd', sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('output_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cost_usd', sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column('ended_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('batch_id'),
    )


def downgrade() -> None:
    op.drop_table('job_ai_runs')
    op.drop_column('job_listings', 'drafted_by')
    op.drop_column('job_listings', 'asks_for_payment')
    op.drop_index('ix_collected_adverts_check_batch_id', table_name='collected_adverts')
    op.drop_column('collected_adverts', 'page_read_at')
    op.drop_column('collected_adverts', 'check_attempts')
    op.drop_column('collected_adverts', 'check_batch_id')
    op.drop_column('collected_adverts', 'details')
