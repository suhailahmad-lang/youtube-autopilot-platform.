-- Incrementing token_version invalidates every previously issued access token.
ALTER TABLE users
  ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0
  CHECK (token_version >= 0);
