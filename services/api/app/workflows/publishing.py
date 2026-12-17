from dataclasses import dataclass
from datetime import datetime

from app.workflows.approval import ApprovalStatus, PublishingNotApprovedError


@dataclass(frozen=True, slots=True)
class ReleaseSnapshot:
    candidate_id: str
    channel_id: str
    version: int
    content_sha256: str


@dataclass(frozen=True, slots=True)
class ApprovalSnapshot:
    candidate_id: str
    channel_id: str
    version: int
    content_sha256: str
    reviewer_owner_id: str
    status: ApprovalStatus
    reviewed_at: datetime


def authorize_release(
    candidate: ReleaseSnapshot,
    approval: ApprovalSnapshot | None,
    *,
    authenticated_owner_id: str,
) -> None:
    """Authorize only an exact immutable candidate snapshot approved by its owner."""
    if approval is None:
        raise PublishingNotApprovedError("No approval record exists for this release.")
    if (
        approval.status is not ApprovalStatus.APPROVED
        or approval.candidate_id != candidate.candidate_id
        or approval.channel_id != candidate.channel_id
        or approval.version != candidate.version
        or approval.content_sha256 != candidate.content_sha256
        or approval.reviewer_owner_id != authenticated_owner_id
        or not approval.reviewed_at
    ):
        raise PublishingNotApprovedError(
            "Release blocked: owner approval does not match this exact candidate snapshot."
        )
