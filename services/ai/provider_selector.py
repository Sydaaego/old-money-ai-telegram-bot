from __future__ import annotations

from dataclasses import dataclass

from app.core.config import get_settings
from app.db.enums import GenerationModelName, GenerationProvider

AUTH_FAILED_ERROR = "PROVIDER_ERROR: auth_failed"
DEFAULT_POLZA_MODEL = "google/gemini-3.1-flash-image-preview"
DEFAULT_OPENROUTER_MODEL = "google/gemini-3.1-flash-image-preview"


@dataclass(frozen=True, slots=True)
class ActiveImageProviderSelection:
    provider: str | None
    model_name: str
    openrouter_enabled: bool
    has_openrouter_key: bool
    openrouter_base_url: str
    has_openrouter_base_url: bool
    polza_enabled: bool
    has_polza_key: bool
    polza_base_url: str
    has_polza_base_url: bool
    stability_enabled: bool
    has_stability_key: bool
    nano_banana_enabled: bool
    has_gemini_key: bool
    error_result: dict[str, object] | None


def get_active_image_provider(
    *,
    fallback_provider: str | None = None,
    fallback_model_name: str | None = None,
) -> ActiveImageProviderSelection:
    settings = get_settings()
    openrouter_enabled = bool(settings.openrouter_enabled)
    has_openrouter_key = bool((settings.openrouter_api_key or "").strip())
    openrouter_base_url = (settings.openrouter_base_url or "").strip()
    has_openrouter_base_url = bool(openrouter_base_url)
    polza_enabled = bool(settings.polza_enabled)
    has_polza_key = bool((settings.polza_api_key or "").strip())
    polza_base_url = (settings.polza_base_url or "").strip()
    has_polza_base_url = bool(polza_base_url)
    stability_enabled = bool(settings.stability_enabled)
    has_stability_key = bool((settings.stability_api_key or "").strip())
    nano_banana_enabled = bool(settings.nano_banana_enabled)
    has_gemini_key = bool((settings.nano_banana_api_key or "").strip())

    if openrouter_enabled and has_openrouter_key:
        selected_model = (
            (settings.openrouter_image_model or DEFAULT_OPENROUTER_MODEL).strip()
            or DEFAULT_OPENROUTER_MODEL
        )
        return ActiveImageProviderSelection(
            provider="openrouter",
            model_name=selected_model,
            openrouter_enabled=openrouter_enabled,
            has_openrouter_key=has_openrouter_key,
            openrouter_base_url=openrouter_base_url,
            has_openrouter_base_url=has_openrouter_base_url,
            polza_enabled=polza_enabled,
            has_polza_key=has_polza_key,
            polza_base_url=polza_base_url,
            has_polza_base_url=has_polza_base_url,
            stability_enabled=stability_enabled,
            has_stability_key=has_stability_key,
            nano_banana_enabled=nano_banana_enabled,
            has_gemini_key=has_gemini_key,
            error_result=None,
        )

    if polza_enabled and has_polza_key and has_polza_base_url:
        selected_model = DEFAULT_POLZA_MODEL
        return ActiveImageProviderSelection(
            provider="polza",
            model_name=selected_model,
            openrouter_enabled=openrouter_enabled,
            has_openrouter_key=has_openrouter_key,
            openrouter_base_url=openrouter_base_url,
            has_openrouter_base_url=has_openrouter_base_url,
            polza_enabled=polza_enabled,
            has_polza_key=has_polza_key,
            polza_base_url=polza_base_url,
            has_polza_base_url=has_polza_base_url,
            stability_enabled=stability_enabled,
            has_stability_key=has_stability_key,
            nano_banana_enabled=nano_banana_enabled,
            has_gemini_key=has_gemini_key,
            error_result=None,
        )

    if stability_enabled and has_stability_key:
        selected_model = (settings.stability_model or "stable-image-core").strip() or "stable-image-core"
        return ActiveImageProviderSelection(
            provider="stability",
            model_name=selected_model,
            openrouter_enabled=openrouter_enabled,
            has_openrouter_key=has_openrouter_key,
            openrouter_base_url=openrouter_base_url,
            has_openrouter_base_url=has_openrouter_base_url,
            polza_enabled=polza_enabled,
            has_polza_key=has_polza_key,
            polza_base_url=polza_base_url,
            has_polza_base_url=has_polza_base_url,
            stability_enabled=stability_enabled,
            has_stability_key=has_stability_key,
            nano_banana_enabled=nano_banana_enabled,
            has_gemini_key=has_gemini_key,
            error_result=None,
        )

    if nano_banana_enabled and has_gemini_key:
        selected_model = (
            (settings.nano_banana_model or GenerationModelName.NANO_BANANA_PRO.value).strip()
            or GenerationModelName.NANO_BANANA_PRO.value
        )
        return ActiveImageProviderSelection(
            provider="gemini",
            model_name=selected_model,
            openrouter_enabled=openrouter_enabled,
            has_openrouter_key=has_openrouter_key,
            openrouter_base_url=openrouter_base_url,
            has_openrouter_base_url=has_openrouter_base_url,
            polza_enabled=polza_enabled,
            has_polza_key=has_polza_key,
            polza_base_url=polza_base_url,
            has_polza_base_url=has_polza_base_url,
            stability_enabled=stability_enabled,
            has_stability_key=has_stability_key,
            nano_banana_enabled=nano_banana_enabled,
            has_gemini_key=has_gemini_key,
            error_result=None,
        )

    selected_provider = fallback_provider or GenerationProvider.NANOBANANA.value
    selected_model = (
        (fallback_model_name or settings.nano_banana_model or GenerationModelName.NANO_BANANA_PRO.value).strip()
        or GenerationModelName.NANO_BANANA_PRO.value
    )
    return ActiveImageProviderSelection(
        provider=None,
        model_name=selected_model,
        openrouter_enabled=openrouter_enabled,
        has_openrouter_key=has_openrouter_key,
        openrouter_base_url=openrouter_base_url,
        has_openrouter_base_url=has_openrouter_base_url,
        polza_enabled=polza_enabled,
        has_polza_key=has_polza_key,
        polza_base_url=polza_base_url,
        has_polza_base_url=has_polza_base_url,
        stability_enabled=stability_enabled,
        has_stability_key=has_stability_key,
        nano_banana_enabled=nano_banana_enabled,
        has_gemini_key=has_gemini_key,
        error_result={
            "success": False,
            "output_url": None,
            "error_message": AUTH_FAILED_ERROR,
            "provider": selected_provider,
            "model_name": selected_model,
            "provider_status": "CONFIG_ERROR",
            "raw_error_summary": "No usable image provider configured",
            "provider_reached": False,
        },
    )
