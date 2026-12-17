from app.render_worker import _scene_texts


def test_scene_texts_extracts_scene_narration() -> None:
    snapshot = {
        "scenes": [
            {"narration": "First scene"},
            {"voiceover": "Second scene"},
            {"text": "Third scene"},
            {"visual_prompt": "not narration"},
        ]
    }
    assert _scene_texts(snapshot) == ["First scene", "Second scene", "Third scene"]


def test_scene_texts_falls_back_to_narration_paragraphs() -> None:
    assert _scene_texts({"narration": "Opening line\n\nSecond line"}) == [
        "Opening line",
        "Second line",
    ]


def test_scene_texts_caps_number_of_scenes() -> None:
    snapshot = {"scenes": [{"text": f"Scene {i}"} for i in range(40)]}
    assert len(_scene_texts(snapshot)) == 30


def test_scene_texts_rejects_non_text_scene_fields() -> None:
    assert _scene_texts({"scenes": [{"text": 42}, None, "bad"]}) == []



def test_estimated_srt_assigns_scene_cues_by_word_weight() -> None:
    from app.render_worker import build_estimated_srt

    result = build_estimated_srt(
        {"scenes": [{"narration": "one two"}, {"narration": "three four five six"}]},
        12.0,
    )
    assert "00:00:00,000 --> 00:00:04,000" in result
    assert "00:00:04,000 --> 00:00:12,000" in result
    assert "one two" in result
    assert "three four five six" in result
    assert result.count("\n") >= 5
    assert "\\n" not in result
    assert result.startswith("1\n00:00:00,000")


def test_estimated_srt_rejects_invalid_duration() -> None:
    import pytest
    from app.render_worker import build_estimated_srt

    with pytest.raises(ValueError, match="positive"):
        build_estimated_srt({"narration": "hello"}, 0)


def test_estimated_srt_handles_empty_script() -> None:
    from app.render_worker import build_estimated_srt

    assert build_estimated_srt({"scenes": []}, 5.0) == ""


def test_render_retry_delay_uses_bounded_exponential_backoff() -> None:
    from app.render_worker import render_retry_delay_seconds

    assert render_retry_delay_seconds(1) == 60
    assert render_retry_delay_seconds(2) == 120
    assert render_retry_delay_seconds(3) == 240
    assert render_retry_delay_seconds(8) == 1800


def test_render_retry_delay_rejects_non_positive_attempts() -> None:
    import pytest
    from app.render_worker import render_retry_delay_seconds

    with pytest.raises(ValueError, match="positive"):
        render_retry_delay_seconds(0)
