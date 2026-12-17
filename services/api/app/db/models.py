import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    BigInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class CandidateState(str, enum.Enum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


class LoginAttemptBucket(Base):
    """Privacy-preserving, database-backed login throttling window."""
    __tablename__ = "login_attempt_buckets"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class PasswordResetToken(Base):
    """Single-use, expiring password-reset token; only its digest is stored."""
    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        Index("ix_password_reset_tokens_user", "user_id"),
        Index("ix_password_reset_tokens_expiry", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EmailVerificationToken(Base):
    """Single-use, expiring email-verification token; only its digest is stored."""
    __tablename__ = "email_verification_tokens"
    __table_args__ = (
        Index("ix_email_verification_tokens_user", "user_id"),
        Index("ix_email_verification_tokens_expiry", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class User(Base, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_email_lower", func.lower(text("email")), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class Channel(Base, TimestampMixin):
    __tablename__ = "channels"
    __table_args__ = (
        UniqueConstraint("owner_id", "youtube_channel_id", name="uq_channel_owner_youtube_id"),
        Index("ix_channels_owner_status", "owner_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    youtube_channel_id: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    # Ciphertext only. Encryption/decryption belongs in a KMS-backed credential service.
    oauth_refresh_token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_key_version: Mapped[str | None] = mapped_column(String(128), nullable=True)

    candidates: Mapped[list["VideoCandidateRecord"]] = relationship(back_populates="channel")


class ChannelProfile(Base, TimestampMixin):
    __tablename__ = "channel_profiles"

    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
    niche: Mapped[str] = mapped_column(String(160), nullable=False)
    target_audience: Mapped[str] = mapped_column(Text, nullable=False, default="")
    primary_language: Mapped[str] = mapped_column(String(64), nullable=False, default="English")
    content_pillars: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )
    brand_voice: Mapped[str] = mapped_column(String(120), nullable=False, default="Clear and engaging")
    default_video_format: Mapped[str] = mapped_column(String(24), nullable=False, default="short")
    videos_per_week: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")


class VideoCandidateRecord(Base, TimestampMixin):
    __tablename__ = "video_candidates"
    __table_args__ = (
        UniqueConstraint("channel_id", "candidate_key", "version", name="uq_candidate_version"),
        Index("ix_candidates_channel_state", "channel_id", "state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    candidate_key: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    video_format: Mapped[str] = mapped_column(String(24), nullable=False)
    state: Mapped[CandidateState] = mapped_column(
        Enum(
            CandidateState,
            name="candidate_state",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ), nullable=False, default=CandidateState.DRAFT
    )
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    media_object_key: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    channel: Mapped[Channel] = relationship(back_populates="candidates")
    approvals: Mapped[list["ReleaseApprovalRecord"]] = relationship(back_populates="candidate")


class ContentPlanRecord(Base, TimestampMixin):
    __tablename__ = "content_plans"
    __table_args__ = (
        Index("ix_content_plans_channel_created", "channel_id", "created_at"),
        Index("ix_content_plans_owner_created", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    items_json: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )


class CalendarEventRecord(Base, TimestampMixin):
    """Persisted editorial slot; never itself authorizes a YouTube upload."""
    __tablename__ = "calendar_events"
    __table_args__ = (
        Index(
            "uq_calendar_channel_scheduled_at_active",
            "channel_id",
            "scheduled_at",
            unique=True,
            postgresql_where=text("status IN ('planned', 'scheduled')"),
            sqlite_where=text("status IN ('planned', 'scheduled')"),
        ),
        Index("ix_calendar_events_owner_schedule", "owner_id", "scheduled_at"),
        Index("ix_calendar_events_channel_schedule", "channel_id", "scheduled_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    working_title: Mapped[str] = mapped_column(String(200), nullable=False)
    pillar: Mapped[str] = mapped_column(String(120), nullable=False, default="General")
    format: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planned")
    publish_job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("publish_jobs.id", ondelete="SET NULL"), nullable=True, unique=True
    )


class ChannelAutomationSchedule(Base, TimestampMixin):
    __tablename__ = "channel_automation_schedules"
    __table_args__ = (
        Index("ix_channel_automation_owner_enabled", "owner_id", "enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    interval_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ScriptDraftRecord(Base, TimestampMixin):
    __tablename__ = "script_drafts"
    __table_args__ = (
        Index("ix_script_drafts_channel_created", "channel_id", "created_at"),
        Index("ix_script_drafts_owner_status", "owner_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_review")
    brief_json: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    script_json: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)



class ProductionJobRecord(Base, TimestampMixin):
    """Durable hand-off from an approved script to the video-production pipeline."""
    __tablename__ = "production_jobs"
    __table_args__ = (
        UniqueConstraint("script_draft_id", name="uq_production_jobs_script_draft"),
        Index("ix_production_jobs_owner_status", "owner_id", "status"),
        Index("ix_production_jobs_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    script_draft_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("script_drafts.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    script_snapshot_json: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False
    )
    output_media_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    render_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    render_lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class ReleaseApprovalRecord(Base):
    __tablename__ = "release_approvals"
    __table_args__ = (Index("ix_approvals_candidate", "candidate_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("video_candidates.id", ondelete="CASCADE"), nullable=False
    )
    candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidate: Mapped[VideoCandidateRecord] = relationship(back_populates="approvals")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_owner_created", "owner_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    details_json: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )



class YoutubeOAuthState(Base):
    __tablename__ = "youtube_oauth_states"
    __table_args__ = (
        Index("ix_youtube_oauth_states_expiry", "expires_at"),
        Index("ix_youtube_oauth_states_owner", "owner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PublishJobState(str, enum.Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    CANCELLED = "cancelled"


class PublishJobRecord(Base, TimestampMixin):
    __tablename__ = "publish_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_publish_job_idempotency_key"),
        Index("ix_publish_jobs_owner_state", "owner_id", "state"),
        Index("ix_publish_jobs_state_scheduled", "state", "scheduled_at"),
        Index("ix_publish_jobs_lease_expiry", "state", "lease_expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("video_candidates.id", ondelete="CASCADE"), nullable=False
    )
    candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[PublishJobState] = mapped_column(
        Enum(
            PublishJobState,
            name="publish_job_state",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
        default=PublishJobState.QUEUED,
    )
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    upload_session_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload_session_key_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    upload_offset: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    upload_total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)



class ChannelAnalyticsSnapshot(Base, TimestampMixin):
    __tablename__ = "channel_analytics_snapshots"
    __table_args__ = (
        UniqueConstraint("channel_id", "report_date", name="uq_channel_analytics_day"),
        Index("ix_channel_analytics_owner_date", "owner_id", "report_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    metrics_json: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
