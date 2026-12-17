"""Evidence-backed topic discovery using the public YouTube Data API."""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import Channel, ChannelProfile
from app.db.session import get_db_session, set_owner_context

router = APIRouter(prefix="/channels", tags=["topic research"])
_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"


class TopicEvidence(BaseModel):
    video_id: str
    title: str
    channel_title: str
    published_at: datetime
    views: int
    likes: int
    comments: int
    views_per_day: float
    engagement_rate: float
    url: str
    suggested_angle: str


class TopicResearchResponse(BaseModel):
    channel_id: UUID
    niche: str
    researched_at: datetime
    lookback_days: int
    evidence_count: int
    caveat: str
    topics: list[TopicEvidence]


def _safe_int(value: object) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, parsed)


def normalize_video_evidence(
    search_items: list[dict],
    video_items: list[dict],
    *,
    now: datetime,
) -> list[TopicEvidence]:
    """Join search snippets to public statistics and rank by recent view velocity."""
    snippets = {
        item.get("id", {}).get("videoId"): item.get("snippet", {})
        for item in search_items
        if isinstance(item, dict)
        and isinstance(item.get("id"), dict)
        and isinstance(item.get("id", {}).get("videoId"), str)
    }
    results: list[TopicEvidence] = []
    for item in video_items:
        if not isinstance(item, dict) or item.get("id") not in snippets:
            continue
        snippet = snippets[item["id"]]
        try:
            published = datetime.fromisoformat(
                str(snippet["publishedAt"]).replace("Z", "+00:00")
            )
        except (KeyError, TypeError, ValueError):
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        age_days = max((now - published).total_seconds() / 86400, 1 / 24)
        statistics = item.get("statistics") or {}
        views = _safe_int(statistics.get("viewCount"))
        likes = _safe_int(statistics.get("likeCount"))
        comments = _safe_int(statistics.get("commentCount"))
        results.append(
            TopicEvidence(
                video_id=item["id"],
                title=str(snippet.get("title") or "Untitled video")[:500],
                channel_title=str(snippet.get("channelTitle") or "Unknown channel")[:200],
                published_at=published,
                views=views,
                likes=likes,
                comments=comments,
                views_per_day=round(views / age_days, 2),
                engagement_rate=round((likes + comments) / views, 5) if views else 0.0,
                url=f"https://www.youtube.com/watch?v={item['id']}",
                suggested_angle=f"Create an original explainer that answers the audience question behind: {str(snippet.get('title') or 'this topic')[:180]}",
            )
        )
    return sorted(results, key=lambda row: (row.views_per_day, row.views), reverse=True)


@router.post("/{channel_id}/topic-research", response_model=TopicResearchResponse)
def research_channel_topics(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    max_results: int = Query(default=20, ge=5, le=50),
) -> TopicResearchResponse:
    """Find recent niche videos and return transparent, source-linked demand signals."""
    set_owner_context(db, user.id)
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    profile = db.get(ChannelProfile, channel_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Configure this channel's strategy first")
    db.commit()

    settings = get_settings()
    if settings.youtube_data_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Topic research requires YOUTUBE_DATA_API_KEY in the API environment",
        )

    now = datetime.now(timezone.utc)
    published_after = (now - timedelta(days=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
    try:
        with httpx.Client(timeout=25.0) as client:
            search_response = client.get(
                _SEARCH_URL,
                params={
                    "key": settings.youtube_data_api_key.get_secret_value(),
                    "part": "snippet",
                    "type": "video",
                    "q": profile.niche,
                    "publishedAfter": published_after,
                    "order": "viewCount",
                    "safeSearch": "moderate",
                    "regionCode": "IN",
                    "maxResults": max_results,
                },
            )
            search_response.raise_for_status()
            search_payload = search_response.json()
            search_items = search_payload.get("items", [])
            video_ids = [
                item.get("id", {}).get("videoId")
                for item in search_items
                if isinstance(item, dict) and isinstance(item.get("id"), dict)
            ]
            video_ids = [video_id for video_id in video_ids if isinstance(video_id, str)]
            if video_ids:
                videos_response = client.get(
                    _VIDEOS_URL,
                    params={
                        "key": settings.youtube_data_api_key.get_secret_value(),
                        "part": "statistics,snippet",
                        "id": ",".join(video_ids),
                    },
                )
                videos_response.raise_for_status()
                video_items = videos_response.json().get("items", [])
            else:
                video_items = []
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (400, 403):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="YouTube Data API rejected the research request; check API enablement and quota",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube topic research is temporarily unavailable",
        ) from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube topic research is temporarily unavailable",
        ) from None

    topics = normalize_video_evidence(search_items, video_items, now=now)
    return TopicResearchResponse(
        channel_id=channel_id,
        niche=profile.niche,
        researched_at=now,
        lookback_days=30,
        evidence_count=len(topics),
        caveat=(
            "These are public search-result signals, not guaranteed trends or forecasts. "
            "View counts can be hidden or delayed; validate every claim and make original content."
        ),
        topics=topics,
    )
