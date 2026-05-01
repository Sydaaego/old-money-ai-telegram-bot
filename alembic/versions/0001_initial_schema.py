"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-03-31 00:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


# Keep enum names stable across ORM + Alembic to avoid duplicate enum-type drift.
balance_transaction_type = sa.Enum(
    "free_grant",
    "purchase",
    "spend",
    "referral_bonus",
    "subscription_credit",
    "admin_adjustment",
    name="balance_transaction_type",
)
generation_mode = sa.Enum("template", "prompt", "edit", name="generation_mode")
generation_status = sa.Enum(
    "pending",
    "processing",
    "completed",
    "failed",
    name="generation_status",
)
generation_provider = sa.Enum("nanobanana", name="generation_provider")
generation_model_name = sa.Enum("nano-banana-pro", name="generation_model_name")
payment_provider = sa.Enum("telegram_stars", "yookassa", name="payment_provider")
payment_status = sa.Enum("pending", "paid", "failed", "cancelled", name="payment_status")
subscription_status = sa.Enum("active", "expired", "cancelled", name="subscription_status")
broadcast_segment = sa.Enum("all", "inactive", "paid_users", name="broadcast_segment")
broadcast_status = sa.Enum("draft", "scheduled", "sent", "failed", name="broadcast_status")


def upgrade() -> None:
    

    op.create_table(
        "users",
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=True),
        sa.Column("first_name", sa.String(length=255), nullable=True),
        sa.Column("is_blocked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"], unique=True)

    op.create_table(
        "template_categories",
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_template_categories_slug",
        "template_categories",
        ["slug"],
        unique=True,
    )

    op.create_table(
        "broadcasts",
        sa.Column("segment", broadcast_segment, nullable=False),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("status", broadcast_status, server_default="draft", nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "payments",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("provider", payment_provider, nullable=False),
        sa.Column("external_payment_id", sa.String(length=255), nullable=True),
        sa.Column("status", payment_status, server_default="pending", nullable=False),
        sa.Column("amount_rub", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("credited_generations", sa.Integer(), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payments_user_id", "payments", ["user_id"], unique=False)
    op.create_index(
        "ix_payments_external_payment_id",
        "payments",
        ["external_payment_id"],
        unique=True,
    )

    op.create_table(
        "subscriptions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", subscription_status, nullable=False),
        sa.Column("daily_generations", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_daily_credit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscriptions_user_id", "subscriptions", ["user_id"], unique=False)

    op.create_table(
        "template_requests",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_template_requests_user_id", "template_requests", ["user_id"], unique=False)

    op.create_table(
        "user_balances",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("generation_balance", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )

    op.create_table(
        "referrals",
        sa.Column("inviter_user_id", sa.Integer(), nullable=False),
        sa.Column("invited_user_id", sa.Integer(), nullable=False),
        sa.Column("invite_bonus_given", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("payer_bonus_given", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["invited_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inviter_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_referrals_invited_user_id", "referrals", ["invited_user_id"], unique=True)
    op.create_index("ix_referrals_inviter_user_id", "referrals", ["inviter_user_id"], unique=False)

    op.create_table(
        "templates",
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("preview_url", sa.String(length=1024), nullable=False),
        sa.Column("prompt_template", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("is_featured", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("max_photos", sa.Integer(), server_default="1", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["template_categories.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_templates_category_id", "templates", ["category_id"], unique=False)
    op.create_index("ix_templates_slug", "templates", ["slug"], unique=True)

    op.create_table(
        "generations",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("mode", generation_mode, nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("prompt_text", sa.Text(), nullable=True),
        sa.Column("input_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("output_url", sa.String(length=2048), nullable=True),
        sa.Column("status", generation_status, server_default="pending", nullable=False),
        sa.Column("provider", generation_provider, nullable=False),
        sa.Column("model_name", generation_model_name, nullable=False),
        sa.Column("internal_cost_rub", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["template_id"], ["templates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_generations_user_id", "generations", ["user_id"], unique=False)
    op.create_index("ix_generations_template_id", "generations", ["template_id"], unique=False)
    op.create_index("ix_generations_status", "generations", ["status"], unique=False)
    op.create_index("ix_generations_created_at", "generations", ["created_at"], unique=False)
    op.create_index("ix_generations_completed_at", "generations", ["completed_at"], unique=False)

    op.create_table(
        "balance_transactions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("type", balance_transaction_type, nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("related_payment_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["related_payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_balance_transactions_user_id", "balance_transactions", ["user_id"], unique=False)
    op.create_index(
        "ix_balance_transactions_related_payment_id",
        "balance_transactions",
        ["related_payment_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_balance_transactions_related_payment_id",
        table_name="balance_transactions",
    )
    op.drop_index("ix_balance_transactions_user_id", table_name="balance_transactions")
    op.drop_table("balance_transactions")

    op.drop_index("ix_generations_completed_at", table_name="generations")
    op.drop_index("ix_generations_created_at", table_name="generations")
    op.drop_index("ix_generations_status", table_name="generations")
    op.drop_index("ix_generations_template_id", table_name="generations")
    op.drop_index("ix_generations_user_id", table_name="generations")
    op.drop_table("generations")

    op.drop_index("ix_templates_slug", table_name="templates")
    op.drop_index("ix_templates_category_id", table_name="templates")
    op.drop_table("templates")

    op.drop_index("ix_referrals_inviter_user_id", table_name="referrals")
    op.drop_index("ix_referrals_invited_user_id", table_name="referrals")
    op.drop_table("referrals")

    op.drop_table("user_balances")

    op.drop_index("ix_template_requests_user_id", table_name="template_requests")
    op.drop_table("template_requests")

    op.drop_index("ix_subscriptions_user_id", table_name="subscriptions")
    op.drop_table("subscriptions")

    op.drop_index("ix_payments_external_payment_id", table_name="payments")
    op.drop_index("ix_payments_user_id", table_name="payments")
    op.drop_table("payments")

    op.drop_table("broadcasts")

    op.drop_index("ix_template_categories_slug", table_name="template_categories")
    op.drop_table("template_categories")

    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_table("users")

   