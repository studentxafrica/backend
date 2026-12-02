"""Allow the status values the models already use

Revision ID: 9c3e5b1f7a24
Revises: e53a19b72c6d
Create Date: 2026-12-02 15:00:00

The models gained these values, but the database columns were never
widened, so MySQL refuses to store them:

- verification_requests.status: 'requested' (asking a student for another document)
- consumers.verification_status: 'REQUESTED' (same action, on the student)
- coupons.status: 'revoked'

Adding values to an ENUM leaves existing rows as they are.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '9c3e5b1f7a24'
down_revision: Union[str, None] = 'e53a19b72c6d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


REQUEST_STATUS_OLD = ('pending', 'approved', 'rejected')
REQUEST_STATUS_NEW = ('pending', 'requested', 'approved', 'rejected')

CONSUMER_STATUS_OLD = ('PENDING', 'IN_PROGRESS', 'APPROVED', 'REJECTED', 'FAILED')
CONSUMER_STATUS_NEW = ('PENDING', 'IN_PROGRESS', 'REQUESTED', 'APPROVED', 'REJECTED', 'FAILED')

COUPON_STATUS_OLD = ('active', 'expired', 'redeemed')
COUPON_STATUS_NEW = ('active', 'expired', 'redeemed', 'revoked')


def _set_enum(table: str, column: str, old: tuple, new: tuple) -> None:
    op.alter_column(table, column,
                    existing_type=sa.Enum(*old),
                    type_=sa.Enum(*new),
                    existing_nullable=False,
                    nullable=False)


def upgrade() -> None:
    _set_enum('verification_requests', 'status', REQUEST_STATUS_OLD, REQUEST_STATUS_NEW)
    _set_enum('consumers', 'verification_status', CONSUMER_STATUS_OLD, CONSUMER_STATUS_NEW)
    _set_enum('coupons', 'status', COUPON_STATUS_OLD, COUPON_STATUS_NEW)


def downgrade() -> None:
    # Move rows off the values being removed, or MySQL would blank them.
    op.execute("UPDATE verification_requests SET status = 'pending' WHERE status = 'requested'")
    op.execute("UPDATE consumers SET verification_status = 'PENDING' WHERE verification_status = 'REQUESTED'")
    op.execute("UPDATE coupons SET status = 'expired' WHERE status = 'revoked'")
    _set_enum('coupons', 'status', COUPON_STATUS_NEW, COUPON_STATUS_OLD)
    _set_enum('consumers', 'verification_status', CONSUMER_STATUS_NEW, CONSUMER_STATUS_OLD)
    _set_enum('verification_requests', 'status', REQUEST_STATUS_NEW, REQUEST_STATUS_OLD)
