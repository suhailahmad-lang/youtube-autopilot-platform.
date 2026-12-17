"""Scheduled live topic research using public YouTube Data API evidence."""
from datetime import datetime, timedelta, timezone

import httpx

from app.topic_research import normalize_video_evidence

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"


def fetch_scheduled_topic_evidence(niche: str, api_key: str, *, limit: int = 20) -> list[dict]:
    now = datetime.now(timezone.utc)
    published_after = (now - timedelta(days=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
    try:
        with httpx.Client(timeout=25.0) as client:
            response = client.get(
                SEARCH_URL,
                params={
                    "key": api_key, "part": "snippet", "type": "video",
                    "q": niche, "publishedAfter": published_after,
                    "order": "viewCount", "safeSearch": "moderate",
                    "regionCode": "IN", "maxResults": limit,
                },
            )
            response.raise_for_status()
            search_items = response.json().get("items", [])
            video_ids = [
                item.get("id", {}).get("videoId")
                for item in search_items
                if isinstance(item, dict) and isinstance(item.get("id"), dict)
            ]
            video_ids = [item for item in video_ids if isinstance(item, str)]
            if not video_ids:
                video_items = []
            else:
                stats = client.get(
                    VIDEOS_URL,
                    params={"key": api_key, "part": "statistics,snippet", "id": ",".join(video_ids)},
                )
                stats.raise_for_status()
                video_items = stats.json().get("items", [])
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("Scheduled YouTube topic research failed") from None
    evidence = normalize_video_evidence(search_items, video_items, now=now)
    return [
        {
            "video_id": item.video_id,
            "title": item.title,
            "channel_title": item.channel_title,
            "published_at": item.published_at.isoformat(),
            "views": item.views,
            "views_per_day": item.views_per_day,
            "engagement_rate": item.engagement_rate,
            "source_url": item.url,
            "suggested_angle": item.suggested_angle,
        }
        for item in evidence[:limit]
    ]
