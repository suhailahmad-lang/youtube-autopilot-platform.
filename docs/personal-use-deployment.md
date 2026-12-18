# Personal-use deployment scope

The first operating target is a private, single-owner installation for the project owner. Public SaaS onboarding, customer billing, tenant administration, and public availability are deferred until a separately funded launch.

## Personal-use product boundary

- One trusted owner account operates the installation.
- The owner may connect and manage multiple YouTube channels from that account.
- Research, planning, script drafting, rendering, thumbnail creation, analytics, and calendar workflows remain available where their required provider credentials are configured.
- Script review and final-video review remain explicit gates. A video is never uploaded or scheduled for release without the owner's approval of that exact rendered release.
- Keep media private by default. Do not expose the dashboard, API, database, worker ports, or media volume directly to the public internet.
- Do not add public signup, customer billing, tenant self-service, or public-facing marketing deployment as prerequisites for personal operation.
- Keep the full product architecture and feature scope. Personal use changes deployment and access, not the product's intended capabilities.

## Local personal installation

A domain, public VPS, and S3-compatible storage are not prerequisites for a local-only installation. The repository includes a personal Compose overlay and environment template:

1. Install Docker Desktop (or Docker Engine plus the Compose plugin).
2. Copy `.env.personal.example` to `.env.personal`.
3. Replace the three database passwords and `APP_SECRET_KEY` with unique random values. The Windows helper below generates them automatically; otherwise use `openssl rand -hex 32` separately for each value. Keep `.env.personal` private.
4. Configure provider credentials only when the corresponding feature is needed. Filesystem media storage is the default.
5. Start the local stack from the repository root. The helper validates Compose, starts PostgreSQL, applies migrations, then starts the app:

   ```powershell
   .\scripts\start-personal.ps1
   ```

   Or run the steps manually:

   ```bash
   docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml config --quiet
   docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml up -d db
   docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml --profile ops run --rm migrate
   docker compose --env-file .env.personal -f docker-compose.yml -f docker-compose.personal.yml up -d --build api worker render-worker automation-worker web mailpit
   ```

6. Open the dashboard at `http://localhost:8080`. The API is available at `http://localhost:8000`; PostgreSQL is not published to the host. Stop the stack with the same Compose files and `down`.

The personal overlay deliberately does not start Caddy. The app and API are reachable only from the same computer through localhost. Do not expose these ports through router forwarding or a public tunnel.

### Account email verification

The personal overlay starts a local Mailpit inbox and the personal environment template routes account email to it. After startup, open `http://localhost:8025` to read the owner's verification and password-reset messages. This local inbox does not send mail to external addresses. Keep the Mailpit UI on localhost; do not expose it publicly. Registration remains fail-closed if SMTP delivery or `WEB_APP_URL` is not configured. For a later remote deployment, replace Mailpit with a real TLS-protected SMTP relay and update the sender/domain settings. Do not weaken email verification just to make setup appear to work.

### External provider requirements

Local hosting does not make provider usage free. AI text, narration, image generation, YouTube API access, Google OAuth, email delivery, electricity, and internet connectivity may have costs, quotas, or account requirements. Configure secrets locally and never commit them. Google OAuth must use the exact callback URI registered in the Google Cloud project. YouTube publishing remains approval-gated.

## Cost-conscious hosting direction

Prefer a local computer that the owner controls for the first private installation. Use PostgreSQL and the existing filesystem media backend on that machine. Keep the API, web app, publishing worker, render worker, and automation worker on the same private host initially.

This does not make every workflow free: AI text, narration, image generation, YouTube API access, email delivery, electricity, and internet connectivity may have provider or operating costs. Provider credentials must be configured by the owner; never place secrets in Git.

## Deferred before remote access

Before exposing the personal installation outside the local machine, configure HTTPS, firewall rules, strong production secrets, database and media backups, monitoring, SMTP delivery, Google OAuth redirect URLs, and a tested recovery process. A public domain and remote server can be added later when a budget is available.

## Verification status

These files provide a local deployment path; they do not claim that it has been run on the owner's computer, that provider integrations are configured, or that an Android release APK or live YouTube upload has been deployed. Use the production-readiness checklist for outstanding implementation and live-environment checks.
