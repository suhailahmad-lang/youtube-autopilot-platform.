-- Claim one recurring schedule at a time.
-- The worker currently processes claims serially; claiming a batch can leave later
-- schedules leased while earlier channels perform external research.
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
    LIMIT 1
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
