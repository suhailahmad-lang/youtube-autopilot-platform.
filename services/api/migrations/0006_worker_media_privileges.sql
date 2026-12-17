-- Runtime roles are provisioned out-of-band by db/init/01-runtime-role.sh.
-- Neither runtime role owns application tables or has BYPASSRLS.
GRANT USAGE ON SCHEMA public TO youtube_api, youtube_worker;

-- API: account, channel, candidate, OAuth, approval and job creation/read paths.
GRANT SELECT, INSERT ON users TO youtube_api;
GRANT SELECT, INSERT, UPDATE ON channels TO youtube_api;
GRANT SELECT, INSERT, UPDATE ON video_candidates TO youtube_api;
GRANT INSERT ON release_approvals TO youtube_api;
GRANT INSERT ON audit_events TO youtube_api;
GRANT SELECT, INSERT, UPDATE ON youtube_oauth_states TO youtube_api;
GRANT SELECT, INSERT ON publish_jobs TO youtube_api;

-- Worker: read only approved context, then update job/candidate state and audit.
GRANT SELECT ON channels, release_approvals TO youtube_worker;
GRANT UPDATE ON channels TO youtube_worker;
GRANT SELECT, UPDATE ON video_candidates TO youtube_worker;
GRANT SELECT, UPDATE ON publish_jobs TO youtube_worker;
GRANT INSERT ON audit_events TO youtube_worker;

-- The SECURITY DEFINER claim function is owned by the migration/table owner.
-- Only the dedicated worker role may atomically claim due jobs.
GRANT EXECUTE ON FUNCTION public.claim_next_publish_job(TEXT, INTEGER) TO youtube_worker;
