"""payment packages and status lifecycle

Revision ID: 0003_payment_packages_and_status
Revises: 0002_generation_refund_hardening
Create Date: 2026-04-22 12:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0003_payment_packages_and_status"
down_revision = "0002_generation_refund_hardening"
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


def _index_exists(index_name: str) -> bool:
    bind = op.get_bind()
    result = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM pg_indexes
            WHERE schemaname = current_schema()
              AND indexname = :index_name
            LIMIT 1
            """
        ),
        {"index_name": index_name},
    ).scalar()
    return result is not None


def _rename_payment_status_value(old_value: str, new_value: str) -> None:
    old_literal = old_value.replace("'", "''")
    new_literal = new_value.replace("'", "''")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM pg_type t
                JOIN pg_enum e ON t.oid = e.enumtypid
                WHERE t.typname = 'payment_status' AND e.enumlabel = '{old_literal}'
            ) THEN
                EXECUTE 'ALTER TYPE payment_status RENAME VALUE ''{old_literal}'' TO ''{new_literal}''';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    _rename_payment_status_value("paid", "succeeded")
    _rename_payment_status_value("cancelled", "canceled")

    if _column_exists("payments", "credited_generations") and not _column_exists("payments", "generation_count"):
        op.alter_column("payments", "credited_generations", new_column_name="generation_count")

    if not _column_exists("payments", "package_slug"):
        op.add_column("payments", sa.Column("package_slug", sa.String(length=100), nullable=True))
    if not _column_exists("payments", "confirmation_url"):
        op.add_column("payments", sa.Column("confirmation_url", sa.String(length=2048), nullable=True))

    if _column_exists("payments", "package_slug") and _column_exists("payments", "generation_count"):
        op.execute(
            """
            UPDATE payments
            SET package_slug = CASE
                WHEN generation_count = 10 AND amount_rub = 149.00 THEN 'starter'
                WHEN generation_count = 30 AND amount_rub = 349.00 THEN 'plus'
                WHEN generation_count = 75 AND amount_rub = 749.00 THEN 'pro'
                WHEN generation_count = 5 THEN 'legacy_5'
                WHEN generation_count = 20 THEN 'legacy_20'
                WHEN generation_count = 50 THEN 'legacy_50'
                ELSE 'legacy'
            END
            WHERE package_slug IS NULL
            """
        )

        op.execute("UPDATE payments SET package_slug = 'legacy' WHERE package_slug IS NULL")
        op.alter_column("payments", "package_slug", nullable=False)

    if not _index_exists("ix_payments_package_slug"):
        op.create_index("ix_payments_package_slug", "payments", ["package_slug"], unique=False)


def downgrade() -> None:
    if _index_exists("ix_payments_package_slug"):
        op.drop_index("ix_payments_package_slug", table_name="payments")
    if _column_exists("payments", "confirmation_url"):
        op.drop_column("payments", "confirmation_url")
    if _column_exists("payments", "package_slug"):
        op.drop_column("payments", "package_slug")
    if _column_exists("payments", "generation_count") and not _column_exists("payments", "credited_generations"):
        op.alter_column("payments", "generation_count", new_column_name="credited_generations")

    _rename_payment_status_value("succeeded", "paid")
    _rename_payment_status_value("canceled", "cancelled")
