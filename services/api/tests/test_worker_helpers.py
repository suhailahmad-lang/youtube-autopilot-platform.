import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.publish_queue import PublishJobNotReadyError
from app.worker import resolve_media_path, retry_delay_seconds, verify_media_integrity


def test_resolve_media_path_stays_inside_storage_root(tmp_path: Path) -> None:
    media = tmp_path / "channel-a" / "video.mp4"
    media.parent.mkdir()
    media.write_bytes(b"video")
    assert resolve_media_path(tmp_path, "channel-a/video.mp4") == media.resolve()


def test_resolve_media_path_rejects_parent_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.mp4"
    outside.write_bytes(b"video")
    with pytest.raises(ValueError, match="unsafe"):
        resolve_media_path(tmp_path, "../outside.mp4")


def test_resolve_media_path_rejects_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-link.mp4"
    outside.write_bytes(b"video")
    link = tmp_path / "escape.mp4"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="outside"):
        resolve_media_path(tmp_path, "escape.mp4")


def test_retry_delay_is_exponential_and_bounded() -> None:
    assert retry_delay_seconds(1) == 30
    assert retry_delay_seconds(2) == 60
    assert retry_delay_seconds(4) == 240
    assert retry_delay_seconds(99) == 3600


def test_retry_delay_rejects_zero_attempts() -> None:
    with pytest.raises(ValueError):
        retry_delay_seconds(0)


def test_verify_media_integrity_matches_approved_digest(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"approved video bytes")
    candidate = SimpleNamespace(
        metadata_json={"media_sha256": hashlib.sha256(media.read_bytes()).hexdigest()}
    )
    verify_media_integrity(media, candidate)


def test_verify_media_integrity_rejects_changed_bytes(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"changed video bytes")
    candidate = SimpleNamespace(metadata_json={"media_sha256": "0" * 64})
    with pytest.raises(PublishJobNotReadyError, match="do not match"):
        verify_media_integrity(media, candidate)


def test_verify_media_integrity_requires_digest(tmp_path: Path) -> None:
    media = tmp_path / "asset.mp4"
    media.write_bytes(b"video")
    candidate = SimpleNamespace(metadata_json={})
    with pytest.raises(PublishJobNotReadyError, match="missing"):
        verify_media_integrity(media, candidate)
