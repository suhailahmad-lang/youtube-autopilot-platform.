from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db.models import Channel, User
from app.db.session import get_db_session

router = APIRouter(prefix="/channels", tags=["channels"])


class ChannelCreate(BaseModel):
    youtube_channel_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=200)


class ChannelRename(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    display_name: str = Field(min_length=1, max_length=200)


class ChannelResponse(BaseModel):
    id: UUID
    youtube_channel_id: str
    display_name: str
    status: str


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")


@router.post("", response_model=ChannelResponse, status_code=status.HTTP_201_CREATED)
def create_channel(
    payload: ChannelCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ChannelResponse:
    channel = Channel(
        owner_id=user.id,
        youtube_channel_id=payload.youtube_channel_id.strip(),
        display_name=payload.display_name.strip(),
    )
    db.add(channel)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This YouTube channel is already connected to your account",
        ) from None
    db.refresh(channel)
    return ChannelResponse(
        id=channel.id,
        youtube_channel_id=channel.youtube_channel_id,
        display_name=channel.display_name,
        status=channel.status,
    )


@router.get("", response_model=list[ChannelResponse])
def list_channels(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> list[ChannelResponse]:
    channels = db.scalars(
        select(Channel).where(Channel.owner_id == user.id).order_by(Channel.created_at.desc())
    ).all()
    return [
        ChannelResponse(
            id=channel.id,
            youtube_channel_id=channel.youtube_channel_id,
            display_name=channel.display_name,
            status=channel.status,
        )
        for channel in channels
    ]


@router.get("/{channel_id}", response_model=ChannelResponse)
def get_channel(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ChannelResponse:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise _not_found()
    return ChannelResponse(
        id=channel.id,
        youtube_channel_id=channel.youtube_channel_id,
        display_name=channel.display_name,
        status=channel.status,
    )


@router.patch("/{channel_id}", response_model=ChannelResponse)
def rename_channel(
    channel_id: UUID,
    payload: ChannelRename,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> ChannelResponse:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise _not_found()
    channel.display_name = payload.display_name
    db.commit()
    db.refresh(channel)
    return ChannelResponse(
        id=channel.id,
        youtube_channel_id=channel.youtube_channel_id,
        display_name=channel.display_name,
        status=channel.status,
    )
