from __future__ import annotations

import logging
import tempfile
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from aiogram import Bot

from app.core.config import get_settings

logger = logging.getLogger(__name__)


async def download_file_by_file_id(file_id: str) -> str:
    settings = get_settings()
    if not settings.telegram_bot_token or settings.telegram_bot_token == "replace-me":
        raise RuntimeError("Telegram bot token is not configured")

    bot = Bot(token=settings.telegram_bot_token)
    try:
        telegram_file = await bot.get_file(file_id)
        if not telegram_file.file_path:
            raise RuntimeError(f"Telegram file path is missing for file_id={file_id}")

        temp_root = Path(tempfile.gettempdir()) / "business_bot2" / "telegram"
        temp_root.mkdir(parents=True, exist_ok=True)

        suffix = Path(telegram_file.file_path).suffix or ".bin"
        local_path = temp_root / f"{uuid4().hex}{suffix}"

        buffer = BytesIO()
        await bot.download_file(file_path=telegram_file.file_path, destination=buffer)
        local_path.write_bytes(buffer.getvalue())
        logger.debug("Telegram file saved to local temporary path: %s", local_path)
        return str(local_path)
    finally:
        await bot.session.close()
