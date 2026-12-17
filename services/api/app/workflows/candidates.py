from dataclasses import dataclass
from enum import StrEnum


class VideoFormat(StrEnum):
    SHORT = "short"
    LONG_FORM = "long_form"


class CandidateStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


@dataclass(frozen=True, slots=True)
class VideoCandidate:
    """Immutable snapshot of the exact creative package submitted for review."""

    candidate_id: str
    channel_id: str
    version: int
    video_format: VideoFormat
    title: str
    description: str
    media_asset_key: str
    status: CandidateStatus = CandidateStatus.DRAFT

    def __post_init__(self) -> None:
        if not self.candidate_id.strip() or not self.channel_id.strip():
            raise ValueError("candidate_id and channel_id are required")
        if self.version < 1:
            raise ValueError("version must be positive")
        if not self.title.strip():
            raise ValueError("title is required")
        if not self.media_asset_key.strip():
            raise ValueError("media_asset_key is required")
