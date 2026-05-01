from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping, TypedDict

from openai import OpenAI
from PIL import Image

from app.core.config import get_settings

logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("/tmp/business_bot/generated")
DEBUG_DIR = Path("/tmp/business_bot/debug")
POLZA_PROVIDER_NAME = "polza"
DEFAULT_POLZA_MODEL = "google/gemini-3.1-flash-image-preview"
POLZA_IMAGE_SIZE = "1024x1024"
POLZA_IMAGE_COUNT = 1
POLZA_IMAGE_RESPONSE_FORMAT = "b64_json"
POLZA_PROVIDER_REQUEST_TIMEOUT_SECONDS = 60
POLZA_RESPONSE_PARSE_TIMEOUT_SECONDS = 20

AUTH_FAILED_ERROR = "PROVIDER_ERROR: auth_failed"
QUOTA_EXCEEDED_ERROR = "PROVIDER_ERROR: quota_exceeded"
PROVIDER_UNAVAILABLE_ERROR = "PROVIDER_ERROR: provider_unavailable"
INVALID_REQUEST_ERROR = "PROVIDER_ERROR: invalid_request"


class PolzaResult(TypedDict):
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


async def generate_from_prompt(
    *,
    prompt_text: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> PolzaResult:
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
) -> PolzaResult:
    _ = input_count
    return await _run_generation(
        prompt_text=f"Apply style: {template_slug}",
        local_file_path=local_file_path,
        mode="template",
    )


async def edit_image(
    *,
    source_url: str | None = None,
    prompt_text: str | None = None,
    local_file_path: str | None = None,
) -> PolzaResult:
    source_path = local_file_path or source_url
    if not source_path:
        return _failure_result(
            INVALID_REQUEST_ERROR,
            provider_status="INVALID_REQUEST",
            raw_error_summary="source image is required",
            provider_reached=False,
            model_name=DEFAULT_POLZA_MODEL,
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
) -> PolzaResult:
    settings = get_settings()
    selected_model = DEFAULT_POLZA_MODEL
    has_polza_key = bool((settings.polza_api_key or "").strip())
    normalized_base_url = _normalize_base_url(settings.polza_base_url)
    has_polza_base_url = bool(normalized_base_url)

    logger.info(
        "Polza provider request start: mode=%s model=%s has_local_file=%s POLZA_ENABLED=%s has_polza_key=%s polza_base_url=%s",
        mode,
        selected_model,
        bool(local_file_path),
        settings.polza_enabled,
        has_polza_key,
        settings.polza_base_url,
    )

    if not settings.polza_enabled:
        return _failure_result(
            AUTH_FAILED_ERROR,
            provider_status="DISABLED",
            raw_error_summary="POLZA_ENABLED is false",
            provider_reached=False,
            model_name=selected_model,
        )
    if not has_polza_key or not has_polza_base_url:
        return _failure_result(
            AUTH_FAILED_ERROR,
            provider_status="CONFIG_ERROR",
            raw_error_summary="POLZA_API_KEY or POLZA_BASE_URL is not configured",
            provider_reached=False,
            model_name=selected_model,
        )

    try:
        response, _, response_dump_path = await asyncio.wait_for(
            asyncio.to_thread(
                _call_polza_sync,
                api_key=settings.polza_api_key,
                base_url=normalized_base_url,
                model=selected_model,
                prompt_text=prompt_text,
                local_file_path=local_file_path,
            ),
            timeout=POLZA_PROVIDER_REQUEST_TIMEOUT_SECONDS,
        )
        image_bytes = await asyncio.wait_for(
            asyncio.to_thread(
                _extract_response_image_bytes,
                response,
                response_dump_path,
            ),
            timeout=POLZA_RESPONSE_PARSE_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        error_body = _extract_full_error_body(exc)
        if error_body:
            logger.warning("Polza provider raw error body: %s", error_body)
        failure = _classify_polza_failure(exc)
        logger.warning(
            "Polza provider request failure: mode=%s model=%s has_local_file=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            bool(local_file_path),
            failure.error_message,
            failure.provider_status,
            failure.provider_reached,
            failure.raw_error_summary,
            exc_info=True,
        )
        return _failure_result(
            failure.error_message,
            provider_status=failure.provider_status,
            raw_error_summary=failure.raw_error_summary,
            provider_reached=failure.provider_reached,
            model_name=selected_model,
        )

    if not image_bytes:
        logger.warning(
            "Polza provider response missing image payload: mode=%s model=%s",
            mode,
            selected_model,
        )
        failure = ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status="INVALID_PROVIDER_RESPONSE",
            raw_error_summary="no image returned by provider",
            provider_reached=True,
        )
        logger.warning(
            "Polza provider request failure: mode=%s model=%s has_local_file=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            bool(local_file_path),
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
            model_name=selected_model,
        )

    output_path = await asyncio.to_thread(_save_output_image, image_bytes)
    logger.info(
        "Polza provider request success: mode=%s model=%s has_local_file=%s output_path=%s",
        mode,
        selected_model,
        bool(local_file_path),
        output_path,
    )
    return _success_result(output_path, model_name=selected_model)


