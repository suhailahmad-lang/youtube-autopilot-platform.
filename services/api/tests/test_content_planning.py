from app.workflows.content_planning import ChannelStrategy, build_content_briefs


def test_builds_seven_briefs_from_channel_pillars():
    strategy = ChannelStrategy(
        niche="personal finance education",
        target_audience="first-time savers",
        primary_language="Hindi",
        content_pillars=("budgeting", "saving habits"),
        default_video_format="both",
    )

    briefs = build_content_briefs(strategy)

    assert len(briefs) == 7
    assert briefs[0].pillar == "budgeting"
    assert briefs[0].format == "short"
    assert briefs[1].format == "long_form"
    assert "first-time savers" in briefs[0].audience_promise
    assert briefs[0].research_checks


def test_uses_default_pillars_when_none_are_configured():
    briefs = build_content_briefs(ChannelStrategy(niche="home gardening"), count=3)

    assert len(briefs) == 3
    assert all("home gardening" in brief.pillar for brief in briefs)


def test_format_can_be_fixed_for_entire_channel():
    briefs = build_content_briefs(
        ChannelStrategy(niche="science", default_video_format="long_form"), count=4
    )

    assert {brief.format for brief in briefs} == {"long_form"}


def test_rejects_invalid_count_and_empty_niche():
    import pytest

    with pytest.raises(ValueError):
        build_content_briefs(ChannelStrategy(niche=""), count=3)
    with pytest.raises(ValueError):
        build_content_briefs(ChannelStrategy(niche="science"), count=22)
