# Runbook — Identity

Owner: Identity team — Service tier: 1 — Dashboards: "Identity / Overview" in Grafana

Identity handles login, sessions and access tokens for customers and for the other services. Every Tier-1 journey depends on it. SLOs: 99.95% availability, p99 < 250 ms (see the SLO catalog).

## Error ORB-6001 — Login error spike

Symptom: more than 2% of login requests return a 5xx error for 5 minutes; alert `identity_login_errors_page`.

1. Check the change log: a recent deployment is the most frequent cause. If the canary is still running, it should have rolled back automatically (see the deployment process).
2. Check the identity database panel; if the primary just failed over, follow the database runbook.
3. Customers who cannot log in cannot pay: if login errors exceed 20%, declare a SEV-1.

## Error ORB-6020 — Signing key rotation failed

Access tokens are signed with a key rotated automatically every **90 days**. The previous key stays valid for **24 hours** after a rotation, so tokens already issued keep working.

If the alert `identity_signing_key_rotation_ticket` fires, the automatic rotation failed. The current key keeps working: open a ticket to the Identity team, who must rotate manually within 5 business days. Never copy a signing key outside the secrets vault (see the access and secrets policy).

## Error ORB-6033 — Account lockouts

After **10 failed login attempts in 15 minutes**, an account is locked for 30 minutes. A sudden rise of lockouts on many accounts usually means a credential-stuffing attack: someone is trying leaked passwords at scale.

1. Do not disable the lockout, even if customers complain.
2. Inform the Security team in the incident channel; they decide whether to block source addresses.
3. A lockout wave on more than 1% of active accounts is handled as a SEV-2.
