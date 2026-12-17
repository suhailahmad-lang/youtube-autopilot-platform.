# Personal-use deployment scope

The first operating target is a private, single-owner installation for the project owner. Public SaaS onboarding, customer billing, tenant administration, and public availability are deferred until a separately funded launch.

## Personal-use product boundary

- One trusted owner account operates the installation.
- The owner may connect and manage multiple YouTube channels from that account.
- Research, planning, script drafting, rendering, thumbnail creation, analytics, and calendar workflows remain available where their required provider credentials are configured.
- Script review and final-video review remain explicit gates. A video is never uploaded or scheduled for release without the owner's approval of that exact rendered release.
- Keep media private by default. Do not expose the dashboard, API, database, worker ports, or media volume directly to the public internet.
- Do not add public signup, customer billing, tenant self-service, or public-facing marketing deployment as prerequisites for personal operation.

## Cost-conscious hosting direction

Prefer a local computer that the owner controls for the first private installation. Use PostgreSQL and the existing filesystem media backend on that machine. Keep the API, web app, publishing worker, render worker, and automation worker on the same private host initially. A domain, public VPS, and S3-compatible storage are not prerequisites for local-only development and testing.

This does not make every workflow free: AI text, narration, image generation, YouTube API access, email delivery, electricity, and internet connectivity may have provider or operating costs. Provider credentials must be configured by the owner; never place secrets in Git.

## Deferred before remote access

Before exposing the personal installation outside the local machine, configure HTTPS, firewall rules, strong production secrets, database and media backups, monitoring, SMTP delivery, Google OAuth redirect URLs, and a tested recovery process. A public domain and remote server can be added later when a budget is available.

## Verification status

This document records the agreed product scope; it does not claim that a local installation, external provider integration, production server, Android release APK, or live YouTube upload has been deployed or verified. Use the production-readiness checklist for outstanding implementation and live-environment checks.
