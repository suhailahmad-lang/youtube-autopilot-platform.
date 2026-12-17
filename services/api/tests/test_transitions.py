import pytest

from app.workflows.candidates import CandidateStatus
from app.workflows.transitions import InvalidCandidateTransition, transition_candidate


def test_draft_must_enter_review_before_approval() -> None:
    with pytest.raises(InvalidCandidateTransition):
        transition_candidate(CandidateStatus.DRAFT, CandidateStatus.APPROVED)


def test_review_can_be_approved() -> None:
    assert (
        transition_candidate(CandidateStatus.IN_REVIEW, CandidateStatus.APPROVED)
        is CandidateStatus.APPROVED
    )


def test_approved_candidate_can_be_published() -> None:
    assert (
        transition_candidate(CandidateStatus.APPROVED, CandidateStatus.PUBLISHED)
        is CandidateStatus.PUBLISHED
    )


def test_published_candidate_is_terminal() -> None:
    with pytest.raises(InvalidCandidateTransition):
        transition_candidate(CandidateStatus.PUBLISHED, CandidateStatus.DRAFT)


def test_rejected_candidate_must_be_reworked() -> None:
    with pytest.raises(InvalidCandidateTransition):
        transition_candidate(CandidateStatus.REJECTED, CandidateStatus.APPROVED)
