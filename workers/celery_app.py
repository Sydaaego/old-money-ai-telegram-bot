from __future__ import annotations

import logging

from celery import Celery
from celery.signals import task_failure, task_postrun, task_prerun, task_received, task_retry, task_success, worker_ready

from app.core.config import get_settings
from app.core.runtime_checks import log_runtime_startup_summary, wait_for_runtime_dependencies
from app.workers.asyncio_runner import run_async

logger = logging.getLogger(__name__)
settings = get_settings()

celery_app = Celery(
    "business_bot",
    broker=settings.celery_broker_dsn,
    backend=settings.celery_result_backend_dsn,
)

celery_app.conf.update(
    imports=("app.workers.tasks.system", "app.workers.tasks.generation", "app.workers.tasks.broadcast"),
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone=settings.timezone,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=1,
    worker_max_tasks_per_child=10,
    task_soft_time_limit=150,
    task_time_limit=180,
    task_reject_on_worker_lost=True,
    task_default_retry_delay=30,
    result_expires=3600,
    broker_pool_limit=10,
    broker_connection_retry=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "visibility_timeout": 3600,
        "health_check_interval": 30,
        "socket_connect_timeout": 5,
        "socket_timeout": 5,
        "retry_on_timeout": True,
    },
    result_backend_transport_options={
        "health_check_interval": 30,
        "socket_connect_timeout": 5,
        "socket_timeout": 5,
        "retry_on_timeout": True,
    },
    worker_cancel_long_running_tasks_on_connection_loss=True,
)


@worker_ready.connect
def _on_worker_ready(**_: object) -> None:
    redis_ready = run_async(wait_for_runtime_dependencies(service_name="worker"))
    log_runtime_startup_summary(service_name="worker", redis_ready=redis_ready)


@task_received.connect
def _on_task_received(request=None, **_: object) -> None:
    logger.info(
        "Queue task received: task_name=%s task_id=%s retries=%s",
        getattr(request, "name", None),
        getattr(request, "id", None),
        getattr(request, "retries", None),
    )


@task_prerun.connect
def _on_task_prerun(task_id=None, task=None, args=None, kwargs=None, **_: object) -> None:
    logger.info(
        "Queue task started: task_name=%s task_id=%s args=%s kwargs_keys=%s",
        getattr(task, "name", None),
        task_id,
        len(args or ()),
        sorted((kwargs or {}).keys()),
    )


@task_success.connect
def _on_task_success(result=None, sender=None, **_: object) -> None:
    logger.info(
        "Queue task succeeded: task_name=%s result_type=%s",
        getattr(sender, "name", None),
        type(result).__name__,
    )


@task_retry.connect
def _on_task_retry(request=None, reason=None, **_: object) -> None:
    logger.warning(
        "Queue task retry: task_name=%s task_id=%s retries=%s reason=%s",
        getattr(request, "task", None),
        getattr(request, "id", None),
        getattr(request, "retries", None),
        str(reason) if reason is not None else None,
    )


@task_failure.connect
def _on_task_failure(task_id=None, exception=None, sender=None, **_: object) -> None:
    logger.error(
        "Queue task failed: task_name=%s task_id=%s exception=%s",
        getattr(sender, "name", None),
        task_id,
        str(exception) if exception is not None else None,
    )


@task_postrun.connect
def _on_task_postrun(task_id=None, task=None, state=None, **_: object) -> None:
    logger.info(
        "Queue task finished: task_name=%s task_id=%s state=%s",
        getattr(task, "name", None),
        task_id,
        state,
    )
