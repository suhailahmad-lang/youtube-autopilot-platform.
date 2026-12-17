from app.workflows.candidates import CandidateStatus


_ALLOWED_TRANSITIONS: dict[CandidateStatus, frozenset[CandidateStatus]] = {
    CandidateStatus.DRAFT: frozenset({CandidateStatus.IN_REVIEW}),
    CandidateStatus.IN_REVIEW: frozenset(
        {CandidateStatus.CHANGES_REQUESTED, CandidateStatus.APPROVED, CandidateStatus.REJECTED}
    ),
    CandidateStatus.CHANGES_REQUESTED: frozenset({CandidateStatus.DRAFT}),
    CandidateStatus.APPROVED: frozenset({CandidateStatus.PUBLISHED}),
    CandidateStatus.REJECTED: frozenset({CandidateStatus.DRAFT}),
    CandidateStatus.PUBLISHED: frozenset(),
}


class InvalidCandidateTransition(ValueError):
    """Raised when a candidate attempts an unsupported lifecycle transition."""


def transition_candidate(
    current: CandidateStatus, target: CandidateStatus
) -> CandidateStatus:
    if target not in _ALLOWED_TRANSITIONS[current]:
        raise InvalidCandidateTransition(
            f"Transition from {current.value} to {target.value} is not allowed."
        )
    return target
