from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.generation import Generation
from app.db.models.payment import Payment
from app.db.models.user import User
from app.services import balance_service


async def list_users(
    session: AsyncSession,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[User]:
    safe_limit = max(1, min(limit, 200))
    safe_offset = max(0, offset)
    stmt = (
        select(User)
        .order_by(User.created_at.desc(), User.id.desc())
        .offset(safe_offset)
        .limit(safe_limit)
    )
    return list(await session.scalars(stmt))


async def get_user_by_telegram_id(session: AsyncSession, *, telegram_id: int) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id).limit(1)
    return await session.scalar(stmt)


async def set_user_blocked(
    session: AsyncSession,
    *,
    telegram_id: int,
    blocked: bool,
) -> User | None:
    user = await get_user_by_telegram_id(session=session, telegram_id=telegram_id)
    if user is None:
        return None
    user.is_blocked = blocked
    await session.flush()
    return user


async def adjust_user_balance(
    session: AsyncSession,
    *,
    telegram_id: int,
    delta: int,
    actor_telegram_id: int,
    comment: str | None = None,
) -> int:
    user = await get_user_by_telegram_id(session=session, telegram_id=telegram_id)
    if user is None:
        raise ValueError("User not found")
    normalized_comment = comment or f"Admin adjustment by {actor_telegram_id}"
    balance = await balance_service.adjust_generations_admin(
        session=session,
        user_id=user.id,
        delta=delta,
        comment=normalized_comment,
        commit=False,
    )
    return balance.generation_balance


async def get_user_generations(
    session: AsyncSession,
    *,
    telegram_id: int,
    limit: int = 30,
) -> list[Generation]:
    user = await get_user_by_telegram_id(session=session, telegram_id=telegram_id)
    if user is None:
        return []
    stmt = (
        select(Generation)
        .where(Generation.user_id == user.id)
        .order_by(Generation.created_at.desc(), Generation.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list(await session.scalars(stmt))


async def get_user_payments(
    session: AsyncSession,
    *,
    telegram_id: int,
    limit: int = 30,
) -> list[Payment]:
    user = await get_user_by_telegram_id(session=session, telegram_id=telegram_id)
    if user is None:
        return []
    stmt = (
        select(Payment)
        .where(Payment.user_id == user.id)
        .order_by(Payment.created_at.desc(), Payment.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list(await session.scalars(stmt))
