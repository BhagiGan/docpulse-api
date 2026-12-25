from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DocPulse Ingestion & Webhook API"
    app_version: str = "1.0.0"
    database_url: str = "sqlite+aiosqlite:///./docpulse.db"
    secret_key: str = "dev-only-insecure-secret-change-in-production-32bytes"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    webhook_timeout_seconds: float = 5.0
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])


@lru_cache
def get_settings() -> Settings:
    return Settings()
