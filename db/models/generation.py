from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SQLEnum, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.enums import GenerationMode, GenerationModelName, GenerationProvider, GenerationStatus
from app.db.models.base import BaseModel

if TYPE_CHECKING:
    from app.db.models.template import Template
    from app.db.models.user import User


class Generation(BaseModel):
    __tablename__ = "generations"
    __table_args__ = (
        Index("ix_generations_created_at", "created_at"),
        Index("ix_generations_completed_at", "completed_at"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mode: Mapped[GenerationMode] = mapped_column(
        SQLEnum(
            GenerationMode,
            name="generation_mode",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("templates.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    output_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[GenerationStatus] = mapped_column(
        SQLEnum(
            GenerationStatus,
            name="generation_status",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        index=True,
        nullable=False,
        default=GenerationStatus.PENDING,
        server_default=GenerationStatus.PENDING.value,
    )
    provider: Mapped[GenerationProvider] = mapped_column(
        SQLEnum(
            GenerationProvider,
            name="generation_provider",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    model_name: Mapped[GenerationModelName] = mapped_column(
        SQLEnum(
            GenerationModelName,
            name="generation_model_name",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    internal_cost_rub: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="generations")
    template: Mapped[Template | None] = relationship(back_populates="generations")
