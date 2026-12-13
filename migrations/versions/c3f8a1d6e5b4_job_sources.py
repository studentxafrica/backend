"""Add job sources and collected adverts

Revision ID: c3f8a1d6e5b4
Revises: 8a4c1e7b3d92
Create Date: 2026-12-13 16:00:00

Where job adverts are collected from, and what has been collected, so each
daily run passes on only new or changed adverts. See app/models/job_source.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c3f8a1d6e5b4'
down_revision: Union[str, None] = '8a4c1e7b3d92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'job_sources',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('kind', sa.String(length=32), nullable=False),
        sa.Column('address', sa.String(length=1024), nullable=False),
        sa.Column('employer', sa.String(length=128), nullable=True),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('added_by', sa.String(length=128), nullable=True),
        sa.Column('last_run_at', sa.DateTime(), nullable=True),
        sa.Column('last_success_at', sa.DateTime(), nullable=True),
        sa.Column('failures', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_error', sa.String(length=500), nullable=True),
        sa.Column('last_found', sa.Integer(), nullable=True),
        sa.Column('last_new', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_job_source_name'),
    )
    op.create_table(
        'collected_adverts',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('advert_key', sa.String(length=64), nullable=False),
        sa.Column('source_id', sa.String(length=64), nullable=True),
        sa.Column('url', sa.String(length=1024), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('outcome', sa.String(length=16), nullable=False),
        sa.Column('drop_reason', sa.String(length=200), nullable=True),
        sa.Column('listing_id', sa.String(length=64), nullable=True),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('changed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['source_id'], ['job_sources.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['listing_id'], ['job_listings.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('advert_key', name='uq_collected_advert_key'),
    )
    op.create_index('ix_collected_adverts_source_id', 'collected_adverts', ['source_id'])


def downgrade() -> None:
    # Dropping the table drops its indexes; MariaDB won't drop one a foreign key uses first.
    op.drop_table('collected_adverts')
    op.drop_table('job_sources')
