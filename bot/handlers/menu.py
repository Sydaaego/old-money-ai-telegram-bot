from __future__ import annotations

import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from sqlalchemy import desc, select

from app.bot.handlers.style_prompt import (
    FLOW_ORIGIN_PROMPT_ONLY,
    FLOW_ORIGIN_TEMPLATE,
    MODE_EDIT_IMAGE,
    MODE_PROMPT_ONLY,
    STATE_EDIT_PHOTO_KEY,
    STATE_MODE_KEY,
    begin_refine_flow,
    resolve_flow_origin_from_generation,
)
from app.bot.keyboards import (
    BACK_BUTTON,
    CANCEL_BUTTON,
    CHOOSE_TEMPLATE_BUTTON,
    COPY_REF_LINK_BUTTON,
    HOME_BUTTON,
    PROMPT_EXAMPLES_BUTTON,
    REFINE_BUTTON,
    RETRY_BUTTON,
    get_back_only_keyboard,
    get_back_with_examples_keyboard,
    get_main_menu_keyboard,
)
from app.bot.keyboards.main import PROFILE_BUTTON, TEMPLATES_BUTTON, build_webapp_url
from app.bot.states import StyleGenerationStates
from app.db.enums import GenerationMode, GenerationStatus
from app.db.models.generation import Generation
from app.db.session import AsyncSessionLocal
from app.services import payment_service, profile_service, user_service

router = Router(name="menu_handler")
logger = logging.getLogger(__name__)

TEMPLATES_BUTTONS = {TEMPLATES_BUTTON, CHOOSE_TEMPLATE_BUTTON, "🧩 Шаблоны", "🎨 Выбрать шаблон"}


def _with_purchase_query(raw_url: str) -> str:
    split = urlsplit(raw_url)
    query = dict(parse_qsl(split.query, keep_blank_values=True))
    query["purchase"] = "1"
    return urlunsplit((split.scheme, split.netloc, split.path, urlencode(query), split.fragment))


def _purchase_webapp_url() -> str | None:
    base_url = build_webapp_url()
    if not base_url:
        return None
    return _with_purchase_query(base_url)


def _fallback_buy_keyboard() -> InlineKeyboardMarkup:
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


def _is_webapp_template_generation(generation: Generation) -> bool:
    prompt_text = str(generation.prompt_text or "")
    return "[webapp_template_slug:" in prompt_text


def _resolve_retry_flow(generation: Generation) -> str:
    if generation.mode == GenerationMode.TEMPLATE or _is_webapp_template_generation(generation):
        return FLOW_ORIGIN_TEMPLATE
    if generation.mode == GenerationMode.EDIT:
        return resolve_flow_origin_from_generation(generation)
    return FLOW_ORIGIN_PROMPT_ONLY


async def _send_templates_entry_message(message: Message) -> None:
    webapp_templates_url = build_webapp_url()
    if not webapp_templates_url:
        await message.answer(
            "WebApp временно недоступен: не настроен публичный HTTPS URL. "
            "Обнови WEBAPP_PUBLIC_URL в окружении бота.",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Выбрать стиль ✨",
                    web_app=WebAppInfo(url=webapp_templates_url),
                )
            ]
        ]
    )
    await message.answer("Открой шаблоны и выбери стиль.", reply_markup=keyboard)


@router.message(F.text == PROFILE_BUTTON)
async def profile_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя. Отправь /start.")
        return

    async with AsyncSessionLocal() as session:
        user = await user_service.get_by_telegram_id(
            session=session,
            telegram_id=telegram_user.id,
        )
        if user is None:
            await message.answer("Профиль не найден. Отправь /start.")
            return

        snapshot = await profile_service.build_user_profile_snapshot(session=session, user=user)
        await session.commit()

    subscription_info = snapshot.active_subscription
    if subscription_info:
        subscription_line = (
            f"Подписка: активна ({subscription_info.get('daily_generations', 0)} / день, "
            f"{subscription_info.get('days_left', 0)} дн.)"
        )
    else:
        subscription_line = "Подписка: не активна"

    referral_link = str(snapshot.referral.get("referral_link") or "—")
    summary = (
        f"Баланс: {snapshot.generation_balance} генераций\n"
        f"{subscription_line}\n"
        f"Приглашено: {snapshot.referral.get('invited_users_total', 0)}\n"
        f"Конверсий: {snapshot.referral.get('converted_users_total', 0)}\n"
        f"Реферальная ссылка:\n{referral_link}"
    )

    webapp_profile_url = build_webapp_url()
    keyboard_rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="Купить генерации", callback_data="profile:buy")],
        [InlineKeyboardButton(text=COPY_REF_LINK_BUTTON, callback_data="profile:copy_ref")],
    ]
    if webapp_profile_url:
        keyboard_rows.append(
            [
                InlineKeyboardButton(
                    text="Открыть профиль в WebApp",
                    web_app=WebAppInfo(url=webapp_profile_url),
                )
            ]
        )
    keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_rows)

    await message.answer(
        "Профиль\n"
        f"{summary}\n"
        "Приглашай друзей и получай бонусные генерации.\n"
        "Покупки пакетов доступны в WebApp.",
        reply_markup=keyboard,
    )


