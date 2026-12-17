# YouTube Autopilot Platform

A multi-channel YouTube operations platform designed around durable workflows, isolated channel workspaces, human approval, and measurable production quality.

## Initial operating target

The first release target is a private, personal-use installation for one owner managing their own channels. Public SaaS onboarding, customer billing, and public availability are deferred until separately funded. See [personal-use deployment scope](docs/personal-use-deployment.md) for the boundary and cost-conscious hosting direction.

## Product boundary

- Supports multiple independently configured channels and both Shorts and long-form production workflows.
- Target workflow includes research, planning, asset production, quality checks, publishing, and analytics. Strategy-based planning, AI script drafts, on-demand source-linked YouTube topic research, analytics ingestion, and persisted owner-scoped editorial calendar events, a unified all-channel calendar view, and atomic bulk event creation, portfolio-wide editorial brief generation, concurrent dashboard-driven script draft creation for configured channels, and bounded render-worker retries with exponential backoff are implemented; owner-controlled recurring content-plan generation with scheduled live YouTube topic evidence is implemented as a durable worker; automated analytics-informed planning now enriches scheduled briefs from saved YouTube snapshots; full production-grade visual editing remains in progress.
- **Public publishing is approval-gated.** A video cannot be uploaded or scheduled for public release until an authorized owner approves that exact release candidate.
- Provider credentials and secrets are supplied at deployment time. Never commit them to this repository.
- External AI, media, storage, and YouTube integrations are adapters; provider quotas, costs, and availability remain real operational constraints.

## Architecture

- API: Python, FastAPI, Pydantic settings.
- Persistence: PostgreSQL; migrations are managed separately from application startup.
- Background execution: PostgreSQL publishing outbox plus a separate rendering worker with atomic claims, token-fenced render leases, a heartbeat during long provider/FFmpeg operations, three-attempt bounded retry policy, and delayed exponential backoff. A reclaimed job replaces its lease token, so a stale worker cannot commit an obsolete render.
- Media: authenticated streaming ingestion, private shared volume, signed review playback, provider-backed narration and scene-image adapters, and an FFmpeg H.264 render worker that validates duration, codec, dimensions and required audio before review. Media assets can use either the private shared filesystem volume or an S3-compatible object store; API uploads, signed preview streaming, rendered outputs, and publishing-worker downloads use the configured backend.
- Web application: responsive Next.js/TypeScript dashboard, statically exported for container hosting and Android packaging.
- Integrations: Google OAuth, YouTube Data API topic research and resumable upload adapters, plus YouTube Analytics API ingestion and weekly channel-level performance insights. Topic research requires `YOUTUBE_DATA_API_KEY` in the API environment.

## Repository status

This is the initial engineering foundation, not a deployed or fully operational service. No cloud resources have been provisioned, no credentials have been configured, and no videos are published by this repository yet. Build and deployment status will be documented as real capabilities are added. See [the production readiness checklist](docs/production-readiness.md) for implemented code, external setup requirements, and remaining product work.


## Web application

The responsive Next.js web workspace lives in `apps/web`. It includes sign-in/registration, channel portfolio, review inbox, approval-gated publishing queue, responsive mobile layout, and an installable-web-app manifest.

Run it locally:

```bash
cd apps/web
cp .env.example .env.local
npm install
npm run dev
```

Set `NEXT_PUBLIC_API_URL` to the deployed API origin. The web client currently uses the API's bearer-token authentication endpoints. Do not use a development API URL for a public deployment.

The web build is checked by `.github/workflows/web.yml`. The manifest enables browser installation where supported. Android packaging is configured with Capacitor in `apps/web/capacitor.config.ts`. The `.github/workflows/android.yml` workflow builds a debug APK artifact when the repository Actions variable `NEXT_PUBLIC_API_URL` is set to the HTTPS production API origin. Configure it under **Settings → Secrets and variables → Actions → Variables**. The workflow is intentionally skipped until this URL exists, so it cannot produce an APK that points at localhost. A Play Store/release APK still requires a protected Android signing key and release-signing workflow; no signed production APK or deployment is claimed until those steps have completed.

## Portfolio script orchestration

