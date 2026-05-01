from __future__ import annotations

import os

from redis.asyncio import Redis

from app.core.config import get_settings

_redis_client: Redis | None = None
_redis_client_pid: int | None = None


def get_redis_client() -> Redis:
    global _redis_client, _redis_client_pid

    current_pid = os.getpid()
    if _redis_client is None or _redis_client_pid != current_pid:
        settings = get_settings()
        _redis_client = Redis.from_url(
            settings.redis_dsn,
            encoding="utf-8",
            decode_responses=True,
            health_check_interval=30,
            socket_connect_timeout=5,
            socket_timeout=5,
            socket_keepalive=True,
            retry_on_timeout=True,
        )
        _redis_client_pid = current_pid
    return _redis_client


async def close_redis_client() -> None:
    global _redis_client, _redis_client_pid

    if _redis_client is not None and _redis_client_pid == os.getpid():
        await _redis_client.aclose()
    _redis_client = None
    _redis_client_pid = None
