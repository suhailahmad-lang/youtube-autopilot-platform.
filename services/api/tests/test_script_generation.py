import json

import httpx
import pytest

from app.workflows.script_generation import (
    ScriptGenerationError,
    generate_video_script,
)


VALID_SCRIPT = {
    "title": "A useful guide",
    "description": "An original overview.",
    "opening_hook": "What if you could simplify this?",
    "narration": "First, understand the basics. Then apply them.",
    "scenes": [
        {
            "scene": 1,
            "visual_direction": "Show a simple title card.",
            "on_screen_text": "Start here",
            "narration_segment": "First, understand the basics.",
        }
    ],
    "tags": ["guide", "learning"],
    "fact_check_items": ["Verify any named product specifications."],
}


def _client_for(payload, status=200):
    def handler(request):
        assert request.url == "https://ai.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-secret"
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            status,
            json={
                "choices": [
                    {"message": {"content": json.dumps(payload)}}
                ]
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def _generate(client):
    return generate_video_script(
        client=client,
        base_url="https://ai.example/v1",
        api_key="test-secret",
        model="test-model",
        brief={"format": "short", "working_title": "Basics"},
        strategy={"niche": "Learning", "primary_language": "English"},
    )


def test_generate_video_script_validates_and_returns_complete_script():
    with _client_for(VALID_SCRIPT) as client:
        result = _generate(client)
    assert result["title"] == VALID_SCRIPT["title"]
    assert result["scenes"][0]["scene"] == 1
    assert result["fact_check_items"]


def test_generate_video_script_rejects_missing_fields():
    with _client_for({"title": "Incomplete"}) as client:
        with pytest.raises(ScriptGenerationError, match="missing required"):
            _generate(client)


def test_generate_video_script_rejects_empty_scene_content():
    invalid = {**VALID_SCRIPT, "scenes": [{"visual_direction": "", "on_screen_text": "Text", "narration_segment": "Words"}]}
    with _client_for(invalid) as client:
        with pytest.raises(ScriptGenerationError, match="invalid scene"):
            _generate(client)


def test_generate_video_script_requires_https():
    with httpx.Client() as client:
        with pytest.raises(ValueError, match="HTTPS"):
            generate_video_script(
                client=client,
                base_url="http://ai.example/v1",
                api_key="test-secret",
                model="test-model",
                brief={},
                strategy={},
            )


def test_revise_video_script_includes_review_feedback_and_previous_script():
    from app.workflows.script_generation import revise_video_script

    def handler(request):
        body = json.loads(request.content)
        user_prompt = body["messages"][1]["content"]
        assert "Clarify the key explanation" in user_prompt
        assert "Previous draft title" in user_prompt
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(VALID_SCRIPT)}}]},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        revised = revise_video_script(
            client=client,
            base_url="https://ai.example/v1",
            api_key="test-secret",
            model="test-model",
            brief={"format": "short", "working_title": "Basics"},
            strategy={"niche": "Learning", "primary_language": "English"},
            previous_script={"title": "Previous draft title", "narration": "Old narration"},
            revision_request="Clarify the key explanation",
        )

    assert revised["title"] == VALID_SCRIPT["title"]


def test_revise_video_script_requires_review_feedback():
    from app.workflows.script_generation import revise_video_script

    with httpx.Client() as client:
        with pytest.raises(ValueError, match="non-empty revision request"):
            revise_video_script(
                client=client,
                base_url="https://ai.example/v1",
                api_key="test-secret",
                model="test-model",
                brief={"format": "short"},
                strategy={},
                previous_script={},
                revision_request="  ",
            )
