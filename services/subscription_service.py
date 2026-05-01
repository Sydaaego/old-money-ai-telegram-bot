from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import BalanceTransactionType, SubscriptionStatus
from app.db.models.subscription import Subscription
from app.services import balance_service


@dataclass(frozen=True, slots=True)
class SubscriptionSnapshot:
    status: str
    daily_generations: int
    expires_at: datetime
    days_left: int


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def expire_outdated_subscriptions(session: AsyncSession, *, user_id: int | None = None) -> int:
    now = _now_utc()
    stmt = select(Subscription).where(Subscription.status == SubscriptionStatus.ACTIVE)
    if user_id is not None:
        stmt = stmt.where(Subscription.user_id == user_id)
    rows = list(await session.scalars(stmt))
    changed = 0
    for row in rows:
        if row.expires_at <= now:
            row.status = SubscriptionStatus.EXPIRED
            changed += 1
    if changed:
        await session.flush()
    return changed


async def get_active_subscription(session: AsyncSession, *, user_id: int) -> Subscription | None:
    await expire_outdated_subscriptions(session=session, user_id=user_id)
    stmt = (
        select(Subscription)
        .where(
            Subscription.user_id == user_id,
            Subscription.status == SubscriptionStatus.ACTIVE,
        )
        .order_by(Subscription.expires_at.desc(), Subscription.id.desc())
        .limit(1)
    )
    return await session.scalar(stmt)


async def activate_subscription(
    session: AsyncSession,
    *,
    user_id: int,
    daily_generations: int,
    duration_days: int,
) -> Subscription:
    now = _now_utc()
    active = await get_active_subscription(session=session, user_id=user_id)

    if active is not None and active.expires_at > now:
        active.expires_at = active.expires_at + timedelta(days=duration_days)
        active.daily_generations = daily_generations
        active.status = SubscriptionStatus.ACTIVE
        await session.flush()
        return active

    subscription = Subscription(
        user_id=user_id,
        status=SubscriptionStatus.ACTIVE,
        daily_generations=daily_generations,
        started_at=now,
        expires_at=now + timedelta(days=duration_days),
        last_daily_credit_at=None,
    )
    session.add(subscription)
    await session.flush()
    return subscription


async def apply_daily_credit_if_due(
    session: AsyncSession,
    *,
    user_id: int,
) -> bool:
    subscription = await get_active_subscription(session=session, user_id=user_id)
    if subscription is None:
        return False
    if subscription.daily_generations <= 0:
        return False

    now = _now_utc()
    if subscription.expires_at <= now:
        subscription.status = SubscriptionStatus.EXPIRED
        await session.flush()
        return False

    last_credit_day = subscription.last_daily_credit_at.date() if subscription.last_daily_credit_at else None
    current_day = now.date()
    if last_credit_day == current_day:
        return False

    await balance_service.credit_generations(
        session=session,
        user_id=user_id,
        amount=subscription.daily_generations,
        tx_type=BalanceTransactionType.SUBSCRIPTION_CREDIT,
        comment=f"Daily subscription credit ({subscription.daily_generations})",
        commit=False,
    )
    subscription.last_daily_credit_at = now
    await session.flush()
    return True


def to_snapshot(subscription: Subscription | None) -> SubscriptionSnapshot | None:
    if subscription is None:
        return None
    now = _now_utc()
    days_left = max(0, (subscription.expires_at.date() - now.date()).days)
    return SubscriptionSnapshot(
        status=subscription.status.value,
        daily_generations=subscription.daily_generations,
        expires_at=subscription.expires_at,
        days_left=days_left,
    )
