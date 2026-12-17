-- Permit the explicit human-requested revision state introduced by the
-- script/video revision workflow. Existing states remain unchanged.
ALTER TABLE production_jobs
  DROP CONSTRAINT IF EXISTS production_jobs_status_check;

ALTER TABLE production_jobs
  ADD CONSTRAINT production_jobs_status_check
  CHECK (status IN (
    'queued',
    'generating',
    'rendering',
    'render_ready',
    'awaiting_video_review',
    'revision_requested',
    'video_approved',
    'failed',
    'cancelled'
  ));
