# Deployment Process

Owner: Platform Engineering — Last review: 2026-02-20

## Standard production deployment

1. The change is merged after review and green CI.
2. **Canary**: the new version receives 5% of the traffic for 30 minutes.
3. **Automatic rollback** if, during the canary, the error rate exceeds 2x the baseline or the p99 latency exceeds the service latency SLO.
4. Progressive rollout: 25%, 50%, then 100%, with 15 minutes between each step.

## Freeze windows

No production deployment (except reliability fixes and critical security patches) is allowed:

- after **16:00 on Fridays** and during weekends;
- during the **last two weeks of December**;
- on a service whose **error budget remaining is below 25%** (see the SLO catalog).

## Emergency changes

An emergency change during a freeze requires approval from the Incident Commander of the ongoing incident, or from the Engineering Manager on duty if there is no incident.