- `POST /portfolio/script-drafts?count=1` generates a review-only script draft for each channel with a configured strategy.
- Each channel is processed independently: a provider failure is reported for that channel while successful drafts are saved for review.
- Editorial plans, script drafts, and audit events are persisted. Generated scripts remain `pending_review`; this endpoint never approves scripts, queues rendering, or publishes videos.
- The endpoint requires `AI_PROVIDER_BASE_URL`, `AI_PROVIDER_API_KEY`, and `AI_PROVIDER_MODEL` in the API environment. AI provider availability, latency, and quota limits still apply.

## Local API development

1. Use Python 3.12 or newer.
2. Copy `.env.example` to `.env` and set a strong local `APP_SECRET_KEY`.
3. Install dependencies with `pip install -e '.[dev]'`.
4. Run `uvicorn app.main:app --reload --app-dir services/api`.
5. Run tests with `pytest`.

Do not expose the development server to the public internet. Production Compose includes Caddy automatic HTTPS for `APP_DOMAIN` and `API_DOMAIN`. Point both DNS records at the server and expose ports 80/443 before launch. Production also requires managed secrets, a persistent database, object storage, backups, monitoring, and an explicit release process.

## Authentication foundation

The API now includes:
- `POST /auth/register` to create an account (minimum 12-character password).
- `POST /auth/login` to obtain a short-lived signed bearer token.
- `GET /auth/me` to retrieve the authenticated account.
- `POST /auth/password-reset/request` and `POST /auth/password-reset/confirm` for generic-response, one-time, expiring password resets.
- Registration creates an unverified account and sends a one-time email-verification link; `POST /auth/email-verification/confirm` verifies it, `POST /auth/email-verification/resend` safely reissues it, and login is blocked until verification. Existing accounts are grandfathered as verified.
- Argon2id password hashing; plaintext passwords are never persisted.
- Atomic PostgreSQL-backed login throttling: 10 attempts per normalized email and 30 attempts per client IP in a 15-minute window; registration is limited to 5 attempts per client IP per hour. Throttle identifiers are HMACed and stale buckets are pruned. Forwarded client addresses are honored only when the immediate peer matches an explicitly configured `TRUSTED_PROXY_IPS` IP/CIDR; otherwise the socket peer is used.
- Owner identity is derived from the signed token before setting PostgreSQL's transaction-local RLS context.

Apply `services/api/migrations/0002_authentication.sql` after the initial schema migration. Set a unique random `APP_SECRET_KEY` of at least 32 bytes and keep it in the deployment secret manager, never in Git.

Password reset uses 256-bit random bearer tokens, stores only SHA-256 digests, expires tokens after a configurable 30 minutes, invalidates older active links, and atomically consumes each token once. Each access token also carries a per-user session version; successful password reset increments that version and immediately revokes all previously issued sessions on their next API request. Requests are rate-limited by client IP and return the same response for known and unknown addresses. Email is delivered through configured SMTP with STARTTLS or implicit TLS; failures never expose tokens in API responses or logs. Configure `WEB_APP_URL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL`, `EMAIL_VERIFICATION_TTL_MINUTES`, and optionally paired `SMTP_USERNAME`/`SMTP_PASSWORD`. Migrations `0025_password_reset_tokens.sql`, `0026_user_session_token_version.sql`, and `0027_email_verification.sql` create the reset store, session-revocation counter, and verification-token store; apply the complete ordered migration chain through 0027 with the migration runner. Email verification and refresh-token rotation/revocation are implemented in code; live SMTP delivery and real Google token rotation/revocation still require provider-backed verification. Managed secret/key custody and rotation remain deployment work. Separate non-superuser `youtube_api` and `youtube_worker` roles are provisioned by the deployment bootstrap and receive different table privileges. The API must be deployed behind TLS and an abuse-protection layer.

## YouTube OAuth connection

The API includes an owner-authenticated connection flow:
- `POST /integrations/youtube/connect` creates a 10-minute, single-use OAuth state and returns the Google authorization URL.
- `GET /integrations/youtube/callback` validates and consumes that state, exchanges the authorization code, verifies the accessible YouTube channel profile, and stores the channel connection.
- Requested Google scopes are YouTube read-only and upload. Upload execution remains a separate approval-gated workflow; the OAuth callback does not upload or publish content.
- Refresh tokens are encrypted with AES-256-GCM before persistence. The nonce is stored with the ciphertext, and the channel ID plus key version are authenticated as associated data.
- The publishing worker persists a replacement refresh token if Google returns one during refresh, using an atomic compare-and-swap update and AES-256-GCM encryption. `POST /integrations/youtube/channels/{channel_id}/disconnect` revokes the Google refresh token before clearing the local credential and records an audit event.

