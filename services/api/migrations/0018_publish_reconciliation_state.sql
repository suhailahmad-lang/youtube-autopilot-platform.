-- A media request can succeed remotely even when its response is lost.
-- Keep such jobs out of automatic retry queues until an operator reconciles them.
ALTER TYPE publish_job_state
    ADD VALUE IF NOT EXISTS 'reconciliation_required';
