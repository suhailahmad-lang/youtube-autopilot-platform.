import json
import httpx
import pytest
from app.workflows.seo_generation import SeoGenerationError, generate_seo_package

VALID = {"seo_title": "A clear useful guide", "seo_description": "A concise and accurate overview.", "tags": ["learning", "guide", "basics", "tutorial", "explained"], "hashtags": ["learning", "guide", "howto"], "thumbnail_concept": "A clear split composition showing the problem and solution.", "thumbnail_prompt": "Original bright editorial illustration, simple composition, no text or logos."}

def _client(payload):
    def handler(request):
        assert request.url == "https://ai.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-secret"
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))

def _generate(client):
    return generate_seo_package(client=client, base_url="https://ai.example/v1", api_key="test-secret", model="test-model", script={"title": "Basics", "narration": "Learn the basics."}, channel_strategy={"niche": "Learning"})

def test_generate_seo_package_returns_valid_metadata_and_thumbnail_brief():
    with _client(VALID) as client:
        result = _generate(client)
    assert result["seo_title"] == VALID["seo_title"]
    assert len(result["tags"]) == 5
    assert result["thumbnail_prompt"].startswith("Original")

def test_generate_seo_package_rejects_duplicate_tags():
    invalid = {**VALID, "tags": ["same", "same", "basics", "tutorial", "guide"]}
    with _client(invalid) as client:
        with pytest.raises(SeoGenerationError, match="duplicates"):
            _generate(client)

def test_generate_seo_package_rejects_overlong_title():
    invalid = {**VALID, "seo_title": "x" * 101}
    with _client(invalid) as client:
        with pytest.raises(SeoGenerationError, match="platform limit"):
            _generate(client)

def test_generate_seo_package_requires_https():
    with httpx.Client() as client:
        with pytest.raises(ValueError, match="HTTPS"):
            generate_seo_package(client=client, base_url="http://ai.example", api_key="key", model="model", script={}, channel_strategy={})
