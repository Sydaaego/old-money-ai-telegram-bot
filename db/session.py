from __future__ import annotations

import os
import asyncio
import logging
from collections.abc import AsyncGenerator
from typing import Awaitable, Callable, TypeVar

from sqlalchemy.exc import DBAPIError, DisconnectionError, InterfaceError, OperationalError, SQLAlchemyError, TimeoutError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_engine_pid: int | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_T = TypeVar("_T")

DB_POOL_RECYCLE_SECONDS = 1800
DB_POOL_SIZE = 5
DB_MAX_OVERFLOW = 10
DB_POOL_TIMEOUT_SECONDS = 30
DB_RETRY_ATTEMPTS = 3
DB_RETRY_BASE_DELAY_SECONDS = 0.2

_TRANSIENT_DB_ERROR_MARKERS = (
    "connection is closed",
    "connection was closed",
    "connection reset",
    "connection refused",
    "connection terminated",
    "server closed the connection",
    "terminating connection",
    "connectiondoesnotexisterror",
    "connectionfailureerror",
    "cannot perform operation: another operation is in progress",
    "ssl syscall error",
    "timeout expired",
)


def _ensure_db_runtime() -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    global _engine, _engine_pid, _session_factory

    pid = os.getpid()
    if _engine is not None and _session_factory is not None and _engine_pid == pid:
        return _engine, _session_factory

    settings = get_settings()
    engine = create_async_engine(
        settings.sqlalchemy_database_uri,
        echo=settings.debug,
        future=True,
        pool_pre_ping=True,
        pool_recycle=DB_POOL_RECYCLE_SECONDS,
        pool_size=DB_POOL_SIZE,
        max_overflow=DB_MAX_OVERFLOW,
        pool_timeout=DB_POOL_TIMEOUT_SECONDS,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

    _engine = engine
    _engine_pid = pid
    _session_factory = session_factory
    return engine, session_factory


def get_engine() -> AsyncEngine:
    engine, _ = _ensure_db_runtime()
    return engine


def get_async_session_maker() -> async_sessionmaker[AsyncSession]:
    _, session_factory = _ensure_db_runtime()
    return session_factory


def async_session_maker(*args, **kwargs):
    return get_async_session_maker()(*args, **kwargs)


def AsyncSessionLocal(*args, **kwargs):
    return get_async_session_maker()(*args, **kwargs)


class _EngineProxy:
    async def dispose(self) -> None:
        await dispose_engine()

    def __getattr__(self, item: str):
        return getattr(get_engine(), item)


engine = _EngineProxy()


async def dispose_engine() -> None:
    global _engine, _engine_pid, _session_factory

    if _engine is not None and _engine_pid == os.getpid():
        await _engine.dispose()
    _engine = None
    _engine_pid = None
    _session_factory = None


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with get_async_session_maker()() as session:
        yield session


def is_transient_db_error(exc: BaseException) -> bool:
    if isinstance(exc, DBAPIError) and getattr(exc, "connection_invalidated", False):
        return True
    if isinstance(exc, (OperationalError, InterfaceError, DisconnectionError, TimeoutError)):
        return True
    if not isinstance(exc, SQLAlchemyError):
        return False

    text = str(exc).lower()
    return any(marker in text for marker in _TRANSIENT_DB_ERROR_MARKERS)


async def rollback_safely(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception:
        logger.exception("DB session rollback failed")


async def run_db_operation_with_retry(
    operation: Callable[[AsyncSession], Awaitable[_T]],
    *,
    operation_name: str,
    attempts: int = DB_RETRY_ATTEMPTS,
    base_delay_seconds: float = DB_RETRY_BASE_DELAY_SECONDS,
) -> _T:
    last_exc: BaseException | None = None
    for attempt in range(1, attempts + 1):
        async with AsyncSessionLocal() as session:
            try:
                return await operation(session)
            except Exception as exc:
                await rollback_safely(session)
                last_exc = exc
                if not is_transient_db_error(exc) or attempt >= attempts:
                    raise
                delay = base_delay_seconds * (2 ** (attempt - 1))
                logger.warning(
                    "Transient DB error; retrying operation=%s attempt=%s/%s delay_seconds=%.2f error_type=%s error=%s",
                    operation_name,
                    attempt,
                    attempts,
                    delay,
                    type(exc).__name__,
                    str(exc),
                )
                await asyncio.sleep(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"DB operation did not run: operation={operation_name}")


__all__ = [
    "engine",
    "get_engine",
    "dispose_engine",
    "get_async_session_maker",
    "async_session_maker",
    "AsyncSessionLocal",
    "get_db_session",
    "is_transient_db_error",
    "rollback_safely",
    "run_db_operation_with_retry",
]
