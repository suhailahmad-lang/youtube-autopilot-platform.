CREATE TABLE content_plans (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_content_plans_channel_created
  ON content_plans (channel_id, created_at DESC);
CREATE INDEX ix_content_plans_owner_created
  ON content_plans (owner_id, created_at DESC);

ALTER TABLE content_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE content_plans FORCE ROW LEVEL SECURITY;
CREATE POLICY content_plans_owner_policy ON content_plans
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

GRANT SELECT, INSERT ON content_plans TO youtube_api;
