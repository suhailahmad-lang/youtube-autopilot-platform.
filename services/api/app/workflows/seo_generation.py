"""Generate reviewable YouTube SEO metadata and thumbnail creative briefs."""
from __future__ import annotations
import json
from typing import Any
from urllib.parse import urljoin
import httpx

class SeoGenerationError(RuntimeError):
    """Raised when the model returns unusable SEO metadata."""

def generate_seo_package(*, client: httpx.Client, base_url: str, api_key: str, model: str, script: dict[str, Any], channel_strategy: dict[str, Any]) -> dict[str, Any]:
    if not base_url.startswith("https://"):
        raise ValueError("AI provider base URL must use HTTPS")
    if not api_key.strip() or not model.strip():
        raise ValueError("AI provider credentials and model are required")
    payload = {"script": {"title": script.get("title"), "description": script.get("description"), "narration": script.get("narration"), "tags": script.get("tags", [])}, "channel_strategy": channel_strategy, "requirements": {"seo_title": "string, compelling and <= 100 characters", "seo_description": "string, accurate, useful, no fabricated links", "tags": "array of 5-20 relevant strings, no duplicates", "hashtags": "array of 3-5 relevant strings without #", "thumbnail_concept": "string describing an original visual composition", "thumbnail_prompt": "detailed original image-generation prompt, no text, logos or copyrighted characters"}, "rules": ["Do not invent facts, claims, statistics, links or endorsements.", "Do not use misleading clickbait or keyword stuffing.", "Keep content suitable for a general audience.", "Use original visual concepts; do not imitate a living artist or creator."]}
    endpoint = urljoin(base_url.rstrip("/") + "/", "chat/completions")
    try:
        response = client.post(endpoint, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, json={"model": model, "temperature": 0.4, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": "You are a careful YouTube metadata editor. Return only valid JSON."}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}, timeout=90.0)
        response.raise_for_status()
        result = json.loads(response.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise SeoGenerationError("AI provider failed or returned invalid SEO JSON") from exc
    required = ("seo_title", "seo_description", "tags", "hashtags", "thumbnail_concept", "thumbnail_prompt")
    if not isinstance(result, dict) or any(key not in result for key in required):
        raise SeoGenerationError("AI response is missing required SEO fields")
    for key in ("seo_title", "seo_description", "thumbnail_concept", "thumbnail_prompt"):
        if not isinstance(result[key], str) or not result[key].strip():
            raise SeoGenerationError(f"AI response field {key} must be non-empty text")
    if len(result["seo_title"]) > 100 or len(result["seo_description"]) > 5000:
        raise SeoGenerationError("SEO title or description exceeds its platform limit")
    for key, minimum, maximum in (("tags", 5, 20), ("hashtags", 3, 5)):
        values = result[key]
        if not isinstance(values, list) or not minimum <= len(values) <= maximum:
            raise SeoGenerationError(f"{key} must contain {minimum}-{maximum} entries")
        if any(not isinstance(item, str) or not item.strip() or len(item) > 100 for item in values):
            raise SeoGenerationError(f"{key} contains an invalid entry")
        normalized = [item.casefold().lstrip("#") for item in values]
        if len(set(normalized)) != len(normalized):
            raise SeoGenerationError(f"{key} must not contain duplicates")
        result[key] = [item.strip().lstrip("#") for item in values]
    return result
