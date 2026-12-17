-- Keep the queue scan bounded as production job history grows.
CREATE INDEX IF NOT EXISTS ix_production_jobs_render_claim
  ON production_jobs (updated_at, created_at)
  WHERE status IN ('queued', 'rendering');

-- Recover render jobs abandoned by a worker crash or host restart.
-- Active renders are expected to finish within this three-hour safety window.
-- The worker claim remains atomic and uses SKIP LOCKED for concurrent workers.
CREATE OR REPLACE FUNCTION public.claim_next_production_job()
RETURNS TABLE (
  id UUID,
  owner_id UUID,
  channel_id UUID,
  script_snapshot_json JSONB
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
    WHERE p.status = 'queued'
       OR (
         p.status = 'rendering'
         AND p.updated_at < now() - interval '3 hours'
       )
    ORDER BY p.updated_at, p.created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
  )
  UPDATE production_jobs AS p
  SET status = 'rendering',
      error_message = NULL,
      updated_at = now()
  FROM picked
  WHERE p.id = picked.id
  RETURNING p.id, p.owner_id, p.channel_id, p.script_snapshot_json;
END;
$$;

REVOKE ALL ON FUNCTION public.claim_next_production_job() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_next_production_job() TO youtube_worker;
