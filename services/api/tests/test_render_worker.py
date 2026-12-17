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


def test_validate_render_metadata_accepts_valid_short_with_audio() -> None:
    from app.render_worker import validate_render_metadata

    validate_render_metadata(
        {
            "format": {"duration": "42.5"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        },
        "short",
        require_audio=True,
    )


def test_validate_render_metadata_rejects_invalid_duration() -> None:
    import pytest
    from app.render_worker import validate_render_metadata

    for duration in ("0", "-1", "nan", "inf", "not-a-number"):
        with pytest.raises(RuntimeError, match="duration"):
            validate_render_metadata(
                {
                    "format": {"duration": duration},
                    "streams": [
                        {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920}
                    ],
                },
                "short",
                require_audio=False,
            )


def test_validate_render_metadata_rejects_wrong_orientation_or_missing_audio() -> None:
    import pytest
    from app.render_worker import validate_render_metadata

    metadata = {
        "format": {"duration": "60"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
        ],
    }
    with pytest.raises(RuntimeError, match="dimensions"):
        validate_render_metadata(metadata, "short", require_audio=False)
    with pytest.raises(RuntimeError, match="audio"):
        validate_render_metadata(metadata, "long", require_audio=True)


def test_render_lease_renewal_is_fenced_to_current_attempt() -> None:
    from uuid import uuid4

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db.models import ProductionJobRecord
    from app.render_worker import _renew_render_lease

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ProductionJobRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, class_=Session)
    owner_id, channel_id, draft_id, job_id = (uuid4() for _ in range(4))
    current_token = uuid4()
    with factory() as session:
        session.add(
            ProductionJobRecord(
                id=job_id,
                owner_id=owner_id,
                channel_id=channel_id,
                script_draft_id=draft_id,
                status="rendering",
                script_snapshot_json={"title": "Test render"},
                render_lease_token=current_token,
            )
        )
        session.commit()

    with factory() as session:
        assert _renew_render_lease(session, job_id, owner_id, current_token) is True
        session.commit()

    with factory() as session:
        assert _renew_render_lease(session, job_id, owner_id, uuid4()) is False
        assert _renew_render_lease(session, uuid4(), owner_id, current_token) is False
        session.rollback()

    engine.dispose()
