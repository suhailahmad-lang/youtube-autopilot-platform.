ALTER TABLE calendar_events
  ADD COLUMN publish_job_id UUID UNIQUE REFERENCES publish_jobs(id) ON DELETE SET NULL;

ALTER TABLE calendar_events
  DROP CONSTRAINT calendar_events_status_check,
  ADD CONSTRAINT calendar_events_status_check
    CHECK (status IN ('planned', 'scheduled', 'cancelled'));

DROP INDEX uq_calendar_channel_scheduled_at_active;
CREATE UNIQUE INDEX uq_calendar_channel_scheduled_at_active
  ON calendar_events (channel_id, scheduled_at)
  WHERE status IN ('planned', 'scheduled');

CREATE INDEX ix_calendar_events_publish_job
  ON calendar_events (publish_job_id)
  WHERE publish_job_id IS NOT NULL;
