from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.config import get_settings
from app.core.redis import get_redis_client
from app.db.session import get_engine
from app.db.session import AsyncSessionLocal
from app.services.ai.provider_selector import get_active_image_provider

logger = logging.getLogger(__name__)


def _sanitize_error_message(message: str) -> str:
    sanitized = re.sub(
        r"(postgresql(?:\+\w+)?://[^:/\s]+:)([^@/\s]+)(@)",
        r"\1***\3",
        message,
    )
    sanitized = re.sub(r"(?i)(password=)([^\s,;]+)", r"\1***", sanitized)
    return sanitized


def _db_connection_context() -> dict[str, str | int]:
    settings = get_settings()
    raw_database_url = (settings.database_url or "").strip()
    parsed_db = urlparse(raw_database_url) if raw_database_url else None

    host = parsed_db.hostname if parsed_db and parsed_db.hostname else settings.postgres_host
    port = parsed_db.port if parsed_db and parsed_db.port else settings.postgres_port
    db_name = parsed_db.path.lstrip("/") if parsed_db and parsed_db.path else settings.postgres_db
    db_user = parsed_db.username if parsed_db and parsed_db.username else settings.postgres_user
    return {
        "host": host,
        "port": port,
        "db_name": db_name,
        "db_user": db_user,
    }


async def get_db_ready_status() -> tuple[bool, str | None]:
    context = _db_connection_context()
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        error_message = _sanitize_error_message(str(exc))
        return (
            False,
            "host={host} port={port} db_name={db_name} db_user={db_user} error_type={error_type} error={error}".format(
                host=context["host"],
                port=context["port"],
                db_name=context["db_name"],
                db_user=context["db_user"],
                error_type=type(exc).__name__,
                error=error_message,
            ),
        )


async def is_db_ready() -> bool:
    is_ready, _ = await get_db_ready_status()
    return is_ready


async def is_redis_ready() -> bool:
    try:
        redis = get_redis_client()
        pong = await redis.ping()
        return pong is True
    except Exception:
        return False


async def ensure_db_schema_compatibility(*, service_name: str) -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                ALTER TABLE IF EXISTS generations
                ADD COLUMN IF NOT EXISTS refunded_at TIMESTAMPTZ NULL
                """
            )
        )
        await conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'balance_transaction_type') THEN
                        ALTER TYPE balance_transaction_type ADD VALUE IF NOT EXISTS 'refund';
                    END IF;

                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'generation_provider') THEN
                        ALTER TYPE generation_provider ADD VALUE IF NOT EXISTS 'openrouter';
                        ALTER TYPE generation_provider ADD VALUE IF NOT EXISTS 'polza';
                        ALTER TYPE generation_provider ADD VALUE IF NOT EXISTS 'stability';
                        ALTER TYPE generation_provider ADD VALUE IF NOT EXISTS 'gemini';
                    END IF;

                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'generationprovider') THEN
                        ALTER TYPE generationprovider ADD VALUE IF NOT EXISTS 'openrouter';
                        ALTER TYPE generationprovider ADD VALUE IF NOT EXISTS 'polza';
                        ALTER TYPE generationprovider ADD VALUE IF NOT EXISTS 'stability';
                        ALTER TYPE generationprovider ADD VALUE IF NOT EXISTS 'gemini';
                    END IF;

                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'generation_model_name') THEN
                        ALTER TYPE generation_model_name ADD VALUE IF NOT EXISTS 'gemini-3.1-flash-image-preview';
                    END IF;

                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'generationmodelname') THEN
                        ALTER TYPE generationmodelname ADD VALUE IF NOT EXISTS 'gemini-3.1-flash-image-preview';
                    END IF;

                    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'payment_status') THEN
                        IF EXISTS (
                            SELECT 1
                            FROM pg_type t
                            JOIN pg_enum e ON t.oid = e.enumtypid
                            WHERE t.typname = 'payment_status' AND e.enumlabel = 'paid'
                        ) AND NOT EXISTS (
                            SELECT 1
                            FROM pg_type t
                            JOIN pg_enum e ON t.oid = e.enumtypid
                            WHERE t.typname = 'payment_status' AND e.enumlabel = 'succeeded'
                        ) THEN
                            ALTER TYPE payment_status RENAME VALUE 'paid' TO 'succeeded';
                        END IF;

                        IF EXISTS (
                            SELECT 1
                            FROM pg_type t
                            JOIN pg_enum e ON t.oid = e.enumtypid
                            WHERE t.typname = 'payment_status' AND e.enumlabel = 'cancelled'
                        ) AND NOT EXISTS (
                            SELECT 1
                            FROM pg_type t
                            JOIN pg_enum e ON t.oid = e.enumtypid
                            WHERE t.typname = 'payment_status' AND e.enumlabel = 'canceled'
                        ) THEN
                            ALTER TYPE payment_status RENAME VALUE 'cancelled' TO 'canceled';
                        END IF;
                    END IF;

                    IF EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_schema = current_schema()
                          AND table_name = 'payments'
                    ) THEN
                        IF EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_schema = current_schema()
                              AND table_name = 'payments'
                              AND column_name = 'credited_generations'
                        ) AND NOT EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_schema = current_schema()
                              AND table_name = 'payments'
                              AND column_name = 'generation_count'
                        ) THEN
                            ALTER TABLE payments RENAME COLUMN credited_generations TO generation_count;
                        END IF;

                        IF NOT EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_schema = current_schema()
                              AND table_name = 'payments'
                              AND column_name = 'package_slug'
                        ) THEN
                            ALTER TABLE payments ADD COLUMN package_slug VARCHAR(100);
                        END IF;

                        IF NOT EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_schema = current_schema()
                              AND table_name = 'payments'
                              AND column_name = 'confirmation_url'
                        ) THEN
                            ALTER TABLE payments ADD COLUMN confirmation_url VARCHAR(2048);
                        END IF;
                    END IF;
                END
                $$;
                """
            )
        )
    logger.info("Runtime DB schema compatibility ensured: service=%s", service_name)


