from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app.bot.keyboards import BUY_GENERATIONS_BUTTON, get_main_menu_keyboard
from app.db.enums import PaymentProvider
from app.db.session import AsyncSessionLocal
from app.services import balance_service, payment_service, user_service
from app.services.payment_service import PaymentServiceError

router = Router(name="payment_handler")
logger = logging.getLogger(__name__)


def _packages_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for package in payment_service.list_packages_payload():
        slug = str(package["slug"])
        title = str(package["title"])
        generation_count = int(package["generation_count"])
        price_rub = str(package["price_rub"])
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"💳 {title} · {generation_count} генераций · {price_rub} ₽",
                    callback_data=f"buy:yookassa:{slug}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text.in_({BUY_GENERATIONS_BUTTON, "💎 Купить генерации"}))
async def open_buy_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Выбери пакет. Баланс обновится сразу после подтверждения оплаты.",
        reply_markup=_packages_keyboard(),
    )


@router.callback_query(F.data.startswith("buy:"))
async def buy_callback_handler(callback: CallbackQuery) -> None:
    data = (callback.data or "").strip()
    parts = data.split(":")
    if len(parts) != 3:
        await callback.answer("Неверный формат оплаты", show_alert=True)
        return

    provider_key = parts[1]
    package_slug = parts[2]

    telegram_user = callback.from_user
    if telegram_user is None:
        await callback.answer("Пользователь не определен", show_alert=True)
        return

    if callback.message is None:
        await callback.answer("Чат недоступен", show_alert=True)
        return

    if provider_key != "yookassa":
        await callback.answer("Этот способ оплаты сейчас недоступен", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        try:
            async with session.begin():
                user, _ = await user_service.get_or_create_user(
                    session=session,
                    telegram_id=telegram_user.id,
                    username=telegram_user.username,
                    first_name=telegram_user.first_name,
                    commit=False,
                )

                payment = await payment_service.create_pending_payment(
                    session=session,
                    user_id=user.id,
                    package_slug=package_slug,
                    provider=PaymentProvider.YOOKASSA.value,
                )

                created = await payment_service.create_yookassa_payment(
                    session=session,
                    payment=payment,
                    user_telegram_id=user.telegram_id,
                )

                if created.status == "succeeded":
                    _payment, credited = await payment_service.mark_payment_succeeded(
                        session=session,
                        payment_id=payment.id,
                        provider=PaymentProvider.YOOKASSA,
                    )
                    if credited:
                        balance = await balance_service.get_balance(session=session, user_id=user.id)
                        await callback.message.answer(
                            f"Оплата подтверждена. Баланс: {balance} генераций.",
                            reply_markup=get_main_menu_keyboard(),
                        )
                    else:
                        balance = await balance_service.get_balance(session=session, user_id=user.id)
                        await callback.message.answer(
                            f"Платеж уже обработан. Баланс: {balance} генераций.",
                            reply_markup=get_main_menu_keyboard(),
                        )
                    await callback.answer("Готово")
                    return

                if created.confirmation_url:
                    keyboard = InlineKeyboardMarkup(
                        inline_keyboard=[
                            [
                                InlineKeyboardButton(
                                    text="Перейти к оплате",
                                    url=created.confirmation_url,
                                )
                            ]
                        ]
                    )
                    await callback.message.answer(
                        "Оплата создана. После успешного платежа баланс обновится автоматически.",
                        reply_markup=keyboard,
                    )
                    await callback.answer("Открываю оплату")
                    return

                await callback.message.answer(
                    "Не удалось получить ссылку оплаты. Попробуй позже.",
                    reply_markup=get_main_menu_keyboard(),
                )
                await callback.answer("Ошибка", show_alert=True)
        except PaymentServiceError as exc:
            logger.warning("Payment callback failed: telegram_id=%s detail=%s", telegram_user.id, exc)
            await callback.answer("Не удалось создать платеж. Попробуй позже.", show_alert=True)

