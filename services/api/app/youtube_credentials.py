import base64
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings


def encrypt_youtube_refresh_token(refresh_token: str, channel_id: UUID) -> tuple[str, str]:
    settings = get_settings()
    configured_key = settings.youtube_token_encryption_key
    if configured_key is None:
        raise RuntimeError("YouTube token encryption is not configured")
    key = base64.urlsafe_b64decode(configured_key.get_secret_value().encode("ascii"))
    nonce = secrets.token_bytes(12)
    key_version = settings.youtube_token_key_version
    associated_data = f"youtube-refresh-token:{channel_id}:{key_version}".encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, refresh_token.encode("utf-8"), associated_data)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return encoded, key_version


def decrypt_youtube_refresh_token(ciphertext: str, channel_id: UUID, key_version: str) -> str:
    settings = get_settings()
    configured_key = settings.youtube_token_encryption_key
    if configured_key is None:
        raise RuntimeError("YouTube token encryption is not configured")
    if key_version != settings.youtube_token_key_version:
        raise RuntimeError("The YouTube token requires an unavailable encryption key version")
    key = base64.urlsafe_b64decode(configured_key.get_secret_value().encode("ascii"))
    payload = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    nonce, encrypted = payload[:12], payload[12:]
    associated_data = f"youtube-refresh-token:{channel_id}:{key_version}".encode("utf-8")
    return AESGCM(key).decrypt(nonce, encrypted, associated_data).decode("utf-8")


def encrypt_youtube_upload_session(upload_url: str, job_id: UUID) -> tuple[str, str]:
    """Encrypt a resumable upload URL; it is a bearer capability."""
    settings = get_settings()
    configured_key = settings.youtube_token_encryption_key
    if configured_key is None:
        raise RuntimeError("YouTube token encryption is not configured")
    key = base64.urlsafe_b64decode(configured_key.get_secret_value().encode("ascii"))
    nonce = secrets.token_bytes(12)
    key_version = settings.youtube_token_key_version
    associated_data = f"youtube-upload-session:{job_id}:{key_version}".encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, upload_url.encode("utf-8"), associated_data)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return encoded, key_version


def decrypt_youtube_upload_session(ciphertext: str, job_id: UUID, key_version: str) -> str:
    """Decrypt a resumable upload URL only for its owning publish job."""
    settings = get_settings()
    configured_key = settings.youtube_token_encryption_key
    if configured_key is None:
        raise RuntimeError("YouTube token encryption is not configured")
    if key_version != settings.youtube_token_key_version:
        raise RuntimeError("The upload session requires an unavailable encryption key version")
    key = base64.urlsafe_b64decode(configured_key.get_secret_value().encode("ascii"))
    payload = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    if len(payload) <= 12:
        raise RuntimeError("Stored YouTube upload session is invalid")
    nonce, encrypted = payload[:12], payload[12:]
    associated_data = f"youtube-upload-session:{job_id}:{key_version}".encode("utf-8")
    return AESGCM(key).decrypt(nonce, encrypted, associated_data).decode("utf-8")
