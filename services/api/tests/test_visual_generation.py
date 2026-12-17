from pathlib import Path

import httpx
import pytest

from app.workflows.visual_generation import (
    VisualGenerationError,
    generate_scene_image,
)


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 128


def test_generates_scene_image_from_base64_response(tmp_path: Path) -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = request.read()
        import base64
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode()}]})

    destination = tmp_path / "scene.png"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        generate_scene_image(
            client=client,
            base_url="https://images.example/v1",
            api_key="secret-token",
            model="image-model",
            prompt="A peaceful city park at sunrise",
            destination=destination,
        )

    assert seen["url"] == "https://images.example/v1/images/generations"
    assert seen["authorization"] == "Bearer secret-token"
    assert b'"response_format":"b64_json"' in seen["body"]
    assert destination.read_bytes() == PNG_BYTES


def test_rejects_non_https_visual_endpoint(tmp_path: Path) -> None:
    with httpx.Client() as client, pytest.raises(ValueError, match="HTTPS"):
        generate_scene_image(
            client=client,
            base_url="http://images.example/v1",
            api_key="secret-token",
            model="image-model",
            prompt="A peaceful city park",
            destination=tmp_path / "scene.png",
        )


def test_rejects_non_image_provider_response(tmp_path: Path) -> None:
    import base64

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"not-image").decode()}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(VisualGenerationError, match="supported PNG or JPEG"):
            generate_scene_image(
                client=client,
                base_url="https://images.example/v1",
                api_key="secret-token",
                model="image-model",
                prompt="A peaceful city park",
                destination=tmp_path / "scene.png",
            )


def test_thumbnail_generation_requests_landscape_artwork(tmp_path: Path) -> None:
    import base64
    import json

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode()}]},
        )

    from app.workflows.visual_generation import generate_thumbnail_image

    destination = tmp_path / "thumbnail.png"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        generate_thumbnail_image(
            client=client,
            base_url="https://images.example/v1",
            api_key="secret-token",
            model="image-model",
            prompt="A clear visual metaphor for learning",
            destination=destination,
        )

    assert seen["body"]["size"] == "1536x1024"
    assert "no lettering or typography" in seen["body"]["prompt"]
    assert destination.read_bytes() == PNG_BYTES



def test_thumbnail_generation_rejects_jpeg_output(tmp_path: Path) -> None:
    import base64

    def handler(request: httpx.Request) -> httpx.Response:
        jpeg_bytes = b"\\xff\\xd8\\xff" + b"jpeg-data"
        return httpx.Response(
            200,
            json={"data": [{"b64_json": base64.b64encode(jpeg_bytes).decode()}]},
        )

    from app.workflows.visual_generation import generate_thumbnail_image

    destination = tmp_path / "thumbnail.png"
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(VisualGenerationError, match="must return PNG"):
            generate_thumbnail_image(
                client=client,
                base_url="https://images.example/v1",
                api_key="secret-token",
                model="image-model",
                prompt="A clear visual metaphor for learning",
                destination=destination,
            )

    assert not destination.exists()
