import pytest

from app.workflows.candidates import VideoCandidate, VideoFormat


def test_candidate_requires_positive_version() -> None:
    with pytest.raises(ValueError, match="version must be positive"):
        VideoCandidate(
            candidate_id="candidate-1",
            channel_id="channel-1",
            version=0,
            video_format=VideoFormat.SHORT,
            title="A useful title",
            description="Description",
            media_asset_key="assets/channel-1/video.mp4",
        )


def test_candidate_requires_title() -> None:
    with pytest.raises(ValueError, match="title is required"):
        VideoCandidate(
            candidate_id="candidate-1",
            channel_id="channel-1",
            version=1,
            video_format=VideoFormat.LONG_FORM,
            title=" ",
            description="Description",
            media_asset_key="assets/channel-1/video.mp4",
        )
