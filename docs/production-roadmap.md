# Production delivery plan

## Non-negotiable controls

1. No public upload or scheduling without explicit approval of the exact video candidate, channel, metadata, and release intent.
2. Channel credentials are isolated per channel and encrypted at rest; secrets never enter source control or logs.
3. Workflow activities are idempotent, retryable, observable, and recoverable after worker restarts.
4. Provider costs, API quotas, and worker capacity are metered with configurable limits and alerts.
5. Copyright, platform policy, media provenance, and technical quality checks are recorded before review.
6. All material actions are attributable through an append-only audit trail.

## Delivery sequence

- [x] Establish repository conventions, API package, safe environment template, and initial approval policy.
- [ ] Add database schema, migrations, tenant/channel isolation, and audit events.
- [ ] Add authentication, owner roles, session security, and encrypted credential storage.
- [ ] Add durable orchestration and job/worker lifecycle management.
- [ ] Add object storage, media asset registry, and FFmpeg render workers.
- [ ] Add research, scripting, voice, visual, editing, thumbnail, and metadata provider adapters.
- [ ] Add YouTube OAuth, channel authorization, quota tracking, and analytics ingestion.
- [ ] Add review inbox with approve/reject/change-request lifecycle and immutable candidate versions.
- [ ] Add web control room, channel dashboards, schedules, and operational alerts.
- [ ] Add integration tests, load/security tests, backups, deployment automation, and runbooks.

## Release gate

A feature is production-ready only after automated tests, security review, failure/retry behavior, observability, and deployment documentation exist. A green liveness endpoint alone is not production readiness.
