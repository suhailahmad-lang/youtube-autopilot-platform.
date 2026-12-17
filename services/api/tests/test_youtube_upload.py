from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.youtube_upload import (
    YoutubeReauthorizationRequired,
    YoutubeUploadError,
    YoutubeUploadOutcomeUnknown,
    upload_video_resumable,
)


class FakeResponse:
    def __init__(self, status_code, *, headers=None, payload=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._payload = payload

    @property
    def is_error(self):
        return self.status_code >= 400

    def json(self):
        return self._payload


class FakeHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self.responses.pop(0)

    def put(self, url, **kwargs):
        self.calls.append(("put", url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_resumable_upload_uses_server_acknowledged_range(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"x" * (256 * 1024 + 10))
    client = FakeHttpClient(
        [
            FakeResponse(
                200,
                headers={"Location": "https://www.googleapis.com/upload/session/123"},
            ),
            FakeResponse(308, headers={"Range": "bytes=0-262143"}),
            FakeResponse(
                201,
                payload={"id": "video-123", "status": {"uploadStatus": "uploaded"}},
            ),
        ]
    )
    candidate = SimpleNamespace(
        metadata_json={"privacy_status": "private", "tags": ["demo"]},
        title="Approved title",
        description="Approved description",
    )

    result = upload_video_resumable(
        client=client,
        access_token="test-access-token",
        media_path=media,
        candidate=candidate,
        chunk_size=256 * 1024,
    )

    assert result.video_id == "video-123"
    assert result.status == "uploaded"
    put_calls = [call for call in client.calls if call[0] == "put"]
    assert len(put_calls) == 2
    assert put_calls[0][2]["headers"]["Content-Range"] == "bytes 0-262143/262154"
    assert put_calls[1][2]["headers"]["Content-Range"] == "bytes 262144-262153/262154"


def test_upload_defaults_to_private_visibility(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video")
    client = FakeHttpClient(
        [
            FakeResponse(
                200,
                headers={"Location": "https://www.googleapis.com/upload/session/123"},
            ),
            FakeResponse(
                201,
                payload={"id": "video-456", "status": {"uploadStatus": "uploaded"}},
            ),
        ]
    )
    candidate = SimpleNamespace(
        metadata_json={},
        title="Approved title",
        description="",
    )

    upload_video_resumable(
        client=client,
        access_token="test-access-token",
        media_path=media,
        candidate=candidate,
    )

    import json

    request_metadata = json.loads(client.calls[0][2]["content"])
    assert request_metadata["status"]["privacyStatus"] == "private"


def test_invalid_upload_location_is_rejected(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video")
    client = FakeHttpClient(
        [FakeResponse(200, headers={"Location": "https://attacker.example/upload"})]
    )
    candidate = SimpleNamespace(metadata_json={}, title="title", description="")

    with pytest.raises(YoutubeUploadError, match="unexpected upload host"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
        )


def test_refresh_token_invalid_grant_requires_reauthorization(monkeypatch):
    from app.youtube_upload import refresh_access_token

    class TokenClient:
        def post(self, url, **kwargs):
            response = FakeResponse(400, payload={"error": "invalid_grant"})
            return response

    with pytest.raises(YoutubeReauthorizationRequired):
        refresh_access_token(
            client=TokenClient(),
            client_id="client",
            client_secret="secret",
            refresh_token="revoked",
        )


def test_resumable_upload_retries_when_google_acknowledges_no_bytes(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(200, headers={"Location": "https://www.googleapis.com/upload/session/empty-range"}),
            FakeResponse(308),
            FakeResponse(201, payload={"id": "video-retried", "status": {"uploadStatus": "uploaded"}}),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    result = upload_video_resumable(
        client=client,
        access_token="test-access-token",
        media_path=media,
        candidate=candidate,
        chunk_size=256 * 1024,
    )

    assert result.video_id == "video-retried"
    put_calls = [call for call in client.calls if call[0] == "put"]
    assert len(put_calls) == 2
    assert put_calls[0][2]["headers"]["Content-Range"] == put_calls[1][2]["headers"]["Content-Range"]


def test_resumable_upload_stops_after_repeated_no_progress(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(200, headers={"Location": "https://www.googleapis.com/upload/session/stalled"}),
            FakeResponse(308),
            FakeResponse(308),
            FakeResponse(308),
            FakeResponse(308),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    with pytest.raises(YoutubeUploadError, match="made no progress"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
            chunk_size=256 * 1024,
        )


def test_resumable_upload_rejects_malformed_acknowledgement(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(200, headers={"Location": "https://www.googleapis.com/upload/session/bad-range"}),
            FakeResponse(308, headers={"Range": "bytes=0-not-a-number"}),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    with pytest.raises(YoutubeUploadError, match="invalid resumable-upload range"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
            chunk_size=256 * 1024,
        )


def test_upload_network_timeout_pauses_for_reconciliation(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(
                200,
                headers={"Location": "https://www.googleapis.com/upload/session/uncertain"},
            ),
            httpx.ReadTimeout("connection closed after request"),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    with pytest.raises(YoutubeUploadOutcomeUnknown, match="automatic retry is paused"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
            chunk_size=256 * 1024,
        )


def test_upload_server_error_pauses_for_reconciliation(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(200, headers={"Location": "https://www.googleapis.com/upload/session/uncertain"}),
            FakeResponse(503),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    with pytest.raises(YoutubeUploadOutcomeUnknown, match="HTTP 503"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
            chunk_size=256 * 1024,
        )


def test_resumable_upload_resumes_from_server_acknowledged_offset(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"x" * (256 * 1024 + 10))
    client = FakeHttpClient(
        [
            FakeResponse(308, headers={"Range": "bytes=0-262143"}),
            FakeResponse(
                201,
                payload={"id": "resumed-video", "status": {"uploadStatus": "uploaded"}},
            ),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")
    progress = []

    result = upload_video_resumable(
        client=client,
        access_token="test-access-token",
        media_path=media,
        candidate=candidate,
        upload_url="https://www.googleapis.com/upload/session/persisted",
        acknowledged_offset=0,
        on_progress=lambda offset, total: progress.append((offset, total)),
        chunk_size=256 * 1024,
    )

    assert result.video_id == "resumed-video"
    put_calls = [call for call in client.calls if call[0] == "put"]
    assert len(put_calls) == 2
    assert put_calls[0][2]["headers"]["Content-Range"] == f"bytes */{len(media.read_bytes())}"
    assert put_calls[1][2]["headers"]["Content-Range"] == f"bytes 262144-262153/{len(media.read_bytes())}"
    assert progress == [(262144, len(media.read_bytes()))]


def test_expired_resumable_session_requires_reconciliation(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient([FakeResponse(404)])
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")

    with pytest.raises(YoutubeUploadOutcomeUnknown, match="session has expired"):
        upload_video_resumable(
            client=client,
            access_token="test-access-token",
            media_path=media,
            candidate=candidate,
            upload_url="https://www.googleapis.com/upload/session/expired",
        )


def test_new_upload_session_is_persisted_before_first_media_chunk(tmp_path: Path):
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"video bytes")
    client = FakeHttpClient(
        [
            FakeResponse(
                200,
                headers={"Location": "https://www.googleapis.com/upload/session/new"},
            ),
            FakeResponse(
                201,
                payload={"id": "new-session-video", "status": {"uploadStatus": "uploaded"}},
            ),
        ]
    )
    candidate = SimpleNamespace(metadata_json={}, title="Approved title", description="")
    events = []

    result = upload_video_resumable(
        client=client,
        access_token="test-access-token",
        media_path=media,
        candidate=candidate,
        on_session_created=lambda url, total: events.append(("persist", url, total)),
        chunk_size=256 * 1024,
    )

    assert result.video_id == "new-session-video"
    assert events == [
        ("persist", "https://www.googleapis.com/upload/session/new", len(media.read_bytes()))
    ]
    assert [call[0] for call in client.calls] == ["post", "put"]



def test_refresh_token_rotation_callback_is_invoked():
    from app.youtube_upload import refresh_access_token

    class RotationResponse:
        status_code = 200
        is_error = False
        def json(self):
            return {"access_token": "fresh-access", "refresh_token": "rotated-refresh"}

    class RotationClient:
        def post(self, url, **kwargs):
            return RotationResponse()

    rotated = []
    result = refresh_access_token(
        client=RotationClient(),
        client_id="client",
        client_secret="secret",
        refresh_token="old-refresh",
        on_refresh_token=rotated.append,
    )
    assert result == "fresh-access"
    assert rotated == ["rotated-refresh"]
