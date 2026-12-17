CREATE TYPE publish_job_state AS ENUM (
  'queued',
  'processing',
  'succeeded',
  'retryable_failed',
  'permanently_failed',
  'cancelled'
);

CREATE TABLE publish_jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  candidate_id UUID NOT NULL REFERENCES video_candidates(id) ON DELETE CASCADE,
  candidate_version INTEGER NOT NULL CHECK (candidate_version > 0),
  content_sha256 VARCHAR(64) NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  idempotency_key VARCHAR(64) NOT NULL UNIQUE,
  state publish_job_state NOT NULL DEFAULT 'queued',
  scheduled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
  youtube_video_id VARCHAR(128),
  last_error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_publish_jobs_owner_state ON publish_jobs(owner_id, state);
CREATE INDEX ix_publish_jobs_state_scheduled ON publish_jobs(state, scheduled_at);

ALTER TABLE publish_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE publish_jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY publish_jobs_owner_policy ON publish_jobs
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

-- The worker must re-check the candidate's approval snapshot before upload.
-- No database row in this outbox is, by itself, permission to publish.