@router.callback_query(F.data == "profile:buy")
async def profile_buy_callback(callback: CallbackQuery) -> None:
    purchase_url = _purchase_webapp_url()
    if callback.message is None:
        await callback.answer()
        return

    if purchase_url:
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Открыть оплату в WebApp", web_app=WebAppInfo(url=purchase_url))]
            ]
        )
        await callback.message.answer(
            "Покупка пакетов проходит в WebApp. Баланс обновится сразу после подтверждения оплаты.",
            reply_markup=keyboard,
        )
        await callback.answer()
        return

    await callback.message.answer(
        "WebApp временно недоступен. Выбери пакет прямо в чате:",
        reply_markup=_fallback_buy_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "profile:copy_ref")
async def profile_copy_ref_callback(callback: CallbackQuery) -> None:
    telegram_user = callback.from_user
    if callback.message is None or telegram_user is None:
        await callback.answer()
        return

    async with AsyncSessionLocal() as session:
        user = await user_service.get_by_telegram_id(
            session=session,
            telegram_id=telegram_user.id,
        )
        if user is None:
            await callback.message.answer("Профиль не найден. Отправь /start.")
            await callback.answer()
            return

        snapshot = await profile_service.build_user_profile_snapshot(session=session, user=user)
        await session.commit()

    referral_link = str(snapshot.referral.get("referral_link") or "").strip()
    if not referral_link:
        await callback.message.answer("Не удалось получить реферальную ссылку. Попробуй позже.")
        await callback.answer()
        return

    await callback.message.answer("Скопируй ссылку ниже:")
    await callback.message.answer(referral_link)
    await callback.answer("Ссылка отправлена")


@router.message(StateFilter("*"), F.text == HOME_BUTTON)
async def go_home_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(StateFilter("*"), F.text == CANCEL_BUTTON)
async def cancel_flow_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Действие отменено. Возвращаю в главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(StateFilter(None), F.text == BACK_BUTTON)
async def back_from_idle_handler(message: Message) -> None:
    await message.answer("Возвращаю в главное меню.", reply_markup=get_main_menu_keyboard())


@router.message(F.text == RETRY_BUTTON)
async def retry_last_flow_handler(message: Message, state: FSMContext) -> None:
    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя. Отправь /start.")
        return

    await state.clear()
    async with AsyncSessionLocal() as session:
        user = await user_service.get_by_telegram_id(session=session, telegram_id=telegram_user.id)
        if user is None:
            await message.answer("Профиль не найден. Отправь /start.", reply_markup=get_main_menu_keyboard())
            return

        latest_generation = await session.scalar(
            select(Generation)
            .where(Generation.user_id == user.id)
            .order_by(desc(Generation.created_at), desc(Generation.id))
            .limit(1)
        )

    if latest_generation is None:
        await message.answer(
            "Пока нет предыдущих генераций. Выбери режим:",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    retry_flow = _resolve_retry_flow(latest_generation)
    logger.info(
        "Retry requested: telegram_id=%s generation_id=%s latest_db_mode=%s resolved_flow=%s",
        telegram_user.id,
        latest_generation.id,
        latest_generation.mode.value,
        retry_flow,
    )

    if retry_flow == FLOW_ORIGIN_TEMPLATE:
        await _send_templates_entry_message(message)
        return

    if retry_flow == FLOW_ORIGIN_PROMPT_ONLY:
        await state.update_data(
            **{
                STATE_MODE_KEY: MODE_PROMPT_ONLY,
                STATE_EDIT_PHOTO_KEY: None,
            }
        )
        await state.set_state(StyleGenerationStates.waiting_for_prompt_only_text)
        await message.answer(
            "Опиши новый запрос для генерации.",
            reply_markup=get_back_with_examples_keyboard(
                examples_button_text=PROMPT_EXAMPLES_BUTTON,
            ),
        )
        return

    await state.update_data(
        **{
            STATE_MODE_KEY: MODE_EDIT_IMAGE,
            STATE_EDIT_PHOTO_KEY: None,
        }
    )
    await state.set_state(StyleGenerationStates.waiting_for_edit_photo)
    await message.answer(
        "Отправь новое фото для редактирования.",
        reply_markup=get_back_only_keyboard(),
    )


@router.message(F.text == REFINE_BUTTON)
async def refine_last_image_handler(message: Message, state: FSMContext) -> None:
    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя. Отправь /start.")
        return

    async with AsyncSessionLocal() as session:
        user = await user_service.get_by_telegram_id(session=session, telegram_id=telegram_user.id)
        if user is None:
            await message.answer("Профиль не найден. Отправь /start.", reply_markup=get_main_menu_keyboard())
            return
        latest_completed_generation = await session.scalar(
            select(Generation)
            .where(
                Generation.user_id == user.id,
                Generation.status == GenerationStatus.COMPLETED,
            )
            .order_by(desc(Generation.completed_at), desc(Generation.id))
            .limit(1)
        )

    logger.info(
        "Refine flow requested: telegram_id=%s has_last_image=%s source_generation_id=%s",
        telegram_user.id,
        latest_completed_generation is not None,
        latest_completed_generation.id if latest_completed_generation else None,
    )
    if latest_completed_generation is None:
        await state.clear()
        await message.answer(
            "Пока нет готового изображения для правок. Сначала сделай генерацию.",
            reply_markup=get_main_menu_keyboard(),
        )
        return

    await begin_refine_flow(
        message=message,
        state=state,
        source_generation=latest_completed_generation,
        prompt_text=(
            "Напиши, что изменить в последнем изображении. "
            "Я сохраню основную композицию и изменю только указанное."
        ),
    )


@router.message(F.text.in_(TEMPLATES_BUTTONS))
async def templates_stub_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    await _send_templates_entry_message(message)
