-- Owner-controlled recurring editorial plan generation.
CREATE TABLE channel_automation_schedules (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id UUID NOT NULL UNIQUE REFERENCES channels(id) ON DELETE CASCADE,
  enabled BOOLEAN NOT NULL DEFAULT FALSE,
  interval_days INTEGER NOT NULL DEFAULT 7 CHECK (interval_days BETWEEN 1 AND 30),
  next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_run_at TIMESTAMPTZ,
  lease_expires_at TIMESTAMPTZ,
  last_error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_channel_automation_due
  ON channel_automation_schedules (next_run_at)
  WHERE enabled = TRUE;

ALTER TABLE channel_automation_schedules ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel_automation_schedules FORCE ROW LEVEL SECURITY;
CREATE POLICY channel_automation_owner_policy ON channel_automation_schedules
  USING (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (owner_id = nullif(current_setting('app.owner_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE ON channel_automation_schedules TO youtube_api;
GRANT SELECT, UPDATE ON channel_automation_schedules TO youtube_worker;
GRANT SELECT ON channel_profiles TO youtube_worker;
GRANT SELECT ON channel_analytics_snapshots TO youtube_worker;
GRANT SELECT ON channels TO youtube_worker;
GRANT INSERT ON content_plans TO youtube_worker;

CREATE OR REPLACE FUNCTION public.claim_due_content_plan_automation()
RETURNS TABLE (schedule_id UUID, owner_id UUID, channel_id UUID)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  RETURN QUERY
  WITH picked AS (
    SELECT s.id
    FROM channel_automation_schedules s
    WHERE s.enabled = TRUE
      AND s.next_run_at <= now()
      AND (s.lease_expires_at IS NULL OR s.lease_expires_at < now())
    ORDER BY s.next_run_at, s.created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 10
  )
  UPDATE channel_automation_schedules s
  SET lease_expires_at = now() + interval '10 minutes',
      updated_at = now()
  FROM picked
  WHERE s.id = picked.id
  RETURNING s.id, s.owner_id, s.channel_id;
END;
$$;
REVOKE ALL ON FUNCTION public.claim_due_content_plan_automation() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_due_content_plan_automation() TO youtube_worker;
