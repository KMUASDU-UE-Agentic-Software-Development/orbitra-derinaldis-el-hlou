# On-call Policy

Owner: Engineering Management — Last review: 2026-05-03

## Rotations

Each Tier-1 and Tier-2 service has a weekly rotation with a **primary** and a **secondary** on-call engineer. The handoff happens every **Monday at 10:00 (Europe/Paris)** during the on-call sync.

## Acknowledgement targets

- Business hours (Mon–Fri, 09:00–18:00): a page must be acknowledged within **5 minutes**.
- Nights, weekends and public holidays: a page must be acknowledged within **10 minutes**.

## Escalation

If a page is not acknowledged within the target, the paging tool (PagerLink) escalates automatically:

1. Primary on-call engineer.
2. Secondary on-call engineer (after the acknowledgement target is missed).
3. Engineering Manager on duty (20 minutes after the initial page if still unacknowledged).

**Any SEV-1 pages the Engineering Manager on duty immediately**, in parallel with the primary on-call, regardless of the time of day.

## Wellbeing

An engineer who was paged more than twice between 22:00 and 07:00 during their shift is entitled to a **recovery day**, to be taken within the following two weeks. Shift swaps must be recorded in PagerLink before they start.
