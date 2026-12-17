import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import AuditEvent, Channel, YoutubeOAuthState
from app.db.session import get_db_session, set_owner_context
from app.youtube_credentials import encrypt_youtube_refresh_token

router = APIRouter(prefix="/integrations/youtube", tags=["YouTube integration"])

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
_YOUTUBE_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
_YOUTUBE_SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
)


def _oauth_configuration():
    settings = get_settings()
    if not all(
        (
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret,
            settings.google_oauth_redirect_uri,
            settings.youtube_token_encryption_key,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube integration is not configured",
        )
    return settings


@router.post("/connect")
def begin_youtube_connection(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    settings = _oauth_configuration()
    raw_state = secrets.token_urlsafe(32)
    state_record = YoutubeOAuthState(
        owner_id=user.id,
        state_hash=hashlib.sha256(raw_state.encode("utf-8")).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    db.add(state_record)
    db.commit()

    query = urlencode(
        {
            "client_id": settings.google_oauth_client_id,
            "redirect_uri": settings.google_oauth_redirect_uri,
            "response_type": "code",
            "scope": " ".join(_YOUTUBE_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": raw_state,
        }
    )
    return {"authorization_url": f"{_GOOGLE_AUTH_URL}?{query}"}


@router.get("/callback")
def finish_youtube_connection(
    db: Annotated[Session, Depends(get_db_session)],
    code: str | None = Query(default=None, min_length=1),
    state: str = Query(min_length=20, max_length=256),
    error: str | None = None,
) -> dict[str, object]:
    if error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="YouTube authorization was not completed",
        )
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Authorization code missing")

    settings = _oauth_configuration()
    state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
    state_record = db.scalar(
        select(YoutubeOAuthState).where(YoutubeOAuthState.state_hash == state_hash)
    )
    now = datetime.now(timezone.utc)
    if state_record is None or state_record.consumed_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state")
    expires_at = state_record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state")

    consumed = db.execute(
        update(YoutubeOAuthState)
        .where(
            YoutubeOAuthState.id == state_record.id,
            YoutubeOAuthState.consumed_at.is_(None),
            YoutubeOAuthState.expires_at > now,
        )
        .values(consumed_at=now)
        .execution_options(synchronize_session=False)
    )
    if consumed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired OAuth state")
    owner_id = state_record.owner_id
    db.commit()

    try:
        with httpx.Client(timeout=15.0) as client:
            token_response = client.post(
                _GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret.get_secret_value(),
                    "redirect_uri": settings.google_oauth_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")
            if not access_token:
                raise ValueError("Google token response did not contain an access token")

            channel_response = client.get(
                _YOUTUBE_CHANNELS_URL,
                params={"part": "snippet", "mine": "true"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            channel_response.raise_for_status()
            channel_items = channel_response.json().get("items", [])
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube authorization could not be completed; please try connecting again",
        ) from None

    if not channel_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The authorized Google account has no accessible YouTube channel",
        )

    set_owner_context(db, owner_id)
    connected: list[dict[str, str]] = []
    for item in channel_items:
        youtube_id = item.get("id")
        snippet = item.get("snippet") or {}
        display_name = snippet.get("title")
        if not youtube_id or not display_name:
            continue

        channel = db.scalar(
            select(Channel).where(
                Channel.owner_id == owner_id,
                Channel.youtube_channel_id == youtube_id,
            )
        )
        if channel is None:
            channel = Channel(
                owner_id=owner_id,
                youtube_channel_id=youtube_id,
                display_name=display_name,
                status="connected",
            )
            db.add(channel)
            db.flush()
        else:
            channel.display_name = display_name
            channel.status = "connected"

        if refresh_token:
            encrypted, key_version = encrypt_youtube_refresh_token(refresh_token, channel.id)
            channel.oauth_refresh_token_ciphertext = encrypted
            channel.oauth_key_version = key_version
        elif not channel.oauth_refresh_token_ciphertext:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Google did not issue a refresh token; revoke this app's access and reconnect",
            )

        connected.append({"id": str(channel.id), "youtube_channel_id": youtube_id, "display_name": display_name})

    if not connected:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube did not return a valid channel profile",
        )
    db.commit()
    return {"status": "connected", "channels": connected}


@router.post("/channels/{channel_id}/disconnect")
def disconnect_youtube_channel(
    channel_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    """Revoke Google's refresh token before removing the local credential."""
    from uuid import UUID
    from app.youtube_credentials import decrypt_youtube_refresh_token

    try:
        parsed_id = UUID(channel_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Channel not found") from None
    channel = db.scalar(select(Channel).where(Channel.id == parsed_id, Channel.owner_id == user.id))
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    if not channel.oauth_refresh_token_ciphertext or not channel.oauth_key_version:
        channel.status = "disconnected"
        db.commit()
        return {"status": "disconnected"}
    _oauth_configuration()
    refresh_token = decrypt_youtube_refresh_token(channel.oauth_refresh_token_ciphertext, channel.id, channel.oauth_key_version)
    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.post(_GOOGLE_REVOKE_URL, data={"token": refresh_token})
            response.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Google could not confirm token revocation; local credentials were retained") from None
    channel.oauth_refresh_token_ciphertext = None
    channel.oauth_key_version = None
    channel.status = "disconnected"
    db.add(AuditEvent(
        owner_id=user.id,
        channel_id=channel.id,
        actor_id=str(user.id),
        action="youtube_channel.disconnected",
        resource_type="channel",
        resource_id=str(channel.id),
        details_json={"google_refresh_token_revoked": True},
    ))
    db.commit()
    return {"status": "disconnected"}
