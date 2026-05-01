from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import User
from app.services import balance_service, payment_service, referral_service, subscription_service


@dataclass(frozen=True, slots=True)
class TransactionItem:
    amount: int
    type: str
    comment: str | None
    created_at_iso: str


@dataclass(frozen=True, slots=True)
class UserProfileSnapshot:
    telegram_id: int
    username: str | None
    first_name: str | None
    generation_balance: int
    active_subscription: dict[str, object] | None
    referral: dict[str, object]
    recent_transactions: list[dict[str, object]]
    recent_payments: list[dict[str, object]]
    invite_rewards_info: str


async def build_user_profile_snapshot(
    session: AsyncSession,
    *,
    user: User,
    tx_limit: int = 8,
    payment_limit: int = 8,
) -> UserProfileSnapshot:
    await subscription_service.apply_daily_credit_if_due(session=session, user_id=user.id)
    balance = await balance_service.get_balance(session=session, user_id=user.id)
    active_subscription = await subscription_service.get_active_subscription(session=session, user_id=user.id)
    subscription_snapshot = subscription_service.to_snapshot(active_subscription)
    referral_status = await referral_service.get_referral_status(session=session, user_id=user.id)
    transactions = await balance_service.list_recent_transactions(
        session=session,
        user_id=user.id,
        limit=tx_limit,
    )
    payments = await payment_service.list_recent_payments(
        session=session,
        user_id=user.id,
        limit=payment_limit,
    )

    return UserProfileSnapshot(
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        generation_balance=balance,
        active_subscription=(
            {
                "status": subscription_snapshot.status,
                "daily_generations": subscription_snapshot.daily_generations,
                "expires_at": subscription_snapshot.expires_at.isoformat(),
                "days_left": subscription_snapshot.days_left,
            }
            if subscription_snapshot
            else None
        ),
        referral={
            "referral_link": referral_status.referral_link,
            "invited_users_total": referral_status.invited_users_total,
            "converted_users_total": referral_status.converted_users_total,
            "invite_bonus_given": referral_status.invite_bonus_given,
            "payer_bonus_given": referral_status.payer_bonus_given,
        },
        recent_transactions=[
            {
                "amount": item.amount,
                "type": item.type.value,
                "comment": item.comment,
                "created_at": item.created_at.isoformat(),
            }
            for item in transactions
        ],
        recent_payments=[
            {
                "id": payment.id,
                "provider": payment.provider.value,
                "status": payment.status.value,
                "package_slug": payment.package_slug,
                "amount_rub": f"{payment.amount_rub:.2f}",
                "generation_count": payment.generation_count,
                "confirmation_url": payment.confirmation_url,
                "external_payment_id": payment.external_payment_id,
                "created_at": payment.created_at.isoformat(),
                "updated_at": payment.updated_at.isoformat(),
                "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
            }
            for payment in payments
        ],
        invite_rewards_info="Приглашай друзей и получай бонусные генерации.",
    )

