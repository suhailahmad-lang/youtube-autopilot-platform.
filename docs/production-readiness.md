# Production readiness checklist

This checklist separates repository implementation from live infrastructure and provider verification. A passing CI run does not establish production deployment.

## Implemented in the repository

- [x] FastAPI authentication, owner-scoped channels, and channel strategy profiles.
- [x] Content planning, AI-assisted script drafts, persistent script review, and audit events.
- [x] Explicit script and final-video approval gates; final-video approval hashes the rendered MP4, creates an exact-snapshot approved candidate and release-approval record, then atomically queues a private-by-default YouTube publish job. The publishing worker rechecks both the approved snapshot and media-byte digest before upload.
- [x] Authenticated media ingestion with size limits, media validation, SHA-256 integrity checks, and private storage through either a shared filesystem or S3-compatible object storage; signed previews, generated thumbnails, rendered outputs, and publishing-worker reads use the selected backend.
- [x] Signed, owner-bound video and thumbnail preview links with short expiry.
- [x] SEO metadata and thumbnail creative briefs, provider-backed landscape thumbnail generation, and dashboard preview.
- [x] PostgreSQL publishing queue, atomic claims, worker leases, bounded retry handling, and separate API/worker database roles.
- [x] Provider-backed narration and scene-art generation adapters, FFmpeg H.264 rendering, MP4 validation, and scene-level estimated subtitle tracks.
- [x] Render-job recovery for work left in the rendering state for more than three hours, plus three-attempt bounded retry with exponential backoff for transient rendering failures.
- [x] Responsive web dashboard, PWA manifest, Capacitor Android wrapper, and Docker Compose deployment skeleton.
- [x] Owner-scoped YouTube Analytics sync and daily snapshots for views, watch time, average view duration, subscribers, likes, comments, and shares.
- [x] Owner-scoped weekly analytics comparisons and directional content-performance recommendations.
- [x] Owner-scoped portfolio orchestration endpoint that atomically generates and persists editorial briefs for every configured channel, while reporting channels that still need strategy setup.
- [x] Portfolio dashboard action generates one script draft per configured channel from its latest editorial brief, continues across per-channel provider failures, and leaves every draft pending explicit review.
- [x] Timezone-aware editorial calendar previews and persistent owner-scoped calendar events with CRUD, soft cancellation, conflict protection, audit events, and a unified owner-scoped portfolio calendar API/dashboard view with atomic multi-channel batch creation. Explicit candidate approval can link an event to a timed publish job; queued jobs stay synchronized when rescheduled or cancelled. Calendar records never bypass approval.
- [x] On-demand, owner-scoped YouTube topic research with source-linked recent video evidence, view-velocity ranking, and engagement signals.
- [x] CI checks for API lint/tests, web production build, Compose configuration, and database bootstrap shell syntax.
- [x] Private personal-use Compose overlay: single-owner local deployment, localhost-only dashboard/API ports, filesystem media, and local Mailpit inbox; Windows startup helper generates local secrets, applies migrations, and waits for API/dashboard health checks.
- [x] Login throttling uses HMACed email and client-IP buckets; registration is capped at 5 attempts per client IP per hour. Forwarded IP headers are accepted only from explicitly trusted proxy IPs/CIDRs (`TRUSTED_PROXY_IPS`).
- [x] Password reset uses random single-use tokens stored as SHA-256 digests, a 30-minute configurable expiry, atomic consumption, prior-token invalidation, generic request responses, and per-IP throttling.
- [x] Password reset increments a per-user access-token version, invalidating all previously issued sessions on their next authenticated request.
- [x] Registration requires one-time email verification before login; token digests are stored, links expire, previous links are invalidated on resend, and responses do not disclose whether an account exists.
- [x] Password-reset email delivery uses configurable SMTP with TLS enforcement in production; production environment validation requires the web URL and SMTP host/from-address.

## Required before a real deployment

- [ ] Provision server infrastructure, DNS records for APP_DOMAIN/API_DOMAIN, persistent PostgreSQL storage, monitoring, and alerting; Caddy automatic HTTPS reverse-proxy configuration is included in Compose. Configure and verify either persistent filesystem media or a private S3-compatible bucket.
- [ ] Set unique production secrets and provider credentials outside Git.
- [ ] Register the exact Google OAuth redirect URI and configure YouTube Data API access.
- [x] CI applies the complete ordered migration chain to a disposable PostgreSQL 16 database and verifies the migration ledger.
- [ ] Run the personal-use startup helper on the owner's computer, complete account verification through local Mailpit, and verify all containers remain healthy; repository CI validates configuration and script syntax but is not a substitute for this machine-level run.
- [ ] Apply database migrations 0001–0027 to the real production PostgreSQL database as its administrator.
- [ ] Verify database roles, RLS policies, grants, and claim/recovery functions against PostgreSQL; CI API tests do not replace this verification.
- [ ] Verify the API, publishing worker, render worker, and automation worker start and remain healthy against the deployed database and persistent media volume.
- [ ] Configure the reverse proxy to stream large request bodies and permit the configured upload size.
- [ ] Complete a real Google OAuth connection and a private test upload; verify retry, reauthorization, and ambiguous-upload reconciliation.
- [ ] Configure TTS, image-generation, and AI-provider credentials; run a complete test from planning and script review through render, thumbnail preview, final-video approval, and private YouTube upload.
- [ ] Set the GitHub Actions variable NEXT_PUBLIC_API_URL to the public HTTPS API origin to enable the Android debug APK workflow.
- [ ] Provision a protected Android signing key and release-signing workflow before creating a signed release APK.

