from datetime import datetime, timezone

import pytest

from app.workflows.approval import (
    ApprovalStatus,
    PublishingNotApprovedError,
    ReleaseApproval,
    assert_publishable,
)


def test_pending_candidate_cannot_be_published() -> None:
    approval = ReleaseApproval("candidate-1", "channel-1", ApprovalStatus.PENDING)
    with pytest.raises(PublishingNotApprovedError):
        assert_publishable(approval, candidate_id="candidate-1", channel_id="channel-1")


def test_approval_for_another_candidate_cannot_be_reused() -> None:
    approval = ReleaseApproval(
        "candidate-1",
        "channel-1",
        ApprovalStatus.APPROVED,
        reviewed_by="owner-1",
        reviewed_at=datetime.now(timezone.utc),
    )
    with pytest.raises(PublishingNotApprovedError):
        assert_publishable(approval, candidate_id="candidate-2", channel_id="channel-1")


def test_approval_for_another_channel_cannot_be_reused() -> None:
    approval = ReleaseApproval(
        "candidate-1",
        "channel-1",
        ApprovalStatus.APPROVED,
        reviewed_by="owner-1",
        reviewed_at=datetime.now(timezone.utc),
    )
    with pytest.raises(PublishingNotApprovedError):
        assert_publishable(approval, candidate_id="candidate-1", channel_id="channel-2")
