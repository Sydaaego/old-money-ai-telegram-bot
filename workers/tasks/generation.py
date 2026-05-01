from __future__ import annotations

import asyncio
import logging
import time
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.notifier import (
    send_generation_balance_update,
    send_generation_failed,
    send_generation_result,
    send_template_feedback_prompt,
)
from app.db.enums import GenerationMode, GenerationStatus
from app.db.models.generation import Generation
from app.db.models.template import Template
from app.db.models.user import User
from app.db.session import AsyncSessionLocal, is_transient_db_error, rollback_safely
from app.services import balance_service, generation_lock_service, generation_service
from app.services.ai import nanobanana_service, openrouter_service, polza_service, stability_service
from app.services.ai.provider_selector import get_active_image_provider
from app.services.exceptions import GenerationAlreadyProcessingError, InsufficientBalanceError
from app.services.prompt_payload import parse_prompt_markers
from app.services.telegram_file_service import download_file_by_file_id
from app.services.template_feedback_service import mark_feedback_prompt_sent, should_prompt_feedback
from app.services.webapp_media_cache import cache_generation_image_from_path, consume_webapp_upload
from app.workers.asyncio_runner import run_async
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
TECH_DOWNLOAD_ERROR_PREFIX = "TECH_DOWNLOAD_ERROR:"
TECH_INTERNAL_ERROR_PREFIX = "TECH_INTERNAL_ERROR:"
PROVIDER_ERROR_PREFIX = "PROVIDER_ERROR:"
PROVIDER_QUOTA_ERROR = f"{PROVIDER_ERROR_PREFIX} quota_exceeded"
PROVIDER_UNAVAILABLE_ERROR = f"{PROVIDER_ERROR_PREFIX} provider_unavailable"
PROVIDER_AUTH_ERROR = f"{PROVIDER_ERROR_PREFIX} auth_failed"
PROVIDER_INVALID_REQUEST_ERROR = f"{PROVIDER_ERROR_PREFIX} invalid_request"
PROVIDER_MODEL_ERROR = f"{PROVIDER_ERROR_PREFIX} no_supported_io_net_image_model"
LEGACY_PROVIDER_TEMPORARY_ERROR = f"{PROVIDER_ERROR_PREFIX} temporary_unavailable"
LEGACY_PROVIDER_AUTH_ERROR = f"{PROVIDER_ERROR_PREFIX} auth_or_config"

MODE_PROMPT_ONLY = "prompt_only"
MODE_EDIT_IMAGE = "edit_image"
MODE_TEMPLATE = "template"
MODE_WEBAPP_TEMPLATE = "webapp_template"
WORKER_TASK_RETRY_MAX = 3
WORKER_PROVIDER_RETRY_MAX = 2
WORKER_PROVIDER_RETRY_BASE_DELAY_SECONDS = 30
WORKER_INFRA_RETRY_BASE_DELAY_SECONDS = 10
WORKER_PROVIDER_TIMEOUT_SECONDS = 60
TRANSIENT_PROVIDER_ERRORS = {
    PROVIDER_UNAVAILABLE_ERROR,
    LEGACY_PROVIDER_TEMPORARY_ERROR,
}


class TransientProviderFailure(RuntimeError):
    pass


class TransientInfrastructureFailure(RuntimeError):
    pass


def _is_transient_infrastructure_error(exc: BaseException) -> bool:
    return is_transient_db_error(exc) or isinstance(
        exc,
        (
            RedisError,
            KombuOperationalError,
            ConnectionError,
            TimeoutError,
        ),
    )


@dataclass(frozen=True, slots=True)
class ParsedPromptPayload:
    source_kind: str | None
    source_reference: str | None
    clean_prompt_text: str | None
    template_slug: str | None
    prompt_template_category: str | None
    prompt_template_id: str | None
    provider_prompt_type: str | None
    flow_origin: str | None
    source_generation_id: int | None


def resolve_worker_generation_mode(*, generation: Generation, parsed_payload: ParsedPromptPayload) -> str:
    if generation.mode == GenerationMode.EDIT:
        return MODE_EDIT_IMAGE
    if generation.mode == GenerationMode.TEMPLATE:
        return MODE_TEMPLATE
    if generation.mode == GenerationMode.PROMPT and parsed_payload.source_kind == "webapp_upload_token":
        return MODE_WEBAPP_TEMPLATE
    return MODE_PROMPT_ONLY


def parse_prompt_payload(prompt_text: str | None) -> ParsedPromptPayload:
    parsed_markers = parse_prompt_markers(prompt_text)
    marker_map = parsed_markers.markers

    source_kind: str | None = None
    source_reference: str | None = None
    if marker_map.get("telegram_file_id"):
        source_kind = "telegram_file_id"
        source_reference = marker_map["telegram_file_id"]
    elif marker_map.get("webapp_upload_token"):
        source_kind = "webapp_upload_token"
        source_reference = marker_map["webapp_upload_token"]

    source_generation_id: int | None = None
    source_generation_raw = str(marker_map.get("source_generation_id") or "").strip()
    if source_generation_raw.isdigit():
        source_generation_id = int(source_generation_raw)

    return ParsedPromptPayload(
        source_kind=source_kind,
        source_reference=source_reference,
        clean_prompt_text=parsed_markers.clean_prompt_text,
        template_slug=marker_map.get("webapp_template_slug"),
        prompt_template_category=marker_map.get("prompt_template_category"),
        prompt_template_id=marker_map.get("prompt_template_id"),
        provider_prompt_type=marker_map.get("provider_prompt_type"),
        flow_origin=marker_map.get("flow_origin"),
        source_generation_id=source_generation_id,
    )


