"""Approval-gated YouTube publishing worker.

Run with: python -m app.worker
The worker uses a durable database lease and revalidates the exact approval
snapshot immediately before starting an upload.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import httpx
from sqlalchemy import update

from app.config import get_settings
from app.db.models import (
    AuditEvent,
    CandidateState,
    Channel,
    PublishJobRecord,
    PublishJobState,
    VideoCandidateRecord,
)
from app.publish_queue import (
    PublishJobNotReadyError,
    claim_next_publish_job,
    load_approved_publish_context,
    renew_publish_job_lease,
)
from app.youtube_credentials import (
    decrypt_youtube_refresh_token,
    decrypt_youtube_upload_session,
    encrypt_youtube_upload_session,
    encrypt_youtube_refresh_token,
)
from app.media_storage import download_file, storage_backend
from app.youtube_upload import (
    YoutubeReauthorizationRequired,
    YoutubeUploadError,
    YoutubeUploadOutcomeUnknown,
    refresh_access_token,
    upload_video_resumable,
)

logger = logging.getLogger("youtube_autopilot.worker")


def _session_factory():
    # Keep helper imports usable without loading runtime database settings.
    from app.db.session import SessionFactory

    return SessionFactory()



def _persist_rotated_refresh_token(*, channel_id: UUID, owner_id: UUID, old_ciphertext: str, new_refresh_token: str) -> None:
    """Atomically replace a rotated Google refresh token, encrypted at rest."""
    from app.db.session import set_owner_context
    ciphertext, key_version = encrypt_youtube_refresh_token(new_refresh_token, channel_id)
    with _session_factory() as db:
        set_owner_context(db, owner_id)
        result = db.execute(update(Channel).where(Channel.id == channel_id, Channel.owner_id == owner_id, Channel.oauth_refresh_token_ciphertext == old_ciphertext).values(oauth_refresh_token_ciphertext=ciphertext, oauth_key_version=key_version))
        if result.rowcount != 1:
            db.rollback()
            raise YoutubeUploadError("Google refresh token changed concurrently; reconnect the channel before retrying")
        db.commit()


def resolve_media_path(storage_root: str | Path, object_key: str) -> Path:
    """Resolve local media or securely materialize an S3 object for resumable upload."""
    if storage_backend() == "s3":
        if not object_key or object_key.startswith("/") or "\\" in object_key or any(
            part in {"", ".", ".."} for part in object_key.split("/")
        ):
            raise ValueError("Media object key contains an unsafe path segment")
        root = Path(storage_root).resolve()
        cache = root / ".s3-upload-cache"
        cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            cache.chmod(0o700)
        except OSError:
            pass
        suffix = Path(object_key).suffix[:12]
        cached = cache / f"{hashlib.sha256(object_key.encode()).hexdigest()}{suffix}"
        if not cached.is_file():
            download_file(object_key, cached)
            try:
                cached.chmod(0o600)
            except OSError:
                pass
        return cached
    root = Path(storage_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Configured media storage root is not a directory")
    key = Path(object_key)
    if key.is_absolute() or not object_key or "\\" in object_key:
        raise ValueError("Media object key must be a non-empty relative path")
    if any(part in {"", ".", ".."} for part in object_key.split("/")):
        raise ValueError("Media object key contains an unsafe path segment")
    target = (root / key).resolve(strict=True)
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError("Media object resolves outside the configured storage root") from None
    if not target.is_file():
        raise ValueError("Media object is not a regular file")
    return target


def verify_media_integrity(media_path: Path, candidate) -> None:
    """Require the exact uploaded bytes to match the digest inside the approved snapshot."""
    metadata = candidate.metadata_json or {}
    expected = metadata.get("media_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        raise PublishJobNotReadyError("Approved candidate is missing its media SHA-256 digest")
    digest = hashlib.sha256()
    with media_path.open("rb") as media:
        for chunk in iter(lambda: media.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    if not hmac.compare_digest(digest.hexdigest(), expected.lower()):
        raise PublishJobNotReadyError("Media bytes do not match the approved SHA-256 digest")


def retry_delay_seconds(attempt_count: int) -> int:
    """Bounded exponential backoff with deterministic timing."""
    if attempt_count < 1:
        raise ValueError("attempt_count must be positive")
    return min(3600, 30 * (2 ** min(attempt_count - 1, 7)))


def _record_failure(
    *,
    job_id: UUID,
    owner_id: UUID,
    worker_id: str,
    attempt_count: int,
    message: str,
    permanent: bool,
    channel_id: UUID | None = None,
    reauthorization_required: bool = False,
) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    terminal = permanent or attempt_count >= settings.publish_max_attempts
    with _session_factory() as db:
        from app.db.session import set_owner_context

        set_owner_context(db, owner_id)
        values = {
            "state": (
                PublishJobState.PERMANENTLY_FAILED
                if terminal
                else PublishJobState.RETRYABLE_FAILED
            ),
            "last_error": message[:1000],
            "locked_by": None,
            "lease_expires_at": None,
            "scheduled_at": now + timedelta(seconds=retry_delay_seconds(attempt_count)),
        }
        result = db.execute(
            update(PublishJobRecord)
            .where(
                PublishJobRecord.id == job_id,
                PublishJobRecord.owner_id == owner_id,
                PublishJobRecord.state == PublishJobState.PROCESSING,
                PublishJobRecord.locked_by == worker_id,
            )
            .values(**values)
        )
        if result.rowcount == 1:
            if reauthorization_required and channel_id is not None:
                db.execute(
                    update(Channel)
                    .where(Channel.id == channel_id, Channel.owner_id == owner_id)
                    .values(status="reauthorization_required")
                )
            db.add(
                AuditEvent(
                    owner_id=owner_id,
                    channel_id=channel_id,
                    actor_id=f"worker:{worker_id}",
                    action="publish_job.failed",
                    resource_type="publish_job",
                    resource_id=str(job_id),
                    details_json={
                        "attempt_count": attempt_count,
                        "permanent": terminal,
                        "reauthorization_required": reauthorization_required,
                        "error": message[:500],
                    },
                )
            )
            db.commit()


def _record_outcome_unknown(
    *, job_id: UUID, owner_id: UUID, worker_id: str, channel_id: UUID, message: str
) -> None:
    """Pause an upload whose remote outcome is uncertain; never blindly retry it."""
    with _session_factory() as db:
        from app.db.session import set_owner_context

        set_owner_context(db, owner_id)
        result = db.execute(
            update(PublishJobRecord)
            .where(
                PublishJobRecord.id == job_id,
                PublishJobRecord.owner_id == owner_id,
                PublishJobRecord.state == PublishJobState.PROCESSING,
                PublishJobRecord.locked_by == worker_id,
            )
            .values(
                state=PublishJobState.RECONCILIATION_REQUIRED,
                last_error=message[:1000],
                locked_by=None,
                lease_expires_at=None,
            )
        )
        if result.rowcount == 1:
            db.add(
                AuditEvent(
                    owner_id=owner_id,
                    channel_id=channel_id,
                    actor_id=f"worker:{worker_id}",
                    action="publish_job.reconciliation_required",
                    resource_type="publish_job",
                    resource_id=str(job_id),
                    details_json={"reason": message[:500], "automatic_retry_paused": True},
                )
            )
            db.commit()


def _persist_upload_session(
    *, job_id: UUID, owner_id: UUID, worker_id: str, upload_url: str, total_bytes: int
) -> None:
    """Encrypt and persist the Google session before sending any media bytes."""
    from app.db.session import set_owner_context

    ciphertext, key_version = encrypt_youtube_upload_session(upload_url, job_id)
    with _session_factory() as db:
        set_owner_context(db, owner_id)
        result = db.execute(
            update(PublishJobRecord)
            .where(
                PublishJobRecord.id == job_id,
                PublishJobRecord.owner_id == owner_id,
                PublishJobRecord.state == PublishJobState.PROCESSING,
                PublishJobRecord.locked_by == worker_id,
            )
            .values(
                upload_session_ciphertext=ciphertext,
                upload_session_key_version=key_version,
                upload_offset=0,
                upload_total_bytes=total_bytes,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            raise YoutubeUploadError("Could not safely persist the YouTube upload session")
        db.commit()


def _persist_upload_progress(
    *, job_id: UUID, owner_id: UUID, worker_id: str, offset: int, total_bytes: int
) -> None:
    """Persist only server-acknowledged bytes while the worker still owns the lease."""
    from app.db.session import set_owner_context

    try:
        with _session_factory() as db:
            set_owner_context(db, owner_id)
            result = db.execute(
                update(PublishJobRecord)
                .where(
                    PublishJobRecord.id == job_id,
                    PublishJobRecord.owner_id == owner_id,
                    PublishJobRecord.state == PublishJobState.PROCESSING,
                    PublishJobRecord.locked_by == worker_id,
                    PublishJobRecord.upload_total_bytes == total_bytes,
                )
                .values(upload_offset=offset)
            )
            if result.rowcount != 1:
                db.rollback()
                raise RuntimeError("Publish lease or upload session changed")
            db.commit()
    except Exception as exc:
        raise YoutubeUploadOutcomeUnknown(
            "YouTube acknowledged upload bytes but the worker could not persist the offset; "
            "automatic retry is paused for reconciliation"
        ) from exc


def _lease_heartbeat(claimed, worker_id: str, stop: threading.Event) -> None:
    """Keep long-running resumable uploads leased while work is active."""
    while not stop.wait(60):
        try:
            with _session_factory() as db:
                renewed = renew_publish_job_lease(
                    db,
                    job_id=claimed.id,
                    owner_id=claimed.owner_id,
                    worker_id=worker_id,
                    lease_seconds=300,
                )
                db.commit()
            if not renewed:
                logger.error("Publish job lease lost: job=%s", claimed.id)
                return
        except Exception:
            logger.exception("Could not renew publish job lease: job=%s", claimed.id)
            return


def process_one_job(worker_id: str) -> bool:
    """Claim and process one due job. Returns False when the queue is empty."""
    with _session_factory() as db:
        claimed = claim_next_publish_job(db, worker_id=worker_id)
        if claimed is None:
            db.rollback()
            return False
        db.commit()

    heartbeat_stop = threading.Event()
    heartbeat = threading.Thread(
        target=_lease_heartbeat,
        args=(claimed, worker_id, heartbeat_stop),
        name=f"publish-lease-{claimed.id}",
        daemon=True,
    )
    heartbeat.start()
    media_path: Path | None = None
    try:
        with _session_factory() as db:
            context = load_approved_publish_context(
                db, claimed_job=claimed, worker_id=worker_id
            )
            media_path = resolve_media_path(
                get_settings().media_storage_root,
                context.candidate.media_object_key,
            )
            refresh_ciphertext = context.channel.oauth_refresh_token_ciphertext
            key_version = context.channel.oauth_key_version
            channel_id = context.channel.id
            owner_id = context.channel.owner_id
            upload_session = db.get(PublishJobRecord, claimed.id)
            session_ciphertext = upload_session.upload_session_ciphertext
            session_key_version = upload_session.upload_session_key_version
            stored_upload_offset = upload_session.upload_offset
            stored_upload_total = upload_session.upload_total_bytes
            if not refresh_ciphertext or not key_version:
                raise PublishJobNotReadyError("YouTube refresh token is not available")
            refresh_token = decrypt_youtube_refresh_token(
                refresh_ciphertext, channel_id, key_version
            )
            candidate = context.candidate

        settings = get_settings()
        if not settings.google_oauth_client_id or not settings.google_oauth_client_secret:
            raise YoutubeUploadError("YouTube OAuth client credentials are not configured")

        with httpx.Client(timeout=120.0) as client:
            access_token = refresh_access_token(
                client=client,
                client_id=settings.google_oauth_client_id,
                client_secret=settings.google_oauth_client_secret.get_secret_value(),
                refresh_token=refresh_token,
                on_refresh_token=lambda rotated: _persist_rotated_refresh_token(channel_id=channel_id, owner_id=owner_id, old_ciphertext=refresh_ciphertext, new_refresh_token=rotated),
            )

            # Re-check lease and approval after token exchange and directly before upload.
            with _session_factory() as db:
                context = load_approved_publish_context(
                    db, claimed_job=claimed, worker_id=worker_id
                )
                candidate = context.candidate
                media_path = resolve_media_path(
                    settings.media_storage_root, candidate.media_object_key
                )
                verify_media_integrity(media_path, candidate)

            resumed_upload_url = None
            if session_ciphertext and session_key_version:
                try:
                    resumed_upload_url = decrypt_youtube_upload_session(
                        session_ciphertext, claimed.id, session_key_version
                    )
                except Exception as exc:
                    raise YoutubeUploadOutcomeUnknown(
                        "Stored YouTube upload session cannot be decrypted; "
                        "verify the channel before starting a new upload"
                    ) from exc
                if stored_upload_total != media_path.stat().st_size:
                    raise YoutubeUploadOutcomeUnknown(
                        "Stored upload session does not match the approved media size; "
                        "automatic retry is paused"
                    )
            elif session_ciphertext or session_key_version:
                raise YoutubeUploadOutcomeUnknown(
                    "Stored YouTube upload session is incomplete; automatic retry is paused"
                )

            def save_session(upload_url: str, total_bytes: int) -> None:
                _persist_upload_session(
                    job_id=claimed.id,
                    owner_id=owner_id,
                    worker_id=worker_id,
                    upload_url=upload_url,
                    total_bytes=total_bytes,
                )

            def save_progress(offset: int, total_bytes: int) -> None:
                _persist_upload_progress(
                    job_id=claimed.id,
                    owner_id=owner_id,
                    worker_id=worker_id,
                    offset=offset,
                    total_bytes=total_bytes,
                )

            # Do not hold a database connection/transaction during network upload.
            # Persist the encrypted session before bytes leave this worker.
            result = upload_video_resumable(
                client=client,
                access_token=access_token,
                media_path=media_path,
                candidate=candidate,
                upload_url=resumed_upload_url,
                acknowledged_offset=stored_upload_offset or 0,
                on_session_created=save_session,
                on_progress=save_progress,
            )

        # Persist the YouTube ID and candidate state together only after confirmed success.
        with _session_factory() as db:
            from app.db.session import set_owner_context

            set_owner_context(db, owner_id)
            job_result = db.execute(
                update(PublishJobRecord)
                .where(
                    PublishJobRecord.id == claimed.id,
                    PublishJobRecord.owner_id == owner_id,
                    PublishJobRecord.state == PublishJobState.PROCESSING,
                    PublishJobRecord.locked_by == worker_id,
                    PublishJobRecord.lease_expires_at > datetime.now(timezone.utc),
                )
                .values(
                    state=PublishJobState.SUCCEEDED,
                    youtube_video_id=result.video_id,
                    last_error=None,
                    locked_by=None,
                    lease_expires_at=None,
                    upload_session_ciphertext=None,
                    upload_session_key_version=None,
                    upload_offset=0,
                    upload_total_bytes=None,
                )
            )
            if job_result.rowcount != 1:
                db.rollback()
                logger.error("Upload completed but job lease was lost; job=%s", claimed.id)
                return True
            db.execute(
                update(VideoCandidateRecord)
                .where(
                    VideoCandidateRecord.id == claimed.candidate_id,
                    VideoCandidateRecord.channel_id == claimed.channel_id,
                    VideoCandidateRecord.version == claimed.candidate_version,
                    VideoCandidateRecord.content_sha256 == claimed.content_sha256,
                    VideoCandidateRecord.state == CandidateState.APPROVED,
                )
                .values(state=CandidateState.PUBLISHED)
            )
            db.add(
                AuditEvent(
                    owner_id=owner_id,
                    channel_id=claimed.channel_id,
                    actor_id=f"worker:{worker_id}",
                    action="publish_job.succeeded",
                    resource_type="publish_job",
                    resource_id=str(claimed.id),
                    details_json={
                        "youtube_video_id": result.video_id,
                        "candidate_id": str(claimed.candidate_id),
                        "candidate_version": claimed.candidate_version,
                    },
                )
            )
            db.commit()
        logger.info("Publish job completed: job=%s video_id=%s", claimed.id, result.video_id)
        return True

    except YoutubeUploadOutcomeUnknown as exc:
        _record_outcome_unknown(
            job_id=claimed.id,
            owner_id=claimed.owner_id,
            worker_id=worker_id,
            channel_id=claimed.channel_id,
            message=str(exc),
        )
        logger.error("YouTube upload outcome requires manual reconciliation: job=%s", claimed.id)
    except YoutubeReauthorizationRequired as exc:
        _record_failure(
            job_id=claimed.id,
            owner_id=claimed.owner_id,
            worker_id=worker_id,
            attempt_count=claimed.attempt_count,
            message=str(exc),
            permanent=True,
            channel_id=claimed.channel_id,
            reauthorization_required=True,
        )
        logger.warning("YouTube reauthorization required for channel=%s", claimed.channel_id)
    except PublishJobNotReadyError as exc:
        _record_failure(
            job_id=claimed.id,
            owner_id=claimed.owner_id,
            worker_id=worker_id,
            attempt_count=claimed.attempt_count,
            message=str(exc),
            permanent=True,
            channel_id=claimed.channel_id,
        )
        logger.warning("Publish job rejected by final approval check: job=%s", claimed.id)
    except (YoutubeUploadError, httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
        _record_failure(
            job_id=claimed.id,
            owner_id=claimed.owner_id,
            worker_id=worker_id,
            attempt_count=claimed.attempt_count,
            message=f"{type(exc).__name__}: {exc}",
            permanent=False,
            channel_id=claimed.channel_id,
        )
        logger.exception("Publish job failed: job=%s", claimed.id)
    finally:
        heartbeat_stop.set()
        heartbeat.join(timeout=2)
        if storage_backend() == "s3" and media_path is not None:
            media_path.unlink(missing_ok=True)
    return True


def main() -> None:
    settings = get_settings()
    worker_id = os.getenv("WORKER_ID") or f"{socket.gethostname()}-{os.getpid()}"
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger.info("YouTube publish worker starting: worker_id=%s", worker_id)
    while True:
        try:
            processed = process_one_job(worker_id)
        except Exception:
            logger.exception("Unexpected worker loop failure")
            time.sleep(settings.worker_poll_seconds)
            continue
        if not processed:
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    main()
