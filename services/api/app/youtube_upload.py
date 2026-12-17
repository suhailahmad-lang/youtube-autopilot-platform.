"""YouTube Data API v3 resumable upload adapter.

This module performs one upload only. Queue claiming, approval validation, retries,
and job-state transitions belong to the worker orchestration layer.
"""
from __future__ import annotations

import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx


TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
VIDEO_SCOPE = "https://www.googleapis.com/auth/youtube.upload"


class YoutubeUploadError(RuntimeError):
    """A safe-to-report upload failure; never contains credentials."""


class YoutubeReauthorizationRequired(YoutubeUploadError):
    """Google rejected the stored refresh token; the channel must reconnect."""


class YoutubeUploadOutcomeUnknown(YoutubeUploadError):
    """A network failure may have happened after YouTube accepted upload bytes."""


@dataclass(frozen=True, slots=True)
class YoutubeUploadResult:
    video_id: str
    status: str


def refresh_access_token(
    *,
    client: httpx.Client,
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> str:
    response = client.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30.0,
    )
    if response.status_code == 400:
        try:
            error = response.json().get("error")
        except (ValueError, AttributeError):
            error = None
        if error in {"invalid_grant", "unauthorized_client"}:
            raise YoutubeReauthorizationRequired(
                "YouTube authorization expired or was revoked; reconnect this channel"
            )
    if response.is_error:
        raise YoutubeUploadError(
            f"Google token refresh failed with HTTP {response.status_code}"
        )
    try:
        token = response.json()["access_token"]
    except (ValueError, KeyError, TypeError):
        raise YoutubeUploadError("Google token refresh returned an invalid response") from None
    if not isinstance(token, str) or not token:
        raise YoutubeUploadError("Google token refresh returned an empty access token")
    return token


def _video_metadata(candidate: Any) -> dict[str, Any]:
    extra = candidate.metadata_json or {}
    snippet: dict[str, Any] = {
        "title": candidate.title,
        "description": candidate.description,
        "categoryId": str(extra.get("category_id", "22")),
    }
    tags = extra.get("tags", [])
    if tags:
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise YoutubeUploadError("Candidate tags must be a list of strings")
        snippet["tags"] = tags[:500]

    privacy = extra.get("privacy_status", "private")
    if privacy not in {"private", "unlisted", "public"}:
        raise YoutubeUploadError("Candidate privacy_status must be private, unlisted, or public")

    status: dict[str, Any] = {"privacyStatus": privacy}
    made_for_kids = extra.get("made_for_kids")
    if made_for_kids is not None:
        if not isinstance(made_for_kids, bool):
            raise YoutubeUploadError("Candidate made_for_kids must be a boolean")
        status["selfDeclaredMadeForKids"] = made_for_kids

    return {"snippet": snippet, "status": status}


def upload_video_resumable(
    *,
    client: httpx.Client,
    access_token: str,
    media_path: Path,
    candidate: Any,
    chunk_size: int = 8 * 1024 * 1024,
) -> YoutubeUploadResult:
    """Upload a local media file using Google's resumable upload protocol."""
    media_path = media_path.resolve(strict=True)
    if not media_path.is_file():
        raise YoutubeUploadError("Configured media object is not a regular file")
    if chunk_size < 256 * 1024:
        raise ValueError("chunk_size must be at least 256 KiB")

    content_type = mimetypes.guess_type(media_path.name)[0] or "application/octet-stream"
    metadata = _video_metadata(candidate)
    size = media_path.stat().st_size
    if size <= 0:
        raise YoutubeUploadError("Video file is empty")

    start = client.post(
        UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": content_type,
            "X-Upload-Content-Length": str(size),
        },
        content=json.dumps(metadata, separators=(",", ":")),
        timeout=30.0,
    )
    if start.is_error:
        raise YoutubeUploadError(
            f"YouTube upload session creation failed with HTTP {start.status_code}"
        )
    upload_url = start.headers.get("Location")
    if not upload_url:
        raise YoutubeUploadError("YouTube did not return a resumable upload URL")
    parsed = urlparse(upload_url)
    if parsed.scheme != "https" or parsed.hostname != "www.googleapis.com":
        raise YoutubeUploadError("YouTube returned an unexpected upload host")

    with media_path.open("rb") as media:
        offset = 0
        consecutive_no_progress = 0
        while offset < size:
            chunk = media.read(chunk_size)
            if not chunk:
                raise YoutubeUploadError("Media file ended before the declared size")
            end = offset + len(chunk) - 1
            try:
                response = client.put(
                    upload_url,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Length": str(len(chunk)),
                        "Content-Type": content_type,
                        "Content-Range": f"bytes {offset}-{end}/{size}",
                    },
                    content=chunk,
                    timeout=120.0,
                )
            except httpx.HTTPError as exc:
                raise YoutubeUploadOutcomeUnknown(
                    "YouTube upload connection failed after a media request; automatic retry is paused " 
                    "to prevent duplicate videos"
                ) from exc
            if response.status_code in {200, 201}:
                try:
                    payload = response.json()
                    video_id = payload["id"]
                    status = payload["status"]["uploadStatus"]
                except (ValueError, KeyError, TypeError):
                    raise YoutubeUploadOutcomeUnknown(
                        "YouTube returned a completion response without a usable video ID; " 
                        "automatic retry is paused"
                    ) from None
                if not isinstance(video_id, str) or not video_id:
                    raise YoutubeUploadOutcomeUnknown(
                        "YouTube may have completed the upload but did not return a usable video ID; " 
                        "automatic retry is paused"
                    )
                return YoutubeUploadResult(video_id=video_id, status=str(status))
            if response.status_code == 308:
                accepted_range = response.headers.get("Range")
                # Google may omit Range when it has not accepted any bytes yet.
                acknowledged = offset - 1
                if accepted_range is not None:
                    if not accepted_range.startswith("bytes=0-"):
                        raise YoutubeUploadError(
                            "YouTube returned an invalid resumable-upload range"
                        )
                    try:
                        acknowledged = int(accepted_range.removeprefix("bytes=0-"))
                    except ValueError:
                        raise YoutubeUploadError(
                            "YouTube returned an invalid resumable-upload range"
                        ) from None
                if acknowledged < offset - 1 or acknowledged > end:
                    raise YoutubeUploadError(
                        "YouTube acknowledged an unexpected media byte range"
                    )
                next_offset = acknowledged + 1
                if next_offset == offset:
                    consecutive_no_progress += 1
                    if consecutive_no_progress > 3:
                        raise YoutubeUploadError(
                            "YouTube resumable upload made no progress after repeated retries"
                        )
                else:
                    consecutive_no_progress = 0
                offset = next_offset
                media.seek(offset)
                continue
            if response.status_code == 408 or response.status_code >= 500:
                raise YoutubeUploadOutcomeUnknown(
                    f"YouTube returned HTTP {response.status_code} after a media request; " 
                    "automatic retry is paused to prevent duplicate videos"
                )
            if response.is_error:
                raise YoutubeUploadError(
                    f"YouTube media upload failed with HTTP {response.status_code}"
                )
            raise YoutubeUploadError(
                f"YouTube returned unexpected resumable-upload status {response.status_code}"
            )

    raise YoutubeUploadError("YouTube upload ended without a completion response")
