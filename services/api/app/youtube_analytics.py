"""Owner-scoped YouTube Analytics API and daily snapshot persistence."""
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import get_settings
from app.db.models import Channel, ChannelAnalyticsSnapshot
from app.db.session import get_db_session, set_owner_context
from app.youtube_credentials import decrypt_youtube_refresh_token
from app.youtube_upload import (
    YoutubeReauthorizationRequired,
    YoutubeUploadError,
    refresh_access_token,
)

router = APIRouter(prefix="/channels", tags=["YouTube analytics"])
_REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
_METRICS = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "subscribersGained",
    "subscribersLost",
    "likes",
    "comments",
    "shares",
)
_METRIC_KEYS = (
    "views",
    "estimated_minutes_watched",
    "average_view_duration_seconds",
    "subscribers_gained",
    "subscribers_lost",
    "likes",
    "comments",
    "shares",
)


class AnalyticsSyncResponse(BaseModel):
    channel_id: UUID
    start_date: date
    end_date: date
    days_synced: int
    rows: list[dict]


def normalize_report_rows(payload: dict) -> list[tuple[date, dict]]:
    """Convert YouTube's positional report rows into stable, typed metric objects."""
    headers = payload.get("columnHeaders")
    rows = payload.get("rows", [])
    if not isinstance(headers, list) or not isinstance(rows, list):
        raise ValueError("YouTube Analytics returned an invalid report")
    positions = {
        item.get("name"): index
        for index, item in enumerate(headers)
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }
    required = {"day", *_METRICS}
    if not required.issubset(positions):
        raise ValueError("YouTube Analytics report is missing required metrics")

    normalized: list[tuple[date, dict]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < len(headers):
            raise ValueError("YouTube Analytics returned a malformed report row")
        try:
            report_day = date.fromisoformat(str(row[positions["day"]]))
            values = {
                key: float(row[positions[metric]])
                for key, metric in zip(_METRIC_KEYS, _METRICS, strict=True)
            }
        except (TypeError, ValueError, IndexError):
            raise ValueError("YouTube Analytics returned invalid metric values") from None
        if any(value < 0 for value in values.values()):
            raise ValueError("YouTube Analytics returned negative metric values")
        # Counts are represented as integers; duration and watch-time retain precision.
        for key in ("views", "subscribers_gained", "subscribers_lost", "likes", "comments", "shares"):
            values[key] = int(values[key])
        normalized.append((report_day, values))
    return normalized


def _date_range(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    today = date.today()
    end = end_date or today - timedelta(days=2)  # YouTube reporting has a processing delay.
    start = start_date or end - timedelta(days=27)
    if end > today or start > end or (end - start).days > 364:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Analytics date range must be ordered, not future-dated, and at most 365 days",
        )
    return start, end


def _owned_channel(db: Session, owner_id: UUID, channel_id: UUID) -> Channel:
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == owner_id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    if not channel.oauth_refresh_token_ciphertext or not channel.oauth_key_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Connect this YouTube channel before syncing analytics",
        )
    return channel


@router.post("/{channel_id}/analytics/sync", response_model=AnalyticsSyncResponse)
def sync_channel_analytics(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
) -> AnalyticsSyncResponse:
    start, end = _date_range(start_date, end_date)
    set_owner_context(db, user.id)
    channel = _owned_channel(db, user.id, channel_id)
    # Release the DB transaction before making outbound Google requests.
    db.commit()
    settings = get_settings()
    if not all((settings.google_oauth_client_id, settings.google_oauth_client_secret)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube integration is not configured",
        )
    try:
        refresh_token = decrypt_youtube_refresh_token(
            channel.oauth_refresh_token_ciphertext,
            channel.id,
            channel.oauth_key_version,
        )
        with httpx.Client(timeout=30.0) as client:
            access_token = refresh_access_token(
                client=client,
                client_id=settings.google_oauth_client_id,
                client_secret=settings.google_oauth_client_secret.get_secret_value(),
                refresh_token=refresh_token,
            )
            response = client.get(
                _REPORTS_URL,
                params={
                    "ids": "channel==MINE",
                    "startDate": start.isoformat(),
                    "endDate": end.isoformat(),
                    "metrics": ",".join(_METRICS),
                    "dimensions": "day",
                    "sort": "day",
                },
                headers={"Authorization": f"Bearer {access_token}"},
            )
            response.raise_for_status()
            report = response.json()
        daily_rows = normalize_report_rows(report)
    except YoutubeReauthorizationRequired:
        channel.status = "reauthorization_required"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="YouTube authorization expired; reconnect this channel",
        ) from None
    except YoutubeUploadError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not refresh YouTube authorization for analytics",
        ) from None
    except httpx.HTTPError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube Analytics is temporarily unavailable",
        ) from None
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="YouTube Analytics returned an invalid report",
        ) from None

    set_owner_context(db, user.id)
    for report_day, metrics in daily_rows:
        snapshot = db.scalar(
            select(ChannelAnalyticsSnapshot).where(
                ChannelAnalyticsSnapshot.owner_id == user.id,
                ChannelAnalyticsSnapshot.channel_id == channel.id,
                ChannelAnalyticsSnapshot.report_date == report_day,
            )
        )
        if snapshot is None:
            snapshot = ChannelAnalyticsSnapshot(
                owner_id=user.id,
                channel_id=channel.id,
                report_date=report_day,
                metrics_json=metrics,
            )
            db.add(snapshot)
        else:
            snapshot.metrics_json = metrics
    db.commit()
    return AnalyticsSyncResponse(
        channel_id=channel.id,
        start_date=start,
        end_date=end,
        days_synced=len(daily_rows),
        rows=[
            {"date": report_day.isoformat(), **metrics}
            for report_day, metrics in daily_rows
        ],
    )


