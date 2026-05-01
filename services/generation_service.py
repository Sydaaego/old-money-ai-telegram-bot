from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import GenerationMode, GenerationModelName, GenerationProvider, GenerationStatus
from app.db.models.generation import Generation
from app.db.models.template import Template
from app.db.models.user import User
from app.db.session import AsyncSessionLocal, async_session_maker, run_db_operation_with_retry
from app.services import generation_lock_service
from app.services.balance_service import debit_generations, has_enough_generations, refund_generations
from app.services.exceptions import (
    GenerationAlreadyProcessingError,
    GenerationAlreadyRunningError,
    GenerationNotFoundError,
    InsufficientBalanceError,
    UserNotFoundError,
)
from app.services.subscription_service import apply_daily_credit_if_due
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
GENERATION_TASK_NAME = "generation.process"
TECH_QUEUE_ERROR_PREFIX = "TECH_QUEUE_ERROR:"
ENQUEUE_MAX_ATTEMPTS = 3
ENQUEUE_RETRY_DELAY_SECONDS = 0.5


def _resolve_dispatch_mode_label(mode: GenerationMode) -> str:
    if mode == GenerationMode.PROMPT:
        return "prompt_only"
    if mode == GenerationMode.EDIT:
        return "edit_image"
    if mode == GenerationMode.TEMPLATE:
        return "template"
    return str(mode.value)


def _transition_allowed(current: GenerationStatus, target: GenerationStatus) -> bool:
    if current == target:
        return True
    if current in (GenerationStatus.COMPLETED, GenerationStatus.FAILED):
        return False
    allowed: dict[GenerationStatus, set[GenerationStatus]] = {
        GenerationStatus.PENDING: {GenerationStatus.PROCESSING, GenerationStatus.COMPLETED, GenerationStatus.FAILED},
        GenerationStatus.PROCESSING: {GenerationStatus.COMPLETED, GenerationStatus.FAILED},
    }
    return target in allowed.get(current, set())


