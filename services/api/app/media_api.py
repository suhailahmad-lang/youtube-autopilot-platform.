"""Authenticated media ingestion into the worker's private media volume."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import AuditEvent, Channel
from app.db.session import get_db_session

router = APIRouter(tags=["media assets"])

_VIDEO_TYPES = {
    "video/mp4": (".mp4", "mp4"),
    "video/quicktime": (".mov", "mov"),
    "video/webm": (".webm", "webm"),
}


class MediaUploadResponse(BaseModel):
    media_object_key: str
    content_type: str
    size_bytes: int


def validate_video_header(content_type: str, header: bytes) -> str:
    """Check a small file signature instead of trusting the client MIME header."""
    if content_type not in _VIDEO_TYPES:
        raise ValueError("Only MP4, MOV, and WebM video uploads are supported")
    if content_type in {"video/mp4", "video/quicktime"} and (
        len(header) < 12 or header[4:8] != b"ftyp"
    ):
        raise ValueError("Uploaded file does not have a valid MP4/MOV container header")
    if content_type == "video/webm" and not header.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("Uploaded file does not have a valid WebM container header")
    return _VIDEO_TYPES[content_type][0]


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
    if content_type not in _VIDEO_TYPES:
        raise HTTPException(status_code=415, detail="Only MP4, MOV, and WebM uploads are supported")

    settings = get_settings()
    root = Path(settings.media_storage_root).resolve()
    channel_dir = root / str(channel.id)
    channel_dir.mkdir(parents=True, exist_ok=True)
    resolved_dir = channel_dir.resolve(strict=True)
    try:
        resolved_dir.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=500, detail="Media storage path is not safe") from None

    extension = _VIDEO_TYPES[content_type][0]
    object_name = f"{uuid4().hex}{extension}"
    destination = resolved_dir / object_name
    temporary_path: Path | None = None
    total = 0
    header = b""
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
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())

        if total == 0:
            raise HTTPException(status_code=400, detail="Uploaded video is empty")
        try:
            validate_video_header(content_type, header)
        except ValueError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from None

        os.replace(temporary_path, destination)
        temporary_path = None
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
    db.commit()
    return MediaUploadResponse(
        media_object_key=object_key,
        content_type=content_type,
        size_bytes=total,
    )
