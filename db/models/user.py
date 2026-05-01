from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, String, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import BaseModel

if TYPE_CHECKING:
    from app.db.models.balance_transaction import BalanceTransaction
    from app.db.models.generation import Generation
    from app.db.models.payment import Payment
    from app.db.models.referral import Referral
    from app.db.models.subscription import Subscription
    from app.db.models.template_request import TemplateRequest
    from app.db.models.user_balance import UserBalance


class User(BaseModel):
    """Current product user model."""

    __tablename__ = "users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_blocked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    balance: Mapped[UserBalance | None] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    balance_transactions: Mapped[list[BalanceTransaction]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    generations: Mapped[list[Generation]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    payments: Mapped[list[Payment]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    subscriptions: Mapped[list[Subscription]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    template_requests: Mapped[list[TemplateRequest]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    referrals_sent: Mapped[list[Referral]] = relationship(
        back_populates="inviter_user",
        foreign_keys="Referral.inviter_user_id",
        cascade="all, delete-orphan",
    )
    referral_received: Mapped[Referral | None] = relationship(
        back_populates="invited_user",
        foreign_keys="Referral.invited_user_id",
        uselist=False,
    )
