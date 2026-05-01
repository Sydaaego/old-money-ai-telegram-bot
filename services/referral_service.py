from __future__ import annotations

from dataclasses import dataclass
import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.enums import BalanceTransactionType, PaymentStatus
from app.db.models.payment import Payment
from app.db.models.referral import Referral
from app.db.models.user import User
from app.services import balance_service

REFERRAL_PREFIX = "ref_"
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ReferralStatus:
    referral_link: str
    invited_users_total: int
    converted_users_total: int
    invite_bonus_given: bool
    payer_bonus_given: bool


def make_referral_code(*, inviter_user_id: int) -> str:
    return f"{REFERRAL_PREFIX}{inviter_user_id}"


def parse_referral_code(raw_code: str | None) -> int | None:
    text = (raw_code or "").strip().lower()
    if not text.startswith(REFERRAL_PREFIX):
        return None
    raw_id = text[len(REFERRAL_PREFIX) :]
    try:
        return int(raw_id)
    except ValueError:
        return None


def build_referral_link(*, inviter_user_id: int) -> str:
    settings = get_settings()
    bot_username = (settings.telegram_bot_username or "").strip().lstrip("@")
    code = make_referral_code(inviter_user_id=inviter_user_id)
    if bot_username:
        return f"https://t.me/{bot_username}?start={code}"
    return code


async def bind_referral_code(
    session: AsyncSession,
    *,
    invited_user_id: int,
    referral_code: str,
) -> bool:
    inviter_user_id = parse_referral_code(referral_code)
    if inviter_user_id is None:
        logger.info(
            "Referral attribution skipped: invited_user_id=%s reason=invalid_code referral_code=%s",
            invited_user_id,
            referral_code,
        )
        return False
    if inviter_user_id == invited_user_id:
        logger.info(
            "Referral attribution skipped: invited_user_id=%s reason=self_referral inviter_user_id=%s",
            invited_user_id,
            inviter_user_id,
        )
        return False

    inviter = await session.get(User, inviter_user_id)
    if inviter is None:
        logger.info(
            "Referral attribution skipped: invited_user_id=%s reason=inviter_not_found inviter_user_id=%s",
            invited_user_id,
            inviter_user_id,
        )
        return False

    existing_for_invited_stmt = (
        select(Referral)
        .where(Referral.invited_user_id == invited_user_id)
        .limit(1)
    )
    existing_for_invited = await session.scalar(existing_for_invited_stmt)
    if existing_for_invited is not None:
        logger.info(
            "Referral attribution skipped: invited_user_id=%s reason=already_bound existing_inviter_user_id=%s",
            invited_user_id,
            existing_for_invited.inviter_user_id,
        )
        return False

    try:
        referral = Referral(
            inviter_user_id=inviter_user_id,
            invited_user_id=invited_user_id,
            invite_bonus_given=False,
            payer_bonus_given=False,
        )
        session.add(referral)
        await session.flush()
    except IntegrityError:
        logger.info(
            "Referral attribution skipped: invited_user_id=%s reason=integrity_race inviter_user_id=%s",
            invited_user_id,
            inviter_user_id,
        )
        return False

    settings = get_settings()
    invited_bonus = max(0, int(settings.referral_invited_bonus))
    if invited_bonus > 0:
        await balance_service.credit_generations(
            session=session,
            user_id=invited_user_id,
            amount=invited_bonus,
            tx_type=BalanceTransactionType.REFERRAL_BONUS,
            comment=f"Referral welcome bonus ({invited_bonus})",
            commit=False,
        )
    referral.invite_bonus_given = True
    await session.flush()
    logger.info(
        "Referral attribution applied: invited_user_id=%s inviter_user_id=%s invited_bonus=%s",
        invited_user_id,
        inviter_user_id,
        invited_bonus,
    )
    return True


async def apply_inviter_bonus_on_first_payment(
    session: AsyncSession,
    *,
    paid_user_id: int,
) -> bool:
    stmt = select(Referral).where(Referral.invited_user_id == paid_user_id).limit(1)
    referral = await session.scalar(stmt)
    if referral is None:
        return False
    if referral.payer_bonus_given:
        return False

    first_paid_count_stmt = select(func.count(Payment.id)).where(
        Payment.user_id == paid_user_id,
        Payment.status == PaymentStatus.SUCCEEDED,
    )
    paid_count = int(await session.scalar(first_paid_count_stmt) or 0)
    if paid_count > 1:
        return False

    settings = get_settings()
    inviter_bonus = max(0, int(settings.referral_inviter_bonus))
    if inviter_bonus <= 0:
        referral.payer_bonus_given = True
        await session.flush()
        return False

    await balance_service.credit_generations(
        session=session,
        user_id=referral.inviter_user_id,
        amount=inviter_bonus,
        tx_type=BalanceTransactionType.REFERRAL_BONUS,
        comment=f"Referral payment bonus ({inviter_bonus})",
        commit=False,
    )
    referral.payer_bonus_given = True
    await session.flush()
    return True


async def get_referral_status(session: AsyncSession, *, user_id: int) -> ReferralStatus:
    referral_link = build_referral_link(inviter_user_id=user_id)

    invited_total_stmt = select(func.count(Referral.id)).where(Referral.inviter_user_id == user_id)
    invited_users_total = int(await session.scalar(invited_total_stmt) or 0)

    converted_total_stmt = select(func.count(Referral.id)).where(
        Referral.inviter_user_id == user_id,
        Referral.payer_bonus_given.is_(True),
    )
    converted_users_total = int(await session.scalar(converted_total_stmt) or 0)

    own_referral_stmt = select(Referral).where(Referral.invited_user_id == user_id).limit(1)
    own_referral = await session.scalar(own_referral_stmt)

    return ReferralStatus(
        referral_link=referral_link,
        invited_users_total=invited_users_total,
        converted_users_total=converted_users_total,
        invite_bonus_given=bool(own_referral.invite_bonus_given) if own_referral else False,
        payer_bonus_given=bool(own_referral.payer_bonus_given) if own_referral else False,
    )
