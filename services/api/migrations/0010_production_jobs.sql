CREATE TABLE production_jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  script_draft_id UUID NOT NULL REFERENCES script_drafts(id) ON DELETE CASCADE,
  status VARCHAR(24) NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued', 'generating', 'rendering', 'render_ready', 'failed', 'cancelled')),
  script_snapshot_json JSONB NOT NULL,
  output_media_object_key TEXT,
  error_message TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_production_jobs_script_draft UNIQUE (script_draft_id)
);

CREATE INDEX ix_production_jobs_owner_status
  ON production_jobs (owner_id, status);
CREATE INDEX ix_production_jobs_status_created
  ON production_jobs (status, created_at);

ALTER TABLE production_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE production_jobs FORCE ROW LEVEL SECURITY;
CREATE POLICY production_jobs_owner_policy ON production_jobs
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON production_jobs TO youtube_api;
GRANT SELECT, UPDATE ON production_jobs TO youtube_worker;
