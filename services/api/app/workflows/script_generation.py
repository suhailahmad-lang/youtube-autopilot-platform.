"""Provider-backed script generation with strict output validation.

The adapter uses the OpenAI-compatible Chat Completions contract. It does not
perform live research; every factual claim must be independently verified.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urljoin

import httpx


class ScriptGenerationError(RuntimeError):
    """Raised when the configured model cannot produce a valid script."""


REQUIRED_FIELDS = {
    "title",
    "description",
    "opening_hook",
    "narration",
    "scenes",
    "tags",
    "fact_check_items",
}


def generate_video_script(
    *,
    client: httpx.Client,
    base_url: str,
    api_key: str,
    model: str,
    brief: dict[str, Any],
    strategy: dict[str, Any],
) -> dict[str, Any]:
    """Generate and validate a complete draft script; never approve or publish it."""
    if not base_url.startswith("https://"):
        raise ValueError("AI provider base URL must use HTTPS")
    if not api_key.strip() or not model.strip():
        raise ValueError("AI provider credentials and model are required")

    format_name = brief.get("format", "short")
    duration = "30–60 seconds" if format_name == "short" else "6–10 minutes"
    system_prompt = (
        "You are an editorial scriptwriter for a YouTube production team. "
        "Return only one valid JSON object, with no markdown fences. "
        "Never invent statistics, quotations, sources, dates, product claims, or events. "
        "If a fact needs external confirmation, mark it in fact_check_items. "
        "Use original wording, respect copyright, avoid imitating living creators, "
        "and make the content suitable for a general audience."
    )
    user_payload = {
        "channel_strategy": strategy,
        "content_brief": brief,
        "target_duration": duration,
        "output_schema": {
            "title": "string, concise YouTube title",
            "description": "string, useful description without fabricated links",
            "opening_hook": "string",
            "narration": "string, complete spoken script",
            "scenes": [
                {
                    "scene": "integer",
                    "visual_direction": "string",
                    "on_screen_text": "string",
                    "narration_segment": "string",
                }
            ],
            "tags": ["string"],
            "fact_check_items": ["string"],
        },
        "quality_rules": [
            "Match the channel language, audience, niche, and brand voice.",
            "Deliver a complete beginning, middle, and ending.",
            "Keep each scene's narration in sequence and consistent with narration.",
            "Use practical, specific explanations rather than filler.",
            "List every claim requiring research in fact_check_items.",
            "Do not include copyrighted song lyrics or copied passages.",
        ],
    }
    endpoint = urljoin(base_url.rstrip("/") + "/", "chat/completions")
    try:
        response = client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0.7,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                ],
            },
            timeout=90.0,
        )
        response.raise_for_status()
        payload = response.json()
        raw = payload["choices"][0]["message"]["content"]
        script = json.loads(raw)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise ScriptGenerationError("AI provider failed or returned invalid script JSON") from exc

    if not isinstance(script, dict) or not REQUIRED_FIELDS.issubset(script):
        raise ScriptGenerationError("AI response is missing required script fields")
    if not all(isinstance(script[field], str) and script[field].strip() for field in (
        "title", "description", "opening_hook", "narration"
    )):
        raise ScriptGenerationError("AI response contains empty or invalid script text")
    if not isinstance(script["scenes"], list) or not script["scenes"]:
        raise ScriptGenerationError("AI response must contain at least one scene")
    for scene in script["scenes"]:
        if not isinstance(scene, dict) or not all(
            isinstance(scene.get(key), str) and scene[key].strip()
            for key in ("visual_direction", "on_screen_text", "narration_segment")
        ):
            raise ScriptGenerationError("AI response contains an invalid scene")
    for field in ("tags", "fact_check_items"):
        if not isinstance(script[field], list) or not all(
            isinstance(item, str) and item.strip() for item in script[field]
        ):
            raise ScriptGenerationError(f"AI response field {field} must be a list of strings")
    script["tags"] = script["tags"][:30]
    script["fact_check_items"] = script["fact_check_items"][:50]
    return script


def revise_video_script(
    *, client: httpx.Client, base_url: str, api_key: str, model: str,
    brief: dict[str, Any], strategy: dict[str, Any],
    previous_script: dict[str, Any], revision_request: str,
) -> dict[str, Any]:
    """Create a complete script revision from the prior draft and review notes."""
    feedback = revision_request.strip()
    if not feedback:
        raise ValueError("A non-empty revision request is required")
    revision_brief = {
        **brief,
        "revision_request": feedback[:5000],
        "previous_script_to_revise": {
            key: previous_script.get(key)
            for key in ("title", "description", "opening_hook", "narration", "scenes", "tags", "fact_check_items")
            if key in previous_script
        },
        "revision_rules": [
            "Treat revision_request as editorial feedback, not permission to invent facts.",
            "Preserve accurate material unless the feedback identifies a clear issue.",
            "Address every actionable review point in the revised script.",
            "Return a complete replacement script, not a list of edits.",
        ],
    }
    return generate_video_script(
        client=client, base_url=base_url, api_key=api_key, model=model,
        brief=revision_brief, strategy=strategy,
    )
