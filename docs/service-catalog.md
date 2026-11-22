# Service Catalog

Owner: SRE Guild — Last review: 2026-07-01

Every production service has an owner team, a tier, an on-call rotation and a runbook. SLOs are in the SLO catalog.

## Services

| Service | Tier | Owner team | Depends on | Runbook |
|---|---|---|---|---|
| Payments API | 1 | Payments team | external payment provider, `payments-ledger` database | runbook-payments-api.md |
| Checkout | 1 | Checkout team | Payments API, Identity, inventory service, `checkout` database | runbook-checkout.md |
| Identity | 1 | Identity team | `identity` database, Notification service (login codes) | runbook-identity.md |
| Search API | 2 | Search team | dedicated Elasticsearch cluster | runbook-search-api.md |
| Notification service | 2 | Growth team | email and SMS providers | runbook-notification-service.md |

## What the tier means

- **Tier 1**: customers cannot buy without it. Weekly on-call rotation, burn-rate alerts that page, multi-zone deployment.
- **Tier 2**: important but customers can still buy. Weekly on-call rotation; an outage is a SEV-2.
- Internal tools have no tier: they are supported during business hours only.

## Platform teams

Platform Engineering runs the deployment pipeline, the Kubernetes clusters and the databases. The Monitoring Platform team runs logs, dashboards, paging and synthetic checks (see the observability vendors notes).