@router.get("/{channel_id}/analytics")
def get_channel_analytics(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
) -> dict:
    start, end = _date_range(start_date, end_date)
    set_owner_context(db, user.id)
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    snapshots = db.scalars(
        select(ChannelAnalyticsSnapshot)
        .where(
            ChannelAnalyticsSnapshot.owner_id == user.id,
            ChannelAnalyticsSnapshot.channel_id == channel.id,
            ChannelAnalyticsSnapshot.report_date >= start,
            ChannelAnalyticsSnapshot.report_date <= end,
        )
        .order_by(ChannelAnalyticsSnapshot.report_date.asc())
    ).all()
    return {
        "channel_id": channel.id,
        "start_date": start,
        "end_date": end,
        "days_available": len(snapshots),
        "rows": [
            {"date": item.report_date, **item.metrics_json}
            for item in snapshots
        ],
    }

def _summarize_snapshots(snapshots: list[ChannelAnalyticsSnapshot]) -> dict:
    metrics = [snapshot.metrics_json for snapshot in snapshots]
    views = sum(int(item.get("views", 0)) for item in metrics)
    watch_minutes = sum(float(item.get("estimated_minutes_watched", 0)) for item in metrics)
    gained = sum(int(item.get("subscribers_gained", 0)) for item in metrics)
    lost = sum(int(item.get("subscribers_lost", 0)) for item in metrics)
    likes = sum(int(item.get("likes", 0)) for item in metrics)
    comments = sum(int(item.get("comments", 0)) for item in metrics)
    shares = sum(int(item.get("shares", 0)) for item in metrics)
    weighted_duration = sum(
        float(item.get("average_view_duration_seconds", 0)) * int(item.get("views", 0))
        for item in metrics
    )
    return {
        "days_with_data": len(snapshots),
        "views": views,
        "watch_hours": round(watch_minutes / 60, 2),
        "average_view_duration_seconds": round(weighted_duration / views, 2) if views else 0,
        "net_subscribers": gained - lost,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "engagement_per_view": round((likes + comments + shares) / views, 5) if views else 0,
    }


def _percentage_change(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return round((current - previous) / previous * 100, 1)


def build_analytics_insights(
    snapshots: list[ChannelAnalyticsSnapshot],
    *,
    current_start: date,
    current_end: date,
    previous_start: date,
    previous_end: date,
) -> dict:
    current_rows = [
        row for row in snapshots if current_start <= row.report_date <= current_end
    ]
    previous_rows = [
        row for row in snapshots if previous_start <= row.report_date <= previous_end
    ]
    current = _summarize_snapshots(current_rows)
    previous = _summarize_snapshots(previous_rows)
    changes = {
        key: _percentage_change(current[key], previous[key])
        for key in ("views", "watch_hours", "average_view_duration_seconds", "net_subscribers", "engagement_per_view")
    }
    recommendations = []
    views_change = changes["views"]
    duration_change = changes["average_view_duration_seconds"]
    engagement_change = changes["engagement_per_view"]
    if views_change is not None and views_change <= -10:
        recommendations.append(
            "Views fell versus the previous week. Compare topic relevance and title/thumbnail clarity before increasing upload volume."
        )
    elif views_change is not None and views_change >= 10:
        recommendations.append(
            "Views rose versus the previous week. Review the topics and formats published in this period to identify repeatable patterns."
        )
    if duration_change is not None and duration_change <= -10:
        recommendations.append(
            "Average view duration declined. Review the opening, pacing, and whether the video delivers its promised payoff early."
        )
    if engagement_change is not None and engagement_change <= -10:
        recommendations.append(
            "Engagement per view declined. Test clearer audience questions and more relevant calls to action."
        )
    if not recommendations:
        recommendations.append(
            "No strong week-over-week signal is available yet. Keep collecting data and compare results by topic and format."
        )
    return {
        "current_period": {"start_date": current_start.isoformat(), "end_date": current_end.isoformat(), **current},
        "previous_period": {"start_date": previous_start.isoformat(), "end_date": previous_end.isoformat(), **previous},
        "changes_percent": changes,
        "recommendations": recommendations,
        "caveat": "Directional heuristics based on daily channel aggregates; not causal conclusions. Allow for reporting delays and compare similar publishing periods.",
    }


@router.get("/{channel_id}/analytics/insights")
def get_channel_analytics_insights(
    channel_id: UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db_session)],
) -> dict:
    end = date.today() - timedelta(days=2)
    current_start = end - timedelta(days=6)
    previous_end = current_start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=6)
    set_owner_context(db, user.id)
    channel = db.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.owner_id == user.id)
    )
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    snapshots = list(
        db.scalars(
            select(ChannelAnalyticsSnapshot).where(
                ChannelAnalyticsSnapshot.owner_id == user.id,
                ChannelAnalyticsSnapshot.channel_id == channel_id,
                ChannelAnalyticsSnapshot.report_date >= previous_start,
                ChannelAnalyticsSnapshot.report_date <= end,
            )
        )
    )
    return build_analytics_insights(
        snapshots,
        current_start=current_start,
        current_end=end,
        previous_start=previous_start,
        previous_end=previous_end,
    )