async def create_generation(
    *,
    user_id: int,
    mode: GenerationMode,
    template_id: int | None = None,
    prompt_text: str | None = None,
    input_photo_reference: str | None = None,
    input_count: int = 1,
) -> Generation:
    dispatch_mode = _resolve_dispatch_mode_label(mode)
    logger.info(
        "create_generation entry: user_id=%s mode=%s dispatch_mode=%s template_id=%s prompt_len=%s has_photo_ref=%s input_count=%s",
        user_id,
        mode.value if isinstance(mode, Enum) else mode,
        dispatch_mode,
        template_id,
        len((prompt_text or "").strip()),
        bool(input_photo_reference),
        input_count,
    )

    if input_count < 1:
        raise ValueError("input_count must be greater than 0")

    if mode == GenerationMode.TEMPLATE and template_id is None:
        raise ValueError("template_id is required for template mode")

    if mode in (GenerationMode.PROMPT, GenerationMode.EDIT) and not prompt_text:
        raise ValueError("prompt_text is required for prompt/edit mode")

    if mode == GenerationMode.PROMPT and input_photo_reference:
        raise ValueError("input_photo_reference is not allowed in prompt mode")

    if mode == GenerationMode.EDIT and not input_photo_reference:
        raise ValueError("input_photo_reference is required for edit mode")

    logger.info(
        "create_generation validation passed: user_id=%s mode=%s dispatch_mode=%s template_id=%s input_count=%s has_photo_ref=%s",
        user_id,
        mode.value if isinstance(mode, Enum) else mode,
        dispatch_mode,
        template_id,
        input_count,
        bool(input_photo_reference),
    )

    lock_token = await generation_lock_service.acquire_generation_lock(user_id=user_id)
    if not lock_token:
        lock_token = await _recover_stale_lock_and_acquire(
            user_id=user_id,
            mode=mode,
            dispatch_mode=dispatch_mode,
        )
    if not lock_token:
        logger.info(
            "Generation creation blocked by active lock: user_id=%s mode=%s dispatch_mode=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
        )
        raise GenerationAlreadyRunningError(f"Generation already running for user_id={user_id}")

    logger.info(
        "Generation lock acquired: user_id=%s mode=%s dispatch_mode=%s",
        user_id,
        mode.value if isinstance(mode, Enum) else mode,
        dispatch_mode,
    )

    generation: Generation | None = None
    generation_id: int | None = None
    generation_status: GenerationStatus | None = None
    lock_promoted_to_generation = False
    try:
        logger.info(
            "create_generation isolated transaction started: user_id=%s mode=%s dispatch_mode=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
        )
        async def _create_generation_db_row(session: AsyncSession) -> tuple[int, GenerationStatus]:
            nonlocal generation
            async with session.begin():
                user = await session.get(User, user_id)
                if user is None:
                    raise UserNotFoundError(f"User with id={user_id} was not found")
                if user.is_blocked:
                    raise ValueError("User is blocked")

                if mode == GenerationMode.TEMPLATE:
                    template = await session.get(Template, template_id)
                    if template is None:
                        raise ValueError(f"Template with id={template_id} was not found")

                await apply_daily_credit_if_due(session=session, user_id=user_id)
                enough_balance = await has_enough_generations(session=session, user_id=user_id, amount=1)
                if not enough_balance:
                    raise InsufficientBalanceError(
                        f"Not enough generations for user_id={user_id}: need=1"
                    )

                # Temporary payload bridge: keep Telegram file reference in prompt_text
                # until object storage upload (S3/MinIO) is introduced.
                stored_prompt_text = prompt_text
                if input_photo_reference:
                    stored_prompt_text = (
                        f"[telegram_file_id:{input_photo_reference}]\n"
                        f"{prompt_text or ''}"
                    )

                generation = Generation(
                    user_id=user_id,
                    mode=mode,
                    template_id=template_id,
                    prompt_text=stored_prompt_text,
                    input_count=input_count,
                    status=GenerationStatus.PENDING,
                    provider=GenerationProvider.OPENROUTER,
                    model_name=GenerationModelName.OPENROUTER_GEMINI_FLASH,
                )
                session.add(generation)
                await session.flush()
                logger.info(
                    "create_generation DB row prepared: generation_id=%s status=%s credits_deducted=%s",
                    generation.id,
                    generation.status.value,
                    False,
                )
            await session.refresh(generation)

            return generation.id, generation.status

        # Use an isolated, retried session so generation visibility never depends
        # on any outer bot/request transaction scope or a stale DB connection.
        generation_id, generation_status = await run_db_operation_with_retry(
            _create_generation_db_row,
            operation_name="create_generation",
        )

        strict_lock_promote = await generation_lock_service.bind_generation_lock(
            user_id=user_id,
            lock_token=lock_token,
            generation_id=generation_id,
        )
        lock_promoted_to_generation = True
        logger.info(
            "Generation lock promoted: user_id=%s generation_id=%s strict_compare_set=%s",
            user_id,
            generation_id,
            strict_lock_promote,
        )
    except Exception:
        if generation_id is not None and lock_promoted_to_generation:
            try:
                await generation_lock_service.release_generation_lock_by_generation(
                    user_id=user_id,
                    generation_id=generation_id,
                )
            except Exception:
                logger.exception(
                    "Failed to release generation lock by generation id after create failure: user_id=%s generation_id=%s",
                    user_id,
                    generation_id,
                )
        else:
            try:
                await generation_lock_service.release_generation_lock_by_token(
                    user_id=user_id,
                    lock_token=lock_token,
                )
            except Exception:
                logger.exception(
                    "Failed to release generation lock by token after create failure: user_id=%s",
                    user_id,
                )

        logger.exception(
            "Generation creation failed and transaction rolled back: user_id=%s mode=%s dispatch_mode=%s template_id=%s has_photo_ref=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
            template_id,
            bool(input_photo_reference),
        )
        raise

    if generation is None or generation_id is None or generation_status is None:
        try:
            await generation_lock_service.release_generation_lock_by_token(
                user_id=user_id,
                lock_token=lock_token,
            )
        except Exception:
            logger.exception(
                "Failed to release generation lock after uninitialized generation: user_id=%s",
                user_id,
            )
        raise RuntimeError("Generation creation failed: generation was not initialized")

    logger.info(
        "create_generation committed: generation_id=%s status=%s credits_deducted=%s",
        generation_id,
        generation_status.value,
        False,
    )

    # Enqueue only after the isolated DB session has been closed, so the worker
    # always observes the committed row from a separate connection.
    enqueued = await enqueue_generation(generation_id=generation_id)
    if not enqueued:
        queue_error = f"{TECH_QUEUE_ERROR_PREFIX} task enqueue failed"
        logger.error(
            "Generation enqueue failed: generation_id=%s task_name=%s error=%s credits_deducted=%s",
            generation_id,
            GENERATION_TASK_NAME,
            queue_error,
            False,
        )
        try:
            async with AsyncSessionLocal() as recovery_session:
                await mark_failed(
                    session=recovery_session,
                    generation_id=generation_id,
                    error_message=queue_error,
                )
        except Exception:
            logger.exception(
                "Failed to finalize queue enqueue failure handling: generation_id=%s",
                generation_id,
            )
        try:
            await generation_lock_service.release_generation_lock_by_generation(
                user_id=user_id,
                generation_id=generation_id,
            )
        except Exception:
            logger.exception(
                "Failed to release generation lock after enqueue failure: user_id=%s generation_id=%s",
                user_id,
                generation_id,
            )
        raise RuntimeError(queue_error)

    logger.info(
        "create_generation enqueue confirmed: generation_id=%s task_name=%s credits_deducted=%s",
        generation_id,
        GENERATION_TASK_NAME,
        False,
    )
    return generation


