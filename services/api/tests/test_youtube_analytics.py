from datetime import date
import os

import pytest

os.environ.setdefault("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
)

from app.youtube_analytics import normalize_report_rows  # noqa: E402


def _report(rows):
    metrics = [
        "day",
        "views",
        "estimatedMinutesWatched",
        "averageViewDuration",
        "subscribersGained",
        "subscribersLost",
        "likes",
        "comments",
        "shares",
    ]
    return {
        "columnHeaders": [{"name": name} for name in metrics],
        "rows": rows,
    }


def test_normalize_report_rows_maps_daily_metrics() -> None:
    result = normalize_report_rows(
        _report([["2026-12-01", 120, 45.5, 22.4, 3, 1, 8, 2, 4]])
    )

    assert result == [
        (
            date(2026, 12, 1),
            {
                "views": 120,
                "estimated_minutes_watched": 45.5,
                "average_view_duration_seconds": 22.4,
                "subscribers_gained": 3,
                "subscribers_lost": 1,
                "likes": 8,
                "comments": 2,
                "shares": 4,
            },
        )
    ]


def test_normalize_report_rows_rejects_missing_metrics() -> None:
    with pytest.raises(ValueError, match="missing required metrics"):
        normalize_report_rows({"columnHeaders": [{"name": "day"}], "rows": []})


def test_normalize_report_rows_rejects_malformed_and_negative_values() -> None:
    with pytest.raises(ValueError, match="malformed report row"):
        normalize_report_rows(_report([["2026-12-01", 1]]))
    with pytest.raises(ValueError, match="negative metric"):
        normalize_report_rows(_report([["2026-12-01", -1, 2, 3, 0, 0, 0, 0, 0]]))
