from __future__ import annotations

import base64
import json
import logging
import mimetypes
import re
import uuid
from collections.abc import Mapping, Sequence
from io import BytesIO
from pathlib import Path
from typing import Any, TypedDict

import httpx
from PIL import Image

from app.core.config import get_settings

logger = logging.getLogger(__name__)

OPENROUTER_PROVIDER_NAME = "openrouter"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_IMAGE_MODEL = "google/gemini-3.1-flash-image-preview"
OUTPUT_DIR = Path("/tmp/business_bot/generated")
DEBUG_DIR = Path("/tmp/business_bot/debug")
DATA_URL_PATTERN = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+")

AUTH_FAILED_ERROR = "PROVIDER_ERROR: auth_failed"
QUOTA_EXCEEDED_ERROR = "PROVIDER_ERROR: quota_exceeded"
INVALID_REQUEST_ERROR = "PROVIDER_ERROR: invalid_request"
PROVIDER_UNAVAILABLE_ERROR = "PROVIDER_ERROR: provider_unavailable"
INVALID_PROVIDER_RESPONSE_ERROR = "PROVIDER_ERROR: invalid_provider_response"
OPENROUTER_PROVIDER_REQUEST_TIMEOUT_SECONDS = 60


class OpenRouterResult(TypedDict):
    success: bool
    output_url: str | None
    error_message: str | None
    provider: str
    model_name: str


async def generate_from_prompt(
    prompt_text: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> OpenRouterResult:
    _ = input_count
    return await _run_generation(
        prompt_text=prompt_text,
        local_file_path=local_file_path,
        mode="prompt",
    )


async def generate_from_template(
    template_slug: str,
    input_count: int = 1,
    local_file_path: str | None = None,
) -> OpenRouterResult:
    _ = input_count
    normalized_slug = (template_slug or "template").strip() or "template"
    polished_prompt = (
        f"Create a premium portrait in {normalized_slug} style with strong realism, "
        "clean lighting, elegant composition, and social-media-ready aesthetics."
    )
    return await _run_generation(
        prompt_text=polished_prompt,
        local_file_path=local_file_path,
        mode="template",
    )


async def edit_image(
    source_url: str | None = None,
    prompt_text: str | None = None,
    local_file_path: str | None = None,
) -> OpenRouterResult:
    source_path = local_file_path or source_url
    if not source_path:
        return _failure_result(
            INVALID_REQUEST_ERROR,
            model_name=_get_model_name(),
        )

    return await _run_generation(
        prompt_text=prompt_text or "Edit this image while preserving key identity details.",
        local_file_path=source_path,
        mode="edit",
    )


async def _run_generation(
    *,
    prompt_text: str,
    local_file_path: str | None,
    mode: str,
) -> OpenRouterResult:
    settings = get_settings()
    api_key = (settings.openrouter_api_key or "").strip()
    base_url = _normalize_base_url(settings.openrouter_base_url)
    model_name = _get_model_name()

    if not settings.openrouter_enabled:
        return _failure_result(AUTH_FAILED_ERROR, model_name=model_name)
    if not api_key:
        return _failure_result(AUTH_FAILED_ERROR, model_name=model_name)

    try:
        request_payload = _build_chat_completion_payload(
            model_name=model_name,
            prompt_text=prompt_text,
            local_file_path=local_file_path,
        )
    except Exception as exc:
        logger.warning(
            "OpenRouter request payload build failed: mode=%s model=%s has_local_file=%s detail=%s",
            mode,
            model_name,
            bool(local_file_path),
            _truncate(str(exc) or type(exc).__name__),
        )
        return _failure_result(INVALID_REQUEST_ERROR, model_name=model_name)

    request_dump_path = _write_debug_dump(request_payload, kind="request")
    logger.info(
        "OpenRouter request body saved path: mode=%s model=%s path=%s",
        mode,
        model_name,
        request_dump_path,
    )

    endpoint = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=OPENROUTER_PROVIDER_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(endpoint, headers=headers, json=request_payload)
    except httpx.RequestError as exc:
        logger.warning(
            "OpenRouter request failed before response: mode=%s model=%s detail=%s",
            mode,
            model_name,
            _truncate(str(exc) or type(exc).__name__),
        )
        return _failure_result(PROVIDER_UNAVAILABLE_ERROR, model_name=model_name)

    response_payload = _response_payload(response)
    response_dump_path = _write_debug_dump(
        {
            "status_code": response.status_code,
            "body": response_payload,
        },
        kind="response",
    )
    logger.info(
        "OpenRouter response body saved path: mode=%s model=%s path=%s status_code=%s",
        mode,
        model_name,
        response_dump_path,
        response.status_code,
    )

    if response.status_code >= 400:
        normalized_error = _normalize_http_error(response.status_code)
        logger.warning(
            "OpenRouter HTTP failure: mode=%s model=%s status=%s error=%s",
            mode,
            model_name,
            response.status_code,
            normalized_error,
        )
        return _failure_result(normalized_error, model_name=model_name)

    image_data_url = _find_image_data_url(response_payload)
    logger.info(
        "OpenRouter image payload found: mode=%s model=%s found=%s request_dump=%s response_dump=%s",
        mode,
        model_name,
        bool(image_data_url),
        request_dump_path,
        response_dump_path,
    )
    if not image_data_url:
        return _failure_result(INVALID_PROVIDER_RESPONSE_ERROR, model_name=model_name)

    try:
        image_bytes = _decode_data_url(image_data_url)
        output_path = _save_output_image(image_bytes)
    except Exception as exc:
        logger.warning(
            "OpenRouter image decode/save failure: mode=%s model=%s detail=%s",
            mode,
            model_name,
            _truncate(str(exc) or type(exc).__name__),
        )
        return _failure_result(INVALID_PROVIDER_RESPONSE_ERROR, model_name=model_name)

    logger.info(
        "OpenRouter final saved output path: mode=%s model=%s output_path=%s",
        mode,
        model_name,
        output_path,
    )
    return _success_result(output_path, model_name=model_name)


def _build_chat_completion_payload(
    *,
    model_name: str,
    prompt_text: str,
    local_file_path: str | None,
) -> dict[str, Any]:
    image_instruction = (
        "Generate and return the final image in the response. "
        "Do not answer with text only. Do not describe the edit. "
        "The response must include an image payload."
    )
    user_prompt = (prompt_text or "").strip() or "Generate image"
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"{image_instruction}\n\nUser request:\n{user_prompt}",
        }
    ]
    if local_file_path:
        image_data_url = _local_image_to_data_url(local_file_path)
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": image_data_url,
                },
            }
        )

    return {
        "model": model_name,
        "modalities": ["image", "text"],
        "stream": False,
        "image_config": {
            "aspect_ratio": "1:1",
            "image_size": "1K",
        },
        "messages": [
            {
                "role": "user",
                "content": content,
            }
        ],
    }


