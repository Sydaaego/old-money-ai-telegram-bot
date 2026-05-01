from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import Bot

from app.core.config import get_settings
from app.db.enums import BroadcastStatus
from app.db.models.broadcast import Broadcast
from app.db.session import AsyncSessionLocal
from app.services import broadcast_service
from app.workers.asyncio_runner import run_async
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="broadcast.send")
def send_broadcast(broadcast_id: int) -> None:
    run_async(_send_broadcast_async(broadcast_id))


async def _send_broadcast_async(broadcast_id: int) -> None:
    settings = get_settings()
    token = (settings.telegram_bot_token or "").strip()
    if not token or token == "replace-me":
        logger.warning("Broadcast skipped: bot token is not configured")
        return

    async with AsyncSessionLocal() as session:
        broadcast = await session.get(Broadcast, broadcast_id)
        if broadcast is None:
            logger.warning("Broadcast not found: id=%s", broadcast_id)
            return

        bot = Bot(token=token)
        sent_count = 0
        failed_count = 0
        try:
            recipients = await broadcast_service.get_broadcast_recipients(
                session=session,
                segment=broadcast.segment,
            )
            for user in recipients:
                try:
                    await bot.send_message(chat_id=user.telegram_id, text=broadcast.message_text)
                    sent_count += 1
                except Exception:
                    failed_count += 1
                    logger.exception(
                        "Broadcast send failed: broadcast_id=%s telegram_id=%s",
                        broadcast_id,
                        user.telegram_id,
                    )

            broadcast.sent_at = datetime.now(timezone.utc)
            if sent_count > 0 and failed_count == 0:
                broadcast.status = BroadcastStatus.SENT
            elif sent_count > 0:
                broadcast.status = BroadcastStatus.SENT
            else:
                broadcast.status = BroadcastStatus.FAILED
            await session.commit()
            logger.info(
                "Broadcast finished: broadcast_id=%s sent=%s failed=%s status=%s",
                broadcast_id,
                sent_count,
                failed_count,
                broadcast.status.value,
            )
        finally:
            await bot.session.close()
