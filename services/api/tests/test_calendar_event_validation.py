import os

os.environ.setdefault("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")

from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.content_calendar_api import _validate_event_fields


def test_calendar_event_accepts_timezone_aware_schedule_and_supported_format():
    _validate_event_fields(datetime(2026, 12, 20, 12, tzinfo=timezone.utc), "Asia/Kolkata", "short")


def test_calendar_event_rejects_naive_datetime():
    with pytest.raises(HTTPException) as error:
        _validate_event_fields(datetime(2026, 12, 20, 12), "UTC", "short")
    assert error.value.status_code == 422


def test_calendar_event_rejects_unknown_timezone():
    with pytest.raises(HTTPException) as error:
        _validate_event_fields(datetime.now(timezone.utc), "Mars/Olympus", "short")
    assert error.value.status_code == 422


def test_calendar_event_rejects_unsupported_video_format():
    with pytest.raises(HTTPException) as error:
        _validate_event_fields(datetime.now(timezone.utc), "UTC", "livestream")
    assert error.value.status_code == 422
