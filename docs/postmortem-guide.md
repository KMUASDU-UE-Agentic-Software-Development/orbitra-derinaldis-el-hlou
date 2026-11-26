# Postmortem Guide

Owner: SRE Guild — Last review: 2026-06-12

A blameless postmortem is mandatory for every SEV-1 and SEV-2 incident (see the incident response process). It is published within 5 business days and reviewed in the weekly reliability review.

## Blameless means

We look for what made the failure possible, not for whom to blame. Write "the deployment was approved without a load test", not "Alex forgot the load test". People who were on call are invited to the review, never summoned.

## Template

Every postmortem has the same sections:

1. **Summary**: what happened, in three sentences, for someone outside the team.
2. **Impact**: duration, users or orders affected, SLO and error budget consumed.
3. **Timeline**: copied from the incident channel kept by the Scribe, in UTC.
4. **Contributing factors**: technical and organisational. There is rarely one root cause.
5. **What went well**: detection, communication, tooling.
6. **Action items**: at most five, each with one owner and a due date.

## Action items

Action items are tracked with the label `postmortem-action`. An action item without an owner is not an action item. Items from a SEV-1 postmortem are due within 30 days; the weekly reliability review follows up on late ones.

## Where to publish

Postmortems are published in the engineering wiki, readable by all engineers. Customer data, secrets and personal names of customers never appear in a postmortem.