Apply `services/api/migrations/0003_youtube_oauth.sql` after migrations 0001 and 0002, then apply `services/api/migrations/0004_publish_jobs.sql` for the publishing outbox, `services/api/migrations/0005_publish_job_leases.sql` for worker leases, `services/api/migrations/0006_worker_media_privileges.sql` for separate runtime roles, and `services/api/migrations/0007_channel_profiles.sql` for channel strategy profiles. Configure `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, and `GOOGLE_OAUTH_REDIRECT_URI` in the deployment secret manager. The redirect URI must exactly match the URI registered in Google Cloud. Configure `YOUTUBE_TOKEN_ENCRYPTION_KEY` as URL-safe base64 encoding of a unique random 32-byte key and set `YOUTUBE_TOKEN_KEY_VERSION`. Never use the example or a shared development key in production.

The current encryption-key configuration is a deployment secret, not a managed KMS integration. Before production launch, move key custody and rotation to a managed KMS or secrets-backed envelope-encryption service, verify OAuth disconnect and token revocation against a real Google account, and test production PostgreSQL RLS policies using the actual least-privilege application role.

## Video candidate review and release approval

The API also provides an owner-scoped review lifecycle:
- Create a candidate under an owned channel with `POST /channels/{channel_id}/candidates`.
- List and inspect candidates with `GET /channels/{channel_id}/candidates` and `GET /candidates/{candidate_id}`.
- Submit a draft for review with `POST /candidates/{candidate_id}/submit`.
- Record an explicit owner decision with `POST /candidates/{candidate_id}/review` using `approved`, `rejected`, or `changes_requested`.
- Create a new immutable version after a change request or rejection with `POST /candidates/{candidate_id}/revisions`.

The API calculates a SHA-256 digest from the exact candidate metadata, title, description, format, and media object key. Approval records bind the owner decision to that exact candidate ID, version, and digest. Revisions receive a new ID and version, so an approval for an older snapshot cannot authorize a changed video. Candidate creation, submission, review, and revision are recorded in the append-only audit log.

The review screen includes private video playback through a short-lived signed URL. After explicit approval, the durable outbox creates a publish job for the worker. The worker and upload adapter are implemented in the repository, but they are not running in a deployed environment and have not been verified against a live Google account.

## Publishing outbox

An approved candidate now creates a durable, idempotent publish-job record in the same database transaction as the approval and audit event. The job stores the exact candidate ID, version, content digest, channel, owner, and a deterministic idempotency key. Job status can be read through `GET /publish-jobs` and `GET /publish-jobs/{job_id}`. PostgreSQL row-level security scopes job records to the owner.

The repository now includes `python -m app.worker` and a resumable YouTube Data API upload adapter. The worker claims durable jobs, re-checks the exact approval snapshot before upload, decrypts channel credentials, refreshes the Google access token, renews its lease during long uploads, and records success or retry/reauthorization failure. It only marks a candidate published after YouTube confirms completion. The worker is code-complete enough for CI validation but is **not running in a deployed environment**, and no live Google upload has been verified. Upload retries currently use bounded exponential backoff; an ambiguous network failure after YouTube accepts an upload may require reconciliation to prevent duplicate uploads.

Migration 0005 adds an atomic `public.claim_next_publish_job(worker_id, lease_seconds)` PostgreSQL function using `FOR UPDATE SKIP LOCKED`, bounded leases, and stale-lease recovery. Provision separate non-owner, non-superuser roles `youtube_api` and `youtube_worker` before applying migration 0006. The API role can create/read jobs but cannot update their processing state; only the worker role can claim and update jobs. The worker role receives only the context-read, state-update, audit-insert, and claim-function privileges it needs. Neither role owns application tables; only the migration/database owner should own the claim function. The worker sets the claimed job's owner context before loading tenant data and re-validates the exact approval before upload.


## Evidence-backed topic research

The owner-authenticated `POST /channels/{channel_id}/topic-research` endpoint searches recent public YouTube videos for the channel niche, joins public view/like/comment counts, and ranks results by views per day. The dashboard exposes the research action in the channel strategy area and links each evidence item to its original video. These are discovery signals, not guaranteed trends or forecasts; the system does not fabricate results when the API key is missing. Configure `YOUTUBE_DATA_API_KEY` in the API environment, enable the YouTube Data API v3 in Google Cloud, and monitor its quota. The endpoint currently uses a 30-day lookback and India region.

## Channel strategy profiles

Each channel can store its niche, target audience, primary language, content pillars, brand voice, preferred formats, weekly publishing target, and IANA timezone through `GET/PUT /channels/{channel_id}/profile`. The web dashboard exposes the same profile editor. Profile rows are owner-isolated by PostgreSQL RLS; the worker role has read-only access so future research and production jobs can use the saved strategy. This is the configuration foundation for autonomous channel operations; automatic research/script/video generation is not yet connected to this profile.

## Media ingestion and publishing worker

The API streams authenticated MP4, MOV, or WebM uploads at `POST /channels/{channel_id}/media`. Set `MEDIA_STORAGE_BACKEND=filesystem` for the private shared volume (default), or `MEDIA_STORAGE_BACKEND=s3` with `MEDIA_S3_BUCKET`, optional HTTPS `MEDIA_S3_ENDPOINT_URL`, `MEDIA_S3_REGION`, and credentials (or the runtime's IAM role) for S3-compatible object storage. The API and both workers must use the same bucket and compatible access policy. It enforces the `MEDIA_MAX_UPLOAD_BYTES` limit (default 4 GiB), checks container headers, uses generated object names, calculates the actual media-file SHA-256, and rejects path traversal and symlink escapes. The web dashboard binds that digest into the candidate's immutable approval snapshot, uploads a video, creates a candidate, and submits it for your review in one flow. The review inbox streams the video through a short-lived signed URL from the configured backend; the publishing worker privately materializes S3 objects for resumable upload and re-hashes the file before upload. Keep the bucket private and grant only the API and worker identities the required object permissions.

The publishing worker entrypoint is `python -m app.worker`. It uses PostgreSQL leases, checks the exact approved candidate version and digest before upload, decrypts the stored refresh token, refreshes the access token, performs a resumable YouTube upload, and writes the confirmed YouTube video ID to the job and audit log. Failed jobs use bounded retry backoff; revoked Google authorization is marked for reconnection. The worker has not been deployed or tested against a live YouTube account in this repository yet. Because a network interruption can happen after a provider has accepted media, retry reconciliation is still required before claiming exactly-once upload behavior.


## Narration, scene artwork, and video rendering

The dedicated `render-worker` service claims approved script jobs from PostgreSQL, generates narration through an OpenAI-compatible `/audio/speech` endpoint, generates one original scene image per script scene through an OpenAI-compatible `/images/generations` endpoint, and assembles the result with FFmpeg into an H.264 MP4. The worker validates the MP4 with `ffprobe` before moving it to the human video-review queue. It embeds selectable scene-level subtitles as an MP4 `mov_text` track; cue timing is estimated from scene word counts across the narration duration and is not word-level alignment. It does not publish videos.

Configure these deployment-only values before starting the render worker:

- `TTS_PROVIDER_BASE_URL`, `TTS_PROVIDER_API_KEY`, `TTS_PROVIDER_MODEL`, `TTS_PROVIDER_VOICE`
- `VISUAL_PROVIDER_BASE_URL`, `VISUAL_PROVIDER_API_KEY`, `VISUAL_PROVIDER_MODEL`

Provider compatibility, model availability, voice availability, rate limits, and usage charges depend on the selected provider. Missing credentials cause a visible failed production job; the worker does not silently substitute fake narration or stock imagery. The current visual treatment is generated scene artwork with text overlays, not a full nonlinear editor or motion-graphics suite. Configure and test providers in a non-production environment before processing real channel content.

## Container deployment

A Docker Compose deployment is included for PostgreSQL, API, publishing worker, rendering worker, recurring automation worker, static web hosting, and Caddy automatic HTTPS. It is not a hosted deployment; you still need a server, DNS, persistent storage, backups, monitoring, and production Google OAuth configuration.

1. Copy `.env.production.example` to `.env.production`. Set unique strong values for all database passwords and `APP_SECRET_KEY`; use URL-safe database passwords for the compose DSN. Set the real Google OAuth client values, encryption key, HTTPS callback URL, `CORS_ORIGINS`, `NEXT_PUBLIC_API_URL`, and the narration/visual provider credentials listed above. Keep this file out of Git.
2. Set different strong values for `APP_DB_PASSWORD` and `WORKER_DB_PASSWORD`. On a new empty PostgreSQL volume, the init script provisions the separate non-superuser roles `youtube_api` and `youtube_worker`.
3. Build and start PostgreSQL, then apply migrations as the administrative database user:

   ```bash
   docker compose --env-file .env.production build
   docker compose --env-file .env.production up -d db
   docker compose --env-file .env.production run --rm migrate
   docker compose --env-file .env.production up -d api worker render-worker automation-worker web caddy
   ```

4. Point `APP_DOMAIN` and `API_DOMAIN` DNS records at the host and allow inbound ports 80/443. Caddy obtains and renews HTTPS certificates and routes the app/API hostnames. Configure the exact public API origin in `NEXT_PUBLIC_API_URL` and `CORS_ORIGINS`, and the Google OAuth redirect URI as `https://YOUR_API_HOST/integrations/youtube/callback`. Do not expose PostgreSQL publicly.
5. The static web container listens on port 8080 and API on 8000; Compose binds both to loopback and Caddy reverse-proxies the public hostnames. Configure large request-body handling for the configured media upload cap at the edge if your deployment adds another proxy.
6. For an Android debug APK, set the repository Actions variable `NEXT_PUBLIC_API_URL` to the public HTTPS API origin and run the Android APK workflow. A signed release APK requires a protected signing key and a separate release-signing step.

