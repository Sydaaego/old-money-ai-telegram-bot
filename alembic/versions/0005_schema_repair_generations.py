"""Repair generations schema drift after failed enum migration attempts.

Revision ID: 0005_schema_repair_generations
Revises: 0004_extend_provider_enums
Create Date: 2026-04-27 23:40:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_schema_repair_generations"
down_revision = "0004_extend_provider_enums"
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


def _enum_type_exists(enum_type: str) -> bool:
    bind = op.get_bind()
    result = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM pg_type
            WHERE typname = :enum_type
            LIMIT 1
            """
        ),
        {"enum_type": enum_type},
    ).scalar()
    return result is not None


def _enum_value_exists(enum_type: str, value: str) -> bool:
    bind = op.get_bind()
    result = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM pg_type t
            JOIN pg_enum e ON t.oid = e.enumtypid
            WHERE t.typname = :enum_type
              AND e.enumlabel = :enum_value
            LIMIT 1
            """
        ),
        {"enum_type": enum_type, "enum_value": value},
    ).scalar()
    return result is not None


def _add_enum_value_if_missing(enum_type: str, value: str) -> None:
    if not _enum_type_exists(enum_type):
        return
    if _enum_value_exists(enum_type, value):
        return
    escaped_enum_type = enum_type.replace('"', '""')
    escaped_value = value.replace("'", "''")
    with op.get_context().autocommit_block():
        op.execute(f'ALTER TYPE "{escaped_enum_type}" ADD VALUE \'{escaped_value}\'')


def upgrade() -> None:
    if not _column_exists("generations", "refunded_at"):
        op.add_column("generations", sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True))

    _add_enum_value_if_missing("balance_transaction_type", "refund")

    for enum_type in ("generation_provider", "generationprovider"):
        _add_enum_value_if_missing(enum_type, "openrouter")
        _add_enum_value_if_missing(enum_type, "polza")
        _add_enum_value_if_missing(enum_type, "stability")
        _add_enum_value_if_missing(enum_type, "gemini")

    for enum_type in ("generation_model_name", "generationmodelname"):
        _add_enum_value_if_missing(enum_type, "gemini-3.1-flash-image-preview")


def downgrade() -> None:
    # Keep repair migration irreversible/safe by design.
    pass
