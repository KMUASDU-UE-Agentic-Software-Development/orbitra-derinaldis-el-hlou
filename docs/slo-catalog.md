# SLO Catalog

Owner: SRE Guild — Last review: 2026-07-01

All SLOs are measured over a rolling **28-day window**.

| Service | Tier | Availability SLO | Latency SLO |
|---|---|---|---|
| Payments API | 1 | 99.95% | p99 < 400 ms |
| Checkout | 1 | 99.9% | p95 < 800 ms |
| Identity | 1 | 99.95% | p99 < 250 ms |
| Search API | 2 | 99.9% | p95 < 300 ms |
| Notification service | 2 | 99.5% | 95% of notifications delivered in < 60 s |

## Error budget policy

The error budget is `1 - SLO` over the window. For the Payments API, 99.95% over 28 days represents about **20 minutes** of allowed unavailability.

- Budget remaining < 25%: only reliability fixes and critical security patches may be deployed to the service (see the deployment process).
- Budget exhausted: the owning team stops feature work on that service until the budget is back above 25%, and a reliability review is scheduled.
