"""OpenAI-compatible text-to-speech adapter for production narration."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urljoin

import httpx


class NarrationGenerationError(RuntimeError):
    """Raised when the configured TTS provider cannot create narration audio."""


def generate_narration_audio(
    *,
    client: httpx.Client,
    base_url: str,
    api_key: str,
    model: str,
    voice: str,
    text: str,
    destination: Path,
) -> None:
    if not base_url.startswith("https://"):
        raise ValueError("TTS provider base URL must use HTTPS")
    if not all(value.strip() for value in (api_key, model, voice, text)):
        raise ValueError("TTS credentials, model, voice and narration are required")
    if len(text) > 40_000:
        raise ValueError("Narration exceeds the 40,000-character provider limit")

    endpoint = urljoin(base_url.rstrip("/") + "/", "audio/speech")
    try:
        response = client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "voice": voice,
                "input": text,
                "response_format": "mp3",
            },
            timeout=180.0,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise NarrationGenerationError("TTS provider failed to generate narration audio") from exc

    audio = response.content
    if len(audio) < 1024 or not (audio.startswith(b"ID3") or audio[0] == 0xFF):
        raise NarrationGenerationError("TTS provider returned an invalid or empty MP3 response")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(audio)
