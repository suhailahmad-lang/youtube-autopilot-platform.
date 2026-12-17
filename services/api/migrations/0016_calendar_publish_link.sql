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


-- Keep the API role from receiving broad UPDATE rights on publish_jobs.
-- These narrow SECURITY DEFINER functions only alter queued jobs for the named owner.
CREATE OR REPLACE FUNCTION public.reschedule_queued_publish_job(
  p_job_id UUID,
  p_owner_id UUID,
  p_scheduled_at TIMESTAMPTZ
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF p_owner_id IS DISTINCT FROM nullif(current_setting('app.owner_id', true), '')::uuid THEN
    RETURN FALSE;
  END IF;
  UPDATE public.publish_jobs
  SET scheduled_at = p_scheduled_at, updated_at = now()
  WHERE id = p_job_id
    AND owner_id = p_owner_id
    AND state IN ('queued', 'retryable_failed');
  RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION public.cancel_queued_publish_job(
  p_job_id UUID,
  p_owner_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  IF p_owner_id IS DISTINCT FROM nullif(current_setting('app.owner_id', true), '')::uuid THEN
    RETURN FALSE;
  END IF;
  UPDATE public.publish_jobs
  SET state = 'cancelled', updated_at = now()
  WHERE id = p_job_id
    AND owner_id = p_owner_id
    AND state IN ('queued', 'retryable_failed');
  RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION public.reschedule_queued_publish_job(UUID, UUID, TIMESTAMPTZ) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.cancel_queued_publish_job(UUID, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.reschedule_queued_publish_job(UUID, UUID, TIMESTAMPTZ) TO youtube_api;
GRANT EXECUTE ON FUNCTION public.cancel_queued_publish_job(UUID, UUID) TO youtube_api;
