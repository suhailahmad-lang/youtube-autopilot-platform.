import pytest

from app.media_validation import validate_video_header


def test_accepts_mp4_header() -> None:
    assert validate_video_header("video/mp4", b"\x00\x00\x00\x18ftypisom") == ".mp4"


def test_accepts_mov_header() -> None:
    assert validate_video_header("video/quicktime", b"\x00\x00\x00\x18ftypqt  ") == ".mov"


def test_accepts_webm_header() -> None:
    assert validate_video_header("video/webm", bytes.fromhex("1a45dfa3") + b"data") == ".webm"


@pytest.mark.parametrize("content_type,header", [
    ("video/mp4", b"not a video file"),
    ("video/webm", b"not a video file"),
    ("application/octet-stream", b"\x00\x00\x00\x18ftypisom"),
])
def test_rejects_invalid_video_header(content_type: str, header: bytes) -> None:
    with pytest.raises(ValueError):
        validate_video_header(content_type, header)



def test_media_upload_response_includes_sha256_checksum(monkeypatch) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-only-secret-not-used-for-production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:5432/test_database")
    from app.config import get_settings

    get_settings.cache_clear()
    from app.media_api import MediaUploadResponse

    response = MediaUploadResponse(
        media_object_key="channel/video.mp4",
        content_type="video/mp4",
        size_bytes=128,
        media_sha256="a" * 64,
    )
    assert response.model_dump()["media_sha256"] == "a" * 64
