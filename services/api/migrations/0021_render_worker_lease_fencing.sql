-- Fence stale render workers so an expired worker cannot publish output
-- after another worker has reclaimed the same production job.
ALTER TABLE production_jobs
  ADD COLUMN render_lease_token UUID;

DROP FUNCTION IF EXISTS public.claim_next_production_job();

CREATE OR REPLACE FUNCTION public.claim_next_production_job()
RETURNS TABLE (
  id UUID,
  owner_id UUID,
  channel_id UUID,
  script_snapshot_json JSONB,
  render_attempt_count INTEGER,
  render_lease_token UUID
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  RETURN QUERY
  WITH picked AS (
    SELECT p.id
    FROM production_jobs AS p
    WHERE (
      p.status = 'queued'
      AND (p.retry_after IS NULL OR p.retry_after <= now())
    ) OR (
      p.status = 'rendering'
      AND p.updated_at < now() - interval '3 hours'
    )
    ORDER BY COALESCE(p.retry_after, p.updated_at), p.created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
  )
  UPDATE production_jobs AS p
  SET status = 'rendering',
      render_attempt_count = p.render_attempt_count + 1,
      render_lease_token = gen_random_uuid(),
      retry_after = NULL,
      error_message = NULL,
      updated_at = now()
  FROM picked
  WHERE p.id = picked.id
  RETURNING p.id, p.owner_id, p.channel_id, p.script_snapshot_json,
            p.render_attempt_count, p.render_lease_token;
END;
$$;

REVOKE ALL ON FUNCTION public.claim_next_production_job() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_next_production_job() TO youtube_worker;
