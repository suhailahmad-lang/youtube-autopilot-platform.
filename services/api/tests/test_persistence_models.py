from app.db.base import Base
from app.db.models import AuditEvent, Channel, ReleaseApprovalRecord, VideoCandidateRecord


def test_expected_persistence_tables_are_registered() -> None:
    assert {
        "channels",
        "video_candidates",
        "release_approvals",
        "audit_events",
    }.issubset(Base.metadata.tables)


def test_candidate_enum_values_match_database_migration() -> None:
    enum_type = VideoCandidateRecord.__table__.c.state.type
    assert enum_type.enums == [
        "draft",
        "in_review",
        "changes_requested",
        "approved",
        "rejected",
        "published",
    ]


def test_candidate_and_channel_are_linked() -> None:
    assert VideoCandidateRecord.__table__.c.channel_id.foreign_keys
    assert Channel.__tablename__ == "channels"


def test_approval_is_bound_to_a_candidate() -> None:
    assert ReleaseApprovalRecord.__table__.c.candidate_id.foreign_keys


def test_audit_events_have_owner_scope() -> None:
    assert "owner_id" in AuditEvent.__table__.c
    assert "created_at" in AuditEvent.__table__.c


def test_audit_event_timestamp_has_database_default() -> None:
    assert AuditEvent.__table__.c.created_at.server_default is not None
