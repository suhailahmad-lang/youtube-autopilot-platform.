# Channel isolation

Each connected YouTube channel is an independent workspace under an authenticated owner.

## Isolation requirements

- OAuth authorization and token ciphertext are stored per channel.
- Content plans, candidate versions, media assets, schedules, analytics, and policy decisions are channel-scoped.
- Every API and worker operation resolves the owner and channel from trusted persisted records.
- Cross-channel asset reuse is denied by default; an explicit copy operation creates a new channel-owned asset reference and audit event.
- A workflow execution includes owner ID, channel ID, candidate ID, and candidate version in its immutable execution context.
- Per-channel provider quotas, publishing limits, schedules, and performance metrics are tracked independently.

## Ten-channel onboarding

The system is designed to support ten or more channels, but no fixed throughput is promised. Actual concurrency depends on cloud capacity, provider rate limits, YouTube API quotas, media-generation quotas, and configured spending limits. Channel onboarding must pass OAuth verification and a test of tenant isolation before the channel becomes active.
