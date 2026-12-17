from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class ReleaseApproval:
    candidate_id: str
    channel_id: str
    status: ApprovalStatus
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None


class PublishingNotApprovedError(PermissionError):
    """Raised whenever a release is attempted without explicit approval."""


def assert_publishable(approval: ReleaseApproval, *, candidate_id: str, channel_id: str) -> None:
    """Fail closed unless this exact candidate and channel were explicitly approved."""
    if (
        approval.status is not ApprovalStatus.APPROVED
        or approval.candidate_id != candidate_id
        or approval.channel_id != channel_id
        or not approval.reviewed_by
        or approval.reviewed_at is None
    ):
        raise PublishingNotApprovedError(
            "Publishing blocked: explicit owner approval for this exact candidate is required."
        )


def approve_candidate(
    *, candidate_id: str, channel_id: str, reviewer_id: str
) -> ReleaseApproval:
    if not reviewer_id.strip():
        raise ValueError("reviewer_id is required")
    return ReleaseApproval(
        candidate_id=candidate_id,
        channel_id=channel_id,
        status=ApprovalStatus.APPROVED,
        reviewed_by=reviewer_id,
        reviewed_at=datetime.now(timezone.utc),
    )