def _call_polza_sync(
    *,
    api_key: str,
    base_url: str,
    model: str,
    prompt_text: str,
    local_file_path: str | None,
) -> tuple[Any, str | None, str | None]:
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=POLZA_PROVIDER_REQUEST_TIMEOUT_SECONDS,
        max_retries=0,
    )
    prompt = prompt_text.strip() or "Generate image"
    if local_file_path:
        # Polza current integration uses text-to-image via Images Generations API; image-conditioned editing will be added separately if provider support is confirmed.
        logger.info(
            "Polza local input image ignored for current Images Generations integration: model=%s",
            model,
        )

    request_payload: dict[str, Any] = {
        "api": "images.generate",
        "model": model,
        "prompt": prompt,
        "size": POLZA_IMAGE_SIZE,
        "n": POLZA_IMAGE_COUNT,
        "response_format": POLZA_IMAGE_RESPONSE_FORMAT,
    }

    request_dump_path = _write_polza_debug_dump(request_payload, kind="request")
    logger.info(
        "Polza request payload saved: path=%s",
        request_dump_path,
    )
    logger.info(
        "Polza using Images Generations API: model=%s size=%s n=%s response_format=%s",
        model,
        POLZA_IMAGE_SIZE,
        POLZA_IMAGE_COUNT,
        POLZA_IMAGE_RESPONSE_FORMAT,
    )

    response = client.images.generate(
        model=model,
        prompt=prompt,
        size=POLZA_IMAGE_SIZE,
        n=POLZA_IMAGE_COUNT,
        response_format=POLZA_IMAGE_RESPONSE_FORMAT,
    )

    response_payload = _to_plain_payload(response)
    logger.info("Polza images.generate raw response JSON: %s", _safe_json(response_payload))
    response_dump_path = _write_polza_debug_dump(response_payload, kind="response")
    logger.info(
        "Polza response payload saved: path=%s",
        response_dump_path,
    )
    return response_payload, request_dump_path, response_dump_path


def _extract_response_image_bytes(response: Any, response_dump_path: str | None = None) -> bytes | None:
    return extract_image_bytes_from_responses_response(
        response,
        response_dump_path=response_dump_path,
    )


def extract_image_bytes_from_responses_response(
    response: Any,
    *,
    response_dump_path: str | None = None,
) -> bytes | None:
    response_payload = _to_plain_payload(response)
    data_items = response_payload.get("data") if isinstance(response_payload, Mapping) else None
    if not isinstance(data_items, list):
        data_items = []

    b64_json: str | None = None
    if data_items and isinstance(data_items[0], Mapping):
        candidate = data_items[0].get("b64_json")
        if isinstance(candidate, str) and candidate.strip():
            b64_json = candidate

    logger.info("Polza Images Generations response has data[0].b64_json: %s", bool(b64_json))
    if not b64_json:
        if not response_dump_path:
            response_dump_path = _write_polza_debug_dump(response_payload, kind="response")
        logger.warning(
            "Polza response parse failed: missing data[0].b64_json; response_dump=%s response_json=%s",
            response_dump_path,
            _safe_json(response_payload),
        )
        return None

    image_bytes = _decode_base64_value(b64_json)
    if image_bytes:
        logger.info("Polza image bytes decoded successfully: bytes=%s", len(image_bytes))
        return image_bytes

    if not response_dump_path:
        response_dump_path = _write_polza_debug_dump(response_payload, kind="response")
    logger.warning(
        "Polza response parse failed: data[0].b64_json is not decodable; response_dump=%s response_json=%s",
        response_dump_path,
        _safe_json(response_payload),
    )
    return None


def _decode_base64_value(value: str) -> bytes | None:
    normalized = value.strip()
    if not normalized:
        return None

    if normalized.lower().startswith("data:image/"):
        parts = normalized.split(",", 1)
        if len(parts) != 2:
            return None
        normalized = parts[1].strip()

    compact = "".join(normalized.split())
    if not compact:
        return None

    padding = len(compact) % 4
    if padding:
        compact = f"{compact}{'=' * (4 - padding)}"

    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            decoded = decoder(compact)
        except Exception:
            continue
        if decoded:
            return decoded
    return None


def _safe_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, default=str)
    except Exception:
        return str(value)


def _extract_full_error_body(error: Exception) -> str | None:
    body = getattr(error, "body", None)
    if body is not None:
        try:
            return json.dumps(body, ensure_ascii=True, default=str)
        except Exception:
            return str(body)

    response = getattr(error, "response", None)
    if response is None:
        return None

    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text

    json_method = getattr(response, "json", None)
    if callable(json_method):
        try:
            payload = json_method()
            return json.dumps(payload, ensure_ascii=True, default=str)
        except Exception:
            return None
    return None


