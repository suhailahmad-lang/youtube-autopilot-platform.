# Production readiness checklist

This checklist distinguishes code in the repository from capabilities that require real infrastructure or provider verification.

## Implemented in the repository

- [x] FastAPI authentication and owner-scoped channel/candidate workflows.
- [x] Explicit approval bound to a candidate version and content digest.
- [x] Channel strategy profiles (niche, audience, language, content pillars, voice, formats, cadence, timezone).
- [x] Authenticated MP4/MOV/WebM media ingestion with size limits, container checks, SHA-256 digest, and private-volume storage.
- [x] Short-lived signed video review playback.
- [x] Durable PostgreSQL publish queue, atomic claim function, worker leases, retry backoff, and separately credentialed API/worker DB roles.
- [x] Resumable YouTube upload adapter and worker lifecycle code.
- [x] Responsive static web dashboard, PWA manifest, Capacitor Android wrapper, Docker Compose deployment skeleton.
- [x] CI checks for API lint/tests, web production build, Compose config, and DB bootstrap shell syntax.

## Required before a real deployment

- [ ] Provision a server, DNS, HTTPS reverse proxy, persistent disk, PostgreSQL backups, monitoring, and alerting.
- [ ] Set unique production secrets in .env.production; do not commit the file.
- [ ] Register the exact Google OAuth redirect URI and configure YouTube Data API access.
- [ ] Apply migrations 0001–0007 to a real PostgreSQL database as the database administrator.
- [ ] Verify youtube_api and youtube_worker roles, RLS policies, and claim-function permissions against PostgreSQL (CI currently uses SQLite for API tests).
- [ ] Configure the reverse proxy to stream large request bodies and allow the configured upload size.
- [ ] Complete a real Google OAuth connection and a private test upload, then verify job recovery and reauthorization.
- [ ] Set the GitHub Actions variable NEXT_PUBLIC_API_URL to the public HTTPS API origin to enable the Android debug APK workflow.
- [ ] Provision a protected Android signing key before creating a signed release APK.

## Product capabilities still to build

- [ ] Automated topic research, trend/competitor analysis, and source verification.
- [ ] AI script and storyboard generation from channel strategy profiles.
- [ ] Automated video assembly/rendering, captions, voice, and quality checks.
- [ ] Thumbnail generation/upload, metadata/SEO workflow, and content calendar.
- [ ] YouTube Analytics ingestion, performance feedback loops, and evidence-based scheduling.
- [ ] Provider-side resumable upload-session persistence and reconciliation for ambiguous network failures.

A green CI run verifies code-level checks only. It does not mean a production service, live Google integration, public website, or APK has been deployed.
