-- Account identity for the API. Passwords are Argon2id hashes, never plaintext.
CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email VARCHAR(320) NOT NULL,
  password_hash TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email));

-- User identity is the tenant owner identity. Users can only read their own row.
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
CREATE POLICY users_self_policy ON users
  USING (id = nullif(current_setting('app.owner_id', true), '')::uuid)
  WITH CHECK (id = nullif(current_setting('app.owner_id', true), '')::uuid);

-- Registration/login use a narrowly privileged authentication DB role or a
-- dedicated SECURITY DEFINER function in production. Do not grant the runtime
-- tenant role unrestricted access to user rows.
