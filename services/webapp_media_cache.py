from __future__ import annotations

import base64
import json
from pathlib import Path
from uuid import uuid4

from app.core.redis import get_redis_client

UPLOAD_KEY_PREFIX = "webapp:upload:"
GENERATED_KEY_PREFIX = "webapp:generation:"

UPLOAD_TTL_SECONDS = 60 * 30
GENERATED_TTL_SECONDS = 60 * 60 * 24 * 14


def _upload_key(upload_token: str) -> str:
    return f"{UPLOAD_KEY_PREFIX}{upload_token}"


def _generated_key(generation_id: int) -> str:
    return f"{GENERATED_KEY_PREFIX}{generation_id}"


def _encode_payload(file_bytes: bytes, mime_type: str) -> str:
    payload = {
        "mime_type": mime_type,
        "base64_data": base64.b64encode(file_bytes).decode("ascii"),
    }
    return json.dumps(payload, ensure_ascii=True)


def _decode_payload(raw_value: str | None) -> tuple[bytes, str] | None:
    if not raw_value:
        return None
    parsed = json.loads(raw_value)
    base64_data = str(parsed.get("base64_data") or "").strip()
    mime_type = str(parsed.get("mime_type") or "image/png").strip() or "image/png"
    if not base64_data:
        return None
    return base64.b64decode(base64_data), mime_type


async def cache_webapp_upload(*, file_bytes: bytes, mime_type: str) -> str:
    upload_token = uuid4().hex
    payload = _encode_payload(file_bytes=file_bytes, mime_type=mime_type)
    redis = get_redis_client()
    await redis.set(_upload_key(upload_token), payload, ex=UPLOAD_TTL_SECONDS)
    return upload_token


async def consume_webapp_upload(upload_token: str) -> tuple[bytes, str] | None:
    redis = get_redis_client()
    fetched = await redis.get(_upload_key(upload_token))
    return _decode_payload(fetched)


async def cache_generation_image_from_path(*, generation_id: int, image_path: str) -> bool:
    path = Path(image_path)
    if not path.exists() or not path.is_file():
        return False
    file_bytes = path.read_bytes()
    if not file_bytes:
        return False

    mime_type = "image/png"
    payload = _encode_payload(file_bytes=file_bytes, mime_type=mime_type)
    redis = get_redis_client()
    await redis.set(_generated_key(generation_id), payload, ex=GENERATED_TTL_SECONDS)
    return True


async def get_cached_generation_image(generation_id: int) -> tuple[bytes, str] | None:
    redis = get_redis_client()
    raw_value = await redis.get(_generated_key(generation_id))
    return _decode_payload(raw_value)
