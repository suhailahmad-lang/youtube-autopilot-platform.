-- Persistent, privacy-preserving login throttling.
-- The HMAC key is derived from APP_SECRET_KEY; raw email addresses are not stored.
CREATE TABLE login_attempt_buckets (
  key_hash CHAR(64) PRIMARY KEY,
  window_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  attempts INTEGER NOT NULL CHECK (attempts >= 0)
);
CREATE INDEX ix_login_attempt_buckets_window
  ON login_attempt_buckets (window_started_at);
REVOKE ALL ON TABLE login_attempt_buckets FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE login_attempt_buckets TO youtube_api;
