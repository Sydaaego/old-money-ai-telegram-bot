from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping, Sequence, TypedDict
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PIL import Image

from app.core.config import get_settings
from app.db.enums import GenerationModelName, GenerationProvider

logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("/tmp/business_bot/generated")
DEFAULT_IO_NET_BASE_URL = "https://api.intelligence.io.solutions/api/v1/"
IO_NET_PROVIDER_NAME = "io_net"
NANOBANANA_PROVIDER_REQUEST_TIMEOUT_SECONDS = 60
NANOBANANA_RESPONSE_PARSE_TIMEOUT_SECONDS = 20

QUOTA_EXCEEDED_ERROR = "PROVIDER_ERROR: quota_exceeded"
MODEL_DISCOVERY_ERROR = "PROVIDER_ERROR: no_supported_io_net_image_model"
PROVIDER_UNAVAILABLE_ERROR = "PROVIDER_ERROR: provider_unavailable"
INVALID_REQUEST_ERROR = "PROVIDER_ERROR: invalid_request"
AUTH_FAILED_ERROR = "PROVIDER_ERROR: auth_failed"


class NanoBananaResult(TypedDict):
    success: bool
    output_url: str | None
    error_message: str | None
    provider: str
    model_name: str
    provider_status: str | None
    raw_error_summary: str | None
    provider_reached: bool


@dataclass(slots=True)
class ProviderFailure:
    error_message: str
    provider_status: str | None
    raw_error_summary: str | None
    provider_reached: bool


class IoNetProviderError(RuntimeError):
    def __init__(
        self,
        error_message: str,
        *,
        provider_status: str | None,
        raw_error_summary: str | None,
        provider_reached: bool,
        model_name: str | None = None,
    ) -> None:
        super().__init__(raw_error_summary or error_message)
        self.error_message = error_message
        self.provider_status = provider_status
        self.raw_error_summary = raw_error_summary
        self.provider_reached = provider_reached
        self.model_name = model_name or ""


