# Ops Glossary

Owner: SRE Guild — Last review: 2026-07-01

## Incidents

- **SEV-1 to SEV-4**: incident severity levels, from customer-facing outage (SEV-1) to cosmetic issue (SEV-4). Definitions in the incident response process.
- **IC — Incident Commander**: the person who coordinates the response and owns decisions during an incident.
- **MTTA — Mean time to acknowledge**: average time between a page and its acknowledgement by the on-call engineer.
- **MTTR — Mean time to resolve**: average time between the opening of an incident and its resolution. Only resolved incidents count; open incidents are excluded.
- **Postmortem**: the blameless written analysis of an incident (see the postmortem guide).
- **Runbook**: the step-by-step procedure for a given alert or error code.

## Reliability

- **SLI — Service level indicator**: a measured value, such as the share of successful requests.
- **SLO — Service level objective**: the target for an SLI over a window, such as 99.9% over 28 days.
- **Error budget**: what the SLO allows to fail, `1 - SLO` over the window.
- **Burn rate**: how fast the error budget is being consumed compared with a steady pace.
- **RPO / RTO**: recovery point objective (how much data we may lose) and recovery time objective (how long a restore may take).

## Delivery

- **Canary**: a new version receiving a small share of traffic before the full rollout.
- **Freeze window**: a period when production deployments are not allowed.
- **WORM**: write once, read many; storage that cannot be modified or deleted early.

## Tools

- **PagerLink**: the paging and on-call scheduling tool.
- **Pulse**: the internal synthetic checks tool.
