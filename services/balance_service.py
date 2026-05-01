from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import BalanceTransactionType
from app.db.models.balance_transaction import BalanceTransaction
from app.db.models.user_balance import UserBalance
from app.services.exceptions import InsufficientBalanceError
from app.services.user_service import get_or_create_balance as get_or_create_user_balance


async def get_balance(session: AsyncSession, user_id: int) -> int:
    balance = await get_or_create_balance(session, user_id)
    return balance.generation_balance


async def has_enough_generations(session: AsyncSession, user_id: int, amount: int = 1) -> bool:
    if amount <= 0:
        return True
    balance = await get_or_create_balance(session, user_id)
    return balance.generation_balance >= amount


async def get_or_create_balance(session: AsyncSession, user_id: int) -> UserBalance:
    return await get_or_create_user_balance(session, user_id)


async def has_transaction_type(
    session: AsyncSession,
    user_id: int,
    tx_type: BalanceTransactionType,
) -> bool:
    stmt = (
        select(BalanceTransaction.id)
        .where(
            BalanceTransaction.user_id == user_id,
            BalanceTransaction.type == tx_type,
        )
        .limit(1)
    )
    return await session.scalar(stmt) is not None


async def _get_balance_for_update(session: AsyncSession, user_id: int) -> UserBalance:
    await get_or_create_balance(session, user_id)
    stmt = (
        select(UserBalance)
        .where(UserBalance.user_id == user_id)
        .with_for_update()
    )
    balance = await session.scalar(stmt)
    if balance is None:
        raise RuntimeError(f"UserBalance for user_id={user_id} was not found")
    return balance


async def credit_generations(
    session: AsyncSession,
    user_id: int,
    amount: int,
    tx_type: BalanceTransactionType,
    comment: str | None = None,
    related_payment_id: int | None = None,
    *,
    commit: bool = True,
) -> UserBalance:
    if amount <= 0:
        raise ValueError("Credit amount must be greater than 0")

    balance = await _get_balance_for_update(session, user_id)
    balance.generation_balance += amount

    tx = BalanceTransaction(
        user_id=user_id,
        type=tx_type,
        amount=amount,
        comment=comment,
        related_payment_id=related_payment_id,
    )
    session.add(tx)
    await session.flush()

    if commit:
        await session.commit()
        await session.refresh(balance)
    return balance


async def debit_generations(
    session: AsyncSession,
    user_id: int,
    amount: int,
    comment: str | None = None,
    *,
    commit: bool = True,
) -> UserBalance:
    if amount <= 0:
        raise ValueError("Debit amount must be greater than 0")

    balance = await _get_balance_for_update(session, user_id)
    if balance.generation_balance < amount:
        raise InsufficientBalanceError(
            f"Not enough generations for user_id={user_id}: "
            f"have={balance.generation_balance}, need={amount}"
        )

    balance.generation_balance -= amount

    tx = BalanceTransaction(
        user_id=user_id,
        type=BalanceTransactionType.SPEND,
        amount=-amount,
        comment=comment,
    )
    session.add(tx)
    await session.flush()

    if commit:
        await session.commit()
        await session.refresh(balance)
    return balance


async def refund_generations(
    session: AsyncSession,
    user_id: int,
    amount: int,
    comment: str | None = None,
    *,
    commit: bool = True,
) -> UserBalance:
    return await credit_generations(
        session=session,
        user_id=user_id,
        amount=amount,
        tx_type=BalanceTransactionType.REFUND,
        comment=comment,
        commit=commit,
    )


async def grant_initial_free_generations_if_needed(
    session: AsyncSession,
    user_id: int,
    *,
    amount: int = 4,
    comment: str | None = "Initial free generations",
    commit: bool = True,
) -> tuple[UserBalance, bool]:
    if amount <= 0:
        raise ValueError("Initial free generation amount must be greater than 0")

    balance = await _get_balance_for_update(session, user_id)
    already_granted = await has_transaction_type(
        session=session,
        user_id=user_id,
        tx_type=BalanceTransactionType.FREE_GRANT,
    )
    if already_granted:
        if commit:
            await session.commit()
            await session.refresh(balance)
        return balance, False

    tx = BalanceTransaction(
        user_id=user_id,
        type=BalanceTransactionType.FREE_GRANT,
        amount=amount,
        comment=comment,
    )
    balance.generation_balance += amount
    session.add(tx)
    await session.flush()

    if commit:
        await session.commit()
        await session.refresh(balance)
    return balance, True


async def adjust_generations_admin(
    session: AsyncSession,
    *,
    user_id: int,
    delta: int,
    comment: str | None = None,
    commit: bool = True,
) -> UserBalance:
    if delta == 0:
        balance = await _get_balance_for_update(session, user_id)
        if commit:
            await session.commit()
            await session.refresh(balance)
        return balance

    balance = await _get_balance_for_update(session, user_id)
    next_value = balance.generation_balance + delta
    if next_value < 0:
        raise InsufficientBalanceError(
            f"Cannot adjust below zero for user_id={user_id}: current={balance.generation_balance}, delta={delta}"
        )
    balance.generation_balance = next_value

    tx = BalanceTransaction(
        user_id=user_id,
        type=BalanceTransactionType.ADMIN_ADJUSTMENT,
        amount=delta,
        comment=comment,
    )
    session.add(tx)
    await session.flush()

    if commit:
        await session.commit()
        await session.refresh(balance)
    return balance


async def list_recent_transactions(
    session: AsyncSession,
    *,
    user_id: int,
    limit: int = 10,
) -> list[BalanceTransaction]:
    stmt = (
        select(BalanceTransaction)
        .where(BalanceTransaction.user_id == user_id)
        .order_by(BalanceTransaction.created_at.desc(), BalanceTransaction.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list(await session.scalars(stmt))
