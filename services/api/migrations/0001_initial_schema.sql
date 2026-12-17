-- Initial PostgreSQL schema. Apply with a migration runner in a controlled deployment.
-- Set app.owner_id with SET LOCAL app.owner_id = '<authenticated-owner-uuid>' per transaction.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TYPE candidate_state AS ENUM (
  'draft', 'in_review', 'changes_requested', 'approved', 'rejected', 'published'
);

CREATE TABLE channels (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL,
  youtube_channel_id VARCHAR(128) NOT NULL,
  display_name VARCHAR(200) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'pending',
  oauth_refresh_token_ciphertext TEXT,
  oauth_key_version VARCHAR(128),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_channel_owner_youtube_id UNIQUE (owner_id, youtube_channel_id)
);
CREATE INDEX ix_channels_owner_id ON channels(owner_id);
CREATE INDEX ix_channels_owner_status ON channels(owner_id, status);

CREATE TABLE video_candidates (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  candidate_key VARCHAR(128) NOT NULL,
  version INTEGER NOT NULL CHECK (version > 0),
  video_format VARCHAR(24) NOT NULL CHECK (video_format IN ('short', 'long_form')),
  state candidate_state NOT NULL DEFAULT 'draft',
  title VARCHAR(100) NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  media_object_key TEXT NOT NULL,
  metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  content_sha256 VARCHAR(64) NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_candidate_version UNIQUE (channel_id, candidate_key, version)
);
CREATE INDEX ix_candidates_channel_state ON video_candidates(channel_id, state);

CREATE TABLE release_approvals (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  candidate_id UUID NOT NULL REFERENCES video_candidates(id) ON DELETE CASCADE,
  candidate_version INTEGER NOT NULL CHECK (candidate_version > 0),
  content_sha256 VARCHAR(64) NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  reviewer_owner_id UUID NOT NULL,
  decision VARCHAR(24) NOT NULL CHECK (decision IN ('approved', 'rejected', 'changes_requested')),
  note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_approvals_candidate ON release_approvals(candidate_id, created_at);

CREATE TABLE audit_events (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL,
  channel_id UUID,
  actor_id VARCHAR(128) NOT NULL,
  action VARCHAR(128) NOT NULL,
  resource_type VARCHAR(64) NOT NULL,
  resource_id VARCHAR(128) NOT NULL,
  details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_owner_created ON audit_events(owner_id, created_at);

-- Audit rows are immutable even if application code accidentally attempts a mutation.
CREATE FUNCTION reject_audit_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_events are append-only';
END;
$$;
CREATE TRIGGER audit_events_no_update_or_delete
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();

-- Owner isolation. The API must set the authenticated owner ID transaction-locally.
ALTER TABLE channels ENABLE ROW LEVEL SECURITY;
ALTER TABLE channels FORCE ROW LEVEL SECURITY;
CREATE POLICY channels_owner_policy ON channels
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

ALTER TABLE video_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE video_candidates FORCE ROW LEVEL SECURITY;
CREATE POLICY candidates_owner_policy ON video_candidates
  USING (EXISTS (
    SELECT 1 FROM channels c
    WHERE c.id = channel_id
      AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
  ))
  WITH CHECK (EXISTS (
    SELECT 1 FROM channels c
    WHERE c.id = channel_id
      AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
  ));

ALTER TABLE release_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE release_approvals FORCE ROW LEVEL SECURITY;
CREATE POLICY approvals_owner_policy ON release_approvals
  USING (reviewer_owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
    AND EXISTS (
      SELECT 1 FROM video_candidates vc
      JOIN channels c ON c.id = vc.channel_id
      WHERE vc.id = candidate_id
        AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
    ))
  WITH CHECK (reviewer_owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
    AND EXISTS (
      SELECT 1 FROM video_candidates vc
      JOIN channels c ON c.id = vc.channel_id
      WHERE vc.id = candidate_id
        AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
    ));

ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_owner_policy ON audit_events
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

-- Production DB roles must not own these tables or have BYPASSRLS.
-- Grant only required DML privileges; never grant UPDATE/DELETE on audit_events.
