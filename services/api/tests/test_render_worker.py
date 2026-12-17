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
