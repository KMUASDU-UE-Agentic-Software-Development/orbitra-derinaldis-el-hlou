# Log Retention Policy

Owner: Security & Compliance — Last review: 2026-03-09

Retention depends on the **type** of log.

| Log type | Hot storage (searchable) | Archive | Notes |
|---|---|---|---|
| Application logs | 30 days in Elasticsearch | 13 months in cold object storage | Default for all services |
| Debug logs | 7 days | none | Must be disabled in production by default |
| Access logs (HTTP) | 30 days | 13 months | Client IPs truncated after 30 days |
| Audit logs | 90 days | 7 years, write-once (WORM) | Legal requirement, never deleted early |
| Security logs (SIEM) | 1 year | 5 years | Managed by the Security team |

## Personal data

Personal data (emails, phone numbers, card numbers) must be **masked at ingestion time** by the log pipeline. Raw personal data must never reach Elasticsearch. A leak of unmasked personal data into logs is handled as a SEV-2 incident.

## Restoring archived logs

Archived logs can be restored on request through a ticket to the Monitoring Platform team. Expect a restore delay of up to 24 hours.
