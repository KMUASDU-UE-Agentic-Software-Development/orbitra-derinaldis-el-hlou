# Runbook — Checkout

Owner: Checkout team — Service tier: 1 — Dashboards: "Checkout / Overview" in Grafana

Checkout turns a basket into an order: it reserves stock, calls the Payments API, then confirms the order. It depends on the Payments API and on Identity (see the service catalog). Latency SLO: p95 < 800 ms (see the SLO catalog).

## Error ORB-3010 — Payment step failing

Symptom: the share of orders failing at the payment step rises; alert `checkout_payment_step_errors_page`.

1. Look at the error codes returned by the Payments API in the "Payment step" panel.
2. If most failures are `ORB-4031` (payment provider timeout), the root cause is on the Payments side: follow the Payments API runbook and page the Payments on-call. Do not change anything in Checkout.
3. Checkout retries a failed payment call **once** only. Never raise the retry count during an incident: a second retry can charge a customer twice.
4. If the checkout success rate drops below 95%, a SEV-1 must be declared (same threshold as in the Payments API runbook).

## Error ORB-3042 — Stock reservation timeout

Symptom: calls to the inventory service exceed 2 seconds; alert `checkout_inventory_timeout_page`.

1. Check the inventory service latency panel and its recent deployments.
2. If more than 10% of reservations time out for 10 minutes, enable the feature flag `checkout.inventory.async_reservation`: orders are accepted and stock is reserved asynchronously.
3. While the flag is on, the nightly reconciliation job cancels orders whose stock could not be reserved, and the customer is notified. Disable the flag once inventory latency has been normal for 30 minutes.

## Error ORB-3105 — Session store memory pressure

Symptom: the checkout session store is above 90% of its memory; alert `checkout_session_store_memory_ticket`.

Old sessions are evicted first, so customers may lose a basket they left open. Scale the session store (see capacity and scaling) and open a ticket to the Checkout team. It becomes a page only if eviction affects active sessions.
