# Incident Response Process

Owner: SRE Guild — Last review: 2026-06-12

## Severity levels

| Severity | Definition | Examples |
|---|---|---|
| SEV-1 | Customer-facing outage or data loss on a Tier-1 service | Payments API down, checkout failing for all users |
| SEV-2 | Major degradation of a Tier-1 service, or outage of a Tier-2 service | Search latency x5, Notification service down |
| SEV-3 | Minor degradation, workaround available | One region slower than usual |
| SEV-4 | Cosmetic or internal-only issue | Broken link on an internal dashboard |

Tier-1 services: Payments API, Checkout, Identity. Tier-2 services: Search API, Notification service.

## Roles

- **Incident Commander (IC)**: coordinates the response, owns decisions. For SEV-1 and SEV-2 the primary on-call engineer is IC until explicitly handed over.
- **Communications Lead**: owns the public status page and internal updates.
- **Scribe**: keeps the incident timeline in the incident channel.

## Timelines

- SEV-1: the first public status page update must be published **within 30 minutes** of incident declaration, then updated **every 30 minutes** until resolution.
- SEV-2: first status page update within 60 minutes, then every hour.
- SEV-3 and SEV-4: no public communication required.

## Declaring an incident

Any engineer can declare an incident with the `/incident declare` command in the chat tool. When in doubt, declare: downgrading is cheap, a late declaration is not.

## After the incident

A **blameless postmortem** is mandatory for SEV-1 and SEV-2 incidents. It must be published within **5 business days** and reviewed in the weekly reliability review. Action items are tracked with the label `postmortem-action`.
