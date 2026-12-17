# Operations and deployment requirements

## Database

The initial schema is in `services/api/migrations/0001_initial_schema.sql`. Apply it through a controlled migration job, not automatically at API startup.

The application database role must:
- Not own the tables and not have `BYPASSRLS`.
- Have only the required table privileges.
- Set `app.owner_id` transaction-locally from the authenticated server-side identity before owner-scoped queries.
- Have no UPDATE or DELETE privileges on `audit_events`.

The migration enables and forces PostgreSQL row-level security for owner-scoped tables. Validate policies with at least two separate owner identities before production.

## Secrets and OAuth

- Generate `APP_SECRET_KEY` from a cryptographically secure secret manager; do not use the example value.
- Use a KMS-backed envelope-encryption service for channel OAuth refresh tokens. Store ciphertext and key version only.
- OAuth tokens must be scoped to the minimum required YouTube permissions.
- Do not log tokens, authorization headers, raw OAuth callback parameters, or sensitive provider responses.

## Runtime

Before a production launch, configure TLS termination, private networking, managed PostgreSQL, object storage, durable workflow workers, backups, restore drills, monitoring, alerting, and deployment rollback.

## Publishing safety

Publishing adapters must call the release authorization service immediately before upload/scheduling and re-check that the candidate content hash still matches the approved snapshot. A changed title, description, media file, channel, or schedule intent requires a new approval record.
