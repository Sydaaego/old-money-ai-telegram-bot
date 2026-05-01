from __future__ import annotations

import logging
from sqlalchemy import desc, select

from aiogram import Router
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from app.bot.handlers.style_prompt import begin_refine_flow
from app.bot.keyboards import get_main_menu_keyboard
from app.db.enums import GenerationStatus
from app.db.models.generation import Generation
from app.db.session import AsyncSessionLocal
from app.services import balance_service, referral_service, user_service

router = Router(name="start_handler")
logger = logging.getLogger(__name__)

REFINE_START_PREFIX = "refine_"


@router.message(StateFilter("*"), CommandStart())
async def start_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    telegram_user = message.from_user
    logger.info(
        "Start handler received: telegram_id=%s has_from_user=%s text=%s",
        telegram_user.id if telegram_user else None,
        telegram_user is not None,
        (message.text or "").strip(),
    )

    if telegram_user is None:
        await message.answer("Не удалось определить пользователя.")
        logger.warning("Start handler aborted: telegram user is missing")
        return

    start_parts = (message.text or "").split(maxsplit=1)
    start_payload = start_parts[1].strip() if len(start_parts) > 1 else ""
    referral_code = start_payload
    requested_refine_generation_id: int | None = None
    if start_payload.lower().startswith(REFINE_START_PREFIX):
        raw_id = start_payload[len(REFINE_START_PREFIX) :].strip()
        if raw_id.isdigit():
            requested_refine_generation_id = int(raw_id)
            referral_code = ""

    try:
        async with AsyncSessionLocal() as session:
            async with session.begin():
                user, is_new = await user_service.get_or_create_user(
                    session=session,
                    telegram_id=telegram_user.id,
                    username=telegram_user.username,
                    first_name=telegram_user.first_name,
                    commit=False,
                )

                # /start can be triggered multiple times or concurrently.
                # Initial free grant must stay idempotent regardless of user-creation races.
                await balance_service.grant_initial_free_generations_if_needed(
                    session=session,
                    user_id=user.id,
                    amount=4,
                    comment="Welcome bonus",
                    commit=False,
                )
                if is_new and referral_code:
                    referral_bound = await referral_service.bind_referral_code(
                        session=session,
                        invited_user_id=user.id,
                        referral_code=referral_code,
                    )
                    logger.info(
                        "Start referral attribution processed: telegram_id=%s user_id=%s referral_code=%s bound=%s",
                        telegram_user.id,
                        user.id,
                        referral_code,
                        referral_bound,
                    )
                balance = await balance_service.get_balance(session=session, user_id=user.id)

            selected_refine_generation: Generation | None = None
            if requested_refine_generation_id is not None:
                selected_refine_generation = await session.scalar(
                    select(Generation)
                    .where(
                        Generation.id == requested_refine_generation_id,
                        Generation.user_id == user.id,
                        Generation.status == GenerationStatus.COMPLETED,
                    )
                    .order_by(desc(Generation.id))
                    .limit(1)
                )
    except Exception:
        logger.exception(
            "Start handler failed: telegram_id=%s referral_code_present=%s",
            telegram_user.id,
            bool(referral_code),
        )
        await message.answer("Не удалось выполнить /start. Попробуй ещё раз через несколько секунд.")
        return

    if requested_refine_generation_id is not None:
        logger.info(
            "Start refine payload received: telegram_id=%s user_id=%s requested_generation_id=%s found=%s",
            telegram_user.id,
            user.id,
            requested_refine_generation_id,
            selected_refine_generation is not None,
        )
        if selected_refine_generation is not None:
            await begin_refine_flow(
                message=message,
                state=state,
                source_generation=selected_refine_generation,
                prompt_text="Напиши, что изменить в выбранном изображении.",
            )
            return
        await message.answer(
            "Не удалось найти выбранное изображение для правки. Открой генерацию в истории и попробуй ещё раз.",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    if is_new:
        text = (
            "Добро пожаловать в Atelier Portrait.\n"
            "Здесь ты создаёшь и дорабатываешь AI-изображения премиального уровня.\n\n"
            "🎨 Шаблоны: открой WebApp, выбери стиль и получи готовый результат.\n"
            "💬 Свой стиль: опиши идею текстом, и я соберу изображение с нуля.\n"
            "🖼 Редактировать фото: отправь фото и точную правку, я изменю нужные детали.\n"
            "👤 Профиль: баланс, покупки пакетов, реферальная ссылка и статистика.\n\n"
            "Примеры промтов доступны прямо внутри сценариев создания и редактирования.\n"
            f"Баланс: {balance} генераций."
        )
    else:
        text = (
            "С возвращением в Atelier Portrait.\n"
            "Шаблоны доступны в WebApp, «Свой стиль» создаёт изображение по твоему тексту, "
            "а «Редактировать фото» вносит точные изменения в присланный кадр.\n"
            "Примеры промтов открываются внутри рабочих сценариев.\n"
            f"Баланс: {balance} генераций."
        )

    await message.answer(text, reply_markup=get_main_menu_keyboard())
    logger.info(
        "Start handler completed: telegram_id=%s user_id=%s is_new=%s balance=%s",
        telegram_user.id,
        user.id,
        is_new,
        balance,
    )
