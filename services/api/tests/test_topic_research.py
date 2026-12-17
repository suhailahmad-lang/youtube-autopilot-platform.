import os

os.environ.setdefault("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")

from datetime import datetime, timezone

from app.topic_research import normalize_video_evidence


def test_topic_evidence_joins_statistics_and_ranks_by_view_velocity():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    search_items = [
        {"id": {"videoId": "older"}, "snippet": {
            "title": "Older topic", "channelTitle": "Channel A",
            "publishedAt": "2026-12-07T00:00:00Z",
        }},
        {"id": {"videoId": "newer"}, "snippet": {
            "title": "Newer topic", "channelTitle": "Channel B",
            "publishedAt": "2026-12-16T00:00:00Z",
        }},
    ]
    video_items = [
        {"id": "older", "statistics": {"viewCount": "10000", "likeCount": "500", "commentCount": "50"}},
        {"id": "newer", "statistics": {"viewCount": "3000", "likeCount": "200", "commentCount": "20"}},
    ]

    result = normalize_video_evidence(search_items, video_items, now=now)

    assert [item.video_id for item in result] == ["newer", "older"]
    assert result[0].views_per_day > result[1].views_per_day
    assert result[0].engagement_rate == 0.07333
    assert result[0].url.endswith("v=newer")


def test_topic_evidence_ignores_malformed_or_unmatched_rows():
    result = normalize_video_evidence(
        [{"id": {"videoId": "missing"}, "snippet": {}}],
        [{"id": "unmatched", "statistics": {"viewCount": "5"}}],
        now=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    assert result == []
