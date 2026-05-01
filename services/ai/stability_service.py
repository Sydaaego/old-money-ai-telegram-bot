from __future__ import annotations

import logging
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any, TypedDict

import httpx
from PIL import Image

from app.core.config import get_settings

logger = logging.getLogger(__name__)

OUTPUT_DIR = Path("/tmp/business_bot/generated")
STABILITY_PROVIDER_NAME = "stability"

AUTH_FAILED_ERROR = "PROVIDER_ERROR: auth_failed"
QUOTA_EXCEEDED_ERROR = "PROVIDER_ERROR: quota_exceeded"
PROVIDER_UNAVAILABLE_ERROR = "PROVIDER_ERROR: provider_unavailable"
INVALID_REQUEST_ERROR = "PROVIDER_ERROR: invalid_request"


class StabilityResult(TypedDict):
    success: bool
    output_url: str | None
    error_message: str | None
    provider: str
    model_name: str
    provider_status: str | None
    raw_error_summary: str | None
    provider_reached: bool


async def generate_from_prompt(
    prompt_text: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> StabilityResult:
    _ = input_count
    _ = local_file_path
    # Stable Image Core is used in prompt-only mode for the current MVP.
    # Photo-conditioned generation support should be implemented in the next phase.
    return await _generate_image(
        prompt_text=prompt_text,
        mode="prompt",
    )


async def generate_from_template(
    template_slug: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> StabilityResult:
    _ = input_count
    _ = local_file_path
    # Stable Image Core is used in prompt-only mode for the current MVP.
    # Photo-conditioned generation support should be implemented in the next phase.
    return await _generate_image(
        prompt_text=f"Apply style: {template_slug}",
        mode="template",
    )


async def edit_image(
    source_url: str | None = None,
    prompt_text: str | None = None,
    local_file_path: str | None = None,
) -> StabilityResult:
    _ = source_url
    _ = local_file_path
    # Stable Image Core prompt-only generation is used as an MVP bridge here.
    # True image-conditioned editing support should be implemented in the next phase.
    return await _generate_image(
        prompt_text=prompt_text or "Edit image",
        mode="edit",
    )


async def _generate_image(
    *,
    prompt_text: str,
    mode: str,
) -> StabilityResult:
    settings = get_settings()
    has_stability_key = bool((settings.stability_api_key or "").strip())
    has_gemini_key = bool((settings.nano_banana_api_key or "").strip())
    selected_model = (settings.stability_model or "stable-image-core").strip() or "stable-image-core"
    logger.info(
        "Image provider execution: mode=%s STABILITY_ENABLED=%s has_stability_key=%s has_gemini_key=%s selected_provider=%s selected_model=%s",
        mode,
        settings.stability_enabled,
        has_stability_key,
        has_gemini_key,
        "stability",
        selected_model,
    )

    if not settings.stability_enabled:
        return _failure_result(
            AUTH_FAILED_ERROR,
            provider_status="DISABLED",
            raw_error_summary="STABILITY_ENABLED is false",
            provider_reached=False,
            model_name=selected_model,
        )
    if not has_stability_key:
        return _failure_result(
            AUTH_FAILED_ERROR,
            provider_status="CONFIG_ERROR",
            raw_error_summary="STABILITY_API_KEY is not configured",
            provider_reached=False,
            model_name=selected_model,
        )

    logger.info(
        "Stability request start: mode=%s model=%s prompt_len=%s",
        mode,
        selected_model,
        len(prompt_text.strip()),
    )

    try:
        image_bytes = await _call_stability_core(
            api_key=settings.stability_api_key,
            base_url=settings.stability_base_url,
            prompt_text=prompt_text,
        )
    except httpx.HTTPStatusError as exc:
        failure = _classify_http_error(exc)
        logger.warning(
            "Stability request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            failure["error_message"],
            failure["provider_status"],
            failure["provider_reached"],
            failure["raw_error_summary"],
        )
        return _failure_result(
            failure["error_message"],
            provider_status=failure["provider_status"],
            raw_error_summary=failure["raw_error_summary"],
            provider_reached=failure["provider_reached"],
            model_name=selected_model,
        )
    except httpx.HTTPError as exc:
        raw_error_summary = _truncate_text(str(exc))
        logger.warning(
            "Stability request normalized failure: mode=%s model=%s error=%s provider_status=%s provider_reached=%s detail=%s",
            mode,
            selected_model,
            PROVIDER_UNAVAILABLE_ERROR,
            type(exc).__name__,
            False,
            raw_error_summary,
        )
        return _failure_result(
            PROVIDER_UNAVAILABLE_ERROR,
            provider_status=type(exc).__name__,
            raw_error_summary=raw_error_summary,
            provider_reached=False,
            model_name=selected_model,
        )
    except Exception as exc:
        raw_error_summary = _truncate_text(str(exc) or type(exc).__name__)
        logger.exception(
            "Stability request failed unexpectedly: mode=%s model=%s detail=%s",
            mode,
            selected_model,
            raw_error_summary,
        )
        return _failure_result(
            PROVIDER_UNAVAILABLE_ERROR,
            provider_status=type(exc).__name__,
            raw_error_summary=raw_error_summary,
            provider_reached=False,
            model_name=selected_model,
        )

    output_path = _save_output_image(image_bytes)
    logger.info(
        "Stability request success: mode=%s model=%s output_path=%s",
        mode,
        selected_model,
        output_path,
    )
    logger.info("Stability output file saved: path=%s", output_path)
    return _success_result(output_path, model_name=selected_model)


async def _call_stability_core(
    *,
    api_key: str,
    base_url: str,
    prompt_text: str,
) -> bytes:
    url = f"{base_url.rstrip('/')}/v2beta/stable-image/generate/core"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "image/*",
    }
    files = {
        "prompt": (None, prompt_text.strip() or "Generate image"),
        "output_format": (None, "jpeg"),
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            url,
            headers=headers,
            files=files,
        )
        if response.status_code != 200:
            logger.error(
                "Stability request HTTP error: code=%s body=%s",
                response.status_code,
                response.text,
            )
        response.raise_for_status()
        return response.content


def _save_output_image(image_bytes: bytes) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{uuid.uuid4()}.png"

    with BytesIO(image_bytes) as in_memory:
        with Image.open(in_memory) as image:
            image.save(output_path, format="PNG")

    return str(output_path)


def _success_result(output_path: str, *, model_name: str) -> StabilityResult:
    return {
        "success": True,
        "output_url": output_path,
        "error_message": None,
        "provider": STABILITY_PROVIDER_NAME,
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
) -> StabilityResult:
    return {
        "success": False,
        "output_url": None,
        "error_message": error_message,
        "provider": STABILITY_PROVIDER_NAME,
        "model_name": model_name,
        "provider_status": provider_status,
        "raw_error_summary": raw_error_summary,
        "provider_reached": provider_reached,
    }


def _classify_http_error(error: httpx.HTTPStatusError) -> dict[str, Any]:
    response = error.response
    status_code = response.status_code
    raw_error_summary = _summarize_http_error(response)

    if status_code in {401, 403}:
        return {
            "error_message": AUTH_FAILED_ERROR,
            "provider_status": str(status_code),
            "raw_error_summary": raw_error_summary,
            "provider_reached": True,
        }

    if status_code in {402, 429} or "credit" in raw_error_summary.lower() or "quota" in raw_error_summary.lower():
        return {
            "error_message": QUOTA_EXCEEDED_ERROR,
            "provider_status": str(status_code),
            "raw_error_summary": raw_error_summary,
            "provider_reached": True,
        }

    if status_code in {400, 404, 413, 415, 422}:
        return {
            "error_message": INVALID_REQUEST_ERROR,
            "provider_status": str(status_code),
            "raw_error_summary": raw_error_summary,
            "provider_reached": True,
        }

    return {
        "error_message": PROVIDER_UNAVAILABLE_ERROR,
        "provider_status": str(status_code),
        "raw_error_summary": raw_error_summary,
        "provider_reached": True,
    }


def _summarize_http_error(response: httpx.Response) -> str:
    parts: list[str] = [f"code={response.status_code}"]
    try:
        payload = response.json()
    except Exception:
        payload = None

    if isinstance(payload, dict):
        if payload.get("message"):
            parts.append(f"message={payload['message']}")
        if payload.get("errors"):
            parts.append(f"errors={payload['errors']}")
        if payload.get("name"):
            parts.append(f"name={payload['name']}")
    else:
        body = response.text.strip()
        if body:
            parts.append(f"message={body}")

    return _truncate_text("; ".join(parts))


def _truncate_text(value: str, limit: int = 500) -> str:
    compact = value.replace("\n", " ").strip()
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."
