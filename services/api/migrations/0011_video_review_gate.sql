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
    'video_approved',
    'failed',
    'cancelled'
  ));