async def generate_from_prompt(
    *,
    prompt_text: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> NanoBananaResult:
    _ = input_count
    return await _run_generation(
        prompt_text=prompt_text,
        local_file_path=local_file_path,
        mode="prompt",
    )


async def generate_from_template(
    *,
    template_slug: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> NanoBananaResult:
    _ = input_count
    prompt = f"Apply style: {template_slug}"
    return await _run_generation(
        prompt_text=prompt,
        local_file_path=local_file_path,
        mode="template",
    )


async def edit_image(
    *,
    source_url: str | None = None,
    prompt_text: str | None = None,
    local_file_path: str | None = None,
) -> NanoBananaResult:
    source_path = local_file_path or source_url
    if not source_path:
        return _failure_result(
            INVALID_REQUEST_ERROR,
            provider_status="INVALID_REQUEST",
            raw_error_summary="source image is required",
            provider_reached=False,
            provider=GenerationProvider.NANOBANANA.value,
            model_name=GenerationModelName.NANO_BANANA_PRO.value,
        )

    return await _run_generation(
        prompt_text=prompt_text or "Edit image",
        local_file_path=source_path,
        mode="edit",
    )


async def _run_generation(
    *,
    prompt_text: str,
    local_file_path: str | None,
    mode: str,
) -> NanoBananaResult:
    settings = get_settings()
    has_stability_key = bool((settings.stability_api_key or "").strip())
    has_gemini_key = bool((settings.nano_banana_api_key or "").strip())
    selected_model = (
        (settings.nano_banana_model or GenerationModelName.NANO_BANANA_PRO.value).strip()
        or GenerationModelName.NANO_BANANA_PRO.value
    )
    logger.info(
        "Image provider execution: mode=%s STABILITY_ENABLED=%s has_stability_key=%s has_gemini_key=%s selected_provider=%s selected_model=%s has_local_file=%s",
        mode,
        settings.stability_enabled,
        has_stability_key,
        has_gemini_key,
        "gemini",
        selected_model,
        bool(local_file_path),
    )

    if not has_gemini_key:
        return _failure_result(
            AUTH_FAILED_ERROR,
            provider_status="CONFIG_ERROR",
            raw_error_summary="GEMINI (NANO_BANANA_API_KEY) is not configured",
            provider_reached=False,
            provider=GenerationProvider.NANOBANANA.value,
            model_name=selected_model,
        )

    return await _run_gemini_generation(
        prompt_text=prompt_text,
        local_file_path=local_file_path,
        mode=mode,
        selected_model=selected_model,
    )


async def _run_gemini_generation(
    *,
    prompt_text: str,
    local_file_path: str | None,
    mode: str,
    selected_model: str,
) -> NanoBananaResult:
    settings = get_settings()
    logger.info(
        "Nano Banana request start: mode=%s model=%s has_local_file=%s",
        mode,
        selected_model,
        bool(local_file_path),
    )

    try:
        contents: list[Any] = [prompt_text.strip() or "Generate image"]
        if local_file_path:
            image = await asyncio.to_thread(_open_image_copy, local_file_path)
            contents.append(image)

        response = await asyncio.wait_for(
            asyncio.to_thread(
                _call_gemini_sync,
                settings.nano_banana_api_key,
                selected_model,
                contents,
            ),
            timeout=NANOBANANA_PROVIDER_REQUEST_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        failure = _classify_gemini_failure(exc)
        logger.warning(
            "Nano Banana request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            provider=GenerationProvider.NANOBANANA.value,
            model_name=selected_model,
        )

    image_bytes = _extract_gemini_image_bytes(response)
    if not image_bytes:
        failure = ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status="INVALID_PROVIDER_RESPONSE",
            raw_error_summary="no image returned by provider",
            provider_reached=True,
        )
        logger.warning(
            "Nano Banana request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            provider=GenerationProvider.NANOBANANA.value,
            model_name=selected_model,
        )

    output_path = await asyncio.to_thread(_save_output_image, image_bytes)
    logger.info(
        "Nano Banana request success: mode=%s model=%s output_path=%s",
        mode,
        selected_model,
        output_path,
    )
    return _success_result(
        output_path,
        provider=GenerationProvider.NANOBANANA.value,
        model_name=selected_model,
    )


async def _run_io_net_generation(
    *,
    prompt_text: str,
    local_file_path: str | None,
    mode: str,
    selected_model: str,
    supports_edits: bool,
) -> NanoBananaResult:
    settings = get_settings()
    uses_edit_endpoint = bool(local_file_path)
    if uses_edit_endpoint and not supports_edits:
        failure = ProviderFailure(
            error_message=INVALID_REQUEST_ERROR,
            provider_status="EDIT_NOT_SUPPORTED",
            raw_error_summary=f"Selected io.net model does not advertise image edit support: {selected_model}",
            provider_reached=False,
        )
        logger.warning(
            "io.net request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            provider=IO_NET_PROVIDER_NAME,
            model_name=selected_model,
        )

    logger.info(
        "io.net provider request start: mode=%s model=%s has_local_file=%s operation=%s",
        mode,
        selected_model,
        bool(local_file_path),
        "edit" if uses_edit_endpoint else "generate",
    )

    try:
        response = await asyncio.wait_for(
            asyncio.to_thread(
                _call_io_net_sync,
                settings.io_net_api_key,
                settings.io_net_base_url,
                selected_model,
                prompt_text.strip() or "Generate image",
                local_file_path,
            ),
            timeout=NANOBANANA_PROVIDER_REQUEST_TIMEOUT_SECONDS,
        )
        image_bytes = await asyncio.wait_for(
            asyncio.to_thread(_extract_openai_image_bytes, response),
            timeout=NANOBANANA_RESPONSE_PARSE_TIMEOUT_SECONDS,
        )
    except IoNetProviderError as exc:
        logger.warning(
            "io.net request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            exc.error_message,
            exc.provider_status,
            exc.provider_reached,
            exc.raw_error_summary,
        )
        return _failure_result(
            exc.error_message,
            provider_status=exc.provider_status,
            raw_error_summary=exc.raw_error_summary,
            provider_reached=exc.provider_reached,
            provider=IO_NET_PROVIDER_NAME,
            model_name=selected_model,
        )
    except Exception as exc:
        failure = _classify_io_net_failure(exc)
        logger.warning(
            "io.net request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            provider=IO_NET_PROVIDER_NAME,
            model_name=selected_model,
        )

    if not image_bytes:
        failure = ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status="INVALID_PROVIDER_RESPONSE",
            raw_error_summary="no image returned by provider",
            provider_reached=True,
        )
        logger.warning(
            "io.net request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            provider=IO_NET_PROVIDER_NAME,
            model_name=selected_model,
        )

    output_path = await asyncio.to_thread(_save_output_image, image_bytes)
    logger.info(
        "io.net provider request success: mode=%s model=%s output_path=%s",
        mode,
        selected_model,
        output_path,
    )
    return _success_result(
        output_path,
        provider=IO_NET_PROVIDER_NAME,
        model_name=selected_model,
    )


def _call_gemini_sync(api_key: str, model: str, contents: list[Any]) -> Any:
    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    return client.models.generate_content(
        model=model,
        contents=contents,
    )


def _call_io_net_sync(
    api_key: str,
    base_url: str,
    model: str,
    prompt_text: str,
    local_file_path: str | None,
) -> Any:
    client = _build_io_net_client(api_key=api_key, base_url=base_url)
    try:
        if local_file_path:
            with Path(local_file_path).open("rb") as image_file:
                return client.images.edit(
                    model=model,
                    prompt=prompt_text,
                    image=image_file,
                )
        return client.images.generate(
            model=model,
            prompt=prompt_text,
        )
    except Exception as exc:
        raise _as_io_net_provider_error(exc, model_name=model) from exc


def _build_io_net_client(*, api_key: str, base_url: str) -> Any:
    from openai import OpenAI

    return OpenAI(
        api_key=api_key,
        base_url=_normalize_io_net_base_url(base_url),
        timeout=NANOBANANA_PROVIDER_REQUEST_TIMEOUT_SECONDS,
        max_retries=0,
    )


def list_io_net_models(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    resolved_api_key = (api_key or settings.io_net_api_key).strip()
    resolved_base_url = base_url or settings.io_net_base_url
    if not resolved_api_key:
        raise IoNetProviderError(
            AUTH_FAILED_ERROR,
            provider_status="CONFIG_ERROR",
            raw_error_summary="IO_NET_API_KEY is not configured",
            provider_reached=False,
            model_name=settings.io_net_image_model or "",
        )

    logger.info("io.net model discovery start: base_url=%s", _normalize_io_net_base_url(resolved_base_url))
    try:
        models_page = _build_io_net_client(
            api_key=resolved_api_key,
            base_url=resolved_base_url,
        ).models.list()
    except Exception as exc:
        failure = _as_io_net_provider_error(exc)
        logger.warning(
            "io.net model discovery failure: error=%s provider_status=%s provider_reached=%s detail=%s",
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
        )
        raise failure from exc

    models = [_serialize_io_net_model(item) for item in getattr(models_page, "data", []) or []]
    logger.info("io.net model discovery success: count=%s", len(models))
    return models


def select_best_io_net_image_model(
    models: Sequence[Mapping[str, Any]],
    *,
    override_model: str | None = None,
) -> str:
    settings = get_settings()
    override = (override_model or settings.io_net_image_model or "").strip()

    if override:
        for model in models:
            model_id = str(model.get("id") or "").strip()
            if model_id == override:
                logger.info("io.net selected configured model: model=%s", override)
                return override
        raise IoNetProviderError(
            MODEL_DISCOVERY_ERROR,
            provider_status="MODEL_NOT_FOUND",
            raw_error_summary=f"Configured io.net image model is not present in /models: {override}",
            provider_reached=True,
            model_name=override,
        )

    ranked_models = sorted(
        (
            (_score_io_net_image_model(model), str(model.get("id") or "").strip())
            for model in models
            if str(model.get("id") or "").strip()
        ),
        reverse=True,
    )
    best_score, best_model = ranked_models[0] if ranked_models else (0, "")
    if best_score <= 0 or not best_model:
        raise IoNetProviderError(
            MODEL_DISCOVERY_ERROR,
            provider_status="NO_SUPPORTED_IMAGE_MODEL",
            raw_error_summary="No suitable io.net image model was discovered from /models",
            provider_reached=True,
            model_name="",
        )

    logger.info("io.net selected discovered model: model=%s score=%s", best_model, best_score)
    return best_model


def _open_image_copy(local_file_path: str) -> Image.Image:
    with Image.open(local_file_path) as image:
        return image.copy()


def _extract_gemini_image_bytes(response: Any) -> bytes | None:
    candidates = getattr(response, "candidates", None) or []
    if candidates:
        candidate_parts = getattr(candidates[0].content, "parts", None) or []
        for part in candidate_parts:
            data = _extract_inline_data(part)
            if data:
                return data

    response_parts = getattr(response, "parts", None) or []
    for part in response_parts:
        data = _extract_inline_data(part)
        if data:
            return data

    return None


def _extract_openai_image_bytes(response: Any) -> bytes | None:
    items = getattr(response, "data", None) or []
    for item in items:
        b64_data = _value_from_mapping_or_attr(item, "b64_json")
        if isinstance(b64_data, str) and b64_data.strip():
            return base64.b64decode(b64_data)

        url = _value_from_mapping_or_attr(item, "url")
        if isinstance(url, str) and url.strip():
            try:
                return _download_binary(url)
            except Exception as exc:
                raise IoNetProviderError(
                    PROVIDER_UNAVAILABLE_ERROR,
                    provider_status="IMAGE_DOWNLOAD_FAILED",
                    raw_error_summary=_summarize_provider_error(exc),
                    provider_reached=True,
                ) from exc

    return None


def _extract_inline_data(part: Any) -> bytes | None:
    inline_data = getattr(part, "inline_data", None)
    if inline_data is None:
        return None

    raw_data = getattr(inline_data, "data", None)
    if raw_data is None:
        return None

    if isinstance(raw_data, bytes):
        return raw_data

    if isinstance(raw_data, str):
        try:
            return base64.b64decode(raw_data)
        except Exception:
            return raw_data.encode()

    return None


def _save_output_image(image_bytes: bytes) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4()}.png"
    output_path = OUTPUT_DIR / filename

    with BytesIO(image_bytes) as in_memory:
        with Image.open(in_memory) as image:
            image.save(output_path, format="PNG")

    return str(output_path)


def _success_result(output_path: str, *, provider: str, model_name: str) -> NanoBananaResult:
    return {
        "success": True,
        "output_url": output_path,
        "error_message": None,
        "provider": provider,
        "model_name": model_name,
        "provider_status": None,
        "raw_error_summary": None,
        "provider_reached": True,
    }


def _failure_result(
    error_message: str,
    *,
    provider_status: str | None,
    raw_error_summary: str | None,
    provider_reached: bool,
    provider: str,
    model_name: str,
) -> NanoBananaResult:
    return {
        "success": False,
        "output_url": None,
        "error_message": error_message,
        "provider": provider,
        "model_name": model_name,
        "provider_status": provider_status,
        "raw_error_summary": raw_error_summary,
        "provider_reached": provider_reached,
    }


def detect_quota_exceeded(error: Exception) -> bool:
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "") or "").upper()
    message = str(getattr(error, "message", "") or error).lower()
    raw_text = str(getattr(error, "details", "") or error).lower()

    if code == 429:
        return True
    if status == "RESOURCE_EXHAUSTED":
        return True
    quota_markers = ("quota exceeded", "quota", "rate limit", "too many requests", "resource_exhausted")
    return any(marker in message or marker in raw_text for marker in quota_markers)


