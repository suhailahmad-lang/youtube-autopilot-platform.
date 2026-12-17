-- One-time, short-lived OAuth state. The state value itself is never stored.
CREATE TABLE youtube_oauth_states (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id UUID NOT NULL,
  state_hash VARCHAR(64) NOT NULL UNIQUE,
  expires_at TIMESTAMPTZ NOT NULL,
  consumed_at TIMESTAMPTZ
);
CREATE INDEX ix_youtube_oauth_states_expiry ON youtube_oauth_states(expires_at);
CREATE INDEX ix_youtube_oauth_states_owner ON youtube_oauth_states(owner_id);
