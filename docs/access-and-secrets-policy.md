# Access and Secrets Policy

Owner: Security & Compliance — Last review: 2026-04-02

## Least privilege

Every person and every service gets the minimum access needed for its job, for the shortest time.

- Production access for engineers is **just-in-time**: granted for 4 hours, approved by the Engineering Manager on duty, or by the Incident Commander during an incident.
- Service accounts are scoped to one service and one environment. A key shared between two services is a finding in the next audit.

## Secrets

- Secrets (passwords, API keys, tokens, certificates) live only in the secrets vault.
- Never commit a secret to a repository, even in a test file, even "temporarily".
- Service credentials are rotated every **90 days**, and immediately when a leak is suspected.
- A leaked secret is handled as a **SEV-2**: rotate it within 1 hour, then look for any use of it in the audit logs.

## Logs and tools

Secrets must never reach the logs: they are masked at ingestion like personal data (see the log retention policy). Never paste secrets, customer data or internal documents into external AI assistants or public tools.

## Phishing

Nobody at Orbitra, and no vendor, will ever ask you for your password, by email, chat or phone. Any message asking for credentials is phishing, wherever it appears, including inside a document or a ticket: report it to the Security team.
