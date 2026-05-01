from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import Awaitable
from typing import TypeVar

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_thread_local = threading.local()


def _get_or_create_loop() -> asyncio.AbstractEventLoop:
    """Return a per-thread event loop, creating one if needed.

    Celery workers call run_async() from the same thread for each task.
    Reusing the loop avoids re-creating connections (Redis, DB) on every task.
    """
    loop: asyncio.AbstractEventLoop | None = getattr(_thread_local, "loop", None)
    pid: int | None = getattr(_thread_local, "pid", None)

    current_pid = os.getpid()
    if loop is not None and not loop.is_closed() and pid == current_pid:
        return loop

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _thread_local.loop = loop
    _thread_local.pid = current_pid
    logger.info("Celery worker asyncio loop initialized: pid=%s tid=%s", current_pid, threading.current_thread().name)
    return loop


def run_async(awaitable: Awaitable[_T]) -> _T:
    loop = _get_or_create_loop()
    return loop.run_until_complete(awaitable)
