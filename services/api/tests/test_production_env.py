from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "validate-production-env.py"


def valid_environment() -> dict[str, str]:
    return {
        "APP_DOMAIN": "app.example.test",
        "API_DOMAIN": "api.example.test",
        "POSTGRES_PASSWORD": "admin-password-that-is-long-enough-2026",
        "APP_DB_PASSWORD": "api-password-that-is-long-enough-2026",
        "WORKER_DB_PASSWORD": "worker-password-that-is-long-enough-2026",
        "APP_SECRET_KEY": "s" * 48,
        "CORS_ORIGINS": "https://app.example.test",
        "WEB_APP_URL": "https://app.example.test",
        "SMTP_HOST": "smtp.mail-provider.test",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "mailer-user",
        "SMTP_PASSWORD": "mailer-secret",
        "SMTP_FROM_EMAIL": "no-reply@mail-provider.test",
        "SMTP_USE_STARTTLS": "true",
        "GOOGLE_OAUTH_CLIENT_ID": "client-id.apps.googleusercontent.com",
        "GOOGLE_OAUTH_CLIENT_SECRET": "google-secret-value",
        "GOOGLE_OAUTH_REDIRECT_URI": "https://api.example.test/integrations/youtube/callback",
        "YOUTUBE_DATA_API_KEY": "youtube-data-key",
        "YOUTUBE_TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(b"k" * 32).decode(),
        "NEXT_PUBLIC_API_URL": "https://api.example.test",
        "AI_PROVIDER_API_KEY": "ai-key",
        "AI_PROVIDER_MODEL": "text-model",
        "AI_PROVIDER_BASE_URL": "https://ai.example.test/v1",
        "TTS_PROVIDER_API_KEY": "tts-key",
        "TTS_PROVIDER_MODEL": "tts-model",
        "TTS_PROVIDER_VOICE": "voice",
        "TTS_PROVIDER_BASE_URL": "https://tts.example.test/v1",
        "VISUAL_PROVIDER_API_KEY": "visual-key",
        "VISUAL_PROVIDER_MODEL": "image-model",
        "VISUAL_PROVIDER_BASE_URL": "https://images.example.test/v1",
    }


def run_validator(tmp_path: Path, values: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env_file = tmp_path / ".env.production"
    env_file.write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()),
        encoding="utf-8",
    )
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(env_file)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_valid_production_environment_passes(tmp_path: Path) -> None:
    result = run_validator(tmp_path, valid_environment())
    assert result.returncode == 0, result.stdout + result.stderr


def test_example_placeholders_are_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["APP_SECRET_KEY"] = "replace-with-a-real-secret-value"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "APP_SECRET_KEY" in result.stdout


def test_reused_database_passwords_are_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["WORKER_DB_PASSWORD"] = values["APP_DB_PASSWORD"]
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "must all be different" in result.stdout


def test_invalid_encryption_key_is_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["YOUTUBE_TOKEN_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(b"short").decode()
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "exactly 32 bytes" in result.stdout


def test_non_https_provider_endpoint_is_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["TTS_PROVIDER_BASE_URL"] = "http://tts.example.test/v1"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "TTS_PROVIDER_BASE_URL" in result.stdout


def test_malformed_encryption_key_is_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["YOUTUBE_TOKEN_ENCRYPTION_KEY"] = "not-valid-base64-%%%!"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "URL-safe base64" in result.stdout


def test_example_provider_domains_are_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["AI_PROVIDER_BASE_URL"] = "https://api.example.net/v1"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "AI_PROVIDER_BASE_URL" in result.stdout


def test_standard_base64_alphabet_is_rejected(tmp_path: Path) -> None:
    values = valid_environment()
    values["YOUTUBE_TOKEN_ENCRYPTION_KEY"] = "+" + values["YOUTUBE_TOKEN_ENCRYPTION_KEY"][1:]
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "URL-safe base64" in result.stdout



def test_production_smtp_requires_tls(tmp_path: Path) -> None:
    values = valid_environment()
    values["SMTP_USE_STARTTLS"] = "false"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "Production SMTP must use" in result.stdout


def test_smtp_credentials_must_be_paired(tmp_path: Path) -> None:
    values = valid_environment()
    values["SMTP_PASSWORD"] = ""
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "SMTP_USERNAME and SMTP_PASSWORD" in result.stdout


def test_app_and_api_domains_must_be_distinct(tmp_path: Path) -> None:
    values = valid_environment()
    values["API_DOMAIN"] = values["APP_DOMAIN"]
    values["NEXT_PUBLIC_API_URL"] = f"https://{values['APP_DOMAIN']}"
    values["GOOGLE_OAUTH_REDIRECT_URI"] = f"https://{values['APP_DOMAIN']}/integrations/youtube/callback"
    result = run_validator(tmp_path, values)
    assert result.returncode == 1
    assert "APP_DOMAIN and API_DOMAIN must be different" in result.stdout
