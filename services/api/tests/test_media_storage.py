from pathlib import Path

import pytest


def _settings(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("APP_SECRET_KEY", "test-secret-key-with-at-least-32-bytes")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@localhost/test")
    monkeypatch.setenv("MEDIA_STORAGE_BACKEND", "filesystem")
    monkeypatch.setenv("MEDIA_STORAGE_ROOT", str(tmp_path / "media"))
    from app.config import get_settings
    get_settings.cache_clear()
    return get_settings()


def test_filesystem_storage_round_trip_and_stream(monkeypatch, tmp_path):
    _settings(monkeypatch, tmp_path)
    from app.media_storage import download_file, iter_object, object_exists, put_file

    source = tmp_path / "source.mp4"
    source.write_bytes(b"video-content" * 100)
    put_file(source, "channel/renders/video.mp4", content_type="video/mp4")

    assert object_exists("channel/renders/video.mp4") is True
    assert b"".join(iter_object("channel/renders/video.mp4", chunk_size=17)) == source.read_bytes()

    destination = tmp_path / "downloaded.mp4"
    download_file("channel/renders/video.mp4", destination)
    assert destination.read_bytes() == source.read_bytes()


@pytest.mark.parametrize("key", ["", "/absolute.mp4", "../escape.mp4", "channel/../escape.mp4", r"channel\\escape.mp4"])
def test_storage_rejects_unsafe_object_keys(key, monkeypatch, tmp_path):
    _settings(monkeypatch, tmp_path)
    from app.media_storage import put_file

    source = tmp_path / "source.mp4"
    source.write_bytes(b"content")
    with pytest.raises(ValueError, match="object key"):
        put_file(source, key)


def test_filesystem_delete_is_idempotent(monkeypatch, tmp_path):
    _settings(monkeypatch, tmp_path)
    from app.media_storage import delete_object, object_exists, put_file

    source = tmp_path / "source.mp4"
    source.write_bytes(b"content")
    put_file(source, "channel/video.mp4")
    delete_object("channel/video.mp4")
    delete_object("channel/video.mp4")
    assert object_exists("channel/video.mp4") is False