@celery_app.task(name="generation.process", bind=True, max_retries=WORKER_TASK_RETRY_MAX)
def process_generation(self, generation_id: int) -> None:
    retry_attempt = int(getattr(self.request, "retries", 0))
    task_id = getattr(self.request, "id", None)
    started_at = time.monotonic()
    logger.info(
        "Generation task received: task_id=%s generation_id=%s retry_attempt=%s",
        task_id,
        generation_id,
        retry_attempt,
    )
    try:
        run_async(_process_generation_async(generation_id, retry_attempt=retry_attempt))
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.info(
            "Generation task finished: task_id=%s generation_id=%s retry_attempt=%s status=ok elapsed_ms=%s",
            task_id,
            generation_id,
            retry_attempt,
            elapsed_ms,
        )
    except TransientProviderFailure as exc:
        countdown = min(300, WORKER_PROVIDER_RETRY_BASE_DELAY_SECONDS * (2 ** retry_attempt))
        logger.warning(
            "Generation retry scheduled: generation_id=%s retry_attempt=%s countdown_seconds=%s reason=%s",
            generation_id,
            retry_attempt + 1,
            countdown,
            str(exc),
        )
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.warning(
            "Generation task finished: task_id=%s generation_id=%s retry_attempt=%s status=retry elapsed_ms=%s",
            task_id,
            generation_id,
            retry_attempt,
            elapsed_ms,
        )
        raise self.retry(exc=exc, countdown=countdown)
    except TransientInfrastructureFailure as exc:
        countdown = min(300, WORKER_INFRA_RETRY_BASE_DELAY_SECONDS * (2 ** retry_attempt))
        logger.warning(
            "Generation infrastructure retry scheduled: generation_id=%s retry_attempt=%s countdown_seconds=%s reason=%s",
            generation_id,
            retry_attempt + 1,
            countdown,
            str(exc),
        )
        raise self.retry(exc=exc, countdown=countdown)
    except Exception as exc:
        if _is_transient_infrastructure_error(exc):
            countdown = min(300, WORKER_INFRA_RETRY_BASE_DELAY_SECONDS * (2 ** retry_attempt))
            logger.warning(
                "Generation raw infrastructure retry scheduled: generation_id=%s retry_attempt=%s countdown_seconds=%s error_type=%s error=%s",
                generation_id,
                retry_attempt + 1,
                countdown,
                type(exc).__name__,
                str(exc),
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.exception(
            "Unhandled generation worker crash: generation_id=%s retry_attempt=%s",
            generation_id,
            retry_attempt,
        )
        try:
            run_async(
                _recover_unhandled_worker_crash(
                    generation_id=generation_id,
                    crash_detail=str(exc) or type(exc).__name__,
                )
            )
        except Exception:
            logger.exception(
                "Failed to recover generation after unhandled worker crash: generation_id=%s",
                generation_id,
            )
        try:
            released_count = run_async(
                generation_lock_service.release_generation_lock_by_generation_any_user(
                    generation_id=generation_id,
                )
            )
            logger.warning(
                "Emergency generation lock cleanup after worker crash: generation_id=%s released_count=%s",
                generation_id,
                released_count,
            )
        except Exception:
            logger.exception(
                "Emergency generation lock cleanup failed after worker crash: generation_id=%s",
                generation_id,
            )
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.error(
            "Generation task finished: task_id=%s generation_id=%s retry_attempt=%s status=crashed elapsed_ms=%s",
            task_id,
            generation_id,
            retry_attempt,
            elapsed_ms,
        )
        return


async def _process_generation_async(generation_id: int, *, retry_attempt: int = 0) -> None:
    logger.info("Generation worker task started: generation_id=%s", generation_id)

    async with AsyncSessionLocal() as session:
        generation = await session.get(Generation, generation_id)
        if generation is None:
            logger.warning("Generation not found in worker: generation_id=%s", generation_id)
            return

        logger.info(
            "Generation loaded: generation_id=%s user_id=%s mode=%s",
            generation.id,
            generation.user_id,
            generation.mode.value,
        )
        logger.info(
            "Generation pipeline started: generation_id=%s user_id=%s",
            generation.id,
            generation.user_id,
        )

        local_file_path: str | None = None
        local_file_is_temporary = False
        selected_generation_mode: str | None = None
        should_release_generation_lock = False
        try:
            try:
                generation = await generation_service.mark_processing(session=session, generation_id=generation.id)
                should_release_generation_lock = True
            except GenerationAlreadyProcessingError:
                logger.info(
                    "Generation is already processing in another worker instance: generation_id=%s user_id=%s",
                    generation.id,
                    generation.user_id,
                )
                return
            except Exception as exc:
                if _is_transient_infrastructure_error(exc):
                    await rollback_safely(session)
                    logger.warning(
                        "Transient infrastructure failure while marking generation processing: generation_id=%s error_type=%s error=%s",
                        generation_id,
                        type(exc).__name__,
                        str(exc),
                    )
                    raise TransientInfrastructureFailure(str(exc) or type(exc).__name__) from exc
                logger.exception("Failed to mark generation as processing: generation_id=%s", generation_id)
                should_release_generation_lock = True
                fallback_error = f"{TECH_INTERNAL_ERROR_PREFIX} mark_processing failed"
                try:
                    await _mark_failed_and_maybe_refund(
                        session=session,
                        generation_id=generation.id,
                        error_message=fallback_error,
                    )
                except Exception:
                    logger.exception(
                        "Failed to finalize generation after mark_processing failure: generation_id=%s",
                        generation.id,
                    )
                await _notify_failure(
                    session=session,
                    user_id=generation.user_id,
                    generation_id=generation.id,
                    error_message=fallback_error,
                    selected_generation_mode=selected_generation_mode,
                )
                return

            parsed_payload = parse_prompt_payload(generation.prompt_text)
            selected_generation_mode = resolve_worker_generation_mode(
                generation=generation,
                parsed_payload=parsed_payload,
            )
            logger.info(
                "Parsed generation payload: generation_id=%s db_mode=%s selected_generation_mode=%s source_kind=%s has_photo_ref=%s template_slug=%s prompt_len=%s prompt_category=%s template_id=%s provider_prompt_type=%s flow_origin=%s source_generation_id=%s",
                generation.id,
                generation.mode.value,
                selected_generation_mode,
                parsed_payload.source_kind,
                bool(parsed_payload.source_reference),
                parsed_payload.template_slug,
                len(parsed_payload.clean_prompt_text or ""),
                parsed_payload.prompt_template_category,
                parsed_payload.prompt_template_id,
                parsed_payload.provider_prompt_type,
                parsed_payload.flow_origin,
                parsed_payload.source_generation_id,
            )
            if selected_generation_mode == MODE_PROMPT_ONLY:
                logger.info(
                    "Prompt-only worker received task: generation_id=%s user_id=%s prompt_len=%s has_input_image=%s has_template_slug=%s",
                    generation.id,
                    generation.user_id,
                    len(parsed_payload.clean_prompt_text or ""),
                    bool(parsed_payload.source_reference),
                    bool(parsed_payload.template_slug),
                )

            source_loading_enabled = selected_generation_mode in {MODE_EDIT_IMAGE, MODE_WEBAPP_TEMPLATE, MODE_TEMPLATE}
            if parsed_payload.source_reference and not source_loading_enabled:
                logger.warning(
                    "Source marker ignored for prompt-only flow: generation_id=%s user_id=%s selected_generation_mode=%s source_kind=%s",
                    generation.id,
                    generation.user_id,
                    selected_generation_mode,
                    parsed_payload.source_kind,
                )

            if parsed_payload.source_reference and source_loading_enabled:
                if parsed_payload.source_kind == "telegram_file_id":
                    source_reference = str(parsed_payload.source_reference or "").strip()
                    if source_reference.startswith("generation:"):
                        raw_generation_id = source_reference.partition(":")[2].strip()
                        source_generation_id = int(raw_generation_id) if raw_generation_id.isdigit() else None
                        logger.info(
                            "Refine target marker detected: generation_id=%s source_generation_id=%s provider_prompt_type=%s",
                            generation.id,
                            source_generation_id,
                            parsed_payload.provider_prompt_type,
                        )
                        try:
                            if source_generation_id is None:
                                raise ValueError("Invalid generation source marker")
                            source_generation = await session.get(Generation, source_generation_id)
                            if source_generation is None:
                                raise RuntimeError("Source generation not found")
                            if source_generation.user_id != generation.user_id:
                                raise RuntimeError("Source generation belongs to another user")
                            source_output = str(source_generation.output_url or "").strip()
                            if not source_output:
                                raise RuntimeError("Source generation output URL is empty")
                            source_path = Path(source_output)
                            if not source_path.exists() or not source_path.is_file():
                                raise RuntimeError("Source generation output file does not exist")
                            local_file_path = str(source_path)
                            local_file_is_temporary = False
                            logger.info(
                                "Refine source generation resolved: generation_id=%s source_generation_id=%s source_output_path=%s",
                                generation.id,
                                source_generation_id,
                                local_file_path,
                            )
                        except Exception:
                            logger.exception(
                                "Refine source generation resolution failed: generation_id=%s source_reference=%s",
                                generation.id,
                                source_reference,
                            )
                            error_message = f"{TECH_DOWNLOAD_ERROR_PREFIX} failed to load source generation image"
                            try:
                                await _mark_failed_and_maybe_refund(
                                    session=session,
                                    generation_id=generation.id,
                                    error_message=error_message,
                                )
                            except Exception:
                                logger.exception(
                                    "Failed to mark generation as failed after source generation load error: generation_id=%s",
                                    generation.id,
                                )
                            await _notify_failure(
                                session=session,
                                user_id=generation.user_id,
                                generation_id=generation.id,
                                error_message=error_message,
                                selected_generation_mode=selected_generation_mode,
                            )
                            return
                    else:
                        logger.info(
                            "Telegram file download started: generation_id=%s file_id=%s",
                            generation.id,
                            source_reference,
                        )
                        try:
                            # Local temp file is an intermediate step and will be replaced by S3/MinIO storage.
                            local_file_path = await download_file_by_file_id(source_reference)
                            local_file_is_temporary = True
                            logger.info(
                                "Telegram file download succeeded: generation_id=%s file_path=%s",
                                generation.id,
                                local_file_path,
                            )
                        except Exception:
                            logger.exception(
                                "Telegram file download failed: generation_id=%s file_id=%s",
                                generation.id,
                                source_reference,
                            )
                            error_message = f"{TECH_DOWNLOAD_ERROR_PREFIX} failed to download input image"
                            try:
                                await _mark_failed_and_maybe_refund(
                                    session=session,
                                    generation_id=generation.id,
                                    error_message=error_message,
                                )
                            except Exception:
                                logger.exception(
                                    "Failed to mark generation as failed after Telegram download error: generation_id=%s",
                                    generation.id,
                                )
                            await _notify_failure(
                                session=session,
                                user_id=generation.user_id,
                                generation_id=generation.id,
                                error_message=error_message,
                                selected_generation_mode=selected_generation_mode,
                            )
                            return
                elif parsed_payload.source_kind == "webapp_upload_token":
                    logger.info(
                        "WebApp upload resolution started: generation_id=%s upload_token=%s",
                        generation.id,
                        parsed_payload.source_reference,
                    )
                    try:
                        cached_upload = await consume_webapp_upload(parsed_payload.source_reference)
                        if cached_upload is None:
                            raise RuntimeError("Upload token not found in cache")
                        upload_bytes, mime_type = cached_upload
                        local_file_path = _persist_webapp_upload_to_local_file(
                            generation_id=generation.id,
                            upload_bytes=upload_bytes,
                            mime_type=mime_type,
                        )
                        local_file_is_temporary = True
                        logger.info(
                            "WebApp upload resolution succeeded: generation_id=%s file_path=%s",
                            generation.id,
                            local_file_path,
                        )
                    except Exception as exc:
                        if _is_transient_infrastructure_error(exc):
                            await rollback_safely(session)
                            logger.warning(
                                "Transient infrastructure failure while resolving WebApp upload: generation_id=%s error_type=%s error=%s",
                                generation.id,
                                type(exc).__name__,
                                str(exc),
                            )
                            raise TransientInfrastructureFailure(str(exc) or type(exc).__name__) from exc
                        logger.exception(
                            "WebApp upload resolution failed: generation_id=%s upload_token=%s",
                            generation.id,
                            parsed_payload.source_reference,
                        )
                        error_message = f"{TECH_DOWNLOAD_ERROR_PREFIX} failed to load WebApp input image"
                        try:
                            await _mark_failed_and_maybe_refund(
                                session=session,
                                generation_id=generation.id,
                                error_message=error_message,
                            )
                        except Exception:
                            logger.exception(
                                "Failed to mark generation as failed after WebApp upload error: generation_id=%s",
                                generation.id,
                            )
                        await _notify_failure(
                            session=session,
                            user_id=generation.user_id,
                            generation_id=generation.id,
                            error_message=error_message,
                            selected_generation_mode=selected_generation_mode,
                        )
                        return

            logger.info(
                "Calling image provider dispatcher: generation_id=%s db_mode=%s selected_generation_mode=%s has_input_image=%s",
                generation.id,
                generation.mode.value,
                selected_generation_mode,
                bool(local_file_path),
            )
            if selected_generation_mode == MODE_PROMPT_ONLY:
                logger.info(
                    "Prompt-only provider request started: generation_id=%s provider_mode=%s has_input_image=%s has_template_slug=%s",
                    generation.id,
                    selected_generation_mode,
                    bool(local_file_path),
                    bool(parsed_payload.template_slug),
                )
            try:
                provider_result = await asyncio.wait_for(
                    _call_provider(
                        session=session,
                        generation=generation,
                        selected_generation_mode=selected_generation_mode,
                        clean_prompt_text=parsed_payload.clean_prompt_text,
                        local_file_path=local_file_path,
                    ),
                    timeout=WORKER_PROVIDER_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                provider_result = {
                    "success": False,
                    "output_url": None,
                    "error_message": PROVIDER_UNAVAILABLE_ERROR,
                    "provider": None,
                    "model_name": generation.model_name.value,
                    "provider_status": "TIMEOUT",
                    "raw_error_summary": f"provider call timeout after {WORKER_PROVIDER_TIMEOUT_SECONDS}s",
                    "provider_reached": False,
                }
                logger.warning(
                    "Provider request timed out: generation_id=%s user_id=%s timeout_seconds=%s",
                    generation.id,
                    generation.user_id,
                    WORKER_PROVIDER_TIMEOUT_SECONDS,
                )
            logger.info(
                "Provider response received: generation_id=%s user_id=%s success=%s provider_status=%s",
                generation.id,
                generation.user_id,
                bool(provider_result.get("success")),
                provider_result.get("provider_status"),
            )
            if selected_generation_mode == MODE_PROMPT_ONLY:
                logger.info(
                    "Prompt-only provider request finished: generation_id=%s success=%s provider=%s model=%s provider_status=%s",
                    generation.id,
                    bool(provider_result.get("success")),
                    provider_result.get("provider"),
                    provider_result.get("model_name"),
                    provider_result.get("provider_status"),
                )

            if provider_result.get("success"):
                output_url = provider_result.get("output_url") or "stub://nanobanana/output"
                try:
                    cached_for_webapp = await cache_generation_image_from_path(
                        generation_id=generation.id,
                        image_path=output_url,
                    )
                except Exception:
                    cached_for_webapp = False
                    logger.exception(
                        "Failed to cache generation image for WebApp: generation_id=%s output_url=%s",
                        generation.id,
                        output_url,
                    )
                logger.info(
                    "Generation image cache status: generation_id=%s cached=%s output_url=%s",
                    generation.id,
                    cached_for_webapp,
                    output_url,
                )
                try:
                    await generation_service.mark_completed(
                        session=session,
                        generation_id=generation.id,
                        output_url=output_url,
                        internal_cost_rub=None,
                    )
                except InsufficientBalanceError:
                    logger.warning(
                        "Generation completed by provider but debit failed: generation_id=%s user_id=%s credits_deducted=%s",
                        generation.id,
                        generation.user_id,
                        False,
                    )
                    await _mark_failed_and_maybe_refund(
                        session=session,
                        generation_id=generation.id,
                        error_message=PROVIDER_INVALID_REQUEST_ERROR,
                    )
                    await _notify_failure(
                        session=session,
                        user_id=generation.user_id,
                        generation_id=generation.id,
                        error_message=PROVIDER_INVALID_REQUEST_ERROR,
                        selected_generation_mode=selected_generation_mode,
                    )
                    return
                logger.info(
                    "Generation completed successfully: generation_id=%s output_url=%s credits_deducted=%s",
                    generation.id,
                    output_url,
                    True,
                )
                logger.info(
                    "Generation result saved: generation_id=%s user_id=%s output_url=%s",
                    generation.id,
                    generation.user_id,
                    output_url,
                )
                await _notify_success(
                    session=session,
                    user_id=generation.user_id,
                    generation_id=generation.id,
                    output_url=output_url,
                    selected_generation_mode=selected_generation_mode,
                )
                return

            error_message = _normalize_provider_error_message(provider_result.get("error_message"))
            provider_name = str(provider_result.get("provider") or generation.provider.value)
            model_name = str(provider_result.get("model_name") or generation.model_name.value)
            provider_status = str(provider_result.get("provider_status") or "UNKNOWN")
            raw_error_summary = str(provider_result.get("raw_error_summary") or "generation failed to complete")
            provider_reached = bool(provider_result.get("provider_reached"))
            if error_message in TRANSIENT_PROVIDER_ERRORS and retry_attempt < WORKER_PROVIDER_RETRY_MAX:
                await _mark_generation_pending_for_retry(
                    session=session,
                    generation_id=generation.id,
                    error_message=error_message,
                )
                raise TransientProviderFailure(error_message)
            await _mark_failed_and_maybe_refund(
                session=session,
                generation_id=generation.id,
                error_message=error_message,
            )
            logger.error(
                "Provider generation failed: generation_id=%s provider=%s model=%s provider_status=%s provider_reached=%s raw_error=%s credits_deducted=%s stored_error=%s",
                generation.id,
                provider_name,
                model_name,
                provider_status,
                provider_reached,
                raw_error_summary,
                False,
                error_message,
            )
            await _notify_failure(
                session=session,
                user_id=generation.user_id,
                generation_id=generation.id,
                error_message=error_message,
                selected_generation_mode=selected_generation_mode,
            )
        except TransientProviderFailure:
            raise
        except Exception as exc:
            if _is_transient_infrastructure_error(exc):
                await rollback_safely(session)
                logger.warning(
                    "Transient infrastructure failure in generation worker: generation_id=%s error_type=%s error=%s",
                    generation.id,
                    type(exc).__name__,
                    str(exc),
                )
                raise TransientInfrastructureFailure(str(exc) or type(exc).__name__) from exc
            logger.exception("Unexpected worker failure: generation_id=%s", generation.id)
            fallback_error = f"{TECH_INTERNAL_ERROR_PREFIX} unexpected exception"
            try:
                await _mark_failed_and_maybe_refund(
                    session=session,
                    generation_id=generation.id,
                    error_message=fallback_error,
                )
                logger.error(
                    "Generation marked failed after exception: generation_id=%s credits_deducted=%s",
                    generation.id,
                    False,
                )
            except Exception:
                logger.exception("Failed to mark generation as failed: generation_id=%s", generation.id)
            await _notify_failure(
                session=session,
                user_id=generation.user_id,
                generation_id=generation.id,
                error_message=fallback_error,
                selected_generation_mode=selected_generation_mode,
            )
        finally:
            if local_file_path and local_file_is_temporary:
                _cleanup_local_file(local_file_path=local_file_path, generation_id=generation.id)
            if should_release_generation_lock:
                await _release_generation_lock(user_id=generation.user_id, generation_id=generation.id)


async def _call_provider(
    *,
    session: AsyncSession,
    generation: Generation,
    selected_generation_mode: str,
    clean_prompt_text: str | None,
    local_file_path: str | None,
) -> dict[str, object]:
    effective_local_file_path = local_file_path
    if selected_generation_mode == MODE_PROMPT_ONLY and local_file_path:
        logger.warning(
            "Input image ignored for prompt-only mode: generation_id=%s db_mode=%s selected_generation_mode=%s has_input_image=%s",
            generation.id,
            generation.mode.value,
            selected_generation_mode,
            True,
        )
        effective_local_file_path = None

    provider_selection = get_active_image_provider(
        fallback_provider=generation.provider.value,
        fallback_model_name=generation.model_name.value,
    )
    selected_provider = provider_selection.provider or "none"
    logger.info(
        "Image provider selection: generation_id=%s db_mode=%s selected_generation_mode=%s OPENROUTER_ENABLED=%s has_openrouter_key=%s openrouter_base_url=%s has_openrouter_base_url=%s POLZA_ENABLED=%s has_polza_key=%s polza_base_url=%s has_polza_base_url=%s STABILITY_ENABLED=%s has_stability_key=%s NANO_BANANA_ENABLED=%s has_gemini_key=%s selected_provider=%s selected_model=%s has_input_image=%s",
        generation.id,
        generation.mode.value,
        selected_generation_mode,
        provider_selection.openrouter_enabled,
        provider_selection.has_openrouter_key,
        provider_selection.openrouter_base_url,
        provider_selection.has_openrouter_base_url,
        provider_selection.polza_enabled,
        provider_selection.has_polza_key,
        provider_selection.polza_base_url,
        provider_selection.has_polza_base_url,
        provider_selection.stability_enabled,
        provider_selection.has_stability_key,
        provider_selection.nano_banana_enabled,
        provider_selection.has_gemini_key,
        selected_provider,
        provider_selection.model_name,
        bool(effective_local_file_path),
    )

    if provider_selection.error_result is not None:
        logger.warning(
            "Image provider selection failed: generation_id=%s db_mode=%s selected_generation_mode=%s selected_provider=%s selected_model=%s has_input_image=%s",
            generation.id,
            generation.mode.value,
            selected_generation_mode,
            selected_provider,
            provider_selection.model_name,
            bool(effective_local_file_path),
        )
        return provider_selection.error_result

    logger.info(
        "Provider request start: generation_id=%s db_mode=%s selected_generation_mode=%s selected_provider=%s selected_model=%s has_input_image=%s",
        generation.id,
        generation.mode.value,
        selected_generation_mode,
        selected_provider,
        provider_selection.model_name,
        bool(effective_local_file_path),
    )

    provider_result: dict[str, object]
    provider_function_name = "none"
    if selected_generation_mode == MODE_PROMPT_ONLY:
        if provider_selection.provider == "openrouter":
            provider_function_name = "openrouter.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                False,
                provider_function_name,
            )
            provider_result = await openrouter_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=None,
            )
        elif provider_selection.provider == "polza":
            provider_function_name = "polza.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                False,
                provider_function_name,
            )
            provider_result = await polza_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=None,
            )
        elif provider_selection.provider == "stability":
            provider_function_name = "stability.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                False,
                provider_function_name,
            )
            provider_result = await stability_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=None,
            )
        else:
            provider_function_name = "nanobanana.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                False,
                provider_function_name,
            )
            provider_result = await nanobanana_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=None,
            )
    elif selected_generation_mode == MODE_WEBAPP_TEMPLATE:
        if provider_selection.provider == "openrouter":
            provider_function_name = "openrouter.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await openrouter_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "polza":
            provider_function_name = "polza.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await polza_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "stability":
            provider_function_name = "stability.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await stability_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        else:
            provider_function_name = "nanobanana.generate_from_prompt"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await nanobanana_service.generate_from_prompt(
                prompt_text=clean_prompt_text or "",
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
    elif selected_generation_mode == MODE_TEMPLATE:
        template_slug = str(generation.template_id or "template")
        if generation.template_id is not None:
            template = await session.get(Template, generation.template_id)
            if template is not None:
                template_slug = template.slug
        if provider_selection.provider == "openrouter":
            provider_function_name = "openrouter.generate_from_template"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await openrouter_service.generate_from_template(
                template_slug=template_slug,
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "polza":
            provider_function_name = "polza.generate_from_template"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await polza_service.generate_from_template(
                template_slug=template_slug,
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "stability":
            provider_function_name = "stability.generate_from_template"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await stability_service.generate_from_template(
                template_slug=template_slug,
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
        else:
            provider_function_name = "nanobanana.generate_from_template"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                bool(effective_local_file_path),
                provider_function_name,
            )
            provider_result = await nanobanana_service.generate_from_template(
                template_slug=template_slug,
                input_count=generation.input_count,
                local_file_path=effective_local_file_path,
            )
    elif selected_generation_mode == MODE_EDIT_IMAGE:
        if not effective_local_file_path:
            provider_function_name = "edit_image(validation)"
            provider_result = {
                "success": False,
                "output_url": None,
                "error_message": f"{PROVIDER_ERROR_PREFIX} invalid_request",
                "provider": selected_provider,
                "model_name": provider_selection.model_name,
                "provider_status": "INVALID_REQUEST",
                "raw_error_summary": "Missing source image reference for edit mode.",
                "provider_reached": False,
            }
        elif provider_selection.provider == "openrouter":
            provider_function_name = "openrouter.edit_image"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                True,
                provider_function_name,
            )
            provider_result = await openrouter_service.edit_image(
                source_url=effective_local_file_path,
                prompt_text=clean_prompt_text,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "polza":
            provider_function_name = "polza.edit_image"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                True,
                provider_function_name,
            )
            provider_result = await polza_service.edit_image(
                source_url=effective_local_file_path,
                prompt_text=clean_prompt_text,
                local_file_path=effective_local_file_path,
            )
        elif provider_selection.provider == "stability":
            provider_function_name = "stability.edit_image"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                True,
                provider_function_name,
            )
            provider_result = await stability_service.edit_image(
                source_url=effective_local_file_path,
                prompt_text=clean_prompt_text,
                local_file_path=effective_local_file_path,
            )
        else:
            provider_function_name = "nanobanana.edit_image"
            logger.info(
                "Provider function called: generation_id=%s selected_generation_mode=%s has_input_image=%s provider_function=%s",
                generation.id,
                selected_generation_mode,
                True,
                provider_function_name,
            )
            provider_result = await nanobanana_service.edit_image(
                source_url=effective_local_file_path,
                prompt_text=clean_prompt_text,
                local_file_path=effective_local_file_path,
            )
    else:
        provider_function_name = "unsupported_mode(validation)"
        provider_result = {
            "success": False,
            "output_url": None,
            "error_message": f"{PROVIDER_ERROR_PREFIX} invalid_request",
            "provider": selected_provider,
            "model_name": provider_selection.model_name,
            "provider_status": "UNSUPPORTED_MODE",
            "raw_error_summary": "Unsupported generation mode.",
            "provider_reached": False,
        }

    if provider_result.get("success"):
        logger.info(
            "Provider request success: generation_id=%s db_mode=%s selected_generation_mode=%s selected_provider=%s selected_model=%s has_input_image=%s provider_function=%s output_path=%s",
            generation.id,
            generation.mode.value,
            selected_generation_mode,
            selected_provider,
            provider_selection.model_name,
            bool(effective_local_file_path),
            provider_function_name,
            provider_result.get("output_url"),
        )
    else:
        logger.warning(
            "Provider request failed: generation_id=%s db_mode=%s selected_generation_mode=%s selected_provider=%s selected_model=%s has_input_image=%s provider_function=%s output_path=%s provider_status=%s raw_error=%s",
            generation.id,
            generation.mode.value,
            selected_generation_mode,
            selected_provider,
            provider_selection.model_name,
            bool(effective_local_file_path),
            provider_function_name,
            provider_result.get("output_url"),
            provider_result.get("provider_status"),
            provider_result.get("raw_error_summary"),
        )
    return provider_result


def _persist_webapp_upload_to_local_file(*, generation_id: int, upload_bytes: bytes, mime_type: str) -> str:
    extension = ".jpg"
    lowered_mime = (mime_type or "").lower()
    if "png" in lowered_mime:
        extension = ".png"
    elif "webp" in lowered_mime:
        extension = ".webp"
    elif "gif" in lowered_mime:
        extension = ".gif"

    upload_root = Path(tempfile.gettempdir()) / "business_bot2" / "webapp_uploads"
    upload_root.mkdir(parents=True, exist_ok=True)
    output_path = upload_root / f"gen_{generation_id}_{uuid4().hex}{extension}"
    output_path.write_bytes(upload_bytes)
    return str(output_path)


def _cleanup_local_file(*, local_file_path: str, generation_id: int) -> None:
    try:
        Path(local_file_path).unlink(missing_ok=True)
        logger.debug("Temporary local file removed: generation_id=%s path=%s", generation_id, local_file_path)
    except Exception:
        logger.warning(
            "Failed to remove temporary local file: generation_id=%s path=%s",
            generation_id,
            local_file_path,
            exc_info=True,
        )


async def _release_generation_lock(*, user_id: int, generation_id: int) -> None:
    try:
        released = await generation_lock_service.release_generation_lock_by_generation(
            user_id=user_id,
            generation_id=generation_id,
        )
        logger.info(
            "Generation lock release attempted: user_id=%s generation_id=%s released=%s",
            user_id,
            generation_id,
            released,
        )
    except Exception:
        logger.exception(
            "Failed to release generation lock in worker: user_id=%s generation_id=%s",
            user_id,
            generation_id,
        )


async def _notify_success(
    *,
    session: AsyncSession,
    user_id: int,
    generation_id: int,
    output_url: str,
    selected_generation_mode: str | None = None,
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        logger.warning(
            "Skipping success notification: user not found user_id=%s generation_id=%s",
            user_id,
            generation_id,
        )
        return

    # Telegram notifications are best-effort and must not affect final DB state.
    try:
        sent = await send_generation_result(telegram_id=user.telegram_id, output_url=output_url)
    except Exception:
        logger.exception(
            "Unexpected notifier error on success path: generation_id=%s telegram_id=%s",
            generation_id,
            user.telegram_id,
        )
        return
    if sent:
        logger.info("Telegram success notification sent: generation_id=%s telegram_id=%s", generation_id, user.telegram_id)
        if selected_generation_mode == MODE_PROMPT_ONLY:
            logger.info(
                "Prompt-only Telegram notification sent: generation_id=%s telegram_id=%s notification=success",
                generation_id,
                user.telegram_id,
            )
        try:
            current_balance = await balance_service.get_balance(session=session, user_id=user_id)
            await send_generation_balance_update(
                telegram_id=user.telegram_id,
                balance=current_balance,
            )
            logger.info(
                "Telegram balance notification sent after generation success: generation_id=%s telegram_id=%s balance=%s",
                generation_id,
                user.telegram_id,
                current_balance,
            )
        except Exception:
            logger.exception(
                "Failed to send balance notification after generation success: generation_id=%s telegram_id=%s",
                generation_id,
                user.telegram_id,
            )
        try:
            should_prompt = await should_prompt_feedback(
                session=session,
                user_id=user_id,
                telegram_id=user.telegram_id,
            )
            if should_prompt:
                prompted = await send_template_feedback_prompt(telegram_id=user.telegram_id)
                if prompted:
                    await mark_feedback_prompt_sent(telegram_id=user.telegram_id)
                    logger.info(
                        "Template feedback prompt sent: generation_id=%s telegram_id=%s",
                        generation_id,
                        user.telegram_id,
                    )
        except Exception:
            logger.exception(
                "Template feedback prompt flow failed: generation_id=%s telegram_id=%s",
                generation_id,
                user.telegram_id,
            )
    else:
        logger.warning(
            "Telegram success notification was not sent: generation_id=%s telegram_id=%s",
            generation_id,
            user.telegram_id,
        )


async def _notify_failure(
    *,
    session: AsyncSession,
    user_id: int,
    generation_id: int,
    error_message: str,
    selected_generation_mode: str | None = None,
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        logger.warning(
            "Skipping failure notification: user not found user_id=%s generation_id=%s",
            user_id,
            generation_id,
        )
        return

    # Telegram notifications are best-effort and must not affect final DB state.
    user_text = _map_failure_message_for_user(error_message)
    try:
        sent = await send_generation_failed(telegram_id=user.telegram_id, error_message=user_text)
    except Exception:
        logger.exception(
            "Unexpected notifier error on failure path: generation_id=%s telegram_id=%s",
            generation_id,
            user.telegram_id,
        )
        return
    if sent:
        logger.info("Telegram failure notification sent: generation_id=%s telegram_id=%s", generation_id, user.telegram_id)
        if selected_generation_mode == MODE_PROMPT_ONLY:
            logger.info(
                "Prompt-only Telegram notification sent: generation_id=%s telegram_id=%s notification=failure",
                generation_id,
                user.telegram_id,
            )
    else:
        logger.warning(
            "Telegram failure notification was not sent: generation_id=%s telegram_id=%s",
            generation_id,
            user.telegram_id,
        )


def _normalize_provider_error_message(error_message: object) -> str:
    normalized = str(error_message or "").strip()
    if not normalized:
        return f"{PROVIDER_ERROR_PREFIX} request_failed"
    if normalized.startswith(PROVIDER_ERROR_PREFIX):
        return normalized
    return f"{PROVIDER_ERROR_PREFIX} request_failed"


async def _mark_generation_pending_for_retry(
    *,
    session: AsyncSession,
    generation_id: int,
    error_message: str,
) -> None:
    generation = await session.get(Generation, generation_id)
    if generation is None:
        return
    generation.status = GenerationStatus.PENDING
    generation.error_message = error_message
    generation.completed_at = None
    await session.commit()


async def _mark_failed_and_maybe_refund(
    *,
    session: AsyncSession,
    generation_id: int,
    error_message: str,
) -> None:
    await generation_service.mark_failed(
        session=session,
        generation_id=generation_id,
        error_message=error_message,
    )
    try:
        refunded = await generation_service.refund_generation_if_needed(
            session=session,
            generation_id=generation_id,
            comment=f"Auto-refund after failed generation_id={generation_id}",
        )
        logger.info(
            "Failed generation refund check: generation_id=%s refunded=%s error_message=%s",
            generation_id,
            refunded,
            error_message,
        )
    except Exception:
        logger.exception(
            "Failed generation refund check failed: generation_id=%s error_message=%s",
            generation_id,
            error_message,
        )


async def _recover_unhandled_worker_crash(*, generation_id: int, crash_detail: str) -> None:
    fallback_error = f"{TECH_INTERNAL_ERROR_PREFIX} worker crash: {crash_detail[:200]}"
    async with AsyncSessionLocal() as session:
        generation = await session.get(Generation, generation_id)
        if generation is None:
            logger.warning(
                "Crash recovery skipped: generation not found generation_id=%s",
                generation_id,
            )
            return

        selected_generation_mode = resolve_worker_generation_mode(
            generation=generation,
            parsed_payload=parse_prompt_payload(generation.prompt_text),
        )

        if generation.status not in (GenerationStatus.COMPLETED, GenerationStatus.FAILED):
            try:
                await _mark_failed_and_maybe_refund(
                    session=session,
                    generation_id=generation.id,
                    error_message=fallback_error,
                )
                logger.error(
                    "Generation marked failed by crash recovery: generation_id=%s user_id=%s status_before=%s",
                    generation.id,
                    generation.user_id,
                    generation.status.value,
                )
            except Exception:
                logger.exception(
                    "Crash recovery failed to mark generation as failed: generation_id=%s",
                    generation.id,
                )

        await _notify_failure(
            session=session,
            user_id=generation.user_id,
            generation_id=generation.id,
            error_message=fallback_error,
            selected_generation_mode=selected_generation_mode,
        )
        await _release_generation_lock(
            user_id=generation.user_id,
            generation_id=generation.id,
        )


def _map_failure_message_for_user(error_message: str) -> str:
    _ = error_message
    return (
        "Не удалось выполнить генерацию.\n"
        "Мы вернули генерацию на баланс, попробуй другой запрос."
    )
