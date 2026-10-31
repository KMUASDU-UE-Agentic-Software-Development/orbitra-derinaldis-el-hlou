# Alerting Guidelines

Owner: Monitoring Platform team — Last review: 2026-04-18

## Principles

1. **Alert on symptoms, not causes.** Page on what users feel (errors, latency, saturation of a user journey), not on CPU usage of a single host.
2. **Every page must be actionable** and must link to a runbook. An alert without a runbook is rejected in review.
3. **Pages are for humans awake at 3 a.m.** If it can wait until the morning, it is a ticket, not a page.

## SLO burn-rate alerts

Tier-1 services use multi-window burn-rate alerts on their error budget:

- Fast burn: 2% of the 28-day budget consumed in 1 hour → page.
- Slow burn: 5% of the budget consumed in 6 hours → page.
- 10% of the budget consumed in 3 days → ticket.

## Naming

Alert names follow `<service>_<symptom>_<severity>`, for example `payments_api_error_rate_page`.

## Hygiene

Noisy alerts are reviewed monthly by the Monitoring Platform team. An alert that fired more than 10 times in a month without leading to an action is either fixed or deleted.
