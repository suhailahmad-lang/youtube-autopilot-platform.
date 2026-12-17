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
    image_size: str = "1024x1024",
) -> None:
    if not base_url.startswith("https://"):
        raise ValueError("Visual provider base URL must use HTTPS")
    if not all(value.strip() for value in (api_key, model, prompt)):
        raise ValueError("Visual provider credentials, model and prompt are required")
    if image_size not in {"1024x1024", "1536x1024"}:
        raise ValueError("Image size must be a supported square or landscape size")

    endpoint = urljoin(base_url.rstrip("/") + "/", "images/generations")
    try:
        response = client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "prompt": (
                    "Create original, family-friendly YouTube artwork. "
                    "No text, logos, watermarks, or copyrighted characters. "
                    + prompt
                ),
                "n": 1,
                "size": image_size,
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


def generate_thumbnail_image(
    *,
    client: httpx.Client,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    destination: Path,
) -> None:
    """Generate landscape artwork for a video thumbnail; text is added by the owner later."""
    generate_scene_image(
        client=client,
        base_url=base_url,
        api_key=api_key,
        model=model,
        prompt=(
            "Compose as a bold, readable landscape thumbnail image with one clear focal subject, "
            "strong visual hierarchy, clean negative space, and no lettering or typography. "
            + prompt
        ),
        destination=destination,
        image_size="1536x1024",
    )
    if not destination.read_bytes().startswith(b"\\x89PNG\\r\\n\\x1a\\n"):
        destination.unlink(missing_ok=True)
        raise VisualGenerationError("Thumbnail provider must return PNG artwork")
