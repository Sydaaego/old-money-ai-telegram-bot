from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.bot.handlers import get_router
from app.bot.middlewares.db_session import DbSessionMiddleware
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.runtime_checks import log_runtime_startup_summary, wait_for_runtime_dependencies


def _is_token_configured(token: str) -> bool:
    return bool(token and token != "replace-me")


async def run_bot() -> None:
    settings = get_settings()
    configure_logging()
    logger = logging.getLogger(__name__)

    if not _is_token_configured(settings.telegram_bot_token):
        logger.warning("TELEGRAM_BOT_TOKEN is not configured. Bot started in idle stub mode.")
        await asyncio.Event().wait()
        return

    redis_ready = await wait_for_runtime_dependencies(service_name="bot")
    log_runtime_startup_summary(service_name="bot", redis_ready=redis_ready)

    dispatcher = Dispatcher()
    dispatcher.include_router(get_router())
    dispatcher.update.middleware(DbSessionMiddleware())

    backoff = 1
    max_backoff = 60

    while True:
        bot = Bot(
            token=settings.telegram_bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        logger.info("Bot polling started (backoff=%ss)", backoff)
        try:
            await dispatcher.start_polling(
                bot,
                handle_signals=False,
                allowed_updates=["message", "callback_query", "pre_checkout_query"],
            )
            logger.info("Bot polling stopped cleanly")
            break
        except asyncio.CancelledError:
            logger.info("Bot polling cancelled")
            break
        except Exception:
            logger.exception("Bot polling crashed, restarting in %ss", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, max_backoff)
        finally:
            try:
                await bot.session.close()
            except Exception:
                logger.exception("Failed to close bot session")


if __name__ == "__main__":
    asyncio.run(run_bot())
