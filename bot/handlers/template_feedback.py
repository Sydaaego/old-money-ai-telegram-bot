from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message

from app.db.session import AsyncSessionLocal
from app.services import template_feedback_service, user_service

router = Router(name="template_feedback_handler")


@router.message(F.text)
async def capture_template_feedback(message: Message) -> None:
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return

    telegram_user = message.from_user
    if telegram_user is None:
        return

    expected = await template_feedback_service.is_feedback_expected(telegram_id=telegram_user.id)
    if not expected:
        return

    if len(text) < 4:
        await message.answer("Напиши чуть подробнее, чтобы мы могли добавить шаблон.")
        return

    async with AsyncSessionLocal() as session:
        async with session.begin():
            user, _ = await user_service.get_or_create_user(
                session=session,
                telegram_id=telegram_user.id,
                username=telegram_user.username,
                first_name=telegram_user.first_name,
                commit=False,
            )
            await template_feedback_service.store_template_feedback(
                session=session,
                user_id=user.id,
                text=text,
            )
    await template_feedback_service.clear_feedback_expected(telegram_id=telegram_user.id)
    await message.answer("Спасибо. Добавили идею в product backlog.")

