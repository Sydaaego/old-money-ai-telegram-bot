from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis_client
from app.db.enums import GenerationStatus
from app.db.models.generation import Generation
from app.db.models.template_request import TemplateRequest

FEEDBACK_EXPECTED_PREFIX = "feedback:expected:"
FEEDBACK_COOLDOWN_PREFIX = "feedback:cooldown:"


def _expected_key(telegram_id: int) -> str:
    return f"{FEEDBACK_EXPECTED_PREFIX}{telegram_id}"


def _cooldown_key(telegram_id: int) -> str:
    return f"{FEEDBACK_COOLDOWN_PREFIX}{telegram_id}"


async def should_prompt_feedback(
    session: AsyncSession,
    *,
    user_id: int,
    telegram_id: int,
) -> bool:
    settings = get_settings()
    cadence = max(1, int(settings.template_feedback_every_completed_generations))

    completed_count_stmt = select(func.count(Generation.id)).where(
        Generation.user_id == user_id,
        Generation.status == GenerationStatus.COMPLETED,
    )
    completed_count = int(await session.scalar(completed_count_stmt) or 0)
    if completed_count < cadence:
        return False
    if completed_count % cadence != 0:
        return False

    redis = get_redis_client()
    cooldown_exists = await redis.exists(_cooldown_key(telegram_id))
    return not bool(cooldown_exists)


async def mark_feedback_prompt_sent(*, telegram_id: int) -> None:
    settings = get_settings()
    expected_ttl = max(300, int(settings.template_feedback_prompt_ttl_seconds))
    cooldown_ttl = max(expected_ttl, int(settings.template_feedback_cooldown_seconds))
    redis = get_redis_client()
    await redis.set(_expected_key(telegram_id), "1", ex=expected_ttl)
    await redis.set(_cooldown_key(telegram_id), "1", ex=cooldown_ttl)


async def is_feedback_expected(*, telegram_id: int) -> bool:
    redis = get_redis_client()
    exists = await redis.exists(_expected_key(telegram_id))
    return bool(exists)


async def clear_feedback_expected(*, telegram_id: int) -> None:
    redis = get_redis_client()
    await redis.delete(_expected_key(telegram_id))


async def store_template_feedback(
    session: AsyncSession,
    *,
    user_id: int,
    text: str,
) -> TemplateRequest:
    item = TemplateRequest(
        user_id=user_id,
        text=text.strip(),
    )
    session.add(item)
    await session.flush()
    return item

