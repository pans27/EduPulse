"""Index check_results by time for the application metrics window.

Revision ID: 5c0e8f3a91d2
Revises: 2bc08cd91a76
Create Date: 2026-11-28
"""
from alembic import op

revision = "5c0e8f3a91d2"
down_revision = "2bc08cd91a76"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # /api/metrics counts the checks of the last few minutes; without this index that query scans
    # every result ever recorded (one resource checked every 10 s adds about 8,600 rows a day).
    # A plain CREATE INDEX blocks writes to check_results until it finishes, and workers record a
    # check result in the same transaction as the state change and alert, so build it concurrently.
    # CONCURRENTLY cannot run inside a transaction, hence the autocommit block. A failed concurrent
    # build leaves an invalid index behind; drop it first so a retried deploy can rebuild it.
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_check_results_checked_at")
        op.create_index(
            "ix_check_results_checked_at", "check_results", ["checked_at"], postgresql_concurrently=True
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index("ix_check_results_checked_at", table_name="check_results", postgresql_concurrently=True)
