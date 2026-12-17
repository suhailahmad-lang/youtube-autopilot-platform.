"""Authenticated media ingestion into the worker's private media volume."""
from __future__ import annotations

import hashlib
import hmac
import mimetypes
import os
import tempfile
import time
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import AuditEvent, Channel, ProductionJobRecord, VideoCandidateRecord
from app.db.session import get_db_session
from app.media_validation import validate_video_header, video_extension
from app.media_storage import MediaStorageError, delete_object, iter_object, put_file

router = APIRouter(tags=["media assets"])


def _media_signature(candidate_id: UUID, owner_id: UUID, expires: int) -> str:
    settings = get_settings()
    payload = f"{candidate_id}:{owner_id}:{expires}".encode("utf-8")
    master_key = settings.app_secret_key.get_secret_value().encode("utf-8")
    key = hmac.new(master_key, b"youtube-autopilot-media-url-v1", hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _safe_media_path(object_key: str) -> Path:
    if not object_key or object_key.startswith("/") or "\\" in object_key:
        raise HTTPException(status_code=404, detail="Media asset not found")
    if any(part in {"", ".", ".."} for part in object_key.split("/")):
        raise HTTPException(status_code=404, detail="Media asset not found")
    try:
        root = Path(get_settings().media_storage_root).resolve(strict=True)
        path = (root / object_key).resolve(strict=True)
        path.relative_to(root)
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="Media asset not found") from None
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Media asset not found")
    return path