The Compose database init script runs only when PostgreSQL initializes a fresh data volume. For an existing database, provision `youtube_api` and `youtube_worker` with separate passwords and grant them database connect/schema usage before running migration 0006. Never delete a production volume to rerun initialization.


## SEO metadata and thumbnail creative briefs

Pending script drafts can request a provider-backed SEO package through
`POST /channels/{channel_id}/script-drafts/{draft_id}/generate-seo`. The
owner-scoped endpoint saves a validated SEO title, description, tags, hashtags,
thumbnail concept, and image-generation prompt into the draft and records an
audit event. The dashboard exposes the saved package in the script review
inbox. This creates a creative brief, not a rendered thumbnail image; image
generation and thumbnail review remain a separate production step. SEO output
is a draft and must be checked for accuracy before use. The configured
`AI_PROVIDER_*` credentials are required.


## Editorial calendar events

The channel calendar preview is available at `GET /channels/{channel_id}/calendar?weeks=4`. Saved editorial events are managed independently through these owner-scoped endpoints:

- `GET /channels/{channel_id}/calendar/events?limit=100&offset=0` — list saved events (paginated; maximum page size 500).
- `POST /channels/{channel_id}/calendar/events` — create a planned editorial slot.
- `PATCH /channels/{channel_id}/calendar/events/{event_id}` — edit its title, pillar, format, timezone, or scheduled time.
- `DELETE /channels/{channel_id}/calendar/events/{event_id}` — cancel the editorial event (soft cancellation).

