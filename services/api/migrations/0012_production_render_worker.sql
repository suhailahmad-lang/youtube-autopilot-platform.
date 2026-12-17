-- Atomic, RLS-safe claim for the dedicated render worker.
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
    ORDER BY p.created_at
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
GRANT SELECT, UPDATE ON production_jobs TO youtube_worker;
GRANT INSERT ON audit_events TO youtube_worker;
