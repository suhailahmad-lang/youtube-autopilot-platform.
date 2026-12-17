"""Private media storage backends (local filesystem or S3-compatible object storage)."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Iterator
from urllib.parse import urlparse

from app.config import get_settings


class MediaStorageError(RuntimeError):
    """Raised when a private media object cannot be read or written."""


def _validate_key(object_key: str) -> str:
    if not isinstance(object_key, str) or not object_key or "\\" in object_key:
        raise ValueError("Media object key must be a non-empty relative POSIX path")
    key = PurePosixPath(object_key)
    if key.is_absolute() or any(part in {"", ".", ".."} for part in object_key.split("/")):
        raise ValueError("Media object key contains an unsafe path segment")
    return key.as_posix()


def _s3_client():
    settings = get_settings()
    if not settings.media_s3_bucket:
        raise MediaStorageError("S3 media storage is not configured")
    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:
        raise MediaStorageError("S3 storage requires the boto3 package") from exc
    return boto3.client(
        "s3",
        endpoint_url=settings.media_s3_endpoint_url or None,
        region_name=settings.media_s3_region or None,
        aws_access_key_id=settings.media_s3_access_key_id or None,
        aws_secret_access_key=settings.media_s3_secret_access_key.get_secret_value()
        if settings.media_s3_secret_access_key else None,
        aws_session_token=settings.media_s3_session_token.get_secret_value()
        if settings.media_s3_session_token else None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": settings.media_s3_addressing_style},
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


def storage_backend() -> str:
    return get_settings().media_storage_backend


def put_file(source: Path, object_key: str, *, content_type: str | None = None) -> None:
    key = _validate_key(object_key)
    settings = get_settings()
    if settings.media_storage_backend == "filesystem":
        root = Path(settings.media_storage_root).resolve()
        destination = (root / key).resolve()
        try:
            destination.relative_to(root)
        except ValueError:
            raise MediaStorageError("Media object path escapes storage root") from None
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.{os.getpid()}.upload")
        try:
            with source.open("rb") as src, temporary.open("wb") as dst:
                while chunk := src.read(8 * 1024 * 1024):
                    dst.write(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return
    if settings.media_storage_backend != "s3":
        raise MediaStorageError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    extra = {"ContentType": content_type} if content_type else {}
    try:
        _s3_client().upload_file(str(source), settings.media_s3_bucket, key, ExtraArgs=extra)
    except Exception as exc:
        raise MediaStorageError("Could not store private media object") from exc


def download_file(object_key: str, destination: Path) -> Path:
    key = _validate_key(object_key)
    settings = get_settings()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if settings.media_storage_backend == "filesystem":
        root = Path(settings.media_storage_root).resolve(strict=True)
        source = (root / key).resolve(strict=True)
        try:
            source.relative_to(root)
        except ValueError:
            raise MediaStorageError("Media object path escapes storage root") from None
        if not source.is_file():
            raise MediaStorageError("Media object not found")
        with source.open("rb") as src, destination.open("wb") as dst:
            while chunk := src.read(8 * 1024 * 1024):
                dst.write(chunk)
        return destination
    if settings.media_storage_backend != "s3":
        raise MediaStorageError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    try:
        _s3_client().download_file(settings.media_s3_bucket, key, str(destination))
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise MediaStorageError("Could not retrieve private media object") from exc
    return destination


def delete_object(object_key: str) -> None:
    key = _validate_key(object_key)
    settings = get_settings()
    if settings.media_storage_backend == "filesystem":
        root = Path(settings.media_storage_root).resolve()
        target = (root / key).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            raise MediaStorageError("Media object path escapes storage root") from None
        target.unlink(missing_ok=True)
        return
    if settings.media_storage_backend != "s3":
        raise MediaStorageError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    try:
        _s3_client().delete_object(Bucket=settings.media_s3_bucket, Key=key)
    except Exception as exc:
        raise MediaStorageError("Could not delete private media object") from exc


def iter_object(object_key: str, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    key = _validate_key(object_key)
    settings = get_settings()
    if settings.media_storage_backend == "filesystem":
        root = Path(settings.media_storage_root).resolve(strict=True)
        source = (root / key).resolve(strict=True)
        try:
            source.relative_to(root)
        except ValueError:
            raise MediaStorageError("Media object path escapes storage root") from None
        if not source.is_file():
            raise MediaStorageError("Media object not found")
        with source.open("rb") as stream:
            while chunk := stream.read(chunk_size):
                yield chunk
        return
    if settings.media_storage_backend != "s3":
        raise MediaStorageError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    body = None
    try:
        body = _s3_client().get_object(Bucket=settings.media_s3_bucket, Key=key)["Body"]
        while chunk := body.read(chunk_size):
            yield chunk
    except Exception as exc:
        raise MediaStorageError("Could not stream private media object") from exc
    finally:
        if body is not None:
            body.close()


def object_exists(object_key: str) -> bool:
    key = _validate_key(object_key)
    settings = get_settings()
    if settings.media_storage_backend == "filesystem":
        try:
            root = Path(settings.media_storage_root).resolve(strict=True)
            target = (root / key).resolve(strict=True)
            target.relative_to(root)
            return target.is_file()
        except (OSError, ValueError):
            return False
    if settings.media_storage_backend != "s3":
        raise MediaStorageError("MEDIA_STORAGE_BACKEND must be filesystem or s3")
    try:
        _s3_client().head_object(Bucket=settings.media_s3_bucket, Key=key)
        return True
    except Exception as exc:
        response = getattr(exc, "response", {})
        code = str(response.get("Error", {}).get("Code", ""))
        if code in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise MediaStorageError("Could not verify private media object") from exc
