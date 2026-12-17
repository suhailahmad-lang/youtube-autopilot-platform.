# Security

## Secret handling

- Never commit API keys, OAuth refresh tokens, passwords, signing keys, or production connection strings.
- Use a managed secret store in deployed environments.
- Rotate credentials immediately if they are exposed.
- Encrypt channel OAuth tokens using envelope encryption with keys managed outside the application database.
- Redact authorization headers, tokens, and sensitive provider payloads from logs.

## Access control

- Every channel-scoped operation must be authorized against the authenticated owner and channel membership.
- Never trust a client-supplied channel ID without checking ownership.
- Publishing must fail closed unless the exact candidate version and channel have a recorded owner approval.
- Record security-sensitive actions in an append-only audit log.

## Reporting

Please report suspected vulnerabilities privately to the repository owner. Do not include live secrets or personal data in public issues.