@router.get("/candidates/{candidate_id}/media-url")
def create_candidate_media_url(
    candidate_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    candidate = db.scalar(
        select(VideoCandidateRecord)
        .join(Channel, VideoCandidateRecord.channel_id == Channel.id)
        .where(VideoCandidateRecord.id == candidate_id, Channel.owner_id == user.id)
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    expires = int(time.time()) + 1800
    signature = _media_signature(candidate.id, user.id, expires)
    return {
        "url": (
            f"/candidates/{candidate.id}/media?owner_id={user.id}"
            f"&expires={expires}&signature={signature}"
        )
    }


@router.get("/candidates/{candidate_id}/media")
def stream_candidate_media(
    candidate_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    owner_id: UUID,
    expires: int = Query(gt=0),
    signature: str = Query(min_length=64, max_length=64),
):
    now = int(time.time())
    if expires < now or expires > now + 1800:
        raise HTTPException(status_code=403, detail="Media link has expired")
    expected = _media_signature(candidate_id, owner_id, expires)
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=403, detail="Invalid media link")

    from app.db.session import set_owner_context

    set_owner_context(db, owner_id)
    candidate = db.scalar(
        select(VideoCandidateRecord)
        .join(Channel, VideoCandidateRecord.channel_id == Channel.id)
        .where(
            VideoCandidateRecord.id == candidate_id,
            Channel.owner_id == owner_id,
        )
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="Media asset not found")
    media_type = mimetypes.guess_type(candidate.media_object_key)[0] or "application/octet-stream"
    try:
        return StreamingResponse(
            iter_object(candidate.media_object_key),
            media_type=media_type,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"},
        )
    except MediaStorageError:
        raise HTTPException(status_code=404, detail="Media asset not found") from None





class MediaUploadResponse(BaseModel):
    media_object_key: str
    content_type: str
    size_bytes: int
    media_sha256: str


@router.post(
    "/channels/{channel_id}/media",
    response_model=MediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_channel_media(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    file: Annotated[UploadFile, File()],
) -> MediaUploadResponse:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")

    content_type = (file.content_type or "").lower()
    try:
        extension = video_extension(content_type)
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from None

    settings = get_settings()
    root = Path(settings.media_storage_root).resolve()
    channel_dir = root / str(channel.id)
    channel_dir.mkdir(parents=True, exist_ok=True)
    resolved_dir = channel_dir.resolve(strict=True)
    try:
        resolved_dir.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=500, detail="Media storage path is not safe") from None

    object_name = f"{uuid4().hex}{extension}"
    destination = resolved_dir / object_name
    temporary_path: Path | None = None
    total = 0
    header = b""
    media_digest = hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".upload-", suffix=".part", dir=resolved_dir, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > settings.media_max_upload_bytes:
                    raise HTTPException(status_code=413, detail="Video exceeds the configured upload limit")
                if len(header) < 32:
                    header += chunk[: 32 - len(header)]
                media_digest.update(chunk)
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())

        if total == 0:
            raise HTTPException(status_code=400, detail="Uploaded video is empty")
        try:
            validate_video_header(content_type, header)
        except ValueError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from None

        object_key = f"{channel.id}/{object_name}"
        put_file(temporary_path, object_key, content_type=content_type)
    except MediaStorageError as exc:
        raise HTTPException(status_code=503, detail="Media storage is temporarily unavailable") from exc
    finally:
        await file.close()
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    object_key = f"{channel.id}/{object_name}"
    db.add(
        AuditEvent(
            owner_id=user.id,
            channel_id=channel.id,
            actor_id=str(user.id),
            action="media.uploaded",
            resource_type="media_asset",
            resource_id=object_name,
            details_json={"content_type": content_type, "size_bytes": total},
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            delete_object(object_key)
        except MediaStorageError:
            pass
        raise
    return MediaUploadResponse(
        media_object_key=object_key,
        content_type=content_type,
        size_bytes=total,
        media_sha256=media_digest.hexdigest(),
    )


def _production_media_signature(job_id: UUID, owner_id: UUID, expires: int) -> str:
    settings = get_settings()
    payload = f"production:{job_id}:{owner_id}:{expires}".encode("utf-8")
    master_key = settings.app_secret_key.get_secret_value().encode("utf-8")
    key = hmac.new(master_key, b"youtube-autopilot-production-media-url-v1", hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


@router.get("/channels/{channel_id}/production-jobs/{job_id}/media-url")
def create_production_media_url(
    channel_id: UUID,
    job_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    """Create a short-lived preview link for an owner's video awaiting review."""
    job = db.scalar(
        select(ProductionJobRecord).join(
            Channel, ProductionJobRecord.channel_id == Channel.id
        ).where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == user.id,
            Channel.owner_id == user.id,
            ProductionJobRecord.status == "awaiting_video_review",
        )
    )
    if job is None or not job.output_media_object_key:
        raise HTTPException(status_code=404, detail="Review video not found")
    expires = int(time.time()) + 900
    signature = _production_media_signature(job.id, user.id, expires)
    return {
        "url": (
            f"/channels/{channel_id}/production-jobs/{job.id}/media"
            f"?owner_id={user.id}&expires={expires}&signature={signature}"
        )
    }


@router.get("/channels/{channel_id}/production-jobs/{job_id}/media")
def stream_production_media(
    channel_id: UUID,
    job_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    owner_id: UUID,
    expires: int = Query(gt=0),
    signature: str = Query(min_length=64, max_length=64),
):
    """Stream a reviewed output only while its signed preview link is valid."""
    now = int(time.time())
    if expires < now or expires > now + 900:
        raise HTTPException(status_code=403, detail="Media link has expired")
    expected = _production_media_signature(job_id, owner_id, expires)
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=403, detail="Invalid media link")

    from app.db.session import set_owner_context

    set_owner_context(db, owner_id)
    job = db.scalar(
        select(ProductionJobRecord).join(
            Channel, ProductionJobRecord.channel_id == Channel.id
        ).where(
            ProductionJobRecord.id == job_id,
            ProductionJobRecord.channel_id == channel_id,
            ProductionJobRecord.owner_id == owner_id,
            Channel.owner_id == owner_id,
            ProductionJobRecord.status == "awaiting_video_review",
        )
    )
    if job is None or not job.output_media_object_key:
        raise HTTPException(status_code=404, detail="Review video not found")
    media_type = mimetypes.guess_type(job.output_media_object_key)[0] or "application/octet-stream"
    try:
        return StreamingResponse(
            iter_object(job.output_media_object_key),
            media_type=media_type,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"},
        )
    except MediaStorageError:
        raise HTTPException(status_code=404, detail="Review video not found") from None


def _thumbnail_signature(draft_id: UUID, owner_id: UUID, expires: int) -> str:
    settings = get_settings()
    payload = f"thumbnail:{draft_id}:{owner_id}:{expires}".encode("utf-8")
    master_key = settings.app_secret_key.get_secret_value().encode("utf-8")
    key = hmac.new(master_key, b"youtube-autopilot-thumbnail-url-v1", hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


@router.get("/channels/{channel_id}/script-drafts/{draft_id}/thumbnail-url")
def create_script_thumbnail_url(
    channel_id: UUID,
    draft_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    """Create a short-lived owner-only preview URL for a private script thumbnail."""
    from app.db.models import ScriptDraftRecord

    draft = db.scalar(
        select(ScriptDraftRecord).join(Channel, ScriptDraftRecord.channel_id == Channel.id).where(
            ScriptDraftRecord.id == draft_id,
            ScriptDraftRecord.channel_id == channel_id,
            ScriptDraftRecord.owner_id == user.id,
            Channel.owner_id == user.id,
            ScriptDraftRecord.status == "pending_review",
        )
    )
    seo = (draft.script_json or {}).get("seo") if draft else None
    if not isinstance(seo, dict) or not seo.get("thumbnail_object_key"):
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    expires = int(time.time()) + 900
    signature = _thumbnail_signature(draft.id, user.id, expires)
    return {"url": f"/channels/{channel_id}/script-drafts/{draft.id}/thumbnail?owner_id={user.id}&expires={expires}&signature={signature}"}


@router.get("/channels/{channel_id}/script-drafts/{draft_id}/thumbnail")
def stream_script_thumbnail(
    channel_id: UUID,
    draft_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    owner_id: UUID,
    expires: int = Query(gt=0),
    signature: str = Query(min_length=64, max_length=64),
):
    """Stream a thumbnail only through a valid, short-lived owner-bound signature."""
    from app.db.models import ScriptDraftRecord
    now = int(time.time())
    if expires < now or expires > now + 900:
        raise HTTPException(status_code=403, detail="Media link has expired")
    if not hmac.compare_digest(_thumbnail_signature(draft_id, owner_id, expires), signature):
        raise HTTPException(status_code=403, detail="Invalid media link")
    from app.db.session import set_owner_context
    set_owner_context(db, owner_id)
    draft = db.scalar(
        select(ScriptDraftRecord).join(Channel, ScriptDraftRecord.channel_id == Channel.id).where(
            ScriptDraftRecord.id == draft_id,
            ScriptDraftRecord.channel_id == channel_id,
            ScriptDraftRecord.owner_id == owner_id,
            Channel.owner_id == owner_id,
            ScriptDraftRecord.status == "pending_review",
        )
    )
    seo = (draft.script_json or {}).get("seo") if draft else None
    object_key = seo.get("thumbnail_object_key") if isinstance(seo, dict) else None
    if not object_key:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    if not object_key.endswith(".png"):
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    try:
        return StreamingResponse(
            iter_object(object_key),
            media_type="image/png",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"},
        )
    except MediaStorageError:
        raise HTTPException(status_code=404, detail="Thumbnail not found") from None
