"""Record when the dispatcher gave up on an alert email.

Revision ID: 9b4e1d7c2a60
Revises: 5c0e8f3a91d2
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa

revision = "9b4e1d7c2a60"
down_revision = "5c0e8f3a91d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # /api/metrics counts emails that failed in the last day. created_at is when the alert was
    # queued, which can be long before it failed (e.g. after a dispatcher outage), so the
    # dispatcher now stamps the moment it marks a row failed.
    op.add_column("notification_outbox", sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True))
    # Existing failed rows: their last attempt was the retry delay before next_attempt_at, at most
    # 15 min. next_attempt_at is the closest recorded time and never earlier than the failure.
    op.execute("UPDATE notification_outbox SET failed_at = next_attempt_at WHERE status = 'failed'")


def downgrade() -> None:
    op.drop_column("notification_outbox", "failed_at")
