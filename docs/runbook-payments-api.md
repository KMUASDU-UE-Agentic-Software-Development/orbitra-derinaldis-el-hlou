# Runbook — Payments API

Owner: Payments team — Service tier: 1 — Dashboards: "Payments / Overview" in Grafana

## Error ORB-4031 — Payment provider timeout

Symptom: requests to the external payment provider exceed the 3-second timeout; alert `payments_api_provider_timeout_page`.

1. Check the provider status page and the "Provider latency" panel.
2. If more than 20% of provider calls time out for 5 minutes, fail over to the secondary provider by enabling the feature flag `payments.provider.failover`.
3. Declare a SEV-1 if checkout success rate drops below 95%.
4. Disable the failover flag once the primary provider has been stable for 30 minutes.

## Error ORB-5002 — Ledger write conflict

Symptom: optimistic-lock conflicts when writing to the ledger database.

1. Check for a stuck batch job in the "Ledger jobs" panel; a stuck reconciliation job is the usual cause.
2. Pause the reconciliation job with `payctl jobs pause reconciliation`.
3. Never retry ledger writes manually: duplicate payments are worse than delayed ones.

## Error ORB-5100 — Certificate expiry

The mTLS certificate towards the provider is renewed automatically 15 days before expiry. If the alert `payments_api_cert_expiry_ticket` fires, the automatic renewal failed: open a ticket to the Platform Engineering team.