Apply `services/api/migrations/0015_calendar_events.sql` after migration 0014, followed by `services/api/migrations/0016_calendar_publish_link.sql`. The table uses forced PostgreSQL row-level security, owner policies, a partial unique index preventing two active events on the same channel/time, and an audit trail for create/update/cancel operations. Time values must include an offset consistent with the selected IANA timezone. Cancelled slots may be reused.

**Important:** editorial calendar events are planning records only. They do not create publish jobs, authorize a YouTube upload, or bypass the final video approval gate. A separate approved release candidate and its approval record are still required before publishing.


## Recurring channel content automation

Each channel can opt into recurring editorial-plan generation. The dashboard exposes the controls in **Channels → Recurring content automation**; the owner can enable/pause a schedule and select a 1–30 day interval.

- `GET /channels/{channel_id}/automation` — read the current schedule (new schedules default to off).
- `PUT /channels/{channel_id}/automation` — set `enabled` and `interval_days`.
- The dedicated `automation-worker` claims due work through a PostgreSQL `FOR UPDATE SKIP LOCKED` lease function, researches recent public YouTube videos through `YOUTUBE_DATA_API_KEY`, ranks evidence by views/day and engagement, attaches source links to review-only briefs, adds recent week-over-week analytics recommendations when snapshots exist, writes an owner-scoped content plan, records an audit event, and retries transient provider failures. If the key is not configured, it records that live research was unavailable and generates strategy-only briefs.
- This automation creates editorial briefs only. It does not generate or approve scripts, render videos, approve releases, or publish uploads. Every video still requires explicit owner review and approval.
- Migration `0022_channel_automation_schedules.sql` creates the schedule table, RLS policy, least-privilege worker grants, and the durable due-work claim function.
- Migration `0023_serial_automation_schedule_claims.sql` limits each worker poll to one schedule claim because the automation worker processes claims serially; this avoids holding leases on later schedules while earlier channels perform external research.

