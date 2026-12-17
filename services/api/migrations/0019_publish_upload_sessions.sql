-- Persist resumable upload capabilities encrypted at rest, plus acknowledged byte offsets.
-- The session URL is a bearer capability and must never be stored or returned in plaintext.
ALTER TABLE publish_jobs
    ADD COLUMN upload_session_ciphertext TEXT NULL,
    ADD COLUMN upload_session_key_version VARCHAR(128) NULL,
    ADD COLUMN upload_offset BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN upload_total_bytes BIGINT NULL;

ALTER TABLE publish_jobs
    ADD CONSTRAINT ck_publish_jobs_upload_offset_nonnegative
    CHECK (upload_offset >= 0);

ALTER TABLE publish_jobs
    ADD CONSTRAINT ck_publish_jobs_upload_total_bytes_positive
    CHECK (upload_total_bytes IS NULL OR upload_total_bytes > 0);

ALTER TABLE publish_jobs
    ADD CONSTRAINT ck_publish_jobs_upload_session_pair
    CHECK (
        (upload_session_ciphertext IS NULL AND upload_session_key_version IS NULL)
        OR
        (upload_session_ciphertext IS NOT NULL AND upload_session_key_version IS NOT NULL)
    );