def _local_image_to_data_url(local_file_path: str) -> str:
    image_path = Path(local_file_path)
    if not image_path.exists() or not image_path.is_file():
        raise FileNotFoundError(f"Input file not found: {local_file_path}")

    image_bytes = image_path.read_bytes()
    if not image_bytes:
        raise ValueError(f"Input file is empty: {local_file_path}")

    mime_type, _ = mimetypes.guess_type(str(image_path))
    if not mime_type or not mime_type.startswith("image/"):
        mime_type = "image/jpeg"

    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _find_image_data_url(response_payload: Any) -> str | None:
    if isinstance(response_payload, Mapping):
        choices = response_payload.get("choices")
        if choices is not None:
            from_choices = _search_data_url(choices)
            if from_choices:
                return from_choices
    return _search_data_url(response_payload)


def _search_data_url(value: Any) -> str | None:
    if isinstance(value, str):
        return _extract_data_url_from_string(value)

    if isinstance(value, Mapping):
        for preferred_key in ("image_url", "url"):
            if preferred_key in value:
                found = _search_data_url(value.get(preferred_key))
                if found:
                    return found
        for nested_value in value.values():
            found = _search_data_url(nested_value)
            if found:
                return found
        return None

    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        for nested_value in value:
            found = _search_data_url(nested_value)
            if found:
                return found
    return None


def _extract_data_url_from_string(value: str) -> str | None:
    stripped = value.strip()
    if stripped.lower().startswith("data:image/"):
        return stripped

    match = DATA_URL_PATTERN.search(stripped)
    if match:
        return match.group(0).strip()
    return None


def _decode_data_url(data_url: str) -> bytes:
    parts = data_url.split(",", 1)
    if len(parts) != 2:
        raise ValueError("Invalid data URL format")

    payload = "".join(parts[1].split())
    if not payload:
        raise ValueError("Empty data URL payload")

    padding = len(payload) % 4
    if padding:
        payload = f"{payload}{'=' * (4 - padding)}"

    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            decoded = decoder(payload)
        except Exception:
            continue
        if decoded:
            return decoded
    raise ValueError("Failed to decode data URL payload")


def _save_output_image(image_bytes: bytes) -> str:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{uuid.uuid4()}.png"
    with BytesIO(image_bytes) as input_stream:
        with Image.open(input_stream) as image:
            image.save(output_path, format="PNG")
    return str(output_path)


def _normalize_base_url(base_url: str | None) -> str:
    normalized = (base_url or DEFAULT_OPENROUTER_BASE_URL).strip() or DEFAULT_OPENROUTER_BASE_URL
    normalized = normalized.rstrip("/")
    return normalized


def _get_model_name() -> str:
    settings = get_settings()
    return (settings.openrouter_image_model or DEFAULT_OPENROUTER_IMAGE_MODEL).strip() or DEFAULT_OPENROUTER_IMAGE_MODEL


def _normalize_http_error(status_code: int) -> str:
    if status_code in {401, 403}:
        return AUTH_FAILED_ERROR
    if status_code == 429:
        return QUOTA_EXCEEDED_ERROR
    if status_code == 400:
        return INVALID_REQUEST_ERROR
    if 500 <= status_code < 600:
        return PROVIDER_UNAVAILABLE_ERROR
    if 400 <= status_code < 500:
        return INVALID_REQUEST_ERROR
    return PROVIDER_UNAVAILABLE_ERROR


def _response_payload(response: httpx.Response) -> Any:
    try:
        return response.json()
    except Exception:
        text = response.text or ""
        return {"raw_text": _truncate(text, limit=10_000)}


def _write_debug_dump(payload: Any, *, kind: str) -> str | None:
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        dump_path = DEBUG_DIR / f"openrouter_{kind}_{uuid.uuid4()}.json"
        dump_path.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, default=str),
            encoding="utf-8",
        )
        return str(dump_path)
    except Exception:
        logger.exception("Failed to write OpenRouter debug dump: kind=%s", kind)
        return None


def _success_result(output_path: str, *, model_name: str) -> OpenRouterResult:
    return {
        "success": True,
        "output_url": output_path,
        "error_message": None,
        "provider": OPENROUTER_PROVIDER_NAME,
        "model_name": model_name,
    }


def _failure_result(error_message: str, *, model_name: str) -> OpenRouterResult:
    return {
        "success": False,
        "output_url": None,
        "error_message": error_message,
        "provider": OPENROUTER_PROVIDER_NAME,
        "model_name": model_name,
    }


def _truncate(value: str, *, limit: int = 500) -> str:
    compact = value.replace("\n", " ").strip()
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."

