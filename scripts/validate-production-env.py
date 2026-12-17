#!/usr/bin/env python3
"""Validate production environment configuration without printing secret values."""
from __future__ import annotations

import base64
import re
import sys
from pathlib import Path
from urllib.parse import urlparse


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ValueError(f"Invalid environment entry at line {number}")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not key.replace("_", "").isalnum():
            raise ValueError(f"Invalid environment key at line {number}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else ".env.production")
    if not path.is_file():
        print(f"Production environment file not found: {path}", file=sys.stderr)
        return 2
    try:
        env = read_env(path)
    except (OSError, ValueError) as exc:
        print(f"Cannot read production environment: {exc}", file=sys.stderr)
        return 2

    errors: list[str] = []
    required = (
        "APP_DOMAIN",
        "API_DOMAIN",
        "POSTGRES_PASSWORD",
        "APP_DB_PASSWORD",
        "WORKER_DB_PASSWORD",
        "APP_SECRET_KEY",
        "CORS_ORIGINS",
        "WEB_APP_URL",
        "SMTP_HOST",
        "SMTP_FROM_EMAIL",
        "GOOGLE_OAUTH_CLIENT_ID",
        "GOOGLE_OAUTH_CLIENT_SECRET",
        "GOOGLE_OAUTH_REDIRECT_URI",
        "YOUTUBE_DATA_API_KEY",
        "YOUTUBE_TOKEN_ENCRYPTION_KEY",
        "NEXT_PUBLIC_API_URL",
        "AI_PROVIDER_API_KEY",
        "AI_PROVIDER_MODEL",
        "TTS_PROVIDER_API_KEY",
        "TTS_PROVIDER_MODEL",
        "TTS_PROVIDER_VOICE",
        "VISUAL_PROVIDER_API_KEY",
        "VISUAL_PROVIDER_MODEL",
    )
    placeholders = ("replace-with-", "example.com", ".example.net", ".example.org", "your-", "change-me")
    for key in required:
        value = env.get(key, "").strip()
        if not value:
            errors.append(f"{key} is required")
        elif any(marker in value.lower() for marker in placeholders):
            errors.append(f"{key} still contains an example placeholder")

    for key in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "WORKER_DB_PASSWORD"):
        value = env.get(key, "")
        if value and len(value) < 24:
            errors.append(f"{key} must contain at least 24 characters")
    if len({env.get(k, "") for k in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "WORKER_DB_PASSWORD")}) != 3:
        errors.append("Database admin, API, and worker passwords must all be different")
    if len(env.get("APP_SECRET_KEY", "")) < 32:
        errors.append("APP_SECRET_KEY must contain at least 32 characters")

    encryption_key = env.get("YOUTUBE_TOKEN_ENCRYPTION_KEY", "")
    if encryption_key:
        try:
            if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", encryption_key):
                raise ValueError("invalid URL-safe base64 alphabet")
            decoded = base64.b64decode(
                encryption_key + "=" * (-len(encryption_key) % 4),
                altchars=b"-_",
                validate=True,
            )
            if len(decoded) != 32:
                errors.append("YOUTUBE_TOKEN_ENCRYPTION_KEY must decode to exactly 32 bytes")
        except (ValueError, base64.binascii.Error):
            errors.append("YOUTUBE_TOKEN_ENCRYPTION_KEY must be URL-safe base64")

    hostname_pattern = re.compile(r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")
    for key in ("APP_DOMAIN", "API_DOMAIN"):
        host = env.get(key, "").strip().lower()
        if host and (not hostname_pattern.fullmatch(host) or any(marker in host for marker in placeholders)):
            errors.append(f"{key} must be a real DNS hostname without scheme or path")
    app_domain = env.get("APP_DOMAIN", "").strip().lower()
    api_domain = env.get("API_DOMAIN", "").strip().lower()
    if app_domain and api_domain and app_domain == api_domain:
        errors.append("APP_DOMAIN and API_DOMAIN must be different hostnames")
    for key in ("NEXT_PUBLIC_API_URL", "GOOGLE_OAUTH_REDIRECT_URI", "WEB_APP_URL"):
        value = env.get(key, "")
        if value:
            parsed = urlparse(value)
            if parsed.scheme != "https" or not parsed.netloc:
                errors.append(f"{key} must be an absolute HTTPS URL")
    for key in ("AI_PROVIDER_BASE_URL", "TTS_PROVIDER_BASE_URL", "VISUAL_PROVIDER_BASE_URL"):
        value = env.get(key, "").strip()
        if value:
            if any(marker in value.lower() for marker in placeholders):
                errors.append(f"{key} still contains an example placeholder")
            parsed = urlparse(value)
            if parsed.scheme != "https" or not parsed.netloc:
                errors.append(f"{key} must be an absolute HTTPS URL")

    try:
        smtp_port = int(env.get("SMTP_PORT", "587"))
        if not 1 <= smtp_port <= 65535:
            raise ValueError
    except ValueError:
        errors.append("SMTP_PORT must be an integer between 1 and 65535")
        smtp_port = 587
    if smtp_port != 465 and env.get("SMTP_USE_STARTTLS", "true").lower() not in {"true", "1", "yes"}:
        errors.append("Production SMTP must use implicit TLS on port 465 or STARTTLS")
    if bool(env.get("SMTP_USERNAME", "").strip()) != bool(env.get("SMTP_PASSWORD", "").strip()):
        errors.append("SMTP_USERNAME and SMTP_PASSWORD must be configured together")

    if env.get("APP_DOMAIN") and env.get("WEB_APP_URL", "").rstrip("/") != "https://" + env["APP_DOMAIN"].strip():
        errors.append("WEB_APP_URL must use APP_DOMAIN")
    if env.get("API_DOMAIN") and not env.get("NEXT_PUBLIC_API_URL", "").startswith("https://" + env["API_DOMAIN"].strip()):
        errors.append("NEXT_PUBLIC_API_URL must use API_DOMAIN")
    if env.get("API_DOMAIN") and not env.get("GOOGLE_OAUTH_REDIRECT_URI", "").startswith("https://" + env["API_DOMAIN"].strip() + "/"):
        errors.append("GOOGLE_OAUTH_REDIRECT_URI must use API_DOMAIN")
    origins = [item.strip() for item in env.get("CORS_ORIGINS", "").split(",") if item.strip()]
    if not origins or any(urlparse(item).scheme != "https" or not urlparse(item).netloc for item in origins):
        errors.append("CORS_ORIGINS must contain comma-separated HTTPS origins")
    if env.get("APP_DOMAIN") and "https://" + env["APP_DOMAIN"].strip() not in origins:
        errors.append("CORS_ORIGINS must include APP_DOMAIN HTTPS origin")


    storage_backend = env.get("MEDIA_STORAGE_BACKEND", "filesystem").strip().lower()
    if storage_backend not in {"filesystem", "s3"}:
        errors.append("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    if storage_backend == "s3":
        if not env.get("MEDIA_S3_BUCKET", "").strip():
            errors.append("MEDIA_S3_BUCKET is required when MEDIA_STORAGE_BACKEND=s3")
        endpoint = env.get("MEDIA_S3_ENDPOINT_URL", "").strip()
        if endpoint:
            parsed = urlparse(endpoint)
            if parsed.scheme != "https" or not parsed.netloc:
                errors.append("MEDIA_S3_ENDPOINT_URL must be an absolute HTTPS URL")
        style = env.get("MEDIA_S3_ADDRESSING_STYLE", "auto").strip()
        if style not in {"auto", "virtual", "path"}:
            errors.append("MEDIA_S3_ADDRESSING_STYLE must be auto, virtual or path")

    if errors:
        print("Production environment validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Production environment configuration passed validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
