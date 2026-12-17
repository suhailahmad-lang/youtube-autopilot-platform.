CREATE TABLE channel_analytics_snapshots (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  report_date DATE NOT NULL,
  metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_channel_analytics_day UNIQUE (channel_id, report_date)
);

CREATE INDEX ix_channel_analytics_owner_date
  ON channel_analytics_snapshots (owner_id, report_date DESC);
CREATE INDEX ix_channel_analytics_channel_date
  ON channel_analytics_snapshots (channel_id, report_date DESC);

ALTER TABLE channel_analytics_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel_analytics_snapshots FORCE ROW LEVEL SECURITY;
CREATE POLICY channel_analytics_owner_policy ON channel_analytics_snapshots
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE ON channel_analytics_snapshots TO youtube_api;