def detect_provider_temporary_failure(error: Exception) -> bool:
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "") or "").upper()
    message = str(getattr(error, "message", "") or error).lower()

    if isinstance(code, int) and 500 <= code < 600:
        return True
    if status in {"UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "SERVER_INTERNAL_ERROR"}:
        return True
    temporary_markers = ("timed out", "timeout", "temporarily unavailable", "connection reset", "service unavailable")
    return any(marker in message for marker in temporary_markers)


def _classify_gemini_failure(error: Exception) -> ProviderFailure:
    provider_status = str(getattr(error, "status", "") or "").upper() or None
    raw_error_summary = _summarize_provider_error(error)
    provider_reached = _provider_reached(error)

    if detect_quota_exceeded(error):
        return ProviderFailure(
            error_message=QUOTA_EXCEEDED_ERROR,
            provider_status=provider_status or "RESOURCE_EXHAUSTED",
            raw_error_summary=raw_error_summary,
            provider_reached=True,
        )

    if _is_auth_or_config_error(error):
        return ProviderFailure(
            error_message=AUTH_FAILED_ERROR,
            provider_status=provider_status or "AUTH_FAILED",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if _is_invalid_request_error(error):
        return ProviderFailure(
            error_message=INVALID_REQUEST_ERROR,
            provider_status=provider_status or "INVALID_ARGUMENT",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if detect_provider_temporary_failure(error):
        return ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status=provider_status or "TEMPORARY_UNAVAILABLE",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    return ProviderFailure(
        error_message=PROVIDER_UNAVAILABLE_ERROR,
        provider_status=provider_status or type(error).__name__,
        raw_error_summary=raw_error_summary,
        provider_reached=provider_reached,
    )


def _as_io_net_provider_error(error: Exception, *, model_name: str | None = None) -> IoNetProviderError:
    if isinstance(error, IoNetProviderError):
        return error

    failure = _classify_io_net_failure(error)
    return IoNetProviderError(
        failure.error_message,
        provider_status=failure.provider_status,
        raw_error_summary=failure.raw_error_summary,
        provider_reached=failure.provider_reached,
        model_name=model_name,
    )


def _classify_io_net_failure(error: Exception) -> ProviderFailure:
    provider_status = _extract_io_net_status(error)
    raw_error_summary = _summarize_provider_error(error)
    provider_reached = _provider_reached(error)
    status_code = _extract_io_net_status_code(error)
    normalized_error_code = _extract_io_net_error_code(error)
    lowered = raw_error_summary.lower()

    if status_code == 429 or normalized_error_code in {"rate_limit_exceeded", "insufficient_quota"}:
        return ProviderFailure(
            error_message=QUOTA_EXCEEDED_ERROR,
            provider_status=provider_status or "RATE_LIMITED",
            raw_error_summary=raw_error_summary,
            provider_reached=True,
        )

    if status_code in {401, 403} or normalized_error_code in {"invalid_api_key", "authentication_error", "auth_failed"}:
        return ProviderFailure(
            error_message=AUTH_FAILED_ERROR,
            provider_status=provider_status or "AUTH_FAILED",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if "model" in lowered and any(marker in lowered for marker in ("not found", "unsupported", "not available", "unknown")):
        return ProviderFailure(
            error_message=MODEL_DISCOVERY_ERROR,
            provider_status=provider_status or "MODEL_NOT_SUPPORTED",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if status_code in {400, 404, 409, 422}:
        return ProviderFailure(
            error_message=INVALID_REQUEST_ERROR,
            provider_status=provider_status or "INVALID_REQUEST",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if status_code in {500, 502, 503, 504} or isinstance(error, (HTTPError, URLError)) or detect_provider_temporary_failure(error):
        return ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status=provider_status or "PROVIDER_UNAVAILABLE",
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    return ProviderFailure(
        error_message=PROVIDER_UNAVAILABLE_ERROR,
        provider_status=provider_status or type(error).__name__,
        raw_error_summary=raw_error_summary,
        provider_reached=provider_reached,
    )


def _is_auth_or_config_error(error: Exception) -> bool:
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "") or "").upper()
    message = str(getattr(error, "message", "") or error).lower()
    raw_text = str(getattr(error, "details", "") or error).lower()

    if code in {401, 403}:
        return True
    if status in {"UNAUTHENTICATED", "PERMISSION_DENIED"}:
        return True
    markers = (
        "api key",
        "permission denied",
        "authentication",
        "unauthorized",
        "forbidden",
        "billing",
        "not configured",
    )
    return any(marker in message or marker in raw_text for marker in markers)


def _is_invalid_request_error(error: Exception) -> bool:
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "") or "").upper()

    if code == 400:
        return True
    return status in {"INVALID_ARGUMENT", "FAILED_PRECONDITION"}


def _provider_reached(error: Exception) -> bool:
    if hasattr(error, "code") or hasattr(error, "status") or hasattr(error, "details"):
        return True
    if isinstance(error, (HTTPError, URLError)):
        return True
    return _extract_io_net_status_code(error) is not None


def _summarize_provider_error(error: Exception) -> str:
    code = _extract_io_net_status_code(error)
    status = _extract_io_net_status(error) or getattr(error, "status", None)
    message = _extract_io_net_message(error) or getattr(error, "message", None)
    details = _extract_io_net_details(error) or getattr(error, "details", None)

    parts: list[str] = []
    if code is not None:
        parts.append(f"code={code}")
    if status:
        parts.append(f"status={status}")
    if message:
        parts.append(f"message={message}")
    elif str(error):
        parts.append(f"message={error}")
    if details and details != message:
        details_text = str(details).replace("\n", " ").strip()
        if len(details_text) > 500:
            details_text = f"{details_text[:497]}..."
        parts.append(f"details={details_text}")
    return "; ".join(parts) or type(error).__name__


def _normalize_io_net_base_url(base_url: str | None) -> str:
    normalized = (base_url or DEFAULT_IO_NET_BASE_URL).strip() or DEFAULT_IO_NET_BASE_URL
    return normalized if normalized.endswith("/") else f"{normalized}/"


def _serialize_io_net_model(model: Any) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        dumped = model.model_dump()
        if isinstance(dumped, dict):
            return dumped

    if isinstance(model, Mapping):
        return dict(model)

    fields = (
        "id",
        "object",
        "created",
        "owned_by",
        "root",
        "parent",
        "description",
        "type",
        "architecture",
        "permission",
        "modalities",
        "input_modalities",
        "output_modalities",
        "tags",
    )
    return {
        field: value
        for field in fields
        if (value := getattr(model, field, None)) is not None
    }


def _score_io_net_image_model(model: Mapping[str, Any]) -> int:
    model_blob = _model_blob(model)
    score = 0

    if any(marker in model_blob for marker in ("free", "no cost", "zero cost")):
        score += 100

    if any(marker in model_blob for marker in ("image-generation", "text-to-image", "img2img", "image to image")):
        score += 70

    if any(marker in model_blob for marker in ("flux", "stable-diffusion", "sdxl", "playground", "recraft", "image")):
        score += 40

    if any(marker in model_blob for marker in ("schnell", "dev", "turbo", "fast")):
        score += 20

    if any(marker in model_blob for marker in ("chat", "instruct", "embedding", "rerank", "speech", "tts", "asr")):
        score -= 80

    if "vision" in model_blob and "image-generation" not in model_blob and "text-to-image" not in model_blob:
        score -= 40

    return score


def _io_net_model_supports_edits(model: Mapping[str, Any] | None) -> bool:
    if not model:
        return False

    model_blob = _model_blob(model)
    return any(
        marker in model_blob
        for marker in (
            "image edit",
            "image-edit",
            "edit",
            "img2img",
            "image to image",
            "variation",
            "inpaint",
            "inpainting",
        )
    )


def _find_model_record(models: Sequence[Mapping[str, Any]], model_name: str) -> Mapping[str, Any] | None:
    for model in models:
        if str(model.get("id") or "").strip() == model_name:
            return model
    return None


def _model_blob(model: Mapping[str, Any]) -> str:
    try:
        serialized = json.dumps(model, ensure_ascii=True, sort_keys=True, default=str)
    except TypeError:
        serialized = str(model)
    return serialized.lower()


def _value_from_mapping_or_attr(value: Any, field: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(field)
    return getattr(value, field, None)


def _download_binary(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "business-bot/1.0"})
    with urlopen(request, timeout=60) as response:
        return response.read()


def _extract_io_net_status_code(error: Exception) -> int | None:
    status_code = getattr(error, "status_code", None)
    if isinstance(status_code, int):
        return status_code

    code = getattr(error, "code", None)
    if isinstance(code, int):
        return code

    response = getattr(error, "response", None)
    if response is not None:
        response_status = getattr(response, "status_code", None)
        if isinstance(response_status, int):
            return response_status

    return None


def _extract_io_net_status(error: Exception) -> str | None:
    status = getattr(error, "status", None)
    if status:
        return str(status)

    response = getattr(error, "response", None)
    if response is not None:
        reason = getattr(response, "reason_phrase", None)
        if reason:
            return str(reason)

    return None


def _extract_io_net_message(error: Exception) -> str | None:
    message = getattr(error, "message", None)
    if message:
        return str(message)

    body = _extract_io_net_response_body(error)
    error_payload = body.get("error")
    if isinstance(error_payload, Mapping):
        payload_message = error_payload.get("message")
        if payload_message:
            return str(payload_message)

    if str(error):
        return str(error)
    return None


def _extract_io_net_details(error: Exception) -> str | None:
    body = _extract_io_net_response_body(error)
    if body:
        return json.dumps(body, ensure_ascii=True, default=str)
    return None


def _extract_io_net_error_code(error: Exception) -> str | None:
    body = _extract_io_net_response_body(error)
    error_payload = body.get("error")
    if isinstance(error_payload, Mapping):
        code = error_payload.get("code")
        if code:
            return str(code).lower()
        error_type = error_payload.get("type")
        if error_type:
            return str(error_type).lower()
    return None


def _extract_io_net_response_body(error: Exception) -> dict[str, Any]:
    body = getattr(error, "body", None)
    if isinstance(body, Mapping):
        return dict(body)

    response = getattr(error, "response", None)
    if response is None:
        return {}

    json_method = getattr(response, "json", None)
    if callable(json_method):
        try:
            payload = json_method()
        except Exception:
            return {}
        if isinstance(payload, Mapping):
            return dict(payload)

    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        try:
            payload = json.loads(text)
        except Exception:
            return {}
        if isinstance(payload, Mapping):
            return dict(payload)

    return {}
