-- Existing accounts predate mandatory verification and remain usable.
ALTER TABLE users ADD COLUMN is_email_verified BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE users ALTER COLUMN is_email_verified SET DEFAULT FALSE;
CREATE TABLE email_verification_tokens (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash VARCHAR(64) NOT NULL UNIQUE,
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_email_verification_tokens_user ON email_verification_tokens(user_id);
CREATE INDEX ix_email_verification_tokens_expiry ON email_verification_tokens(expires_at);
REVOKE ALL ON TABLE email_verification_tokens FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE email_verification_tokens TO youtube_api;
