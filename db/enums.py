from __future__ import annotations

from enum import Enum

# Reuse these enum classes across ORM models and Alembic migrations so
# PostgreSQL enum type names stay stable and we avoid duplicate type creation.

class BalanceTransactionType(str, Enum):
    FREE_GRANT = "free_grant"
    PURCHASE = "purchase"
    SPEND = "spend"
    REFUND = "refund"
    REFERRAL_BONUS = "referral_bonus"
    SUBSCRIPTION_CREDIT = "subscription_credit"
    ADMIN_ADJUSTMENT = "admin_adjustment"


class GenerationMode(str, Enum):
    TEMPLATE = "template"
    PROMPT = "prompt"
    EDIT = "edit"


class GenerationStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class GenerationProvider(str, Enum):
    NANOBANANA = "nanobanana"  # legacy, kept for old DB rows
    OPENROUTER = "openrouter"
    POLZA = "polza"
    STABILITY = "stability"
    GEMINI = "gemini"


class GenerationModelName(str, Enum):
    NANO_BANANA_PRO = "nano-banana-pro"  # legacy
    OPENROUTER_GEMINI_FLASH = "gemini-3.1-flash-image-preview"


class PaymentProvider(str, Enum):
    TELEGRAM_STARS = "telegram_stars"
    YOOKASSA = "yookassa"


class PaymentStatus(str, Enum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class BroadcastSegment(str, Enum):
    ALL = "all"
    INACTIVE = "inactive"
    PAID_USERS = "paid_users"


class BroadcastStatus(str, Enum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    SENT = "sent"
    FAILED = "failed"
