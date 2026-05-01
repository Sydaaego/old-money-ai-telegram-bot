from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from aiogram import Bot
from aiogram.types import ReplyKeyboardMarkup
from aiogram.types import FSInputFile

from app.bot.keyboards import get_generation_followup_keyboard
from app.core.config import get_settings

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


def _is_bot_configured() -> bool:
    settings = get_settings()
    token = (settings.telegram_bot_token or "").strip()
    return bool(token and token != "replace-me")


async def _with_bot(fn: Callable[[Bot], Awaitable[_T]]) -> _T | None:
    """Run a callback with a temporary Bot instance; return None on failure."""
    if not _is_bot_configured():
        logger.warning("Telegram notification skipped: bot token is not configured")
        return None

    bot = Bot(token=get_settings().telegram_bot_token)
    try:
        return await fn(bot)
    except Exception:
        logger.exception("Telegram notification failed unexpectedly")
        return None
    finally:
        await bot.session.close()


async def _send_text(
    bot: Bot,
    telegram_id: int,
    text: str,
    *,
    reply_markup: ReplyKeyboardMarkup | None = None,
) -> bool:
    try:
        await bot.send_message(
            chat_id=telegram_id,
            text=text,
            reply_markup=reply_markup,
        )
        return True
    except Exception:
        logger.exception(
            "Telegram text notification send failed: telegram_id=%s text_len=%s",
            telegram_id,
            len(text),
        )
        return False


async def _send_photo_if_local_file(bot: Bot, telegram_id: int, output_url: str) -> bool:
    local_path = Path(output_url)
    if not local_path.exists() or not local_path.is_file():
        return False

    try:
        await bot.send_photo(
            chat_id=telegram_id,
            photo=FSInputFile(path=str(local_path)),
            caption="Готово. Портрет уже в галерее ✨",
            reply_markup=get_generation_followup_keyboard(),
        )
        return True
    except Exception:
        logger.exception(
            "Telegram photo notification send failed: telegram_id=%s path=%s",
            telegram_id,
            output_url,
        )
        return False


async def send_generation_result(telegram_id: int, output_url: str) -> bool:
    async def _do(bot: Bot) -> bool:
        sent_photo = await _send_photo_if_local_file(bot, telegram_id, output_url)
        if sent_photo:
            return True
        fallback_text = (
            "Готово. Генерация завершена ✨\n"
            f"Результат: {output_url}"
        )
        return await _send_text(
            bot, telegram_id, fallback_text,
            reply_markup=get_generation_followup_keyboard(),
        )

    result = await _with_bot(_do)
    return result or False


async def send_generation_failed(telegram_id: int, error_message: str) -> bool:
    async def _do(bot: Bot) -> bool:
        return await _send_text(
            bot, telegram_id, error_message,
            reply_markup=get_generation_followup_keyboard(),
        )

    result = await _with_bot(_do)
    return result or False


async def send_generation_balance_update(telegram_id: int, *, balance: int) -> bool:
    async def _do(bot: Bot) -> bool:
        return await _send_text(bot, telegram_id, f"Баланс: {balance} генераций.")

    result = await _with_bot(_do)
    return result or False


async def send_template_feedback_prompt(telegram_id: int) -> bool:
    async def _do(bot: Bot) -> bool:
        return await _send_text(bot, telegram_id, "Какого шаблона тебе не хватает? Напиши идею одним сообщением.")

    result = await _with_bot(_do)
    return result or False


async def send_payment_success(telegram_id: int, *, generation_count: int, balance: int) -> bool:
    async def _do(bot: Bot) -> bool:
        return await _send_text(
            bot, telegram_id,
            f"✅ Баланс пополнен на {generation_count} генераций.\nТекущий баланс: {balance} генераций.",
        )

    result = await _with_bot(_do)
    return result or False


async def send_payment_failed(telegram_id: int) -> bool:
    async def _do(bot: Bot) -> bool:
        return await _send_text(bot, telegram_id, "Оплата не завершена. Баланс не изменился.")

    result = await _with_bot(_do)
    return result or False
