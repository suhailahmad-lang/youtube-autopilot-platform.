# Persistence model

The initial relational model separates an account owner from independently authorized YouTube channels.

- `channels`: owner-scoped YouTube channel identity and encrypted OAuth refresh-token ciphertext. The encryption key must remain in a managed KMS/secret service.
- `video_candidates`: versioned immutable release candidates, channel-scoped metadata, media object key, and content hash.
- `release_approvals`: reviewer identity and approval bound to a specific candidate version and content hash.
- `audit_events`: actor-attributed operational history.

## Required application invariants

- Resolve owner identity from the authenticated session, never from a caller-supplied owner ID.
- Every channel query must include an owner authorization check.
- Candidate versions are immutable after review submission. Any change creates a new version and invalidates prior approval.
- A release must match the approved candidate ID, channel, version, and content hash.
- A database row containing OAuth ciphertext is not sufficient: only the KMS-backed credential service may decrypt it.
- Audit events are append-only at the application and database-permission layers.

This model is an initial schema contract. Database migrations, row-level security policies, authentication, and KMS integration are separate release gates and must be completed before production data is stored.
