-- The API/worker database role must be a non-owner, non-superuser role.
-- Provision the role out-of-band before applying this migration, then grant
-- only the table privileges required by the application.
-- Replace youtube_app with the dedicated runtime role name if customized.
GRANT SELECT, INSERT, UPDATE ON users TO youtube_app;
GRANT SELECT, INSERT, UPDATE ON channels TO youtube_app;
GRANT SELECT, INSERT, UPDATE ON video_candidates TO youtube_app;
GRANT SELECT, INSERT ON release_approvals TO youtube_app;
GRANT SELECT, INSERT ON audit_events TO youtube_app;
GRANT SELECT, INSERT, UPDATE ON youtube_oauth_states TO youtube_app;
GRANT SELECT, INSERT, UPDATE ON publish_jobs TO youtube_app;

-- The claim function is SECURITY DEFINER and performs a narrowly scoped
-- atomic claim. Do not grant this function to PUBLIC.
GRANT EXECUTE ON FUNCTION public.claim_next_publish_job(TEXT, INTEGER) TO youtube_app;