## Product capabilities still to build or verify

- [ ] Scheduled topic research, multi-query competitor analysis, deeper source verification, and policy-aware factual checks. On-demand YouTube public-video research is implemented; it requires a configured YouTube Data API key.
- [ ] Deeper per-video and per-topic attribution for content-performance feedback. Weekly channel-level comparisons and directional recommendations are implemented.
- [ ] Automated recurring cross-channel scheduler orchestration and production worker deployment. Explicit approval-to-calendar-to-timed-publish-job integration is implemented; the live worker and real YouTube timing behavior still require deployment verification.
- [x] S3-compatible object-storage adapter for private uploads, thumbnail/render writes, signed preview streaming, and publishing-worker materialization; deployment can use IAM roles or explicit credentials.
- [ ] Provision and verify the production bucket, least-privilege IAM policy, versioning/lifecycle/retention, off-site replication, and bucket backup/restore drills. The local backup script does not snapshot remote S3 buckets.
- [ ] Refresh-token rotation/revocation is implemented in code; verify it against a real Google account before launch. Managed secret/key custody and rotation through KMS or envelope encryption remain to be implemented. Email verification, password-reset tokens, and session revocation are implemented in migrations 0025–0027; configure a real SMTP relay and verify end-to-end delivery and redemption before launch.
- [x] Detect ambiguous YouTube upload outcomes (lost response, timeout, or server error) and pause automatic retries in `reconciliation_required` to prevent duplicate uploads.
- [x] Owner-scoped manual reconciliation endpoint and dashboard controls: verify an existing YouTube video ID to mark the job published, or explicitly confirm absence before re-queueing; both decisions are audited and duplicate reconciliation is rejected.
- [x] Persist Google resumable-upload session URLs encrypted with AES-256-GCM, bound to the publish-job ID, before sending media bytes; persist only server-acknowledged offsets and query Google's authoritative session range after worker restart.
- [ ] Verify session-expiry handling and restart recovery with a real Google test upload; expired or missing remote sessions remain paused for manual reconciliation rather than creating a duplicate video.
- [ ] Real-device Android testing and signed release packaging.

A green CI run verifies code-level checks only. It does not mean a production service, live Google integration, public website, or APK has been deployed.


## Deployment operations

- [x] Compose now passes `YOUTUBE_DATA_API_KEY` into the API container so source-linked topic research can be enabled in production.
- [x] Web container has an HTTP health check; static web server sends baseline anti-sniffing, clickjacking, referrer, and permissions-policy headers.
- [x] Add an operator-triggered PostgreSQL custom-format and private-media backup script with restrictive local permissions and SHA-256 manifests.
- [x] Add Caddy automatic HTTPS reverse proxy for APP_DOMAIN/API_DOMAIN, including persistent certificate and configuration volumes.
- [ ] Point both domain DNS records to the production host, expose ports 80/443, and verify certificate issuance; firewall, off-host encrypted backup retention, restore drills, and monitoring must be provisioned and verified on the target host.
- [x] Add a production environment validator that rejects example secrets, weak/reused database passwords, invalid encryption keys, and non-HTTPS provider/API origins before deployment; automated tests cover valid configuration and key/password/endpoint rejection.
- [x] Add an idempotent production deployment script that validates secrets and Compose, starts PostgreSQL, applies migrations, builds services, and checks API/web readiness plus worker process state.
- [x] Add a post-deployment smoke-test script that revalidates production configuration, checks all seven runtime services, verifies PostgreSQL, and probes API liveness/readiness plus the web listener.
- [x] Implement opt-in, owner-scoped recurring content-plan schedules with durable PostgreSQL leases, live YouTube topic evidence enrichment, saved analytics-informed recommendations, retry handling, audit events, and a dedicated automation worker. This creates review-only editorial plans and cannot approve or publish videos.
- [ ] Apply migrations and run the deployment script on the real production host.
- [ ] Verify live health endpoints and a private upload on a dedicated test channel before onboarding real channels.

Run `sh scripts/smoke-test-production.sh .env.production` after deployment to repeat the runtime checks. See the README production deployment runbook for the operator sequence. These repository changes do not provision a host or claim a live deployment.
