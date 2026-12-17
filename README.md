# YouTube Autopilot Platform

A multi-channel YouTube operations platform designed around durable workflows, isolated channel workspaces, human approval, and measurable production quality.

## Product boundary

- Supports multiple independently configured channels and both Shorts and long-form production workflows.
- Keeps research, planning, asset production, quality checks, and analytics as explicit workflow stages.
- **Public publishing is approval-gated.** A video cannot be uploaded or scheduled for public release until an authorized owner approves that exact release candidate.
- Provider credentials and secrets are supplied at deployment time. Never commit them to this repository.
- External AI, media, storage, and YouTube integrations are adapters; provider quotas, costs, and availability remain real operational constraints.

## Architecture

- API: Python, FastAPI, Pydantic settings.
- Persistence: PostgreSQL; migrations are managed separately from application startup.
- Background execution: durable workflow orchestration (Temporal integration planned) with idempotent activities.
- Media: FFmpeg workers and S3-compatible object storage.
- Web application: Next.js/TypeScript (separate application package to be added).
- Integrations: YouTube Data API and Analytics API behind replaceable adapters.

## Repository status

This is the initial engineering foundation, not a deployed or fully operational service. No cloud resources have been provisioned, no credentials have been configured, and no videos are published by this repository yet. Build and deployment status will be documented as real capabilities are added.

## Local API development

1. Use Python 3.12 or newer.
2. Copy `.env.example` to `.env` and set a strong local `APP_SECRET_KEY`.
3. Install dependencies with `pip install -e '.[dev]'`.
4. Run `uvicorn app.main:app --reload --app-dir services/api`.
5. Run tests with `pytest`.

Do not expose the development server to the public internet. Production deployments require TLS, managed secrets, a persistent database, object storage, backups, monitoring, and an explicit release process.

## Authentication foundation

The API now includes:
- `POST /auth/register` to create an account (minimum 12-character password).
- `POST /auth/login` to obtain a short-lived signed bearer token.
- `GET /auth/me` to retrieve the authenticated account.
- Argon2id password hashing; plaintext passwords are never persisted.
- Owner identity is derived from the signed token before setting PostgreSQL's transaction-local RLS context.

Apply `services/api/migrations/0002_authentication.sql` after the initial schema migration. Set a unique random `APP_SECRET_KEY` of at least 32 bytes and keep it in the deployment secret manager, never in Git.

This is the authentication foundation, not a complete public account-security program yet. Before internet-facing launch, add email verification, password reset, login/register rate limiting, refresh-token rotation/revocation, and a dedicated restricted database role. The API must be deployed behind TLS and an abuse-protection layer.

## YouTube OAuth connection

The API includes an owner-authenticated connection flow:
- `POST /integrations/youtube/connect` creates a 10-minute, single-use OAuth state and returns the Google authorization URL.
- `GET /integrations/youtube/callback` validates and consumes that state, exchanges the authorization code, verifies the accessible YouTube channel profile, and stores the channel connection.
- Requested Google scopes are YouTube read-only and upload. Upload execution remains a separate approval-gated workflow; the OAuth callback does not upload or publish content.
- Refresh tokens are encrypted with AES-256-GCM before persistence. The nonce is stored with the ciphertext, and the channel ID plus key version are authenticated as associated data.

Apply `services/api/migrations/0003_youtube_oauth.sql` after migrations 0001 and 0002. Configure `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, and `GOOGLE_OAUTH_REDIRECT_URI` in the deployment secret manager. The redirect URI must exactly match the URI registered in Google Cloud. Configure `YOUTUBE_TOKEN_ENCRYPTION_KEY` as URL-safe base64 encoding of a unique random 32-byte key and set `YOUTUBE_TOKEN_KEY_VERSION`. Never use the example or a shared development key in production.

The current encryption-key configuration is a deployment secret, not a managed KMS integration. Before production launch, move key custody and rotation to a managed KMS or secrets-backed envelope-encryption service, restrict callback rate/abuse, add OAuth disconnect and token revocation, and test the production PostgreSQL RLS policies using the actual least-privilege application role.
