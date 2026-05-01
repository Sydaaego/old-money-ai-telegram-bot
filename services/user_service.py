from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import User
from app.db.models.user_balance import UserBalance
from app.services.exceptions import UserNotFoundError


async def get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id)
    return await session.scalar(stmt)


async def create_user(
    session: AsyncSession,
    telegram_id: int,
    username: str | None = None,
    first_name: str | None = None,
    *,
    commit: bool = True,
) -> User:
    user = User(
        telegram_id=telegram_id,
        username=username,
        first_name=first_name,
    )
    session.add(user)
    await session.flush()
    await get_or_create_balance(session, user.id)
    if commit:
        await session.commit()
        await session.refresh(user)
    return user


async def get_or_create_user(
    session: AsyncSession,
    telegram_id: int,
    username: str | None = None,
    first_name: str | None = None,
    *,
    commit: bool = True,
) -> tuple[User, bool]:
    user = await get_by_telegram_id(session, telegram_id)
    if user is not None:
        await get_or_create_balance(session, user.id)
        if commit:
            await session.commit()
            await session.refresh(user)
        return user, False

    try:
        async with session.begin_nested():
            user = await create_user(
                session=session,
                telegram_id=telegram_id,
                username=username,
                first_name=first_name,
                commit=False,
            )
        if commit:
            await session.commit()
            await session.refresh(user)
        return user, True
    except IntegrityError:
        # Concurrent first-start race: fetch the row created by another request.
        existing = await get_by_telegram_id(session, telegram_id)
        if existing is None:
            raise
        await get_or_create_balance(session, existing.id)
        if commit:
            await session.commit()
            await session.refresh(existing)
        return existing, False


async def get_or_create_balance(session: AsyncSession, user_id: int) -> UserBalance:
    user = await session.get(User, user_id)
    if user is None:
        raise UserNotFoundError(f"User with id={user_id} was not found")

    stmt = select(UserBalance).where(UserBalance.user_id == user_id)
    balance = await session.scalar(stmt)
    if balance is not None:
        return balance

    try:
        async with session.begin_nested():
            balance = UserBalance(user_id=user_id, generation_balance=0)
            session.add(balance)
            await session.flush()
    except IntegrityError:
        # Concurrent creation race: load the winner row below.
        pass

    existing = await session.scalar(stmt)
    if existing is None:
        raise RuntimeError(f"Failed to create UserBalance for user_id={user_id}")
    return existing
