import base64
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "YouTube Autopilot Platform API"
    app_version: str = "0.1.0"
    app_secret_key: SecretStr
    auth_token_ttl_minutes: int = Field(default=30, gt=0, le=1440)
    database_url: str
    cors_origins: str = "http://localhost:3000"
    google_oauth_client_id: str | None = None
    youtube_data_api_key: SecretStr | None = None
    google_oauth_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: str | None = None
    youtube_token_encryption_key: SecretStr | None = None
    youtube_token_key_version: str = "v1"
    media_storage_root: str = "/var/lib/youtube-autopilot/media"
    media_max_upload_bytes: int = Field(default=4_294_967_296, gt=0)
    worker_poll_seconds: int = Field(default=5, gt=0, le=300)
    publish_max_attempts: int = Field(default=5, gt=0, le=20)
    ai_provider_base_url: str | None = None
    ai_provider_api_key: SecretStr | None = None
    ai_provider_model: str | None = None
    tts_provider_base_url: str | None = None
    tts_provider_api_key: SecretStr | None = None
    tts_provider_model: str | None = None
    tts_provider_voice: str | None = None
    visual_provider_base_url: str | None = None
    visual_provider_api_key: SecretStr | None = None
    visual_provider_model: str | None = None

    @field_validator(
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "google_oauth_redirect_uri",
        mode="before",
    )
    @classmethod
    def empty_google_settings_to_none(cls, value):
        return None if value == "" else value

    @field_validator("app_secret_key")
    @classmethod
    def validate_secret_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("APP_SECRET_KEY must contain at least 32 bytes")
        return value

    @field_validator("youtube_token_encryption_key")
    @classmethod
    def validate_youtube_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value():
            return None
        try:
            decoded = base64.urlsafe_b64decode(value.get_secret_value().encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError("YOUTUBE_TOKEN_ENCRYPTION_KEY must be URL-safe base64") from exc
        if len(decoded) != 32:
            raise ValueError("YOUTUBE_TOKEN_ENCRYPTION_KEY must decode to exactly 32 bytes")
        return value

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
