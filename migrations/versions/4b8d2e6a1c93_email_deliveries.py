"""Record which provider sent each email

Revision ID: 4b8d2e6a1c93
Revises: 9c3e5b1f7a24
Create Date: 2026-12-02 16:00:00

One row per email the backend sends (or fails to send): the provider that
accepted it, whether it fell back from the first provider, and the errors
on the way. See app/email.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '4b8d2e6a1c93'
down_revision: Union[str, None] = '9c3e5b1f7a24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'email_deliveries',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('template', sa.String(length=128), nullable=False),
        sa.Column('subject', sa.String(length=255), nullable=False),
        sa.Column('recipients', sa.String(length=1024), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('provider', sa.String(length=16), nullable=True),
        sa.Column('provider_message_id', sa.String(length=255), nullable=True),
        sa.Column('fell_back', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('error', sa.String(length=1024), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_email_deliveries_created_at', 'email_deliveries', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_email_deliveries_created_at', table_name='email_deliveries')
    op.drop_table('email_deliveries')
