CREATE TABLE calendar_events (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  scheduled_at TIMESTAMPTZ NOT NULL,
  timezone VARCHAR(64) NOT NULL,
  working_title VARCHAR(200) NOT NULL,
  pillar VARCHAR(120) NOT NULL DEFAULT 'General',
  format VARCHAR(24) NOT NULL CHECK (format IN ('short', 'long_form')),
  status VARCHAR(24) NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'cancelled')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_calendar_channel_scheduled_at_active
  ON calendar_events (channel_id, scheduled_at) WHERE status = 'planned';
CREATE INDEX ix_calendar_events_owner_schedule
  ON calendar_events (owner_id, scheduled_at);
CREATE INDEX ix_calendar_events_channel_schedule
  ON calendar_events (channel_id, scheduled_at);

ALTER TABLE calendar_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE calendar_events FORCE ROW LEVEL SECURITY;
CREATE POLICY calendar_events_owner_policy ON calendar_events
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE, DELETE ON calendar_events TO youtube_api;
