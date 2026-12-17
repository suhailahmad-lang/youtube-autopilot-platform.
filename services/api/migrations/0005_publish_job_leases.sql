ALTER TABLE publish_jobs NO FORCE ROW LEVEL SECURITY;

ALTER TABLE publish_jobs
  ADD COLUMN locked_by VARCHAR(128),
  ADD COLUMN lease_expires_at TIMESTAMPTZ;

CREATE INDEX ix_publish_jobs_lease_expiry
  ON publish_jobs(state, lease_expires_at);

-- Atomic queue claim with SKIP LOCKED. The function owner must be the
-- publish_jobs table owner; the application role must not own this table.
-- The table has RLS enabled but not FORCE so this narrowly-scoped
-- SECURITY DEFINER function can claim work across tenants.
CREATE OR REPLACE FUNCTION public.claim_next_publish_job(
  p_worker_id TEXT,
  p_lease_seconds INTEGER DEFAULT 300
)
RETURNS SETOF public.publish_jobs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
BEGIN
  IF p_worker_id IS NULL OR length(trim(p_worker_id)) = 0 OR length(p_worker_id) > 128 THEN
    RAISE EXCEPTION 'worker ID is required and must be at most 128 characters';
  END IF;
  IF p_lease_seconds < 30 OR p_lease_seconds > 1800 THEN
    RAISE EXCEPTION 'lease duration must be between 30 and 1800 seconds';
  END IF;

  RETURN QUERY
  WITH next_job AS (
    SELECT id
    FROM public.publish_jobs
    WHERE (
      (state IN ('queued', 'retryable_failed') AND scheduled_at <= now())
      OR (state = 'processing' AND (lease_expires_at IS NULL OR lease_expires_at <= now()))
    )
    ORDER BY scheduled_at, created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
  )
  UPDATE public.publish_jobs AS job
  SET state = 'processing',
      attempt_count = job.attempt_count + 1,
      locked_by = p_worker_id,
      lease_expires_at = now() + make_interval(secs => p_lease_seconds),
      updated_at = now()
  FROM next_job
  WHERE job.id = next_job.id
  RETURNING job.*;
END;
$$;

REVOKE ALL ON FUNCTION public.claim_next_publish_job(TEXT, INTEGER) FROM PUBLIC;
-- After creating a dedicated worker DB role, grant only this function:
-- GRANT EXECUTE ON FUNCTION public.claim_next_publish_job(TEXT, INTEGER) TO youtube_worker;
