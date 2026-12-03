"""Record each reshuffle of a drop's selected winners

Revision ID: 7e2c9a4d1f58
Revises: 4b8d2e6a1c93
Create Date: 2026-12-03 10:00:00

Admins can redraw some or all of a drop's winners before approving them.
Each redraw is kept here: who did it, who was taken out and who was drawn in.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '7e2c9a4d1f58'
down_revision: Union[str, None] = '4b8d2e6a1c93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'drop_reshuffles',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('drop_id', sa.String(length=64), sa.ForeignKey('drops.id'), nullable=False),
        sa.Column('reshuffled_at', sa.DateTime(), nullable=False),
        sa.Column('reshuffled_by', sa.String(length=128), nullable=False),
        sa.Column('replaced_ids', sa.Text(), nullable=False),
        sa.Column('drawn_ids', sa.Text(), nullable=False),
        sa.Column('eligible_count', sa.Integer(), nullable=False),
        sa.Column('eligible_digest', sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('drop_reshuffles')
