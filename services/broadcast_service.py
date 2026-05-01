from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import BroadcastSegment, BroadcastStatus, PaymentStatus
from app.db.models.broadcast import Broadcast
from app.db.models.generation import Generation
from app.db.models.payment import Payment
from app.db.models.user import User


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_segment(segment: str) -> BroadcastSegment:
    normalized = (segment or "").strip().lower()
    if normalized == BroadcastSegment.ALL.value:
        return BroadcastSegment.ALL
    if normalized == BroadcastSegment.INACTIVE.value:
        return BroadcastSegment.INACTIVE
    if normalized == BroadcastSegment.PAID_USERS.value:
        return BroadcastSegment.PAID_USERS
    raise ValueError(f"Unsupported broadcast segment: {segment}")


async def create_broadcast(
    session: AsyncSession,
    *,
    segment: str,
    message_text: str,
) -> Broadcast:
    broadcast = Broadcast(
        segment=_normalize_segment(segment),
        message_text=message_text.strip(),
        status=BroadcastStatus.DRAFT,
    )
    session.add(broadcast)
    await session.flush()
    return broadcast


def enqueue_broadcast_task(*, broadcast_id: int) -> None:
    from app.workers.celery_app import celery_app

    celery_app.send_task("broadcast.send", kwargs={"broadcast_id": broadcast_id})


async def get_broadcast_recipients(
    session: AsyncSession,
    *,
    segment: BroadcastSegment,
) -> list[User]:
    stmt = select(User).where(User.is_blocked.is_(False))

    if segment == BroadcastSegment.ALL:
        stmt = stmt.order_by(User.id.asc())
        return list(await session.scalars(stmt))

    if segment == BroadcastSegment.PAID_USERS:
        paid_exists = exists(
            select(Payment.id).where(
                Payment.user_id == User.id,
                Payment.status == PaymentStatus.SUCCEEDED,
            )
        )
        stmt = stmt.where(paid_exists).order_by(User.id.asc())
        return list(await session.scalars(stmt))

    inactivity_threshold = _now_utc() - timedelta(days=14)
    last_generation_subquery = (
        select(
            Generation.user_id.label("user_id"),
            func.max(Generation.created_at).label("last_generation_at"),
        )
        .group_by(Generation.user_id)
        .subquery()
    )
    stmt = (
        stmt.outerjoin(last_generation_subquery, last_generation_subquery.c.user_id == User.id)
        .where(
            or_(
                last_generation_subquery.c.last_generation_at.is_(None),
                last_generation_subquery.c.last_generation_at < inactivity_threshold,
            )
        )
        .order_by(User.id.asc())
    )
    return list(await session.scalars(stmt))
