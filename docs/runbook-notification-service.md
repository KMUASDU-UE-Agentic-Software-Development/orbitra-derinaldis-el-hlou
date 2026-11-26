# Runbook — Notification service

Owner: Growth team — Service tier: 2 — Dashboards: "Notifications / Overview" in Grafana

The Notification service sends transactional emails and SMS: order confirmations, password resets, one-time login codes. SLOs: 99.5% availability, 95% of notifications delivered in less than 60 seconds (see the SLO catalog). An outage of the Notification service is a SEV-2.

## Error ORB-8001 — Email provider rejecting messages

Symptom: the email provider answers with rate-limit errors; alert `notifications_email_rejected_page`.

1. Check the provider status page and the "Email rejections" panel.
2. Enable the feature flag `notifications.email.secondary_pool` to send through the secondary sender pool.
3. Marketing emails are paused automatically while the flag is on: transactional messages have priority.

## Error ORB-8015 — Queue backlog

Symptom: more than 10,000 messages waiting for more than 10 minutes; alert `notifications_queue_backlog_page`.

Scale the consumers (see capacity and scaling). Messages are processed again in order of priority, not in order of arrival: one-time login codes first, then order confirmations, then the rest. A code older than 10 minutes is discarded, because it has expired anyway.

## Error ORB-8030 — SMS provider unavailable

When the SMS provider is down, one-time login codes are sent by email instead. Inform the Identity on-call in the incident channel: customers without access to their mailbox cannot log in, which may raise login complaints.
