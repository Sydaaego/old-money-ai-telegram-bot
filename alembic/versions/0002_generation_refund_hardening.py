"""generation refund hardening

Revision ID: 0002_generation_refund_hardening
Revises: 0001_initial_schema
Create Date: 2026-03-31 16:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0002_generation_refund_hardening"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    result = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).scalar()
    return result is not None


def upgrade() -> None:
    # Keep DB enum values aligned with application enum `.value` persistence.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE balance_transaction_type ADD VALUE IF NOT EXISTS 'refund'")

    if not _column_exists("generations", "refunded_at"):
        op.add_column("generations", sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    if _column_exists("generations", "refunded_at"):
        op.drop_column("generations", "refunded_at")
    # PostgreSQL enum value removal requires type recreation; keep added value on downgrade.
