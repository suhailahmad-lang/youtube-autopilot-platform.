from pathlib import Path
from types import SimpleNamespace

import pytest

from app.youtube_upload import (
    YoutubeReauthorizationRequired,
    YoutubeUploadError,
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
        return self.responses.pop(0)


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