async def enqueue_generation(*, generation_id: int) -> bool:
    logger.info(
        "enqueue_generation start: generation_id=%s task_name=%s max_attempts=%s",
        generation_id,
        GENERATION_TASK_NAME,
        ENQUEUE_MAX_ATTEMPTS,
    )
    for attempt in range(1, ENQUEUE_MAX_ATTEMPTS + 1):
        try:
            # Enqueue is intentionally outside DB transaction to keep DB state durable
            # even if broker is temporarily unavailable.
            result = celery_app.send_task(
                GENERATION_TASK_NAME,
                kwargs={"generation_id": generation_id},
            )
            # Worker implementations should be idempotent because retries or duplicate
            # deliveries can happen in distributed task queues.
            logger.info(
                "enqueue_generation success: generation_id=%s task_name=%s attempt=%s celery_task_id=%s",
                generation_id,
                GENERATION_TASK_NAME,
                attempt,
                getattr(result, "id", None),
            )
            return True
        except Exception:
            # Caller keeps DB state and can decide retry/orchestration policy.
            logger.exception(
                "enqueue_generation attempt failed: generation_id=%s task_name=%s attempt=%s",
                generation_id,
                GENERATION_TASK_NAME,
                attempt,
            )
            if attempt < ENQUEUE_MAX_ATTEMPTS:
                await asyncio.sleep(ENQUEUE_RETRY_DELAY_SECONDS)
    logger.error(
        "enqueue_generation exhausted retries: generation_id=%s task_name=%s attempts=%s",
        generation_id,
        GENERATION_TASK_NAME,
        ENQUEUE_MAX_ATTEMPTS,
    )
    return False


async def mark_processing(session: AsyncSession, generation_id: int) -> Generation:
    generation = await _get_generation_for_update_or_raise(session, generation_id)
    if not _transition_allowed(generation.status, GenerationStatus.PROCESSING):
        raise ValueError(
            f"Invalid generation transition: {generation.status.value} -> {GenerationStatus.PROCESSING.value}"
        )
    if generation.status == GenerationStatus.PROCESSING:
        raise GenerationAlreadyProcessingError(
            f"Generation with id={generation_id} is already processing"
        )

    generation.status = GenerationStatus.PROCESSING
    await session.commit()
    await session.refresh(generation)
    return generation


