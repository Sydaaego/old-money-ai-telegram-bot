from __future__ import annotations

from functools import lru_cache
import os
import re
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Business Bot"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    timezone: str = "UTC"
    secret_key: str = "change-me"

    api_host: str = "0.0.0.0"
    api_port: int = 8000

    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_stars_enabled: bool = False

    postgres_host: str = "db"
    postgres_port: int = 5432
    postgres_db: str = "business_bot"
    postgres_user: str = "postgres"
    postgres_password: str = "postgres"
    database_url: str = "postgresql+asyncpg://postgres:postgres@db:5432/business_bot"

    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = None
    redis_url: str | None = None

    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    nano_banana_api_key: str = ""
    nano_banana_enabled: bool = True
    nano_banana_model: str = "gemini-3-pro-image-preview"
    openrouter_enabled: bool = False
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_image_model: str = "google/gemini-3.1-flash-image-preview"
    polza_enabled: bool = False
    polza_api_key: str = ""
    polza_base_url: str = ""
    polza_image_model: str = "google/gemini-3.1-flash-image-preview"
    stability_enabled: bool = False
    stability_api_key: str = ""
    stability_base_url: str = "https://api.stability.ai"
    stability_model: str = "stable-image-core"
    io_net_api_key: str = ""
    io_net_base_url: str = "https://api.intelligence.io.solutions/api/v1/"
    io_net_image_model: str = ""

    s3_endpoint: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = True

    yookassa_shop_id: str = ""
    yookassa_secret_key: str = ""
    yookassa_return_url: str = ""
    yookassa_enabled: bool = False

    webhook_base_url: str = ""
    webhook_secret: str = ""
    webapp_public_url: str = ""
    webapp_auth_max_age_seconds: int = 86400
    webapp_dev_mode: bool = False
    webapp_dev_telegram_id: int = 0
    admin_telegram_ids: str = ""
    referral_invited_bonus: int = 2
    referral_inviter_bonus: int = 5
    template_feedback_every_completed_generations: int = 3
    template_feedback_prompt_ttl_seconds: int = 86400
    template_feedback_cooldown_seconds: int = 86400

    @field_validator(
        "debug",
        "telegram_stars_enabled",
        "openrouter_enabled",
        "polza_enabled",
        "stability_enabled",
        "nano_banana_enabled",
        "s3_use_ssl",
        "yookassa_enabled",
        "webapp_dev_mode",
        mode="before",
    )
    @classmethod
    def _parse_resilient_bool(cls, value: object) -> object:
        if not isinstance(value, str):
            return value

        normalized = value.strip().lower()
        if normalized in {"1", "true", "t", "yes", "y", "on", "enable", "enabled", "debug"}:
            return True
        if normalized in {
            "",
            "0",
            "false",
            "f",
            "no",
            "n",
            "off",
            "disable",
            "disabled",
            "none",
            "null",
            "release",
            "prod",
            "production",
        }:
            return False
        return value

    @property
    def sqlalchemy_database_uri(self) -> str:
        database_url = (self.database_url or "").strip()
        if not database_url:
            raise ValueError("DATABASE_URL must be configured")
        return database_url

    @property
    def database_config_source(self) -> str:
        return "database_url"

    @property
    def is_database_url_from_env(self) -> bool:
        return bool((os.getenv("DATABASE_URL") or "").strip())

    @property
    def redis_dsn(self) -> str:
        if self.redis_url:
            return self.redis_url
        return self._redis_url_for_db(self.redis_db)

    @property
    def celery_broker_dsn(self) -> str:
        if self.celery_broker_url:
            return self.celery_broker_url
        return self._redis_url_for_db(1)

    @property
    def celery_result_backend_dsn(self) -> str:
        if self.celery_result_backend:
            return self.celery_result_backend
        return self._redis_url_for_db(2)

    def _redis_url_for_db(self, db: int) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{db}"

    @property
    def admin_telegram_id_set(self) -> set[int]:
        result: set[int] = set()
        raw_parts = (self.admin_telegram_ids or "").split(",")
        for item in raw_parts:
            candidate = item.strip()
            if not candidate:
                continue
            match = re.search(r"\d+", candidate)
            if match is None:
                continue
            result.add(int(match.group(0)))
        return result

    @property
    def public_base_url(self) -> str:
        webhook_base = (self.webhook_base_url or "").strip().rstrip("/")
        if webhook_base:
            return webhook_base
        return f"http://localhost:{self.api_port}"

    @property
    def validated_webapp_public_url(self) -> str | None:
        raw_url = (self.webapp_public_url or "").strip().rstrip("/")
        if not raw_url:
            return None

        parsed = urlparse(raw_url)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            return None

        host = (parsed.hostname or "").lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            return None

        return raw_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
