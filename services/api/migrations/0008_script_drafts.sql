CREATE TABLE script_drafts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  status VARCHAR(24) NOT NULL DEFAULT 'pending_review'
    CHECK (status IN ('pending_review', 'approved', 'changes_requested', 'rejected')),
  brief_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  script_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  review_note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_script_drafts_channel_created
  ON script_drafts (channel_id, created_at DESC);
CREATE INDEX ix_script_drafts_owner_status
  ON script_drafts (owner_id, status);

ALTER TABLE script_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE script_drafts FORCE ROW LEVEL SECURITY;
CREATE POLICY script_drafts_owner_policy ON script_drafts
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON script_drafts TO youtube_api;
GRANT SELECT ON script_drafts TO youtube_worker;