async def mark_completed(
    session: AsyncSession,
    generation_id: int,
    output_url: str,
    internal_cost_rub: Decimal | None = None,
) -> Generation:
    generation = await _get_generation_or_raise(session, generation_id)
    if not _transition_allowed(generation.status, GenerationStatus.COMPLETED):
        raise ValueError(
            f"Invalid generation transition: {generation.status.value} -> {GenerationStatus.COMPLETED.value}"
        )
    if generation.status == GenerationStatus.COMPLETED:
        return generation

    debited_balance = await debit_generations(
        session=session,
        user_id=generation.user_id,
        amount=1,
        comment=f"Generation debit: generation_id={generation_id}",
        commit=False,
    )
    generation.status = GenerationStatus.COMPLETED
    generation.output_url = output_url
    generation.internal_cost_rub = internal_cost_rub
    generation.error_message = None
    generation.completed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(generation)
    logger.info(
        "Generation completed and credits deducted: generation_id=%s user_id=%s credits_deducted=%s balance_after=%s",
        generation_id,
        generation.user_id,
        True,
        debited_balance.generation_balance,
    )
    return generation


async def mark_failed(
    session: AsyncSession,
    generation_id: int,
    error_message: str,
) -> Generation:
    generation = await _get_generation_or_raise(session, generation_id)
    if not _transition_allowed(generation.status, GenerationStatus.FAILED):
        raise ValueError(
            f"Invalid generation transition: {generation.status.value} -> {GenerationStatus.FAILED.value}"
        )
    if generation.status == GenerationStatus.FAILED:
        return generation

    generation.status = GenerationStatus.FAILED
    generation.error_message = error_message
    generation.completed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(generation)
    logger.error(
        "Generation marked as failed: generation_id=%s user_id=%s error_message=%s credits_deducted=%s",
        generation_id,
        generation.user_id,
        error_message,
        False,
    )
    return generation


async def refund_generation_if_needed(
    session: AsyncSession,
    generation_id: int,
    comment: str | None = None,
) -> bool:
    tx_context = session.begin_nested() if session.in_transaction() else session.begin()
    async with tx_context:
        generation = await _get_generation_for_update_or_raise(session, generation_id)
        if generation.status != GenerationStatus.FAILED:
            logger.info(
                "Generation refund skipped: status is not failed generation_id=%s status=%s",
                generation_id,
                generation.status.value,
            )
            return False

        if generation.refunded_at is not None:
            logger.info(
                "Generation refund skipped: already refunded generation_id=%s refunded_at=%s",
                generation_id,
                generation.refunded_at,
            )
            return False

        if not generation.error_message:
            logger.info(
                "Refund skipped (missing error message): generation_id=%s",
                generation_id,
            )
            return False

        if not generation.error_message.startswith("TECH_"):
            logger.info(
                "Refund skipped (non-technical failure): generation_id=%s error=%s",
                generation_id,
                generation.error_message,
            )
            return False

        await refund_generations(
            session=session,
            user_id=generation.user_id,
            amount=1,
            comment=comment or f"Technical refund for generation_id={generation_id}",
            commit=False,
        )
        generation.refunded_at = datetime.now(timezone.utc)
        await session.flush()

    logger.info("Generation refunded: generation_id=%s user_id=%s", generation_id, generation.user_id)
    return True


async def _get_generation_or_raise(session: AsyncSession, generation_id: int) -> Generation:
    generation = await session.get(Generation, generation_id)
    if generation is None:
        raise GenerationNotFoundError(f"Generation with id={generation_id} was not found")
    return generation


