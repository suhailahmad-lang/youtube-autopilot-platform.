# Workflow contract

Long-running production work must execute as durable, restart-safe workflows. The API request handler must not hold a request open while media is generated or rendered.

## Activity requirements

- Every activity has a stable idempotency key derived from owner, channel, candidate, version, and operation.
- Activities write outputs to immutable object keys and persist checksums before advancing workflow state.
- Retries use bounded exponential backoff with jitter and classify permanent versus transient provider failures.
- External provider calls carry correlation IDs; secrets and raw authorization headers are redacted.
- Workflow state transitions are validated centrally and audited.
- Cancellation and manual pause/resume are first-class states.

## Publishing boundary

The publish activity is the final external side effect. It must re-load the candidate and approval snapshot from the database, verify owner/channel authorization and content hash, then call the publishing authorization service immediately before invoking YouTube. Any mismatch fails closed. The workflow may prepare a release, but it may never grant its own approval.
