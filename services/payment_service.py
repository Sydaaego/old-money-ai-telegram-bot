from __future__ import annotations

import base64
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.enums import BalanceTransactionType, PaymentProvider, PaymentStatus
from app.db.models.payment import Payment
from app.services import balance_service, referral_service
from app.services.monetization_catalog import (
    GenerationPackage,
    get_package,
    list_packages_payload,
    resolve_package_by_payment_shape,
)

YOOKASSA_API_URL = "https://api.yookassa.ru/v3/payments"
TEST_YOOKASSA_PAYMENT_PREFIX = "test_yookassa_"

logger = logging.getLogger(__name__)


class PaymentServiceError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class CreatedYooKassaPayment:
    payment_id: int
    external_payment_id: str | None
    confirmation_url: str | None
    status: str


@dataclass(frozen=True, slots=True)
class SyncedPaymentStatus:
    payment_id: int
    status: str
    credited: bool
    confirmation_url: str | None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _is_success_status(status: PaymentStatus) -> bool:
    return status == PaymentStatus.SUCCEEDED


def _as_payment_provider(provider: str) -> PaymentProvider:
    normalized = (provider or "").strip().lower()
    if normalized == PaymentProvider.TELEGRAM_STARS.value:
        return PaymentProvider.TELEGRAM_STARS
    if normalized == PaymentProvider.YOOKASSA.value:
        return PaymentProvider.YOOKASSA
    raise PaymentServiceError(f"Unsupported payment provider: {provider}")


def _yookassa_auth_token() -> str:
    settings = get_settings()
    shop_id = (settings.yookassa_shop_id or "").strip()
    secret_key = (settings.yookassa_secret_key or "").strip()
    if not shop_id or not secret_key:
        raise PaymentServiceError("YooKassa credentials are not configured")
    return base64.b64encode(f"{shop_id}:{secret_key}".encode("utf-8")).decode("ascii")


def _resolve_package_for_payment(payment: Payment) -> GenerationPackage:
    package = get_package(payment.package_slug)
    if package is not None:
        return package

    # Backward-compatible fallback for old rows that may have legacy slugs.
    package = resolve_package_by_payment_shape(
        amount_rub=Decimal(payment.amount_rub),
        generation_count=payment.generation_count,
    )
    if package is None:
        raise PaymentServiceError(f"Unknown package mapping for payment_id={payment.id}")
    return package


def _to_local_status(yookassa_status: str) -> PaymentStatus:
    normalized = (yookassa_status or "").strip().lower()
    if normalized == "succeeded":
        return PaymentStatus.SUCCEEDED
    if normalized == "canceled":
        return PaymentStatus.CANCELED
    if normalized in {"pending", "waiting_for_capture"}:
        return PaymentStatus.PENDING
    return PaymentStatus.FAILED


def _extract_confirmation_url(payload: dict[str, Any]) -> str | None:
    confirmation = payload.get("confirmation")
    if not isinstance(confirmation, dict):
        return None
    raw_url = str(confirmation.get("confirmation_url") or "").strip()
    return raw_url or None


def _build_test_external_payment_id(*, payment_id: int) -> str:
    return f"{TEST_YOOKASSA_PAYMENT_PREFIX}{payment_id}_{uuid.uuid4().hex[:12]}"


def _is_test_external_payment_id(value: str | None) -> bool:
    return bool(value and value.startswith(TEST_YOOKASSA_PAYMENT_PREFIX))


