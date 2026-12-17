from pathlib import Path

import httpx
import pytest

from app.workflows.narration_generation import (
    NarrationGenerationError,
    generate_narration_audio,
)


def test_generates_mp3_with_openai_compatible_request(tmp_path: Path) -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = request.read()
        return httpx.Response(200, content=b"ID3" + b"0" * 2048)

    destination = tmp_path / "voice.mp3"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        generate_narration_audio(
            client=client,
            base_url="https://tts.example/v1",
            api_key="secret-token",
            model="speech-model",
            voice="alloy",
            text="A short narration.",
            destination=destination,
        )

    assert seen["url"] == "https://tts.example/v1/audio/speech"
    assert seen["authorization"] == "Bearer secret-token"
    assert b'"response_format":"mp3"' in seen["body"]
    assert destination.read_bytes().startswith(b"ID3")


def test_rejects_non_https_tts_endpoint(tmp_path: Path) -> None:
    with httpx.Client() as client, pytest.raises(ValueError, match="HTTPS"):
        generate_narration_audio(
            client=client,
            base_url="http://tts.example/v1",
            api_key="secret-token",
            model="speech-model",
            voice="alloy",
            text="A short narration.",
            destination=tmp_path / "voice.mp3",
        )


def test_rejects_invalid_audio_response(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-an-audio-file" * 100)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(NarrationGenerationError, match="invalid or empty"):
            generate_narration_audio(
                client=client,
                base_url="https://tts.example/v1",
                api_key="secret-token",
                model="speech-model",
                voice="alloy",
                text="A short narration.",
                destination=tmp_path / "voice.mp3",
            )