async def wait_for_runtime_dependencies(
    *,
    service_name: str,
    max_attempts: int = 60,
    delay_seconds: float = 2.0,
) -> bool:
    last_db_ready = False
    last_redis_ready = False
    last_db_error: str | None = None
    for attempt in range(1, max_attempts + 1):
        last_db_ready, last_db_error = await get_db_ready_status()
        last_redis_ready = await is_redis_ready()
        if last_db_ready and last_redis_ready:
            await ensure_db_schema_compatibility(service_name=service_name)
            logger.info(
                "Runtime dependency check passed: service=%s attempt=%s db_ready=%s redis_ready=%s",
                service_name,
                attempt,
                True,
                True,
            )
            return True

        logger.warning(
            "Runtime dependency check pending: service=%s attempt=%s db_ready=%s redis_ready=%s db_error=%s",
            service_name,
            attempt,
            last_db_ready,
            last_redis_ready,
            last_db_error or "none",
        )
        await asyncio.sleep(delay_seconds)

    raise RuntimeError(
        f"Runtime dependency check failed: service={service_name} db_ready={last_db_ready} redis_ready={last_redis_ready} db_error={last_db_error or 'none'}"
    )


def log_runtime_startup_summary(*, service_name: str, redis_ready: bool | None = None) -> None:
    settings = get_settings()
    parsed_db = urlparse(settings.sqlalchemy_database_uri)
    provider_selection = get_active_image_provider()
    selected_provider = provider_selection.provider or "none"
    selected_model = provider_selection.model_name
    webapp_public_url = settings.validated_webapp_public_url or "not_configured"
    redis_status = "ready" if redis_ready else ("unknown" if redis_ready is None else "not_ready")

    logger.info(
        "Runtime startup summary: service=%s db_source=%s database_url_present=%s database_url_from_env=%s db_host=%s db_port=%s db_name=%s db_user=%s redis_status=%s selected_provider=%s selected_model=%s webapp_public_url=%s",
        service_name,
        settings.database_config_source,
        bool((settings.database_url or "").strip()),
        settings.is_database_url_from_env,
        parsed_db.hostname or settings.postgres_host,
        parsed_db.port or settings.postgres_port,
        parsed_db.path.lstrip("/") or settings.postgres_db,
        parsed_db.username or settings.postgres_user,
        redis_status,
        selected_provider,
        selected_model,
        webapp_public_url,
    )
