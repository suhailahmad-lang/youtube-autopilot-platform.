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
    trusted_proxy_ips: str = ""
    web_app_url: str | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, gt=0, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from_email: str | None = None
    smtp_use_starttls: bool = True
    password_reset_ttl_minutes: int = Field(default=30, gt=0, le=120)
    email_verification_ttl_minutes: int = Field(default=60, gt=0, le=1440)
    google_oauth_client_id: str | None = None
    youtube_data_api_key: SecretStr | None = None
    google_oauth_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: str | None = None
    youtube_token_encryption_key: SecretStr | None = None
    youtube_token_key_version: str = "v1"
    media_storage_root: str = "/var/lib/youtube-autopilot/media"
    media_storage_backend: str = "filesystem"
    media_s3_bucket: str | None = None
    media_s3_region: str = "us-east-1"
    media_s3_endpoint_url: str | None = None
    media_s3_access_key_id: str | None = None
    media_s3_secret_access_key: SecretStr | None = None
    media_s3_session_token: SecretStr | None = None
    media_s3_addressing_style: str = "auto"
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

    @field_validator("smtp_password", mode="before")
    @classmethod
    def empty_smtp_password_to_none(cls, value):
        return None if value == "" else value

    @field_validator("media_s3_secret_access_key", "media_s3_session_token", mode="before")
    @classmethod
    def empty_s3_secrets_to_none(cls, value):
        return None if value == "" else value

    @field_validator("media_storage_backend")
    @classmethod
    def validate_media_storage_backend(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"filesystem", "s3"}:
            raise ValueError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
        return normalized

    @field_validator("media_s3_addressing_style")
    @classmethod
    def validate_s3_addressing_style(cls, value: str) -> str:
        if value not in {"auto", "virtual", "path"}:
            raise ValueError("MEDIA_S3_ADDRESSING_STYLE must be auto, virtual or path")
        return value

    @field_validator("media_s3_endpoint_url")
    @classmethod
    def validate_s3_endpoint(cls, value: str | None) -> str | None:
        if value:
            from urllib.parse import urlparse
            parsed = urlparse(value)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError("MEDIA_S3_ENDPOINT_URL must be an absolute HTTPS URL")
        return value

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
