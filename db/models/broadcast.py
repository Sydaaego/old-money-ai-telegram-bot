from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Enum as SQLEnum, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.enums import BroadcastSegment, BroadcastStatus
from app.db.models.base import BaseModel


class Broadcast(BaseModel):
    __tablename__ = "broadcasts"

    segment: Mapped[BroadcastSegment] = mapped_column(
        SQLEnum(
            BroadcastSegment,
            name="broadcast_segment",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[BroadcastStatus] = mapped_column(
        SQLEnum(
            BroadcastStatus,
            name="broadcast_status",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
        default=BroadcastStatus.DRAFT,
        server_default=BroadcastStatus.DRAFT.value,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