The worker is included in `docker-compose.yml`, `scripts/deploy-production.sh`, and the production smoke test.

## Automated video production review and revisions

- Approved script drafts enter the durable production queue and are rendered by the separate render worker.
- A completed render is submitted to the owner through `POST /channels/{channel_id}/production-jobs/{job_id}/submit-video-review`. The dashboard provides a private preview URL while the job is awaiting review.
- Final review uses `POST /channels/{channel_id}/production-jobs/{job_id}/video-review` with `approved`, `changes_requested`, or `rejected`. Approval creates the exact media-bound release candidate and queues its publish job; the dashboard confirms that approval queues the YouTube upload (private visibility by default).
- A change request moves the production job to `revision_requested`. The owner can then call `POST /channels/{channel_id}/production-jobs/{job_id}/revise-video` with a required editorial note. The AI revision adapter receives the previous script and review feedback, validates a complete replacement script, stores the new snapshot, and queues a fresh render. The new render must pass the final video review gate again.
- Revision generation requires `AI_PROVIDER_BASE_URL`, `AI_PROVIDER_API_KEY`, and `AI_PROVIDER_MODEL`. Provider failures leave the job in `revision_requested`; they do not silently reuse or approve the previous render.
- Migration `0020_production_revision_state.sql` adds the `revision_requested` state to the PostgreSQL status constraint. Apply all migrations before deploying API and worker code.



## Production deployment runbook

Production deployment is an operator-run procedure; CI does not provision cloud resources or publish a live service.

1. Provision a Linux host with Docker Engine and the Docker Compose plugin, persistent disk, DNS, and firewall access for ports 80/443. Caddy in Compose routes the public app hostname to web:8080 and API hostname to api:8000 and manages TLS certificates. Do not expose the database or worker containers publicly.
2. Copy `.env.production.example` to `.env.production`. Replace every example value with unique production credentials. Use distinct database passwords for the admin, API, and worker roles; generate APP_SECRET_KEY with at least 32 random bytes; generate YOUTUBE_TOKEN_ENCRYPTION_KEY from 32 random bytes encoded as URL-safe base64. Set the real HTTPS app/API origins, Google OAuth client ID/secret/redirect URI, YouTube Data API key, and AI/TTS/visual provider credentials.
3. Confirm the Google OAuth redirect URI exactly matches the URI registered in Google Cloud. Keep all secrets in the host's restricted environment file or a secret manager; never commit it.
4. Run `sh scripts/deploy-production.sh .env.production`. The script first validates required secrets, password separation/strength, AES key format, and HTTPS endpoints without printing secret values. It validates Compose, starts PostgreSQL, applies pending migrations, builds and starts the API/web/publishing/render/automation services, and checks container readiness.
5. Run `sh scripts/smoke-test-production.sh .env.production` to re-check all six services, PostgreSQL connectivity, API liveness/readiness, and the web listener after deployment.
6. Check `docker compose --env-file .env.production ps` and `docker compose --env-file .env.production logs --tail=200 api worker render-worker automation-worker web`. The migration runner records applied migration filenames and is safe to re-run.
7. Verify `https://api.example.com/health/live`, `https://api.example.com/health/ready`, and the public web app through the TLS proxy. Replace example hostnames with the configured real domains.
8. Connect a dedicated test YouTube channel, generate a test video, inspect the final rendered file, approve it, and confirm the first upload is private in YouTube Studio. Exercise worker restart recovery and reconciliation before onboarding other channels.
9. Run `sh scripts/backup-production.sh .env.production ./backups` for PostgreSQL and private-media snapshots. Copy backups off-host, encrypt them at rest, define retention, and test a restore before regular operation.

The Compose file intentionally binds web/API ports to loopback. Caddy handles TLS and reverse proxying; DNS and firewall rules allowing ports 80/443 are required. For S3 mode, configure bucket versioning/lifecycle and private access policies separately; the backup script still snapshots only the local media volume, so S3 bucket backup/replication must be configured and tested independently. Local named volumes are not a substitute for off-host backups or highly available object storage. Android debug packaging requires the HTTPS API URL in the GitHub Actions variable `NEXT_PUBLIC_API_URL`; a signed release APK additionally requires protected signing credentials.