def _write_polza_debug_dump(payload: Any, *, kind: str) -> str | None:
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        dump_path = DEBUG_DIR / f"polza_{kind}_{uuid.uuid4()}.json"
        serialized = json.dumps(payload, ensure_ascii=True, indent=2, default=str)
        dump_path.write_text(serialized, encoding="utf-8")
        return str(dump_path)
    except Exception:
        logger.exception("Failed to write Polza %s debug dump", kind)
        return None


def _save_output_image(image_bytes: bytes) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{uuid.uuid4()}.png"
    with BytesIO(image_bytes) as in_memory:
        with Image.open(in_memory) as image:
            image.save(output_path, format="PNG")
    return str(output_path)


def _normalize_base_url(base_url: str | None) -> str:
    normalized = (base_url or "").strip()
    if not normalized:
        return ""
    return normalized if normalized.endswith("/") else f"{normalized}/"


def _classify_polza_failure(error: Exception) -> ProviderFailure:
    status_code = _extract_status_code(error)
    provider_status = str(status_code) if status_code is not None else type(error).__name__
    raw_error_summary = _summarize_error(error)
    provider_reached = _provider_reached(error, status_code=status_code)
    lowered = raw_error_summary.lower()

    if status_code in {401, 403}:
        return ProviderFailure(
            error_message=AUTH_FAILED_ERROR,
            provider_status=provider_status,
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if status_code == 429 or any(marker in lowered for marker in ("quota", "rate limit", "insufficient_quota")):
        return ProviderFailure(
            error_message=QUOTA_EXCEEDED_ERROR,
            provider_status=provider_status,
            raw_error_summary=raw_error_summary,
            provider_reached=True,
        )

    if status_code in {400, 404, 409, 415, 422}:
        return ProviderFailure(
            error_message=INVALID_REQUEST_ERROR,
            provider_status=provider_status,
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    if status_code is not None and status_code >= 500:
        return ProviderFailure(
            error_message=PROVIDER_UNAVAILABLE_ERROR,
            provider_status=provider_status,
            raw_error_summary=raw_error_summary,
            provider_reached=provider_reached,
        )

    return ProviderFailure(
        error_message=PROVIDER_UNAVAILABLE_ERROR,
        provider_status=provider_status,
        raw_error_summary=raw_error_summary,
        provider_reached=provider_reached,
    )


def _extract_status_code(error: Exception) -> int | None:
    status_code = getattr(error, "status_code", None)
    if isinstance(status_code, int):
        return status_code

    response = getattr(error, "response", None)
    if response is not None:
        response_status = getattr(response, "status_code", None)
        if isinstance(response_status, int):
            return response_status

    return None


def _summarize_error(error: Exception) -> str:
    status_code = _extract_status_code(error)
    message = getattr(error, "message", None)
    body = getattr(error, "body", None)
    response = getattr(error, "response", None)

    parts: list[str] = []
    if status_code is not None:
        parts.append(f"code={status_code}")
    if message:
        parts.append(f"message={message}")
    elif str(error):
        parts.append(f"message={error}")

    if body:
        try:
            body_text = json.dumps(body, ensure_ascii=True, default=str)
        except Exception:
            body_text = str(body)
        parts.append(f"body={_truncate(body_text)}")

    response_text = getattr(response, "text", None)
    if isinstance(response_text, str) and response_text.strip():
        parts.append(f"response_text={_truncate(response_text)}")

    return "; ".join(parts) or type(error).__name__


def _provider_reached(error: Exception, *, status_code: int | None) -> bool:
    if status_code is not None:
        return True
    if getattr(error, "response", None) is not None:
        return True
    return False


def _truncate(value: str, limit: int = 500) -> str:
    compact = value.replace("\n", " ").strip()
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."


def _to_plain_payload(response: Any) -> Any:
    if isinstance(response, (dict, list)):
        return response

    if hasattr(response, "model_dump"):
        try:
            dumped = response.model_dump()
            if isinstance(dumped, (dict, list)):
                return dumped
        except Exception:
            pass

    if hasattr(response, "model_dump_json"):
        try:
            dumped_json = response.model_dump_json()
            parsed = json.loads(dumped_json)
            if isinstance(parsed, (dict, list)):
                return parsed
        except Exception:
            pass

    if isinstance(response, tuple):
        return list(response)

    response_dict = getattr(response, "__dict__", None)
    if isinstance(response_dict, dict):
        return response_dict

    return {}


def _success_result(output_path: str, *, model_name: str) -> PolzaResult:
    return {
        "success": True,
        "output_url": output_path,
        "error_message": None,
        "provider": POLZA_PROVIDER_NAME,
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
    model_name: str,
) -> PolzaResult:
    return {
        "success": False,
        "output_url": None,
        "error_message": error_message,
        "provider": POLZA_PROVIDER_NAME,
        "model_name": model_name,
        "provider_status": provider_status,
        "raw_error_summary": raw_error_summary,
        "provider_reached": provider_reached,
    }
