"""OpenAI-compatible image generation adapter for scene artwork."""
from __future__ import annotations

import base64
import binascii
from pathlib import Path
from urllib.parse import urljoin

import httpx


class VisualGenerationError(RuntimeError):
    """Raised when a visual provider cannot return a valid scene image."""


def generate_scene_image(
    *,
    client: httpx.Client,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    destination: Path,
) -> None:
    if not base_url.startswith("https://"):
        raise ValueError("Visual provider base URL must use HTTPS")
    if not all(value.strip() for value in (api_key, model, prompt)):
        raise ValueError("Visual provider credentials, model and prompt are required")

    endpoint = urljoin(base_url.rstrip("/") + "/", "images/generations")
    try:
        response = client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "prompt": (
                    "Create original, family-friendly YouTube scene artwork. "
                    "No text, logos, watermarks, or copyrighted characters. "
                    + prompt
                ),
                "n": 1,
                "size": "1024x1024",
                "response_format": "b64_json",
            },
            timeout=180.0,
        )
        response.raise_for_status()
        encoded = response.json()["data"][0]["b64_json"]
        image = base64.b64decode(encoded, validate=True)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, binascii.Error) as exc:
        raise VisualGenerationError("Visual provider failed to return a valid scene image") from exc

    if not (image.startswith(b"\x89PNG\r\n\x1a\n") or image.startswith(b"\xff\xd8\xff")):
        raise VisualGenerationError("Visual provider response is not a supported PNG or JPEG image")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(image)
