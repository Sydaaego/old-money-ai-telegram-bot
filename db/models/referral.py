from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import BaseModel

if TYPE_CHECKING:
    from app.db.models.user import User


class Referral(BaseModel):
    __tablename__ = "referrals"

    inviter_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    invited_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        # One invited user can belong to only one inviter referral chain.
        unique=True,
        index=True,
        nullable=False,
    )
    invite_bonus_given: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    payer_bonus_given: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    inviter_user: Mapped[User] = relationship(
        back_populates="referrals_sent",
        foreign_keys=[inviter_user_id],
    )
    invited_user: Mapped[User] = relationship(
        back_populates="referral_received",
        foreign_keys=[invited_user_id],
    )
