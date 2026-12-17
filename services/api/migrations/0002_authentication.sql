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

-- The users table is accessed only by the authentication service. Do not expose
-- direct database access to end users or add a user-listing API. Tenant-owned
-- application data remains protected by the owner-scoped RLS policies in 0001.
