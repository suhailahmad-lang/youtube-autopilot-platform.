from datetime import datetime, timezone

import pytest

from app.workflows.approval import ApprovalStatus, PublishingNotApprovedError
from app.workflows.publishing import ApprovalSnapshot, ReleaseSnapshot, authorize_release


def _candidate() -> ReleaseSnapshot:
    return ReleaseSnapshot("candidate-a", "channel-a", 3, "a" * 64)


def _approval(**overrides) -> ApprovalSnapshot:
    values = {
        "candidate_id": "candidate-a",
        "channel_id": "channel-a",
        "version": 3,
        "content_sha256": "a" * 64,
        "reviewer_owner_id": "owner-a",
        "status": ApprovalStatus.APPROVED,
        "reviewed_at": datetime.now(timezone.utc),
    }
    values.update(overrides)
    return ApprovalSnapshot(**values)


def test_exact_owner_approved_snapshot_is_authorized() -> None:
    authorize_release(_candidate(), _approval(), authenticated_owner_id="owner-a")


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"content_sha256": "b" * 64},
        {"channel_id": "channel-b"},
        {"candidate_id": "candidate-b"},
        {"reviewer_owner_id": "owner-b"},
        {"status": ApprovalStatus.REJECTED},
    ],
)
def test_mismatched_approval_is_rejected(change: dict) -> None:
    with pytest.raises(PublishingNotApprovedError):
        authorize_release(_candidate(), _approval(**change), authenticated_owner_id="owner-a")


def test_missing_approval_is_rejected() -> None:
    with pytest.raises(PublishingNotApprovedError):
        authorize_release(_candidate(), None, authenticated_owner_id="owner-a")
