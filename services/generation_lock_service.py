from __future__ import annotations

from uuid import uuid4

from app.core.redis import get_redis_client

LOCK_TTL_SECONDS = 15 * 60

_BIND_LOCK_SCRIPT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  redis.call('SET', KEYS[1], ARGV[2], 'EX', tonumber(ARGV[3]))
  return 1
end
return 0
"""

_RELEASE_LOCK_SCRIPT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  redis.call('DEL', KEYS[1])
  return 1
end
return 0
"""


def _lock_key(user_id: int) -> str:
    return f"generation_lock:user:{user_id}"


def _pending_token() -> str:
    return f"pending:{uuid4().hex}"


def _generation_token(generation_id: int) -> str:
    return f"generation:{generation_id}"


def parse_generation_id_from_lock_value(lock_value: str | None) -> int | None:
    normalized = str(lock_value or "").strip()
    if not normalized.startswith("generation:"):
        return None
    _, _, raw_generation_id = normalized.partition(":")
    if not raw_generation_id.isdigit():
        return None
    return int(raw_generation_id)


async def get_generation_lock_value(*, user_id: int) -> str | None:
    redis = get_redis_client()
    value = await redis.get(_lock_key(user_id))
    normalized = str(value or "").strip()
    return normalized or None


async def acquire_generation_lock(*, user_id: int) -> str | None:
    redis = get_redis_client()
    token = _pending_token()
    acquired = await redis.set(
        _lock_key(user_id),
        token,
        ex=LOCK_TTL_SECONDS,
        nx=True,
    )
    if acquired:
        return token
    return None


async def bind_generation_lock(*, user_id: int, lock_token: str, generation_id: int) -> bool:
    redis = get_redis_client()
    bound = await redis.eval(
        _BIND_LOCK_SCRIPT,
        1,
        _lock_key(user_id),
        lock_token,
        _generation_token(generation_id),
        str(LOCK_TTL_SECONDS),
    )
    if int(bound or 0) == 1:
        return True

    # Best-effort fallback for rare cases when pending token was lost/expired
    # between DB commit and lock promotion.
    await redis.set(
        _lock_key(user_id),
        _generation_token(generation_id),
        ex=LOCK_TTL_SECONDS,
    )
    return False


async def release_generation_lock_by_token(*, user_id: int, lock_token: str) -> bool:
    redis = get_redis_client()
    released = await redis.eval(
        _RELEASE_LOCK_SCRIPT,
        1,
        _lock_key(user_id),
        lock_token,
    )
    return int(released or 0) == 1


async def release_generation_lock_by_generation(*, user_id: int, generation_id: int) -> bool:
    redis = get_redis_client()
    released = await redis.eval(
        _RELEASE_LOCK_SCRIPT,
        1,
        _lock_key(user_id),
        _generation_token(generation_id),
    )
    return int(released or 0) == 1


async def release_generation_lock_by_generation_any_user(*, generation_id: int) -> int:
    redis = get_redis_client()
    match_value = _generation_token(generation_id)
    cursor = 0
    released_count = 0

    while True:
        cursor, keys = await redis.scan(cursor=cursor, match="generation_lock:user:*", count=200)
        for key in keys:
            value = await redis.get(key)
            if str(value or "").strip() != match_value:
                continue
            deleted = await redis.delete(key)
            released_count += int(deleted or 0)
        if cursor == 0:
            break

    return released_count