async def _get_generation_for_update_or_raise(session: AsyncSession, generation_id: int) -> Generation:
    stmt = select(Generation).where(Generation.id == generation_id).with_for_update()
    generation = await session.scalar(stmt)
    if generation is None:
        raise GenerationNotFoundError(f"Generation with id={generation_id} was not found")
    return generation


async def _recover_stale_lock_and_acquire(
    *,
    user_id: int,
    mode: GenerationMode,
    dispatch_mode: str,
) -> str | None:
    lock_value = await generation_lock_service.get_generation_lock_value(user_id=user_id)
    if not lock_value:
        logger.info(
            "Generation lock disappeared before recovery: user_id=%s mode=%s dispatch_mode=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
        )
        return await generation_lock_service.acquire_generation_lock(user_id=user_id)

    lock_generation_id = generation_lock_service.parse_generation_id_from_lock_value(lock_value)
    stale_reason: str | None = None

    if lock_generation_id is not None:
        async with async_session_maker() as session:
            lock_generation = await session.get(Generation, lock_generation_id)
        if lock_generation is None:
            stale_reason = "generation_missing"
        elif lock_generation.status in (GenerationStatus.COMPLETED, GenerationStatus.FAILED):
            stale_reason = f"generation_{lock_generation.status.value}"
        else:
            logger.info(
                "Generation lock is active: user_id=%s mode=%s dispatch_mode=%s lock_value=%s generation_id=%s generation_status=%s",
                user_id,
                mode.value if isinstance(mode, Enum) else mode,
                dispatch_mode,
                lock_value,
                lock_generation_id,
                lock_generation.status.value,
            )
            return None

        released = await generation_lock_service.release_generation_lock_by_generation(
            user_id=user_id,
            generation_id=lock_generation_id,
        )
        logger.warning(
            "Stale generation lock cleanup attempted: user_id=%s mode=%s dispatch_mode=%s lock_value=%s stale_reason=%s released=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
            lock_value,
            stale_reason,
            released,
        )
        if not released:
            return None

        recovered_token = await generation_lock_service.acquire_generation_lock(user_id=user_id)
        if recovered_token:
            logger.info(
                "Generation lock recovered after stale cleanup: user_id=%s mode=%s dispatch_mode=%s stale_reason=%s",
                user_id,
                mode.value if isinstance(mode, Enum) else mode,
                dispatch_mode,
                stale_reason,
            )
        return recovered_token

    if not lock_value.startswith("pending:"):
        logger.info(
            "Generation lock has unknown token format: user_id=%s mode=%s dispatch_mode=%s lock_value=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
            lock_value,
        )
        return None

    async with async_session_maker() as session:
        active_generation_stmt = (
            select(Generation.id)
            .where(
                Generation.user_id == user_id,
                Generation.status.in_([GenerationStatus.PENDING, GenerationStatus.PROCESSING]),
            )
            .order_by(Generation.created_at.desc())
            .limit(1)
        )
        active_generation_id = await session.scalar(active_generation_stmt)

    if active_generation_id is not None:
        logger.info(
            "Pending lock appears active: user_id=%s mode=%s dispatch_mode=%s lock_value=%s active_generation_id=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
            lock_value,
            active_generation_id,
        )
        return None

    released_pending = await generation_lock_service.release_generation_lock_by_token(
        user_id=user_id,
        lock_token=lock_value,
    )
    logger.warning(
        "Stale pending lock cleanup attempted: user_id=%s mode=%s dispatch_mode=%s lock_value=%s stale_reason=%s released=%s",
        user_id,
        mode.value if isinstance(mode, Enum) else mode,
        dispatch_mode,
        lock_value,
        "pending_without_active_generation",
        released_pending,
    )
    if not released_pending:
        return None

    recovered_token = await generation_lock_service.acquire_generation_lock(user_id=user_id)
    if recovered_token:
        logger.info(
            "Generation lock recovered after stale pending cleanup: user_id=%s mode=%s dispatch_mode=%s",
            user_id,
            mode.value if isinstance(mode, Enum) else mode,
            dispatch_mode,
        )
    return recovered_token
