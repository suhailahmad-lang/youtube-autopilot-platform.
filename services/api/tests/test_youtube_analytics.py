from datetime import date
import os

import pytest

os.environ.setdefault("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@127.0.0.1:5432/test_database",
)

from app.youtube_analytics import build_analytics_insights, normalize_report_rows  # noqa: E402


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



def test_weekly_insights_compare_periods_and_emit_directional_recommendations():
    from types import SimpleNamespace

    rows = [
        SimpleNamespace(report_date=date(2026, 12, 3), metrics_json={
            "views": 100, "estimated_minutes_watched": 50,
            "average_view_duration_seconds": 30, "subscribers_gained": 4,
            "subscribers_lost": 1, "likes": 10, "comments": 2, "shares": 1,
        }),
        SimpleNamespace(report_date=date(2026, 12, 10), metrics_json={
            "views": 50, "estimated_minutes_watched": 20,
            "average_view_duration_seconds": 20, "subscribers_gained": 1,
            "subscribers_lost": 2, "likes": 3, "comments": 1, "shares": 0,
        }),
    ]
    result = build_analytics_insights(
        rows,
        current_start=date(2026, 12, 10),
        current_end=date(2026, 12, 16),
        previous_start=date(2026, 12, 3),
        previous_end=date(2026, 12, 9),
    )

    assert result["changes_percent"]["views"] == -50.0
    assert result["current_period"]["net_subscribers"] == -1
    assert any("Views fell" in item for item in result["recommendations"])
    assert any("Average view duration declined" in item for item in result["recommendations"])