async def list_recent_payments(session: AsyncSession, *, user_id: int, limit: int = 10) -> list[Payment]:
    stmt = (
        select(Payment)
        .where(Payment.user_id == user_id)
        .order_by(Payment.created_at.desc(), Payment.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list(await session.scalars(stmt))


async def create_pending_payment(
    session: AsyncSession,
    *,
    user_id: int,
    package_slug: str,
    provider: str,
) -> Payment:
    package = get_package(package_slug)
    if package is None:
        raise PaymentServiceError(f"Unknown package: {package_slug}")

    provider_enum = _as_payment_provider(provider)
    payment = Payment(
        user_id=user_id,
        provider=provider_enum,
        package_slug=package.slug,
        status=PaymentStatus.PENDING,
        amount_rub=package.price_rub,
        generation_count=package.generation_count,
    )
    session.add(payment)
    await session.flush()
    logger.info(
        "Payment created: payment_id=%s user_id=%s provider=%s package=%s amount=%s generations=%s status=%s",
        payment.id,
        user_id,
        provider_enum.value,
        package.slug,
        f"{package.price_rub:.2f}",
        package.generation_count,
        payment.status.value,
    )
    return payment


async def mark_payment_status(
    session: AsyncSession,
    *,
    payment_id: int,
    status: PaymentStatus,
) -> Payment:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise PaymentServiceError(f"Payment not found: id={payment_id}")
    payment.status = status
    if status == PaymentStatus.SUCCEEDED:
        payment.paid_at = _now_utc()
    await session.flush()
    return payment


async def mark_payment_succeeded(
    session: AsyncSession,
    *,
    payment_id: int | None = None,
    external_payment_id: str | None = None,
    provider: PaymentProvider | None = None,
) -> tuple[Payment, bool]:
    if payment_id is None and not external_payment_id:
        raise PaymentServiceError("payment_id or external_payment_id is required")

    stmt = select(Payment)
    if payment_id is not None:
        stmt = stmt.where(Payment.id == payment_id)
    else:
        stmt = stmt.where(Payment.external_payment_id == external_payment_id)
    if provider is not None:
        stmt = stmt.where(Payment.provider == provider)
    stmt = stmt.with_for_update().limit(1)

    payment = await session.scalar(stmt)
    if payment is None:
        raise PaymentServiceError("Payment not found")

    if _is_success_status(payment.status):
        logger.info(
            "Duplicate success confirmation ignored: payment_id=%s external_payment_id=%s",
            payment.id,
            payment.external_payment_id,
        )
        return payment, False

    package = _resolve_package_for_payment(payment)

    payment.status = PaymentStatus.SUCCEEDED
    payment.paid_at = _now_utc()
    await session.flush()

    await balance_service.credit_generations(
        session=session,
        user_id=payment.user_id,
        amount=payment.generation_count,
        tx_type=BalanceTransactionType.PURCHASE,
        comment=f"Payment credit: {package.title}",
        related_payment_id=payment.id,
        commit=False,
    )
    logger.info(
        "Balance credited: payment_id=%s user_id=%s generations=%s",
        payment.id,
        payment.user_id,
        payment.generation_count,
    )

    await referral_service.apply_inviter_bonus_on_first_payment(
        session=session,
        paid_user_id=payment.user_id,
    )
    await session.flush()
    return payment, True


async def mark_payment_failed_or_canceled(
    session: AsyncSession,
    *,
    payment_id: int | None = None,
    external_payment_id: str | None = None,
    provider: PaymentProvider | None = None,
    canceled: bool,
) -> Payment:
    if payment_id is None and not external_payment_id:
        raise PaymentServiceError("payment_id or external_payment_id is required")

    stmt = select(Payment)
    if payment_id is not None:
        stmt = stmt.where(Payment.id == payment_id)
    else:
        stmt = stmt.where(Payment.external_payment_id == external_payment_id)
    if provider is not None:
        stmt = stmt.where(Payment.provider == provider)
    stmt = stmt.with_for_update().limit(1)

    payment = await session.scalar(stmt)
    if payment is None:
        raise PaymentServiceError("Payment not found")

    if _is_success_status(payment.status):
        logger.info(
            "Failure/cancel signal ignored for succeeded payment: payment_id=%s status=%s",
            payment.id,
            payment.status.value,
        )
        return payment

    payment.status = PaymentStatus.CANCELED if canceled else PaymentStatus.FAILED
    await session.flush()
    logger.info(
        "Payment terminal failure status set: payment_id=%s status=%s",
        payment.id,
        payment.status.value,
    )
    return payment


async def get_payment_for_user(
    session: AsyncSession,
    *,
    payment_id: int,
    user_id: int,
) -> Payment | None:
    stmt = (
        select(Payment)
        .where(Payment.id == payment_id, Payment.user_id == user_id)
        .limit(1)
    )
    return await session.scalar(stmt)


async def create_yookassa_payment(
    session: AsyncSession,
    *,
    payment: Payment,
    user_telegram_id: int,
) -> CreatedYooKassaPayment:
    settings = get_settings()
    if not settings.yookassa_enabled:
        simulated_external_payment_id = payment.external_payment_id or _build_test_external_payment_id(payment_id=payment.id)
        simulated_confirmation_url = (settings.yookassa_return_url or "").strip() or settings.public_base_url
        payment.external_payment_id = simulated_external_payment_id
        payment.confirmation_url = simulated_confirmation_url
        await session.flush()
        logger.info(
            "YooKassa test payment simulated: payment_id=%s external_payment_id=%s package=%s amount=%s user_telegram_id=%s",
            payment.id,
            simulated_external_payment_id,
            payment.package_slug,
            f"{Decimal(payment.amount_rub):.2f}",
            user_telegram_id,
        )
        return CreatedYooKassaPayment(
            payment_id=payment.id,
            external_payment_id=simulated_external_payment_id,
            confirmation_url=simulated_confirmation_url,
            status=PaymentStatus.SUCCEEDED.value,
        )

    auth_token = _yookassa_auth_token()
    return_url = (settings.yookassa_return_url or "").strip() or settings.public_base_url
    idempotence_key = str(uuid.uuid4())
    package = _resolve_package_for_payment(payment)

    body = {
        "amount": {"value": f"{Decimal(payment.amount_rub):.2f}", "currency": "RUB"},
        "capture": True,
        "confirmation": {
            "type": "redirect",
            "return_url": return_url,
        },
        "description": f"{package.title} - {payment.generation_count} генераций",
        "metadata": {
            "payment_id": str(payment.id),
            "user_telegram_id": str(user_telegram_id),
            "package_slug": payment.package_slug,
        },
    }

    headers = {
        "Authorization": f"Basic {auth_token}",
        "Content-Type": "application/json",
        "Idempotence-Key": idempotence_key,
    }

    logger.info(
        "YooKassa create request: payment_id=%s package=%s amount=%s user_telegram_id=%s",
        payment.id,
        payment.package_slug,
        f"{Decimal(payment.amount_rub):.2f}",
        user_telegram_id,
    )

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(YOOKASSA_API_URL, headers=headers, json=body)

    if response.status_code >= 400:
        logger.warning(
            "YooKassa create failed: payment_id=%s status_code=%s response=%s",
            payment.id,
            response.status_code,
            response.text[:500],
        )
        raise PaymentServiceError("YooKassa payment create failed")

    payload = response.json()
    external_payment_id = str(payload.get("id") or "").strip() or None
    confirmation_url = _extract_confirmation_url(payload)
    external_status = str(payload.get("status") or "pending").strip().lower()
    local_status = _to_local_status(external_status)

    if external_payment_id:
        payment.external_payment_id = external_payment_id
    payment.confirmation_url = confirmation_url
    if local_status != PaymentStatus.SUCCEEDED:
        payment.status = local_status

    await session.flush()

    logger.info(
        "YooKassa create response: payment_id=%s external_payment_id=%s external_status=%s local_status=%s confirmation_url_present=%s",
        payment.id,
        payment.external_payment_id,
        external_status,
        local_status.value,
        bool(confirmation_url),
    )

    return CreatedYooKassaPayment(
        payment_id=payment.id,
        external_payment_id=external_payment_id,
        confirmation_url=confirmation_url,
        status=local_status.value,
    )


async def sync_yookassa_payment_status(
    session: AsyncSession,
    *,
    payment: Payment,
) -> SyncedPaymentStatus:
    if payment.provider != PaymentProvider.YOOKASSA:
        raise PaymentServiceError("Payment provider mismatch")
    if not payment.external_payment_id:
        raise PaymentServiceError("Payment is missing external payment id")

    settings = get_settings()
    if not settings.yookassa_enabled:
        if _is_test_external_payment_id(payment.external_payment_id):
            _payment, credited = await mark_payment_succeeded(
                session=session,
                payment_id=payment.id,
                provider=PaymentProvider.YOOKASSA,
            )
            logger.info(
                "YooKassa test payment status synced: payment_id=%s status=%s credited=%s",
                payment.id,
                payment.status.value,
                credited,
            )
            return SyncedPaymentStatus(
                payment_id=payment.id,
                status=payment.status.value,
                credited=credited,
                confirmation_url=payment.confirmation_url,
            )
        raise PaymentServiceError("YooKassa is disabled")

    auth_token = _yookassa_auth_token()
    headers = {
        "Authorization": f"Basic {auth_token}",
    }

    url = f"{YOOKASSA_API_URL}/{payment.external_payment_id}"
    logger.info(
        "YooKassa status sync requested: payment_id=%s external_payment_id=%s",
        payment.id,
        payment.external_payment_id,
    )

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(url, headers=headers)

    if response.status_code >= 400:
        logger.warning(
            "YooKassa status sync failed: payment_id=%s status_code=%s response=%s",
            payment.id,
            response.status_code,
            response.text[:500],
        )
        raise PaymentServiceError("YooKassa payment status check failed")

    payload = response.json()
    external_status = str(payload.get("status") or "pending").strip().lower()
    next_status = _to_local_status(external_status)
    confirmation_url = _extract_confirmation_url(payload)
    if confirmation_url:
        payment.confirmation_url = confirmation_url

    credited = False
    if next_status == PaymentStatus.SUCCEEDED:
        _payment, credited = await mark_payment_succeeded(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
        )
    elif next_status == PaymentStatus.CANCELED:
        await mark_payment_failed_or_canceled(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
            canceled=True,
        )
    elif next_status == PaymentStatus.FAILED:
        await mark_payment_failed_or_canceled(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
            canceled=False,
        )
    else:
        payment.status = PaymentStatus.PENDING
        await session.flush()

    logger.info(
        "YooKassa status sync result: payment_id=%s external_status=%s local_status=%s credited=%s",
        payment.id,
        external_status,
        payment.status.value,
        credited,
    )

    return SyncedPaymentStatus(
        payment_id=payment.id,
        status=payment.status.value,
        credited=credited,
        confirmation_url=payment.confirmation_url,
    )


async def process_yookassa_webhook(
    session: AsyncSession,
    *,
    payload: dict[str, Any],
) -> dict[str, object]:
    event = str(payload.get("event") or "").strip().lower()
    object_data = payload.get("object") or {}
    if not isinstance(object_data, dict):
        raise PaymentServiceError("Invalid YooKassa webhook payload")

    external_payment_id = str(object_data.get("id") or "").strip()
    if not external_payment_id:
        raise PaymentServiceError("YooKassa webhook missing payment id")

    status_raw = str(object_data.get("status") or "").strip().lower()
    local_status = _to_local_status(status_raw)
    if local_status == PaymentStatus.PENDING and event == "payment.succeeded":
        local_status = PaymentStatus.SUCCEEDED
    if local_status == PaymentStatus.PENDING and event == "payment.canceled":
        local_status = PaymentStatus.CANCELED
    confirmation_url = _extract_confirmation_url(object_data)

    result: dict[str, object] = {
        "external_payment_id": external_payment_id,
        "event": event,
        "status": local_status.value,
        "credited": False,
    }

    stmt = (
        select(Payment)
        .where(
            Payment.external_payment_id == external_payment_id,
            Payment.provider == PaymentProvider.YOOKASSA,
        )
        .with_for_update()
        .limit(1)
    )
    payment = await session.scalar(stmt)
    if payment is None:
        raise PaymentServiceError("Payment not found")

    if confirmation_url:
        payment.confirmation_url = confirmation_url

    logger.info(
        "YooKassa webhook received: event=%s payment_id=%s external_payment_id=%s provider_status=%s",
        event,
        payment.id,
        external_payment_id,
        status_raw,
    )

    if local_status == PaymentStatus.SUCCEEDED:
        payment, credited = await mark_payment_succeeded(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
        )
        result["payment_id"] = payment.id
        result["status"] = payment.status.value
        result["credited"] = credited
        logger.info(
            "YooKassa webhook success handled: payment_id=%s credited=%s",
            payment.id,
            credited,
        )
        return result

    if local_status == PaymentStatus.CANCELED:
        payment = await mark_payment_failed_or_canceled(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
            canceled=True,
        )
        result["payment_id"] = payment.id
        result["status"] = payment.status.value
        return result

    if local_status == PaymentStatus.FAILED:
        payment = await mark_payment_failed_or_canceled(
            session=session,
            payment_id=payment.id,
            provider=PaymentProvider.YOOKASSA,
            canceled=False,
        )
        result["payment_id"] = payment.id
        result["status"] = payment.status.value
        return result

    if payment.status == PaymentStatus.PENDING:
        await session.flush()
    else:
        logger.info(
            "Pending webhook state ignored for terminal payment: payment_id=%s current_status=%s",
            payment.id,
            payment.status.value,
        )
    result["payment_id"] = payment.id
    result["status"] = payment.status.value
    return result


def make_telegram_invoice_payload(*, payment_id: int, package_slug: str) -> str:
    return f"payment:{payment_id}:{package_slug}"


def parse_telegram_invoice_payload(payload: str | None) -> tuple[int, str] | None:
    raw = (payload or "").strip()
    parts = raw.split(":")
    if len(parts) != 3 or parts[0] != "payment":
        return None
    try:
        payment_id = int(parts[1])
    except ValueError:
        return None
    package_slug = parts[2].strip().lower()
    if not package_slug:
        return None
    return payment_id, package_slug
