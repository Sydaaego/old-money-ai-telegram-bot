from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Enum as SQLEnum, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.enums import BalanceTransactionType
from app.db.models.base import BaseModel

if TYPE_CHECKING:
    from app.db.models.payment import Payment
    from app.db.models.user import User


class BalanceTransaction(BaseModel):
    __tablename__ = "balance_transactions"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[BalanceTransactionType] = mapped_column(
        SQLEnum(
            BalanceTransactionType,
            name="balance_transaction_type",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )

    user: Mapped[User] = relationship(back_populates="balance_transactions")
    related_payment: Mapped[Payment | None] = relationship(back_populates="balance_transactions")
